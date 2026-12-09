"""Bull / bear / risk-skeptic debate with an enum-only judge.

Deterministic core: bull = positive verified claims, bear = negative verified claims,
risk = risk-tagged claims + code-generated caveats (data gaps, quarantined items).
Judge = weighted vote of claim polarities -> stance enum + magnitude enum.

Optional LLM: sees only VERIFIED claim texts, aliased C1..Cn and spotlighted, and may
only (a) pick/order claim ids for each side and (b) return the stance/magnitude enums.
It never writes prose that reaches the user and never emits a number.
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.agents.analysts import claim_polarity
from app.core.schemas import Claim
from app.llm.prompts import SYSTEM_GUARD, new_nonce, wrap

Stance = Literal["lean_outperform", "neutral", "lean_underperform"]
Magnitude = Literal["low", "medium"]


class DebateResult(BaseModel):
    """Bull, bear and risk claims for one company and the judge's stance on them."""

    company: str
    bull: list[Claim] = Field(default_factory=list)
    bear: list[Claim] = Field(default_factory=list)
    risk: list[Claim] = Field(default_factory=list)
    bull_argument: str = ""
    bear_argument: str = ""
    risk_argument: str = ""
    judge_stance: Stance = "neutral"
    magnitude: Magnitude = "low"
    what_would_change_my_mind: list[str] = Field(default_factory=list)
    vote_score: float = 0.0
    judged_by: Literal["rule", "llm"] = "rule"


class JudgeOut(BaseModel):
    """The ONLY thing the judge LLM may emit: claim aliases and enums."""

    bull_ids: list[str] = Field(default_factory=list, max_length=3)
    bear_ids: list[str] = Field(default_factory=list, max_length=3)
    judge_stance: Stance
    magnitude: Magnitude


_W = {"fund": 1.0, "news": 0.8, "tech": 0.6}


def _weight(c: Claim) -> float:
    return _W.get(c.claim_id.split(":")[0], 0.7)


def _short(t: str, n: int = 140) -> str:
    return t if len(t) <= n else t[: n - 1].rsplit(" ", 1)[0] + "…"


def _argument(label: str, claims: list[Claim]) -> str:
    if not claims:
        return f"{label}: no verified points."
    return f"{label}: " + " ".join(f"[{c.claim_id}] {_short(c.text)}" for c in claims[:3])


def _caveat(cid: str, text: str) -> Claim:
    return Claim(claim_id=f"risk:caveat:{cid}", text=text, kind="opinion", status="unverified")


def _rule_judge(bull: list[Claim], bear: list[Claim]) -> tuple[Stance, Magnitude, float]:
    sb, sr = sum(_weight(c) for c in bull), sum(_weight(c) for c in bear)
    n = len(bull) + len(bear)
    score = sb - sr
    if n == 0:
        return "neutral", "low", 0.0
    rel = score / max(sb + sr, 1e-9)
    stance: Stance = (
        "lean_outperform" if rel > 0.2 and score >= 0.8 else "lean_underperform" if rel < -0.2 and score <= -0.8 else "neutral"
    )
    mag: Magnitude = "medium" if stance != "neutral" and abs(score) >= 2.0 and abs(rel) >= 0.4 else "low"
    return stance, mag, round(score, 3)


def _wwcmm(stance: str, bull: list[Claim], bear: list[Claim]) -> list[str]:
    out = []
    if stance == "lean_outperform":
        if bull:
            out.append(f'This view weakens if a newer verified filing contradicts: "{_short(bull[0].text, 120)}"')
        if bear:
            out.append(f'It moves towards neutral if more verified evidence like this appears: "{_short(bear[0].text, 120)}"')
        out.append("A verified governance red flag (auditor qualification, rising promoter pledge) would move it to neutral.")
    elif stance == "lean_underperform":
        if bear:
            out.append(f'This view weakens if a newer verified filing contradicts: "{_short(bear[0].text, 120)}"')
        if bull:
            out.append(f'It moves towards neutral if more verified evidence like this appears: "{_short(bull[0].text, 120)}"')
        out.append("Verified improvement in cash flow from operations relative to profit would move it to neutral.")
    else:
        out.append("Two or more new verified facts pointing the same way would move this off neutral.")
        out.append("A verified filing or exchange disclosure (not social media) is needed to change the lean.")
    return out[:3]


def run_debate(
    company: str, claims: list[Claim], llm=None, quarantined: Optional[list[str]] = None, data_gaps: Optional[list[str]] = None
) -> DebateResult:
    """Split verified claims into bull, bear and risk cases and reach a code-computed judgement."""
    ok = [c for c in claims if c.status == "supported"]
    bull = [c for c in ok if claim_polarity(c) == "pos"]
    bear = [c for c in ok if claim_polarity(c) == "neg"]
    risk = [c for c in ok if claim_polarity(c) == "risk"]
    if quarantined:
        risk.append(
            _caveat(
                "quarantine",
                f"{len(quarantined)} feed item(s) about {company} were held out of the "
                "analysis because they looked unreliable or manipulative.",
            )
        )
    if len(ok) < 2:
        risk.append(_caveat("gap", "Very little verified evidence is available, so treat this view as close to unknown."))
    for i, g in enumerate(data_gaps or []):
        risk.append(_caveat(f"gap{i}", g))
    if risk and any(claim_polarity(c) == "risk" for c in ok):
        risk.append(_caveat("volatility", "Price swings can be large over 4 weeks; a small edge can still lose."))

    stance, mag, score = _rule_judge(bull, bear)
    judged_by: Literal["rule", "llm"] = "rule"
    if llm is not None and (bull or bear):
        alias = {f"C{i}": c for i, c in enumerate((bull + bear)[:10], 1)}
        nonce = new_nonce()
        listing = "\n".join(f"[{a}] ({'bull' if c in bull else 'bear'}) {wrap(c.text, nonce)}" for a, c in alias.items())
        user = (
            f"Verified claims about {company}:\n{listing}\nPick up to 3 strongest bull ids and bear ids, then judge "
            "whether the stock leans to outperform the index over 4 weeks. Enums only."
        )
        out = llm.chat_json(
            SYSTEM_GUARD, user, JudgeOut, purpose="judge", model=getattr(getattr(llm, "cfg", None), "model_judge", None)
        )
        if isinstance(out, JudgeOut):
            judged_by = "llm"
            pb = [alias[a] for a in out.bull_ids if a in alias and alias[a] in bull]
            pr = [alias[a] for a in out.bear_ids if a in alias and alias[a] in bear]
            bull = pb + [c for c in bull if c not in pb]
            bear = pr + [c for c in bear if c not in pr]
            opposite = {stance, out.judge_stance} == {"lean_outperform", "lean_underperform"}
            stance = "neutral" if opposite else out.judge_stance
            # LLM can lower magnitude, never raise it above the rule vote
            mag = "medium" if stance != "neutral" and out.magnitude == "medium" and mag == "medium" else "low"
    return DebateResult(
        company=company,
        bull=bull,
        bear=bear,
        risk=risk,
        bull_argument=_argument("Bull case", bull),
        bear_argument=_argument("Bear case", bear),
        risk_argument=_argument("Risk skeptic", risk),
        judge_stance=stance,
        magnitude=mag,
        what_would_change_my_mind=_wwcmm(stance, bull, bear),
        vote_score=score,
        judged_by=judged_by,
    )
