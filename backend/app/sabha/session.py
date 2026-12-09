"""A StockSabha session: the advisory council deliberates on one company.

Order of business (mirrors a real investment-committee meeting):
  1. opening      Chair reads the agenda and the rules of evidence.
  2. statements   Each seat speaks ONLY from verified claims inside its mandate (members.lens).
  3. rebuttal     The most bullish and most bearish seats answer each other.
  4. compliance   Compliance Officer checks every speech: advice language, promised returns,
                  numbers without citations. Offending text is redacted, never shown raw.
  5. votes        Every voting seat votes a stance enum, computed by code from its own evidence.
  6. resolution   Chair reads the weighted tally. The resolution (stance + magnitude) replaces the
                  old single judge and feeds the small, capped judge tilt. The PROBABILITY itself is
                  always computed by the quant model, never by the council.

Two voices:
  * rule (default): statements are templated from verified claim text; deterministic, no LLM.
  * live: the local LLM voices each seat in persona. It sees only that seat's verified claims
    (aliased, spotlighted) and returns {statement, claim_ids}. Gates: claim ids must be in the
    seat's list, every number in the statement must appear in the cited claims, and compliance
    must pass; otherwise the templated statement is used. Votes stay code-computed in both modes,
    so a live session can never move a forecast.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable, Iterator, Sequence
from typing import Optional

from pydantic import BaseModel, Field

from app.agents.analysts import claim_polarity
from app.core.schemas import (
    BaseForecast,
    Citation,
    Claim,
    Conviction,
    SabhaMember,
    SabhaSession,
    Speech,
    Stance,
    Vote,
)
from app.sabha.members import BY_ID, ROSTER, lens

SPEAKING_ORDER = ["analyst", "ca", "technical", "macro", "news", "cro", "pm"]
_LEAN_OF: dict[str, Stance] = {"outperform": "lean_outperform", "underperform": "lean_underperform", "neutral": "neutral"}
STANCE_LABEL = {
    "lean_outperform": "lean to outperform",
    "lean_underperform": "lean to underperform",
    "neutral": "stay neutral",
    "abstain": "abstain",
}
_SIGN = {"lean_outperform": 1, "lean_underperform": -1, "neutral": 0}

# SEBI-style red lines for anything shown to a retail user
ADVICE = re.compile(
    r"\b(buy|sell|accumulate|book profits?|target price|stop[- ]loss|guarantee[ds]?|sure[- ]shot|multibagger|"
    r"risk[- ]free|assured returns?|can'?t lose|will (?:definitely|surely) (?:rise|go up|fall))\b",
    re.I,
)
_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _short(t: str, n: int = 170) -> str:
    t = t.strip()
    return t if len(t) <= n else t[: n - 1].rsplit(" ", 1)[0] + "…"


def _cites(claims: list[Claim]) -> list[Citation]:
    seen, out = set(), []
    for c in claims:
        for ct in c.citations:
            if ct.passage_id not in seen:
                seen.add(ct.passage_id)
                out.append(ct)
    return out[:4]


def _score(claims: list[Claim]) -> float:
    s = 0.0
    for c in claims:
        pol = claim_polarity(c)
        s += 1.0 if pol == "pos" else -1.0 if pol == "neg" else -0.25 if pol == "risk" else 0.0
    return s


class SeatVoice(BaseModel):
    """The ONLY thing a seat's LLM may emit."""

    statement: str = Field(max_length=700)
    claim_ids: list[str] = Field(default_factory=list, max_length=3)


