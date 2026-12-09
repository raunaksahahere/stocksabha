"""Forecaster: numeric model + bounded text tilt -> ForecastRecord.

The probability is NEVER produced by an LLM:
    p = forecast.engine.final_probability(base, tilt)
    tilt = forecast.tilt.evidence_tilt(evidence) + judge tilt (lean ±0.05 logit), capped.
The thesis is composed only of verified claim texts plus the probability phrased as a
natural frequency ("about 56 in 100").
"""

from __future__ import annotations

import math
from typing import Optional

from app.agents.debate import DebateResult
from app.core.config import Config
from app.core.schemas import (
    BaseForecast,
    Citation,
    Claim,
    Confidence,
    Direction,
    Evidence,
    ForecastRecord,
    ForensicReport,
)

MIN_SUPPORTED = 2
JUDGE_TILT = {"medium": 0.05, "low": 0.03}
_MAGW = {"low": 1 / 3, "medium": 2 / 3, "high": 1.0}


LEAN_BAND = 0.02  # a lean needs the probability this far from the base rate


def base_rate(base: Optional[BaseForecast]) -> float:
    """b: the historical share of stocks that beat the equal-weight index (usually a bit under 50%)."""
    return 0.5 if base is None else _sigmoid(base.base_logit)


def direction_for(p: float, base: Optional[BaseForecast]) -> Direction:
    """Lean relative to the base rate, not to 50%: index-relative outcomes are skewed, so p=0.47 can be
    exactly 'no information' when b=0.47."""
    b = base_rate(base)
    return "outperform" if p > b + LEAN_BAND else "underperform" if p < b - LEAN_BAND else "neutral"


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def _fallback_final(base: BaseForecast, tilt: float, cfg: Config) -> float:
    z = base.base_logit + cfg.forecast.lam * base.signal_confidence * 0.25 * base.signal + tilt
    return min(cfg.forecast.prob_cap, max(cfg.forecast.prob_floor, _sigmoid(z)))


def _fallback_tilt(evidence: list[Evidence], cfg: Config) -> float:
    tot = 0.0
    for ev in evidence:
        if ev.claim.status != "supported" or ev.polarity == "neutral":
            continue
        s = 1.0 if ev.polarity == "positive" else -1.0
        tot += s * min(
            cfg.forecast.per_item_tilt_cap_logit, _MAGW[ev.magnitude] * ev.credibility * cfg.forecast.per_item_tilt_cap_logit
        )
    cap = cfg.forecast.text_tilt_cap_logit
    return max(-cap, min(cap, tot))


def final_probability(base: BaseForecast, tilt: float, cfg: Config) -> float:
    """Base probability plus a capped text tilt, clipped to the forecast band."""
    try:
        from app.forecast.engine import final_probability as fp

        p = float(fp(base, tilt, cfg))
    except Exception:
        p = _fallback_final(base, tilt, cfg)
    return min(cfg.forecast.prob_cap, max(cfg.forecast.prob_floor, p))


def evidence_tilt(evidence: list[Evidence], cfg: Config) -> float:
    """Logit tilt from verified evidence, capped per source."""
    try:
        from app.forecast.tilt import evidence_tilt as et

        t = float(et(evidence, cfg))
    except Exception:
        t = _fallback_tilt(evidence, cfg)
    cap = cfg.forecast.text_tilt_cap_logit
    return max(-cap, min(cap, t))


def judge_tilt(debate: Optional[DebateResult]) -> float:
    """Small logit tilt from the debate judge's stance and conviction."""
    if debate is None or debate.judge_stance == "neutral":
        return 0.0
    t = JUDGE_TILT.get(debate.magnitude, 0.03)
    return t if debate.judge_stance == "lean_outperform" else -t


def _union_citations(claims: list[Claim]) -> list[Citation]:
    seen, out = set(), []
    for c in claims:
        if c.status != "supported":
            continue
        for cit in c.citations:
            k = (cit.passage_id, cit.char_start, cit.char_end)
            if k not in seen:
                seen.add(k)
                out.append(cit)
    return out


