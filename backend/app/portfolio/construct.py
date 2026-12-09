"""Long-only, benchmark-hugging portfolio construction from desk probabilities.

Benchmark = equal weight across the investable universe (no index weights are provided in the
dataset; this assumption is stated in `constraints['benchmark_equal_weight']`).

    raw_i = b_i * exp(k * (p_i - 0.5)) * (median_vol / vol_i) ** a
    -> scale to (1 - cash), clip |w_i - b_i*(1-cash)| <= max_abs_tilt, iterate single-name and
       sector caps (redistributing any residual), drop dust, apply turnover cap vs prev,
       drawdown breaker raises cash pro rata.

Only prices dated <= corpus.as_of are ever read.
"""

from __future__ import annotations

import math

import numpy as np

from app.core.schemas import Portfolio, PortfolioPosition
from app.portfolio import metrics as M
from app.portfolio._data import betas, panels, returns, universe, window_returns
from app.portfolio.limits import DUST, check_limits, turnover
from app.portfolio.sectors import sector_map

K_TILT = 4.0  # p=0.6 -> x1.49 before caps
A_VOL = 0.5  # partial inverse-vol scaling
P_LO, P_HI = 0.35, 0.65
VOL_WINDOW = 60
COV_WINDOW = 250
HYSTERESIS_DD = -0.04  # breaker cash is kept until drawdown recovers above -4%


# ───────────────────────────── numeric core ─────────────────────────────
def breaker_cash(drawdown: float, cfg) -> float:
    """Cash level forced by the drawdown circuit breaker (0.0 when not triggered)."""
    lvl = 0.0
    for thr, cash in sorted(cfg.portfolio.breaker_levels, key=lambda t: t[0], reverse=True):
        if drawdown <= thr + 1e-12:
            lvl = max(lvl, float(cash))
    return lvl


def _cap_sectors(w: np.ndarray, grp: np.ndarray, groups: np.ndarray, sect_cap: float) -> None:
    """Scale down, in place, any sector whose weights sum above the cap."""
    for g in groups:
        m = grp == g
        s = w[m].sum()
        if s > sect_cap:
            w[m] *= sect_cap / s


def _fill(w, resid, hi, grp, groups, sect_cap) -> np.ndarray | None:
    """Spread positive residual in proportion to weight, within stock and sector headroom; None if nothing fits."""
    room = {g: sect_cap - w[grp == g].sum() for g in groups}
    head = np.array([max(0.0, min(hi[i] - w[i], room[grp[i]])) for i in range(len(w))])
    elig = head > 1e-12
    if not elig.any():
        return None
    base = np.where(elig, np.maximum(w, 1e-6), 0.0)
    add = np.minimum(resid * base / base.sum(), head)
    for g in groups:  # never overfill a sector within one step
        m = grp == g
        s = add[m].sum()
        if s > room[g] + 1e-15 and s > 0:
            add[m] *= room[g] / s
    return None if add.sum() < 1e-14 else w + add


def _trim(w: np.ndarray, resid: float, lo: np.ndarray) -> np.ndarray:
    """Remove excess weight, first from weight above each stock's floor."""
    above = np.maximum(w - lo, 0.0)
    if above.sum() < 1e-14:
        above = w.copy()
    return w - min(-resid, above.sum()) * above / above.sum()


def project(
    target: np.ndarray, lo: np.ndarray, hi: np.ndarray, grp: np.ndarray, sect_cap: float, total: float, iters: int = 300
) -> np.ndarray:
    """Find w close to target with lo<=w<=hi (lo soft vs sector cap), sector sums <= cap, sum(w) <= total.

    Residual that cannot be placed anywhere is left out (it becomes cash)."""
    w = np.clip(target, lo, hi)
    groups = np.unique(grp)
    for _ in range(iters):
        _cap_sectors(w, grp, groups, sect_cap)
        resid = total - w.sum()
        if abs(resid) < 1e-12:
            break
        if resid < 0:
            w = _trim(w, resid, lo)
            continue
        filled = _fill(w, resid, hi, grp, groups, sect_cap)
        if filled is None:
            break
        w = filled
    return np.maximum(w, 0.0)