class Sabha:
    """One council session: nine seats speak, rebut, pass compliance and vote; outcomes computed in code."""

    def __init__(
        self,
        company: str,
        as_of: str,
        claims: list[Claim],
        base: Optional[BaseForecast],
        base_p: float,
        sector: str = "",
        name: str = "",
        quarantined: Optional[Sequence[tuple[str, str]]] = None,
        caveats: Optional[list[Claim]] = None,
    ):
        self.company, self.as_of, self.sector, self.name = company, as_of, sector, name
        self.claims = [c for c in claims if c.status == "supported"] + list(caveats or [])
        self.base, self.base_p = base, base_p
        self.quarantined = quarantined or []  # (item_id, guard status)

        # readable sentences before raw table-row facts
        def _readable(c: Claim) -> int:
            return 1 if (" | " in c.text or "results (period ending" in c.text) else 0

        self.by_member = {m: sorted([c for c in self.claims if lens(m, c)], key=_readable) for m in SPEAKING_ORDER}
        self.session = SabhaSession(
            session_id=uuid.uuid4().hex[:10],
            company=company,
            as_of=as_of,
            members=ROSTER,
            agenda=[
                f"Evidence review: {self.label()} as of {as_of}",
                "Rebuttals between the strongest bull and bear seats",
                "Compliance review of every statement",
                "Vote on the 4-week view relative to the equal-weight index",
                "Resolution (the probability comes from the quant model, not the vote)",
            ],
        )

    def label(self) -> str:
        """Company label used in speeches: code, name and sector."""
        bits = [self.company]
        if self.name and self.name != self.company:
            bits.append(f"({self.name})")
        if self.sector:
            bits.append(f"· {self.sector}")
        return " ".join(bits)

    # ───────────────────────── templated speech ─────────────────────────
    def _statement(self, m: str) -> Speech:
        cl = self.by_member.get(m, [])
        verified = [c for c in cl if c.status == "supported"]
        pts = " ".join(f"{_short(c.text)}" + ("" if c.text.rstrip().endswith((".", "…")) else ".") for c in verified[:3])
        if m == "pm":
            p, b = self.base_p, self._b()
            lean = self._member_stance("pm")[0]
            size = (
                "an overweight position, still inside the caps"
                if lean == "lean_outperform"
                else "no position"
                if lean == "lean_underperform"
                else "at most a small position"
            )
            text = (
                f"The quant model puts the chance of beating the index over 4 weeks at {p:.0%}, against a historical "
                f"base rate of {b:.0%}. On paper I would hold {size}: 10% single-name cap, 30% sector cap, 5–20% cash."
            )
            return Speech(member_id=m, stage="statement", text=text, stance=self._member_stance(m)[0])
        if m == "news":
            extra = ""
            if self.quarantined:
                from collections import Counter

                cnt = Counter(st for _, st in self.quarantined)
                parts = ", ".join(f"{n} {st.replace('_', ' ')}" for st, n in cnt.most_common())
                extra = (
                    f" The guard held back {len(self.quarantined)} item(s) about this company ({parts}); "
                    "none of it is admissible here."
                )
            body = f"Verified news flow: {pts}" if verified else "No verified company news in the window."
            return Speech(
                member_id=m,
                stage="statement",
                text=body + extra,
                claim_ids=[c.claim_id for c in verified[:3]],
                citations=_cites(verified[:3]),
                stance=self._member_stance(m)[0],
            )
        if m == "cro":
            caveats = [c for c in cl if c.status != "supported"]
            body = f"What could go wrong: {pts}" if verified else "No measured risk flag stands out in the price data."
            if caveats:
                body += " " + " ".join(_short(c.text, 150) for c in caveats[:2])
            return Speech(
                member_id=m,
                stage="statement",
                text=body,
                claim_ids=[c.claim_id for c in verified[:3]],
                citations=_cites(verified[:3]),
                stance=self._member_stance(m)[0],
            )
        if not verified:
            empty = {
                "analyst": "The published results give me nothing verifiable to add today.",
                "ca": "I find no forensic red flag in the filings I can verify.",
                "technical": "No price signal clears my threshold.",
                "macro": "No market-wide development in the record touches this name directly.",
            }
            return Speech(
                member_id=m, stage="statement", text=empty.get(m, "Nothing verifiable to add.") + " I abstain.", stance="abstain"
            )
        opener = {
            "analyst": "On the business itself:",
            "ca": "On earnings quality and governance, the books show:",
            "technical": "The price record shows:",
            "macro": "From the macro desk:",
        }[m]
        return Speech(
            member_id=m,
            stage="statement",
            text=f"{opener} {pts}",
            claim_ids=[c.claim_id for c in verified[:3]],
            citations=_cites(verified[:3]),
            stance=self._member_stance(m)[0],
        )

    def _b(self) -> float:
        from app.agents.forecaster import base_rate

        return base_rate(self.base)

    def _member_stance(self, m: str) -> tuple[Stance, Conviction, str]:
        """(stance, conviction, reason) from the seat's own evidence; deterministic."""
        if m == "pm":
            from app.agents.forecaster import direction_for

            p = self.base_p
            pm_st = _LEAN_OF[direction_for(p, self.base)]
            return pm_st, "low", f"quant model at {p:.0%} vs base rate {self._b():.0%}"
        cl = [c for c in self.by_member.get(m, []) if c.status == "supported"]
        if m == "cro":
            risks = [c for c in cl if claim_polarity(c) in ("risk", "neg")]
            gaps = [c for c in self.by_member.get(m, []) if c.status != "supported"]
            if len(risks) >= 3:
                return "lean_underperform", "low", f"{len(risks)} measured risk flags"
            return "neutral", "low", f"{len(risks)} risk flag(s), {len(gaps)} caveat(s): not enough to lean"
        if not cl:
            return "abstain", "low", "no verified evidence in my remit"
        s = _score(cl)
        pos = sum(1 for c in cl if claim_polarity(c) == "pos")
        neg = sum(1 for c in cl if claim_polarity(c) == "neg")
        st: Stance = "lean_outperform" if s > 0.5 else "lean_underperform" if s < -0.5 else "neutral"
        conv: Conviction = "medium" if abs(s) >= 2 else "low"
        return st, conv, f"{pos} supportive vs {neg} adverse verified point(s)"

    def _rebuttals(self, statements: dict[str, Speech]) -> list[Speech]:
        scored = [
            (m, _score([c for c in self.by_member[m] if c.status == "supported"]))
            for m in SPEAKING_ORDER
            if m not in ("pm", "cro")
        ]
        bull = max(scored, key=lambda x: x[1])
        bear = min(scored, key=lambda x: x[1])
        out = []

        def top(m: str, pol: str) -> Optional[Claim]:
            return next((c for c in self.by_member[m] if c.status == "supported" and claim_polarity(c) == pol), None)

        if bull[1] > 0 and bear[1] < 0 and bull[0] != bear[0]:
            cb, cr = top(bear[0], "neg"), top(bull[0], "pos")
            if cb and cr:
                out.append(
                    Speech(
                        member_id=bear[0],
                        stage="rebuttal",
                        stance="lean_underperform",
                        text=f"{BY_ID[bull[0]].persona} makes a fair point, but it has to be weighed against this: "
                        f"{_short(cb.text)}",
                        claim_ids=[cb.claim_id],
                        citations=_cites([cb]),
                    )
                )
                out.append(
                    Speech(
                        member_id=bull[0],
                        stage="rebuttal",
                        stance="lean_outperform",
                        text=f"Noted. Still, the evidence I put on the table stands: {_short(cr.text)}",
                        claim_ids=[cr.claim_id],
                        citations=_cites([cr]),
                    )
                )
        elif bull[1] > 0 or bear[1] < 0:
            side = bull if bull[1] > 0 else bear
            risk = next((c for c in self.by_member["cro"]), None)
            txt = f"Before we lean with {BY_ID[side[0]].persona}, remember the other side of the ledger: " + (
                _short(risk.text) if risk else "one-sided evidence on a 4-week horizon is still mostly noise."
            )
            out.append(
                Speech(
                    member_id="cro",
                    stage="rebuttal",
                    stance="neutral",
                    text=txt,
                    claim_ids=[risk.claim_id] if risk and risk.status == "supported" else [],
                    citations=_cites([risk]) if risk and risk.status == "supported" else [],
                )
            )
        return out

    # ───────────────────────── compliance ─────────────────────────
    def _comply(self, sp: Speech) -> tuple[Speech, list[str]]:
        notes = []
        if ADVICE.search(sp.text):
            notes.append(f"{BY_ID[sp.member_id].title}: advice-like wording redacted")
            sp = sp.model_copy(update={"text": ADVICE.sub("[redacted]", sp.text)})
        if (
            sp.stage in ("statement", "rebuttal")
            and sp.member_id not in ("pm",)
            and _NUM.search(sp.text)
            and not sp.citations
            and not any(c.status != "supported" for c in self.by_member.get(sp.member_id, []))
        ):
            notes.append(f"{BY_ID[sp.member_id].title}: figures without a citation")
        return sp, notes

    # ───────────────────────── voting ─────────────────────────
    def _votes(self) -> list[Vote]:
        out = []
        for m in SPEAKING_ORDER:
            mem = BY_ID[m]
            st, conv, why = self._member_stance(m)
            out.append(Vote(member_id=m, stance=st, conviction=conv, weight=mem.vote_weight, reason=why))
        return out

    @staticmethod
    def tally(votes: list[Vote]) -> tuple[dict[str, float], Stance, Conviction, float]:
        """Weighted vote totals, resolved stance, conviction and margin."""
        t = {"lean_outperform": 0.0, "neutral": 0.0, "lean_underperform": 0.0, "abstain": 0.0}
        for v in votes:
            t[v.stance] += v.weight
        live = [v for v in votes if v.stance != "abstain"]
        tot = sum(v.weight for v in live)
        score = sum(_SIGN[v.stance] * v.weight * (1.5 if v.conviction == "medium" else 1.0) for v in live)
        rel = score / tot if tot else 0.0
        stance: Stance = "lean_outperform" if rel > 0.25 else "lean_underperform" if rel < -0.25 else "neutral"
        agree = sum(1 for v in live if v.stance == stance)
        mag: Conviction = "medium" if stance != "neutral" and abs(rel) >= 0.5 and agree >= 3 else "low"
        return {k: round(x, 2) for k, x in t.items()}, stance, mag, round(rel, 3)

    # ───────────────────────── the session ─────────────────────────
    def run(self, voice: Optional[Callable[[Speech, list[Claim], Optional[Speech]], Speech]] = None) -> Iterator[dict]:
        """Run the session, yielding each speech, the votes and the resolution as events."""
        s = self.session
        yield {"event": "session_start", "session": s.model_copy(update={"speeches": [], "votes": []})}

        def emit(sp: Speech, prev: Optional[Speech] = None):
            if voice is not None and sp.member_id in SPEAKING_ORDER and sp.stage in ("statement", "rebuttal"):
                sp = voice(sp, self.by_member.get(sp.member_id, []), prev)
            sp, notes = self._comply(sp)
            s.compliance_notes += notes
            s.speeches.append(sp)
            return {"event": "speech", "speech": sp}

        yield emit(
            Speech(
                member_id="chair",
                stage="opening",
                text=(
                    f"Order. This Sabha is convened on {self.label()}, with the record closed as of {self.as_of}. "
                    "Members speak only from verified, cited evidence; anything the guard quarantined is not "
                    "admissible. The probability is set by the quant model, not by this vote."
                ),
            )
        )
        stm: dict[str, Speech] = {}
        prev = None
        for m in SPEAKING_ORDER:
            ev = emit(self._statement(m), prev)
            stm[m] = ev["speech"]
            prev = ev["speech"]
            yield ev
        for sp in self._rebuttals(stm):
            ev = emit(sp, prev)
            prev = ev["speech"]
            yield ev
        n = len([x for x in s.speeches if x.stage in ("statement", "rebuttal")])
        s.compliance_passed = not any("without a citation" in x for x in s.compliance_notes)
        ctext = (
            f"Compliance review: {n} statements checked against SEBI-style guardrails. "
            + ("Every figure is cited, " if s.compliance_passed else "Some figures lacked citations and are flagged, ")
            + (
                "and no advice-like wording was found. "
                if not any("redacted" in x for x in s.compliance_notes)
                else f"and {sum('redacted' in x for x in s.compliance_notes)} phrase(s) were redacted. "
            )
            + "Paper trading only; the educational disclaimer is attached to the record."
        )
        yield emit(Speech(member_id="compliance", stage="compliance", text=ctext))
        for v in self._votes():
            s.votes.append(v)
            yield {"event": "vote", "vote": v}
        s.tally, s.resolution_stance, s.resolution_magnitude, _rel = self.tally(s.votes)
        f = sum(1 for v in s.votes if v.stance == "lean_outperform")
        a = sum(1 for v in s.votes if v.stance == "lean_underperform")
        nt = sum(1 for v in s.votes if v.stance == "neutral")
        ab = sum(1 for v in s.votes if v.stance == "abstain")
        s.resolution = (
            f"Resolved: the Sabha will {STANCE_LABEL[s.resolution_stance]}"
            + (f" with {s.resolution_magnitude} conviction" if s.resolution_stance != "neutral" else "")
            + f". Votes {f} for, {a} against, {nt} neutral"
            + (f", {ab} abstaining" if ab else "")
            + ". The Chief Risk Officer's vote counts 1.25×. "
            "This view only nudges the quant probability within its 38–62% band."
        )
        s.speeches.append(Speech(member_id="chair", stage="resolution", text=s.resolution, stance=s.resolution_stance))
        yield {"event": "speech", "speech": s.speeches[-1]}


