"""Hard limit checks on a Portfolio. Pure; returns name -> passed."""

from __future__ import annotations

from app.core.schemas import Portfolio

TOL = 1e-6
DUST = 0.005  # a "name" counts towards min_names only at >= 0.5% weight


def turnover(p: Portfolio, prev: Portfolio | None) -> float:
    """One-way turnover of stock weights: 0.5 * sum |w - w_prev|."""
    if prev is None:
        return 0.0
    a = {x.company: x.weight for x in p.positions}
    b = {x.company: x.weight for x in prev.positions}
    return 0.5 * sum(abs(a.get(c, 0.0) - b.get(c, 0.0)) for c in set(a) | set(b))


STRESS_LINEAR = (
    "worst_4w_replay",
    "market_-10pct",
    "market_-20pct",
    "sector_-15pct_largest",
    "rate_hike_proxy",
    "gap_top3_5sigma",
)


def check_limits(p: Portfolio, cfg, prev: Portfolio | None = None) -> dict[str, bool]:
    """Pass/fail for every portfolio limit: caps, cash band, names, turnover and stress budget."""
    pc = cfg.portfolio
    ws = [x.weight for x in p.positions]
    out: dict[str, bool] = {}
    out["single_name"] = all(w <= pc.max_weight + TOL for w in ws)
    sect: dict[str, float] = {}
    for x in p.positions:
        sect[x.sector or "Unclassified"] = sect.get(x.sector or "Unclassified", 0.0) + x.weight
    out["sector"] = all(v <= pc.max_sector + TOL for v in sect.values())
    out["min_names"] = sum(1 for w in ws if w >= DUST - TOL) >= pc.min_names
    out["long_only"] = all(w >= -TOL for w in ws) and p.cash_weight >= -TOL
    breaker_cash = float(p.constraints.get("breaker_cash", 0.0))
    upper = max(pc.cash_max, breaker_cash, float(p.constraints.get("stress_cash", 0.0)))
    out["cash_band"] = pc.cash_min - TOL <= p.cash_weight <= upper + TOL
    out["weights_sum_to_1"] = abs(sum(ws) + p.cash_weight - 1.0) <= 1e-6
    if p.stress:
        worst = min((v for k, v in p.stress.items() if k in STRESS_LINEAR), default=0.0)
        out["stress_budget"] = worst >= getattr(pc, "stress_budget", -1.0) - TOL
    exempt = bool(p.constraints.get("turnover_exempt", 0.0))
    if prev is not None:
        out["turnover"] = exempt or turnover(p, prev) <= pc.max_turnover + TOL
    elif "turnover" in p.risk:
        out["turnover"] = exempt or p.risk["turnover"] <= pc.max_turnover + TOL
    return out