def solve_weights(
    bench: np.ndarray,
    p: np.ndarray,
    vol: np.ndarray,
    grp: np.ndarray,
    cash: float,
    cfg,
    w_prev: np.ndarray | None = None,
    apply_turnover: bool = True,
) -> tuple[np.ndarray, dict]:
    """Stock weights (sum <= 1-cash) and a dict of diagnostics (capped flags, turnover)."""
    pc = cfg.portfolio
    n = len(bench)
    invest = 1.0 - cash
    p = np.clip(np.nan_to_num(p, nan=0.5), P_LO, P_HI)
    v = np.where(np.isfinite(vol) & (vol > 0), vol, np.nanmedian(vol[vol > 0]) if (vol > 0).any() else 1.0)
    raw = bench * np.exp(K_TILT * (p - 0.5)) * (np.median(v) / v) ** A_VOL
    raw = raw / raw.sum() * invest
    neutral = bench / bench.sum() * invest
    lo = np.maximum(neutral - pc.max_abs_tilt, 0.0)
    hi = np.minimum(neutral + pc.max_abs_tilt, pc.max_weight)
    w = project(raw, lo, hi, grp, pc.max_sector, invest)
    if invest - w.sum() > 1e-9:  # tilt band too tight for hard caps: relax it, hard caps stay
        w = project(
            w + (invest - w.sum()) * w / max(w.sum(), 1e-12), np.zeros(n), np.full(n, pc.max_weight), grp, pc.max_sector, invest
        )
    # drop dust and re-place it
    for _ in range(5):
        dust = (w > 0) & (w < DUST)
        if not dust.any():
            break
        hi2 = np.where(dust | (w <= 0), 0.0, np.full(n, pc.max_weight))
        w = project(np.where(dust, 0.0, w), np.zeros(n), hi2, grp, pc.max_sector, invest)
    diag = {
        "capped_single": w >= pc.max_weight - 1e-9,
        "tilt_capped": (np.abs(w - neutral) >= pc.max_abs_tilt - 1e-9),
        "neutral": neutral,
        "turnover_raw": 0.0,
        "turnover_scaled": False,
    }
    sect_sum = {g: w[grp == g].sum() for g in np.unique(grp)}
    diag["capped_sector"] = np.array([sect_sum[g] >= pc.max_sector - 1e-9 for g in grp])
    if w_prev is not None:
        to = 0.5 * np.abs(w - w_prev).sum()
        diag["turnover_raw"] = float(to)
        if apply_turnover and to > pc.max_turnover:
            w = w_prev + (w - w_prev) * (pc.max_turnover / to)
            w = np.maximum(w, 0.0)
            diag["turnover_scaled"] = True
            # w_prev may itself breach today's caps; re-project without the tilt band if so
            if w.max() > pc.max_weight + 1e-9 or any(w[grp == g].sum() > pc.max_sector + 1e-9 for g in np.unique(grp)):
                w = project(w, np.zeros(n), np.full(n, pc.max_weight), grp, pc.max_sector, w.sum())
    return w, diag


# ───────────────────────────── helpers ─────────────────────────────
def _regime_cash(close, names, cfg) -> tuple[float, float]:
    """cash_base nudged by where today's 20d market vol sits in its own pre-T history."""
    pc = cfg.portfolio
    r = returns(close[names]).fillna(0.0).mean(axis=1)
    if len(r) < 60:
        return pc.cash_base, 0.5
    rv = r.rolling(20).std().dropna()
    stress = float((rv <= rv.iloc[-1]).mean())
    cash = float(np.clip(pc.cash_base + 0.10 * (stress - 0.5), pc.cash_min, pc.cash_max))
    return cash, stress


def _pct(x: float) -> str:
    return f"{x * 100:.0f}%"


def _rationale(c, p, w, neutral, vol, med_vol, capped_single, capped_sector, tilt_capped, sector, cfg) -> str:
    active = w - neutral
    if w <= 0:
        return "Not held: weight fell below the 0.5% minimum position size."
    if abs(active) < 0.0005:
        stance = "held close to its benchmark weight"
    elif active > 0:
        stance = "overweight" if active >= 0.75 * cfg.portfolio.max_abs_tilt else "slightly overweight"
    else:
        stance = "underweight" if -active >= 0.75 * cfg.portfolio.max_abs_tilt else "slightly underweight"
    txt = f"{c} is {stance} ({w * 100:.1f}% vs {neutral * 100:.1f}% neutral) because the desk's probability of beating the index over ~4 weeks is {_pct(p)}"
    extras = []
    if med_vol > 0 and vol > 1.2 * med_vol:
        extras.append(f"trimmed for higher volatility ({_pct(vol)} a year vs {_pct(med_vol)} median)")
    elif med_vol > 0 and vol < 0.8 * med_vol:
        extras.append(f"nudged up for lower volatility ({_pct(vol)} a year vs {_pct(med_vol)} median)")
    if tilt_capped:
        extras.append(f"tilt limited to {cfg.portfolio.max_abs_tilt * 100:.1f} points from neutral")
    if capped_single:
        extras.append(f"held at the {cfg.portfolio.max_weight * 100:.0f}% single-name limit")
    if capped_sector:
        extras.append(f"{sector} is at the {cfg.portfolio.max_sector * 100:.0f}% sector limit")
    return txt + ("; " + "; ".join(extras) if extras else "") + "."


