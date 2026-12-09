"""Beginner risk meter (1-5) and the "why not?" counter-case for each forecast. Deterministic code only.

The level is relative to the stocks the desk covers (large caps), not an absolute safety rating. Each point
comes from a measurable, explained factor so the user can see why a stock is rated as it is.
"""

from __future__ import annotations

import math

from app.core.schemas import BaseForecast, ForecastRecord

LABELS = {1: "Lower risk", 2: "Moderate-low risk", 3: "Moderate risk", 4: "High risk", 5: "Very high risk"}


def _pct_rank(values: dict[str, float], key: str) -> float | None:
    v = values.get(key)
    if v is None or not math.isfinite(v):
        return None
    pool = [x for x in values.values() if math.isfinite(x)]
    return sum(1 for x in pool if x <= v) / len(pool) if pool else None


def assess(records: dict[str, ForecastRecord], base: dict[str, BaseForecast]) -> None:
    """Fill risk_level, risk_label, risk_factors and why_not on every record, in place."""
    vols = {c: b.features["vol60"] for c, b in base.items() if "vol60" in b.features}
    for c, r in records.items():
        f = base[c].features if c in base else {}
        points, why = 0, []
        vr = _pct_rank(vols, c)
        if vr is not None and vr >= 0.8:
            points += 2
            why.append(f"price swings are among the largest 20% of covered stocks ({f['vol60']:.0%} a year)")
        elif vr is not None and vr >= 0.6:
            points += 1
            why.append(f"price swings are above average ({f['vol60']:.0%} a year)")
        if f.get("beta", 0.0) > 1.2:
            points += 1
            why.append(f"it tends to move {f['beta']:.1f}x as much as the market")
        if f.get("d52", 0.0) <= -0.25:
            points += 1
            why.append(f"it trades {abs(f['d52']):.0%} below its 52-week high")
        q = r.quality_score
        if q is not None and q < 40:
            points += 2
            why.append(f"the accounting-quality checklist scored it {q:.0f}/100")
        elif q is not None and q < 55:
            points += 1
            why.append(f"the accounting-quality checklist flagged concerns ({q:.0f}/100)")
        if any(cl.claim_id.startswith("risk:event") for cl in r.risk_notes):
            points += 1
            why.append("a results announcement falls inside the 4-week window")
        if len(r.excluded_evidence) >= 2:
            points += 1
            why.append(f"{len(r.excluded_evidence)} rumours or suspicious posts about it were screened out")
        level = 1 if points == 0 else 2 if points == 1 else 3 if points == 2 else 4 if points <= 4 else 5
        r.risk_level, r.risk_label = level, LABELS[level]
        r.risk_factors = why or ["no elevated risk factor among the ones the desk measures"]
        r.why_not = why_not(r)


def why_not(r: ForecastRecord) -> list[str]:
    """The strongest verified points against the desk's own lean, then what would change its mind."""
    against = (
        r.bear_case
        if r.direction == "outperform"
        else r.bull_case
        if r.direction == "underperform"
        else r.bear_case[:1] + r.bull_case[:1]
    )
    out = [cl.text for cl in against if cl.status == "supported"][:3]
    if r.direction == "neutral":
        out.insert(0, "The desk does not lean either way: the evidence is too balanced or too thin to beat the base rate.")
    return out + [w for w in r.what_would_change_my_mind if w not in out][:2]
