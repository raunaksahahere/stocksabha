"""Market shocks -> bounded probability updates -> explained trade diff.

Update rule per affected company: p' = sigmoid(logit(p) + clip(s_i * 0.4 * severity, -0.4, 0.4)),
then |p' - p| <= 0.10 and p' within [prob_floor, prob_cap]. s_i in [-1, 1] is a sensitivity
from sector / beta / leverage; the desk keeps updates small because the model is weak.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from app.core.schemas import Portfolio, ShockEvent, TradeDiff
from app.portfolio._data import betas, panels, universe, window_returns
from app.portfolio.sectors import high_beta_cluster, is_defensive, is_rate_sensitive, sector_map

MAX_DP = 0.10
MAX_DLOGIT = 0.4
_POSITIVE_WORDS = (
    "boost",
    "positive",
    "windfall",
    "upgrade",
    "approval",
    "approved",
    "beat",
    "tailwind",
    "relief",
    "stimulus",
    "tax cut",
    "rally",
    "wins",
    "order win",
)


def _logit(p: float) -> float:
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def _leverage(corpus) -> dict[str, float]:
    """Latest published debt/equity per company (results dated <= as_of)."""
    df = getattr(corpus.raw, "results", None)
    if df is None or len(df) == 0 or "total_debt" not in df.columns or "net_worth" not in df.columns:
        return {}
    d = df.copy()
    d["pub"] = (pd.to_datetime(d["period_end"], errors="coerce") + pd.Timedelta(days=20)).dt.strftime("%Y-%m-%d")
    d = d[d["pub"] <= corpus.as_of].sort_values("pub")
    out = {}
    for c, g in d.groupby("company"):
        r = g.iloc[-1]
        if pd.notna(r["total_debt"]) and pd.notna(r["net_worth"]) and r["net_worth"] > 0:
            out[str(c)] = float(r["total_debt"] / r["net_worth"])
    return out


def _betas(corpus) -> dict[str, float]:
    close, _ = panels(corpus)
    names = universe(corpus, close, min_obs=20)
    if not names:
        return {}
    return dict(zip(names, betas(window_returns(close, names, 250))))


def _severity(shock: ShockEvent) -> float:
    if shock.kind in ("rate_hike", "rate_cut"):
        return float(np.clip(abs(shock.magnitude_bps or 50.0) / 100.0, 0.25, 1.0))
    return 1.0


def _sign(shock: ShockEvent) -> float:
    d = (shock.description or "").lower()
    if shock.kind == "rate_cut":
        return 1.0
    if shock.kind in ("sector_shock", "company_event") and any(k in d for k in _POSITIVE_WORDS):
        return 1.0
    return -1.0


_BROAD_RATE = (0.4, "most stocks move somewhat with interest rates")


def _rate_base(sec: str, inferred: bool, high_beta: str) -> tuple[float, str]:
    """Rate sensitivity from the sector (or, when sectors are inferred, from the highest-beta cluster)."""
    if inferred:
        if sec == high_beta:
            return 1.0, f"{sec} is the highest-beta group, used as the rate-sensitive proxy (sectors are inferred)"
        return _BROAD_RATE
    if is_rate_sensitive(sec):
        return 1.0, f"{sec} is a rate-sensitive sector"
    if is_defensive(sec):
        return 0.2, f"{sec} is usually less sensitive to interest rates"
    return _BROAD_RATE


def _rate_sensitivities(corpus, companies, smap, inferred: bool) -> dict[str, tuple[float, str]]:
    """Rate moves: sector sensitivity, raised for companies whose debt exceeds their net worth."""
    lev = _leverage(corpus)
    high_beta = high_beta_cluster(smap, _betas(corpus)) if inferred else ""
    out = {}
    for c in companies:
        s, why = _rate_base(smap.get(c, ""), inferred, high_beta)
        de = lev.get(c)
        if de is not None and de > 1.0:
            s = min(1.0, s + 0.3)
            why += f", and its latest reported debt is {de:.1f}x its net worth"
        out[c] = (s, why)
    return out


def _crash_sensitivities(corpus, companies) -> dict[str, tuple[float, str]]:
    """Market crash: sensitivity scales with beta to the index."""
    beta = _betas(corpus)
    out = {}
    for c in companies:
        b = beta.get(c, 1.0)
        why = f"its beta to the market is {b:.2f}, so it tends to fall {'more' if b > 1 else 'less'} than the market"
        out[c] = (float(np.clip(b / 1.5, 0.0, 1.0)), why)
    return out


def _event_sensitivities(shock: ShockEvent, companies, smap) -> dict[str, tuple[float, str]]:
    """Sector shock or company event: named companies fully, same-sector peers partly."""
    secs = {s.strip().lower() for s in shock.sectors}
    named = set(shock.companies)
    out = {}
    for c in companies:
        if c in named:
            out[c] = (1.0, "it is named in the event")
        elif smap.get(c, "").strip().lower() in secs:
            out[c] = (0.8 if shock.kind == "sector_shock" else 0.4, f"it is in the affected sector ({smap.get(c)})")
    return out


def sensitivities(shock: ShockEvent, corpus, cfg) -> dict[str, tuple[float, str]]:
    """company -> (s in [-1,1] magnitude before sign, plain-language why)."""
    smap, inferred = sector_map(corpus)
    companies = corpus.companies()
    if shock.kind in ("rate_hike", "rate_cut"):
        return _rate_sensitivities(corpus, companies, smap, inferred)
    if shock.kind == "market_crash":
        return _crash_sensitivities(corpus, companies)
    return _event_sensitivities(shock, companies, smap)


def apply_shock(probs: dict[str, float], shock: ShockEvent, corpus, cfg) -> tuple[dict[str, float], dict[str, str]]:
    """Shift each company's probability by its shock sensitivity; returns new probabilities and reasons."""
    fc = cfg.forecast
    sev, sign = _severity(shock), _sign(shock)
    sens = sensitivities(shock, corpus, cfg)
    if shock.kind in ("rate_hike", "rate_cut", "market_crash") and sens:
        # forecasts are RELATIVE to an equal-weight index of these same stocks, so a market-wide shock
        # cannot lower everyone: centre the sensitivities so the more exposed names move against the rest
        mu = float(np.mean([v[0] for v in sens.values()]))
        sens = {
            c: (v[0] - mu, v[1] if v[0] >= mu else v[1] + ", so it should hold up better than the average stock")
            for c, v in sens.items()
        }
    new = dict(probs)
    reasons: dict[str, str] = {}
    cause = shock.description.strip() or shock.kind.replace("_", " ")
    for c, p in probs.items():
        if c not in sens:
            continue
        s, why = sens[c]
        dl = float(np.clip(sign * s * MAX_DLOGIT * sev, -MAX_DLOGIT, MAX_DLOGIT))
        if abs(dl) < 1e-9:
            continue
        q = _sigmoid(_logit(p) + dl)
        q = float(np.clip(q, p - MAX_DP, p + MAX_DP))
        q = float(np.clip(q, fc.prob_floor, fc.prob_cap))
        if abs(q - p) < 1e-6:
            continue
        new[c] = q
        verb = "lowered" if q < p else "raised"
        reasons[c] = (
            f'Shock: "{cause}". {c}: {why}, so the desk {verb} its probability of beating the index '
            f"from {p * 100:.0f}% to {q * 100:.0f}% (bounded update, at most 10 points)."
        )
    return new, reasons


