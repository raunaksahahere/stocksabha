"""Walk-forward paper-trading simulation inside pre-T history.

At each rebalance date t (every 20 trading days) the desk sees only prices dated <= t (a corpus view
with as_of = t), builds the portfolio with the same construction code used live, then holds the
(drifting) positions for the next 20 days. Costs: 10 bps of traded value. Cash earns rf.

Honest caveats are returned with the numbers: in-sample window, few 4-week periods, wide error bars.
"""

from __future__ import annotations

import copy

import numpy as np

from app.portfolio import metrics as M
from app.portfolio._data import panels, returns, universe
from app.portfolio.construct import build_portfolio

STEP = 20
COST_BPS = 10.0


def momentum_probs(view, cfg) -> dict[str, float]:
    """Weak, shrunk proxy: 60d return skipping the last 5 days, cross-sectional z -> p near 0.5."""
    close, _ = panels(view)
    names = universe(view, close)
    if len(close) < 70 or not names:
        return dict.fromkeys(names, 0.5)
    c = close[names].ffill()
    mom = (c.iloc[-6] / c.iloc[-66] - 1.0).fillna(0.0)
    sd = mom.std(ddof=0)
    z = (mom - mom.mean()) / sd if sd > 0 else mom * 0
    p = 0.5 + 0.05 * np.tanh(z.to_numpy())
    p = np.clip(p, cfg.forecast.prob_floor, cfg.forecast.prob_cap)
    return dict(zip(names, map(float, p)))


def _stats(r: np.ndarray, rf: float) -> dict[str, float]:
    return {
        "ann_return": M.annualised_return(r),
        "ann_vol": M.annualised_vol(r),
        "sharpe": M.sharpe(r, rf=rf),
        "sharpe_rf0": M.sharpe(r, rf=0.0),
        "max_drawdown": M.max_drawdown_from_returns(r),
        "total_return": float(np.prod(1 + r) - 1) if r.size else 0.0,
    }


def walk_forward(
    corpus, cfg, prob_fn=None, rf: float | None = None, step: int = STEP, cost_bps: float = COST_BPS, t0: int | None = None
) -> dict:
    rf = cfg.portfolio.risk_free if rf is None else rf
    source = "custom" if prob_fn is not None else "momentum proxy"
    prob_fn = prob_fn or (lambda view: momentum_probs(view, cfg))
    close, _ = panels(corpus)
    dates = list(close.index)
    T = len(dates)
    if t0 is None:
        t0 = 250 if 250 + 3 * step <= T else max(70, T // 3)
    if t0 + step + 1 > T:
        return {"error": "not enough pre-T history for a walk-forward simulation", "n_days": T}
    R = returns(close).fillna(0.0)  # row k = return from dates[k] to dates[k+1]
    cols = list(close.columns)
    col_ix = {c: i for i, c in enumerate(cols)}
    Rm = R.to_numpy()
    rf_d = rf / M.TD
    cost = cost_bps / 1e4

    h = np.zeros(len(cols))  # strategy holdings (NAV units)
    cash = 1.0
    hb = np.zeros(len(cols))  # equal-weight benchmark holdings
    peak = 1.0
    prev = None
    strat_r, bench_r, bcash_r, curve = [], [], [], []
    turnovers, breaker_events, n_reb = [], 0, 0

    for t in range(t0, T - 1, step):
        d = dates[t]
        view = copy.copy(corpus)
        view.as_of = d
        nav = h.sum() + cash
        dd = nav / peak - 1.0
        probs = prob_fn(view)
        # prev with drifted weights so the turnover cap is measured against what is actually held
        if prev is not None:
            prev = prev.model_copy(deep=True)
            for x in prev.positions:
                x.weight = float(h[col_ix[x.company]] / nav)
            prev.cash_weight = float(cash / nav)
        port = build_portfolio(probs, view, cfg, prev=prev, drawdown=dd, with_stress=False)
        if port.constraints.get("turnover_exempt", 0.0) > 0:
            breaker_events += 1
        w = np.zeros(len(cols))
        for x in port.positions:
            w[col_ix[x.company]] = x.weight
        new_h = w * nav
        traded = np.abs(new_h - h).sum()
        turnovers.append(0.5 * traded / nav)
        h = new_h
        cash = nav - h.sum() - cost * traded
        # benchmark: equal weight over the same universe, fully invested, same costs
        names = universe(view, close.loc[:d])
        wb = np.zeros(len(cols))
        wb[[col_ix[c] for c in names]] = 1.0 / max(len(names), 1)
        navb = hb.sum() if n_reb else 1.0
        tb = np.abs(wb * navb - hb).sum()
        hb = wb * navb * (1 - cost * tb / max(navb, 1e-12))
        n_reb += 1
        prev = port
        for k in range(t, min(t + step, T - 1)):
            r = Rm[k]
            nav0, navb0 = h.sum() + cash, hb.sum()
            h = h * (1 + r)
            cash = cash * (1 + rf_d)
            nav1 = h.sum() + cash
            hb = hb * (1 + r)
            navb1 = hb.sum()
            strat_r.append(nav1 / nav0 - 1)
            bench_r.append(navb1 / navb0 - 1)
            bcash_r.append(0.9 * bench_r[-1] + 0.1 * rf_d)
            peak = max(peak, nav1)
            curve.append({"date": dates[k + 1], "strategy": float(nav1), "benchmark": float(np.prod(1 + np.array(bench_r)))})

    sr, br, bc = np.array(strat_r), np.array(bench_r), np.array(bcash_r)
    act = sr - br
    te = float(act.std(ddof=1) * np.sqrt(M.TD)) if act.size > 1 else 0.0
    return {
        "start": dates[t0],
        "end": dates[-1],
        "n_days": int(sr.size),
        "n_rebalances": n_reb,
        "rebalance_every_days": step,
        "rf": rf,
        "cost_bps": cost_bps,
        "strategy": _stats(sr, rf) | {"avg_turnover": float(np.mean(turnovers)) if turnovers else 0.0},
        "benchmark_equal_weight": _stats(br, rf),
        "benchmark_ew_10pct_cash": _stats(bc, rf),
        "tracking_error_ann": te,
        "information_ratio": float(act.mean() * M.TD / te) if te > 0 else 0.0,
        "breaker_events": breaker_events,
        "prob_source": source,
        "curve": curve,
        "caveats": [
            "Paper simulation on pre-T history only; not a forecast of future returns.",
            f"Only {n_reb} four-week periods: Sharpe and drawdown estimates have wide error bars.",
            "The probability proxy is deliberately weak and shrunk; the benchmark is equal weight (no index weights provided).",
            f"Transaction cost assumed {cost_bps:.0f} bps of traded value; cash earns rf={rf:.1%} a year (assumed).",
        ],
    }