def _risk_note(vol, med_vol, dd52, days_to_exit) -> str:
    notes = []
    if med_vol > 0 and vol > 1.5 * med_vol:
        notes.append(f"High volatility: {_pct(vol)} annualised vs desk median {_pct(med_vol)}.")
    if dd52 <= -0.25:
        notes.append(f"Trading {_pct(-dd52)} below its 52-week high.")
    if days_to_exit > 1.0:
        notes.append(f"Low liquidity: ~{days_to_exit:.1f} days to exit at 10% of average daily value.")
    return " ".join(notes)


def _prev_vector(prev, names) -> np.ndarray | None:
    if prev is None:
        return None
    d = {x.company: x.weight for x in prev.positions}
    return np.array([d.get(c, 0.0) for c in names])


# ───────────────────────────── public API ─────────────────────────────
def _risk_metrics(w, bench, neutral, close, names, stress: float, drawdown: float) -> dict[str, float]:
    """Ex-ante risk of the book on a Ledoit-Wolf covariance, plus concentration measures."""
    R = window_returns(close, names, COV_WINDOW)
    cov, shrink = M.ledoit_wolf(R)
    return {
        "projected_vol_ann": M.portfolio_vol(w, cov),
        "benchmark_vol_ann": M.portfolio_vol(bench, cov),
        "tracking_error_ann": M.tracking_error(w, bench, cov),
        "active_tracking_error_ann": M.tracking_error(w, neutral, cov),
        "var_4w_95_parametric": M.var_4w(w, cov),
        "var_4w_95_historical": M.hist_var_4w(R @ w),
        "beta": float(w @ betas(R)),
        "lw_shrinkage": shrink,
        "n_names": float((w >= DUST).sum()),
        "effective_n": float(1.0 / (np.square(w / w.sum())).sum()) if w.sum() > 0 else 0.0,
        "active_share": float(0.5 * np.abs(w / max(w.sum(), 1e-12) - bench).sum()),
        "regime_stress_pct": stress,
        "drawdown_input": float(drawdown),
    }


def _positions(names, w, p, vol, grp, diag, close, volume, cfg) -> list[PortfolioPosition]:
    """One position per held name, with a plain-language rationale and risk note."""
    med_vol = float(np.median(vol)) if len(names) else 0.0
    last = close[names].ffill().iloc[-1]
    hi52 = close[names].iloc[-252:].max()
    adv = (close[names] * volume[names]).iloc[-20:].median()
    out = []
    for i, c in enumerate(names):
        if w[i] <= 1e-6:
            continue
        dd52 = float(last[c] / hi52[c] - 1.0) if hi52[c] > 0 else 0.0
        a = float(adv[c]) if np.isfinite(adv[c]) and adv[c] > 0 else 0.0
        dte = (w[i] * 1_000_000 / (0.1 * a)) if a > 0 else float("inf")
        neutral = float(diag["neutral"][i])
        rationale = _rationale(
            c,
            float(np.clip(p[i], P_LO, P_HI)),
            float(w[i]),
            neutral,
            float(vol[i]),
            med_vol,
            bool(diag["capped_single"][i]),
            bool(diag["capped_sector"][i]),
            bool(diag["tilt_capped"][i]),
            grp[i],
            cfg,
        )
        out.append(
            PortfolioPosition(
                company=c,
                weight=float(w[i]),
                benchmark_weight=neutral,
                sector=grp[i],
                rationale=rationale,
                risk_note=_risk_note(float(vol[i]), med_vol, dd52, dte),
            )
        )
    return out


