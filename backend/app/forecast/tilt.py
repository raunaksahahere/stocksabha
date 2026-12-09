"""Bounded log-odds tilt from extracted evidence.

delta_k = 0.04 * sign * magnitude_mult * credibility
    sign: positive +1, negative -1, neutral 0
    magnitude_mult: low 0.5, medium 1.0, high 1.5
    credibility in [0, 1] (0 => no effect; quarantined/fake items arrive with 0)
per item |delta_k| <= cfg.forecast.per_item_tilt_cap_logit
evidence sharing a source_item counts once (largest |delta| kept)
tilt = clip(sum_k delta_k, +/- cfg.forecast.text_tilt_cap_logit)
"""

from __future__ import annotations

import math

from app.core.config import Config
from app.core.schemas import Evidence

UNIT = 0.04
MAGNITUDE_MULT = {"low": 0.5, "medium": 1.0, "high": 1.5}
SIGN = {"positive": 1.0, "negative": -1.0, "neutral": 0.0}


def item_delta(e: Evidence, cfg: Config) -> float:
    """Logit contribution of one evidence item: polarity times magnitude times credibility."""
    cred = float(e.credibility) if e.credibility is not None and math.isfinite(e.credibility) else 0.0
    cred = min(max(cred, 0.0), 1.0)
    d = UNIT * SIGN.get(e.polarity, 0.0) * MAGNITUDE_MULT.get(e.magnitude, 0.0) * cred
    cap = cfg.forecast.per_item_tilt_cap_logit
    return max(-cap, min(cap, d))


def evidence_tilt(evidence: list[Evidence], cfg: Config) -> float:
    """Total logit tilt from evidence, capped per source and overall."""
    by_source: dict[str, float] = {}
    total = 0.0
    for e in evidence or []:
        d = item_delta(e, cfg)
        if d == 0.0:
            continue
        if e.source_item:
            prev = by_source.get(e.source_item)
            if prev is None or abs(d) > abs(prev):
                by_source[e.source_item] = d
        else:
            total += d
    total += sum(by_source.values())
    cap = cfg.forecast.text_tilt_cap_logit
    return float(max(-cap, min(cap, total)))