def shock_cash_bump(shock: ShockEvent) -> float:
    """Extra cash to hold after a shock (passed to build_portfolio(extra_cash=...))."""
    return {"market_crash": 0.05, "rate_hike": 0.03, "sector_shock": 0.02}.get(shock.kind, 0.0)


def diff_portfolios(old: Portfolio, new: Portfolio, reasons: dict[str, str]) -> list[TradeDiff]:
    """Weight changes between two portfolios, largest first, with reasons."""
    a = {x.company: x.weight for x in old.positions}
    b = {x.company: x.weight for x in new.positions}
    diffs = []
    for c in set(a) | set(b):
        ow, nw = a.get(c, 0.0), b.get(c, 0.0)
        if abs(nw - ow) < 1e-4:
            continue
        r = reasons.get(c)
        if not r:
            if new.cash_weight - old.cash_weight > 0.005:
                r = (
                    f"Trimmed pro rata as cash rose from {old.cash_weight * 100:.0f}% to {new.cash_weight * 100:.0f}%."
                    if nw < ow
                    else "Rebalanced to keep sector and single-name limits after other changes."
                )
            else:
                r = "Rebalanced to keep sector, single-name and turnover limits after other positions changed."
        diffs.append(TradeDiff(company=c, old_weight=ow, new_weight=nw, reason=r))
    diffs.sort(key=lambda d: (-abs(d.new_weight - d.old_weight), d.company))
    return diffs