def _apply_stress_budget(port: Portfolio, corpus, cfg, prev: Portfolio | None) -> None:
    """Run the stress scenarios; if the worst linear one breaches the budget, scale the book into cash."""
    from app.portfolio.limits import STRESS_LINEAR
    from app.portfolio.stress import run_stress

    port.stress = run_stress(port, corpus, cfg)
    worst_key = min((k for k in port.stress if k in STRESS_LINEAR), key=lambda k: port.stress[k], default=None)
    budget = getattr(cfg.portfolio, "stress_budget", None)
    if budget is not None and worst_key and port.stress[worst_key] < budget:
        # every scenario except liquidity is linear in the weights: scaling the book by s scales its loss by s
        s = budget / port.stress[worst_key] * 0.995
        for x in port.positions:
            x.weight *= s
        port.cash_weight = 1.0 - sum(x.weight for x in port.positions)
        port.constraints["stress_cash"] = port.cash_weight
        port.constraints["stress_scaled_by"] = s
        port.constraints["stress_binding_scenario_" + worst_key] = 1.0
        port.stress = run_stress(port, corpus, cfg)
    else:
        port.constraints["stress_scaled_by"] = 1.0
    port.limit_checks = check_limits(port, cfg, prev)


def build_portfolio(
    probs: dict[str, float],
    corpus,
    cfg,
    prev: Portfolio | None = None,
    drawdown: float = 0.0,
    extra_cash: float = 0.0,
    with_stress: bool = True,
) -> Portfolio:
    """Desk probabilities -> paper Portfolio. `extra_cash` lets a shock rebalance add a cash buffer
    (still capped at cash_max unless the breaker is on)."""
    pc = cfg.portfolio
    close, volume = panels(corpus)
    names = universe(corpus, close)
    smap, inferred = sector_map(corpus)
    n = len(names)
    if n == 0:
        return Portfolio(
            as_of=corpus.as_of,
            cash_weight=1.0,
            positions=[],
            constraints={"max_weight": pc.max_weight},
            risk={},
            limit_checks={},
            sectors_inferred=inferred,
        )
    grp = np.array([smap.get(c, "Unclassified") for c in names])
    bench = np.full(n, 1.0 / n)
    R_vol = window_returns(close, names, VOL_WINDOW)
    vol = R_vol.std(0, ddof=1) * math.sqrt(M.TD)
    p = np.array([float(probs.get(c, 0.5)) for c in names])

    cash, stress = _regime_cash(close, names, cfg)
    cash = min(pc.cash_max, cash + max(0.0, extra_cash))
    brk = breaker_cash(drawdown, cfg)
    if prev is not None and prev.constraints.get("breaker_cash", 0.0) > 0 and drawdown < HYSTERESIS_DD:
        brk = max(brk, float(prev.constraints["breaker_cash"]))
    breaker_on = brk > 0
    cash = max(cash, brk)

    w_prev = _prev_vector(prev, names)
    w, diag = solve_weights(bench, p, vol, grp, cash, cfg, w_prev=w_prev, apply_turnover=not breaker_on)
    cash_w = 1.0 - float(w.sum())
    breaker_level = brk
    if diag["turnover_scaled"] and prev is not None and prev.cash_weight > pc.cash_max:
        breaker_level = max(breaker_level, cash_w)  # unwinding a breaker gradually under the turnover cap

    risk = _risk_metrics(w, bench, diag["neutral"], close, names, stress, drawdown)

    positions = _positions(names, w, p, vol, grp, diag, close, volume, cfg)
    positions.sort(key=lambda x: -x.weight)
    # renormalise tiny float drift into cash so sum == 1 exactly
    cash_w = 1.0 - sum(x.weight for x in positions)

    constraints = {
        "max_weight": pc.max_weight,
        "max_sector": pc.max_sector,
        "min_names": float(pc.min_names),
        "cash_min": pc.cash_min,
        "cash_base": pc.cash_base,
        "cash_max": pc.cash_max,
        "max_turnover": pc.max_turnover,
        "max_abs_tilt": pc.max_abs_tilt,
        "risk_free": pc.risk_free,
        "cash_target": float(cash),
        "breaker_cash": float(breaker_level),
        "turnover_exempt": float(breaker_on),
        "benchmark_equal_weight": 1.0,
        "k_tilt": K_TILT,
        "a_vol": A_VOL,
    }
    port = Portfolio(
        as_of=corpus.as_of,
        cash_weight=float(cash_w),
        positions=positions,
        constraints=constraints,
        risk=risk,
        sectors_inferred=inferred,
    )
    if prev is not None:
        port.risk["turnover"] = turnover(port, prev)
        port.risk["turnover_uncapped"] = diag["turnover_raw"]
    if with_stress:
        _apply_stress_budget(port, corpus, cfg, prev)
    else:
        port.limit_checks = check_limits(port, cfg, prev)
    return port