def _q(t: str, n: int = 160) -> str:
    t = t.strip()
    return '"' + (t if len(t) <= n else t[: n - 1].rsplit(" ", 1)[0] + "…") + '"'


LEAN = {"outperform": "lean: mild positive", "underperform": "lean: mild negative", "neutral": "lean: neutral"}


def build_record(
    company: str,
    base: BaseForecast,
    forensic: Optional[ForensicReport],
    evidence: list[Evidence],
    debate: Optional[DebateResult],
    corpus,
    cfg: Config,
    llm=None,
    excluded: Optional[list[str]] = None,
) -> ForecastRecord:
    """Assemble the cited ForecastRecord for one company from base forecast, evidence and debate."""
    ev = [e for e in evidence if e.company == company]
    debate = debate or DebateResult(company=company)
    supported = [c for c in debate.bull + debate.bear + debate.risk if c.status == "supported"]
    insufficient = len(supported) < MIN_SUPPORTED
    et = evidence_tilt(ev, cfg)
    jt = 0.0 if insufficient else judge_tilt(debate)
    cap = cfg.forecast.text_tilt_cap_logit
    tilt = max(-cap, min(cap, et + jt)) if not insufficient else 0.0
    p_model = final_probability(base, 0.0, cfg)
    p = p_model if insufficient else final_probability(base, tilt, cfg)
    direction = direction_for(p, base)
    weeks = max(1, round(cfg.forecast.horizon_days / 5))
    p100 = round(p * 100)
    if insufficient:
        thesis = (
            f"Not enough verified evidence to form a view on {company}. The numeric model alone puts the chance "
            f"that it beats the index over the next {weeks} weeks at about {p100} in 100. Treat this as close to "
            f"unknown."
        )
    else:
        parts = [
            f"Over the next {weeks} weeks, the desk puts the chance that {company} beats the index at about "
            f"{p100} in 100 ({LEAN[direction]})."
        ]
        used: set[str] = set()

        def readable(c: Claim) -> bool:
            # prefer interpretive sentences over verbatim table rows ("Company A7 | Q3 results | Revenue: ...")
            return " | " not in c.text and "period ending" not in c.text

        def pick(cs: list[Claim]) -> list[str]:
            out: list[str] = []
            for c in sorted((c for c in cs if c.status == "supported"), key=lambda c: (not readable(c), len(c.text))):
                if c.text not in used and len(out) < 2:
                    used.add(c.text)
                    out.append(_q(c.text))
            return out

        pro, con = pick(debate.bull), pick(debate.bear)
        if pro:
            parts.append("Verified points for: " + "; ".join(pro) + ".")
        if con:
            parts.append("Verified points against: " + "; ".join(con) + ".")
        thesis = " ".join(parts)
    edge = abs(p - 0.5)
    conf: Confidence = "low" if insufficient or edge < 0.04 or len(supported) < 4 else "medium"
    notes = "This is only a small edge over a coin toss; you can lose even when the odds favour you."
    if insufficient:
        notes = "Abstain: fewer than 2 verified facts back any view. " + notes
    return ForecastRecord(
        company=company,
        horizon_days=cfg.forecast.horizon_days,
        direction=direction,
        probability=round(p, 4),
        confidence_label=conf,
        thesis=thesis,
        bull_case=debate.bull,
        bear_case=debate.bear,
        risk_notes=debate.risk,
        citations=_union_citations(debate.bull + debate.bear + debate.risk),
        excluded_evidence=list(excluded or []),
        what_would_change_my_mind=debate.what_would_change_my_mind,
        confidence_notes=notes,
        quality_score=forensic.quality_score if forensic else None,
        components={
            "base_rate": base.base_logit,
            "signal": base.signal,
            "text_tilt": round(tilt, 4),
            "evidence_tilt": round(et, 4),
            "judge_tilt": round(jt, 4),
            "p_model": round(p_model, 4),
        },
        insufficient_evidence=insufficient,
    )
