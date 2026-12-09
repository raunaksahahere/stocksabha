"""Base (numeric) forecast: P(20-day return beats the equal-weight index).

    logit p = logit(b) + lam * c * S + clip(text_tilt)
    p       = clip(sigmoid(.), prob_floor, prob_cap)

- S: prior-signed composite of cross-sectional z-scores (features.py), re-standardised.
- b: pooled historical frequency of beating the index, halved toward 0.5, clipped [0.45, 0.52].
- c: Platt slope of an L2 logistic (C=0.05) of y on S, fitted ONLY on labels whose 20-day window
     ended on or before as_of; floored at 0 (a contrarian history means "no signal", not "flip it").
- lam: chosen by the walk-forward backtest (0.5; 0.3 if IC t < 1; 0 if model Brier >= constant base
     rate Brier) and stored in BaseForecast.features["lam"] so final_probability is self-contained.
"""

from __future__ import annotations

import numpy as np

from app.core.config import Config
from app.core.schemas import BaseForecast
from app.forecast.backtest import fit_calibration, logit, run_backtest, sigmoid
from app.forecast.features import fmt_pct, get_panels, latest_features
from app.forecast.priors import load_priors

_NOTE_RULES = {
    "mom3": ("3-month return excluding the last week", "momentum"),
    "rev1w": ("1-week return", "short-term reversal"),
    "vol60": ("60-day volatility", "volatility"),
    "d52": ("distance from 52-week high", "52-week-high proximity"),
    "eg": ("PAT growth year on year", "earnings growth"),
    "cfo_pat": ("cash conversion", "cash conversion"),
}


def _strength(contrib: float, good: str = "strong", bad: str = "weak") -> str:
    return good if contrib > 0 else bad


def _d52_note(v: float, lean: str) -> str:
    if v < 0:
        return f"The stock is {fmt_pct(-v)} below its 52-week high, which {lean}."
    return f"The stock is at its 52-week high, which {lean}."


# feature -> (sign of its effect on the forecast, sentence builder(value, contribution, lean))
_NOTE_TEXT = {
    "mom3": (1, lambda v, c, lean: f"3-month return excluding the last week was {fmt_pct(v)}, which {lean} (momentum)."),
    "rev1w": (1, lambda v, c, lean: f"5-day return was {fmt_pct(-v)}; short-term reversal {lean}."),
    "vol60": (
        -1,
        lambda v, c, lean: (
            f"60-day volatility of {fmt_pct(v)} annualised is {_strength(c, 'low', 'high')} versus peers, which {lean}."
        ),
    ),
    "d52": (1, lambda v, c, lean: _d52_note(v, lean)),
    "eg": (
        1,
        lambda v, c, lean: (
            f"Latest published PAT growth versus a year earlier is {_strength(c)} relative to peers, which {lean}."
        ),
    ),
    "cfo_pat": (
        1,
        lambda v, c, lean: f"Cash conversion (operating cash flow versus PAT) is {_strength(c)} relative to peers, which {lean}.",
    ),
}


def _notes(f: dict[str, float]) -> list[str]:
    """Plain-language drivers, strongest first. Price numbers use the same formatting as the
    derived price-summary passage so they can be cited from it."""
    items = []
    for k, (sign, text) in _NOTE_TEXT.items():
        z, v = f.get("z_" + k), f.get(k)
        if z is None or v is None or abs(sign * z) < 0.5:
            continue
        contrib = sign * z
        lean = "supports outperformance" if contrib > 0 else "weighs against outperformance"
        items.append((abs(contrib), text(v, contrib, lean)))
    items.sort(key=lambda t: -t[0])
    notes = [t for _, t in items[:4]]
    return notes or ["No price or results feature is far from the peer average; the forecast stays near the base rate."]


def compute_base(corpus, cfg: Config) -> dict[str, BaseForecast]:
    """Base forecast for every company from price and results features, weighted by the backtest."""
    P = get_panels(corpus, cfg)
    bt = run_backtest(corpus, cfg)
    lam = float(bt.lam_recommended)
    pri = load_priors()
    if pri is not None:
        # Real-market evidence caps how much weight the price signal may get: a short dataset can
        # look predictive by chance; the long NSE history decides whether that is plausible.
        # Override only when the dataset's own walk-forward evidence is strong (IC t >= 2 and the
        # bootstrap CI of the Brier improvement excludes zero).
        strong = (bt.ic_t or 0) >= 2 and bool(bt.brier_diff_ci90) and bt.brier_diff_ci90[1] < 0
        if float(pri.get("lam_prior", 0.0)) == 0 and not strong:
            lam = 0.0
    H = cfg.forecast.horizon_days
    last_label = len(P.px) - 1 - H
    b_hat, b, c, n_train = fit_calibration(P, last_label) if last_label >= 0 else (0.5, 0.5, 0.0, 0)
    feats = latest_features(corpus, cfg)
    out: dict[str, BaseForecast] = {}
    for co in corpus.companies():
        f = dict(feats.get(co, {"S": 0.0}))
        S = float(f.get("S", 0.0))
        f.update(base_rate=b, base_rate_hat=b_hat, platt_c=c, lam=lam, n_train=float(n_train), signal_logit=lam * c * S)
        if bt.ic_t is not None:
            f["backtest_ic_t"] = bt.ic_t
        notes = _notes(f) if co in feats else ["No price history available at the as-of date; base rate only."]
        if lam == 0:
            if pri is not None and pri.get("lam_prior", 0) == 0:
                notes.append(
                    "On held-out recent years of real NSE price history, these price signals did not beat a constant base rate "
                    "out-of-sample, so they get zero weight; the forecast stays near the base rate."
                )
            else:
                notes.append(
                    "The walk-forward backtest did not beat a constant base rate, so the price/results signal gets zero weight."
                )
        out[co] = BaseForecast(
            company=co, base_logit=logit(b), signal=S, signal_confidence=float(np.clip(c, 0, 1)), features=f, feature_notes=notes
        )
    return out


def final_probability(base: BaseForecast, tilt_logit: float, cfg: Config) -> float:
    """Base probability plus a capped text tilt, clipped to the forecast band."""
    lam = float(base.features.get("lam", cfg.forecast.lam))
    cap = cfg.forecast.text_tilt_cap_logit
    tilt = float(np.clip(tilt_logit if np.isfinite(tilt_logit) else 0.0, -cap, cap))
    sig = lam * base.signal_confidence * base.signal
    z = (base.base_logit if np.isfinite(base.base_logit) else 0.0) + (sig if np.isfinite(sig) else 0.0) + tilt
    p = float(sigmoid(z))
    return float(np.clip(p, cfg.forecast.prob_floor, cfg.forecast.prob_cap))


def components(base: BaseForecast, tilt_logit: float, cfg: Config) -> dict[str, float]:
    """Logit decomposition for ForecastRecord.components."""
    lam = float(base.features.get("lam", cfg.forecast.lam))
    cap = cfg.forecast.text_tilt_cap_logit
    return {
        "base_rate": base.base_logit,
        "signal": lam * base.signal_confidence * base.signal,
        "text_tilt": float(np.clip(tilt_logit if np.isfinite(tilt_logit) else 0.0, -cap, cap)),
    }
