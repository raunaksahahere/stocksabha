"""Stress tests of the current paper portfolio (all on pre-T data only).

Every value is a portfolio return (negative = loss) except the liquidity/beta entries.
"""

from __future__ import annotations

import numpy as np

from app.core.schemas import Portfolio
from app.portfolio._data import betas, panels, returns, universe
from app.portfolio.sectors import high_beta_cluster, is_rate_sensitive

NOTIONAL_RS = 1_000_000  # Rs 10 lakh paper portfolio
PARTICIPATION = 0.10  # trade at most 10% of 20-day average daily traded value
HORIZON = 20


def _rolling_compound(r: np.ndarray, h: int) -> np.ndarray:
    if r.size < h:
        return np.array([float(np.prod(1 + r) - 1)]) if r.size else np.array([0.0])
    c = np.r_[0.0, np.cumsum(np.log1p(r))]
    return np.expm1(c[h:] - c[:-h])


def run_stress(p: Portfolio, corpus, cfg) -> dict[str, float]:
    """Loss of the book under each stress scenario (market crash, rate shock, sector shock, liquidity)."""
    close, volume = panels(corpus)
    names_all = universe(corpus, close, min_obs=20)
    held = [x for x in p.positions if x.company in close.columns]
    out: dict[str, float] = {}
    if not held or not names_all:
        return out
    names = [x.company for x in held]
    w = np.array([x.weight for x in held])
    sect = {x.company: x.sector for x in held}

    R_all = returns(close[names_all]).iloc[-750:].fillna(0.0)
    mkt = R_all.mean(axis=1).to_numpy()
    R = R_all[names].to_numpy()

    # 1. worst historical 4-week replay of current weights (cash earns 0 here: conservative)
    port = R @ w
    roll = _rolling_compound(port, HORIZON)
    bench_roll = _rolling_compound(mkt, HORIZON)
    out["worst_4w_replay"] = float(roll.min())
    out["p5_4w_replay"] = float(np.quantile(roll, 0.05))
    out["benchmark_worst_4w_replay"] = float(bench_roll.min())

    # 2. market shocks via betas to the equal-weight market (last ~250d)
    R250 = R_all.iloc[-250:].to_numpy()
    b_all = betas(R250)
    beta = dict(zip(names_all, b_all))
    b = np.array([beta.get(c, 1.0) for c in names])
    out["portfolio_beta"] = float(w @ b)
    out["market_-10pct"] = float(w @ (b * -0.10))
    out["market_-20pct"] = float(w @ (b * -0.20))

    # 3. -15% on the largest sector, others beta * -3%
    sw: dict[str, float] = {}
    for c, wi in zip(names, w):
        sw[sect[c]] = sw.get(sect[c], 0.0) + wi
    largest = max(sorted(sw), key=lambda s: sw[s])
    shock = np.array([-0.15 if sect[c] == largest else beta.get(c, 1.0) * -0.03 for c in names])
    out["sector_-15pct_largest"] = float(w @ shock)
    out["largest_sector_weight"] = float(sw[largest])

    # 4. rate-hike proxy: rate-sensitive sectors -5%, others -2% (inferred: high-beta cluster -5%)
    if p.sectors_inferred:
        hb = high_beta_cluster(sect, beta)
        hit = np.array([sect[c] == hb for c in names])
    else:
        hit = np.array([is_rate_sensitive(sect[c]) for c in names])
    out["rate_hike_proxy"] = float(w @ np.where(hit, -0.05, -0.02))

    # 5. single-name gap: -5 sigma daily move on each of the top-3 weights
    sd = R250.std(0, ddof=1)
    sdm = dict(zip(names_all, sd))
    top = np.argsort(-w)[:3]
    out["gap_top3_5sigma"] = float(sum(w[i] * max(-0.5, -5 * sdm.get(names[i], 0.02)) for i in top))

    # 6. liquidity: days to exit each position at 10% of 20d median traded value
    adv = (close[names] * volume[names]).iloc[-20:].median().to_numpy()
    with np.errstate(divide="ignore", invalid="ignore"):
        dte = np.where(adv > 0, w * NOTIONAL_RS / (PARTICIPATION * adv), np.inf)
    finite = dte[np.isfinite(dte)]
    out["liquidity_max_days_to_exit"] = float(finite.max()) if finite.size else float("nan")
    out["liquidity_names_over_1day"] = float((dte > 1.0).sum())
    out["notional_rs"] = float(NOTIONAL_RS)
    return out


def stress_table(p: Portfolio) -> list[dict]:
    """Plain-language rows for the UI."""
    labels = {
        "worst_4w_replay": "Worst 4-week stretch in the history, current weights",
        "p5_4w_replay": "Bad-but-typical 4 weeks (5th percentile)",
        "benchmark_worst_4w_replay": "Worst 4 weeks for the equal-weight benchmark",
        "market_-10pct": "Market falls 10%",
        "market_-20pct": "Market falls 20%",
        "sector_-15pct_largest": "Largest sector falls 15%",
        "rate_hike_proxy": "Rate-hike shock (rate-sensitive -5%, others -2%)",
        "gap_top3_5sigma": "Top 3 holdings each gap down 5 standard deviations",
    }
    return [{"scenario": labels[k], "portfolio_return": v} for k, v in p.stress.items() if k in labels]