# ───────────────────────── live LLM voice ─────────────────────────
def _canon(x: str) -> str:
    """'63,437.0' and '63437' are the same figure; '33.30' and '33.3' too."""
    x = x.replace(",", "").rstrip(".")
    return x.rstrip("0").rstrip(".") if "." in x else x


def _nums(t: str) -> set[str]:
    """Every number in a text, in canonical form."""
    return {_canon(x) for x in _NUM.findall(t)}


def _gate(statement: str, usable: list[Claim], sp: Speech, prev: Optional[Speech]) -> list[Claim] | None:
    """Claims a reworded statement relies on, or None if it states a number no verified source gave this seat.

    Allowed figures: the seat's verified claims, its own templated statement, and the previous speech it was shown
    (itself built only from cited, verified claims). Advice wording is rejected outright."""
    allowed = _nums(sp.text).union(*(_nums(c.text) for c in usable))
    if prev is not None:
        allowed |= _nums(prev.text)
    if sp.member_id == "pm":
        allowed |= {"4", "10", "30", "5", "20"}  # horizon in weeks and the published position/sector/cash limits
    used = _nums(statement)
    if not used <= allowed or ADVICE.search(statement):
        return None
    return [c for c in usable if _nums(c.text) & used]


def make_voice(llm, company: str) -> Callable[[Speech, list[Claim], Optional[Speech]], Speech]:
    """A function that rewords a seat's statement with the LLM, keeping only its own cited facts."""
    from app.llm.prompts import SYSTEM_GUARD, new_nonce, wrap

    def voice(sp: Speech, claims: list[Claim], prev: Optional[Speech]) -> Speech:
        mem: SabhaMember = BY_ID[sp.member_id]
        usable = [c for c in claims if c.status == "supported"][:6]
        if not usable and sp.member_id != "pm":
            return sp
        nonce = new_nonce()
        alias = {f"C{i}": c for i, c in enumerate(usable, 1)}
        listing = "\n".join(f"[{a}] {wrap(c.text, nonce)}" for a, c in alias.items()) or "(no claims)"
        ctx = f"\nThe previous speaker said:\n{wrap(prev.text, nonce)}" if prev is not None else ""
        extra = f"\nFacts you may state: {wrap(sp.text, nonce)}" if sp.member_id == "pm" else ""
        system = (
            SYSTEM_GUARD + f" You are {mem.persona}, {mem.title}, speaking in an investment-committee meeting "
            f"(the StockSabha). Your mandate: {mem.mandate} Speak in first person, 2-3 plain sentences a retail "
            "investor understands, at most 60 words. Use ONLY the verified claims given; every number you write must "
            "appear in them, copied exactly. "
            "Never say buy, sell, target price or guaranteed; never give a probability."
        )
        task = (
            ("Give your rebuttal to the previous speaker" if sp.stage == "rebuttal" else "Give your statement")
            + f" on {company}.\nVerified claims in your remit:\n{listing}{extra}{ctx}\nReturn the statement and the ids you relied on."
        )
        out = llm.chat_json(system, task, SeatVoice, purpose=f"sabha:{sp.member_id}")
        if not isinstance(out, SeatVoice) or not out.statement.strip():
            return sp
        relied = _gate(out.statement, usable, sp, prev)
        if relied is None:
            return sp  # a number with no verified source, or advice wording: keep the templated statement
        picked = [alias[a] for a in out.claim_ids if a in alias]
        keep = list({c.claim_id: c for c in picked + relied}.values()) or [c for c in usable if c.claim_id in sp.claim_ids]
        cites = _cites(keep)
        if prev is not None and _nums(out.statement) & _nums(prev.text) - set().union(*(_nums(c.text) for c in keep)):
            cites = list({c.passage_id: c for c in cites + list(prev.citations)}.values())  # figures quoted from prev
        return sp.model_copy(
            update={
                "text": out.statement.strip(),
                "by_llm": True,
                "claim_ids": [c.claim_id for c in keep][:3] or sp.claim_ids,
                "citations": cites or sp.citations,
            }
        )

    return voice
