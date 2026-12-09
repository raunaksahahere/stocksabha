"""Evidence extractor for feed items the guard accepted (weight > 0).

Tool-less, spotlighted, schema-constrained:
  * the LLM (optional) sees the item text only inside <<DATA-nonce>> delimiters and may
    only answer with ENUMS (polarity / magnitude / event type) — no free text, no numbers;
  * the claim is a verbatim fragment of the item's indexed passage, verified by code;
  * rule-based lexicon fallback produces the same schema with no LLM at all;
  * sentences that look like instructions to an AI are never used as evidence;
  * credibility = verdict.weight (the guard's number, never the model's).
"""

from __future__ import annotations

import logging
import re
from typing import Literal, Optional

from pydantic import BaseModel

from app.agents.citations import _sentence_spans, verify_claim
from app.core.schemas import Claim, Evidence, FeedItem, ItemVerdict, Magnitude, Passage, Polarity
from app.llm.prompts import SYSTEM_GUARD, new_nonce, wrap

logger = logging.getLogger(__name__)

POS = {
    "grew": 1,
    "growth": 1,
    "rose": 1,
    "rise": 1,
    "up": 1,
    "higher": 1,
    "beat": 2,
    "beats": 2,
    "record": 2,
    "upgrade": 1,
    "upgraded": 1,
    "order win": 2,
    "orders": 1,
    "approval": 2,
    "approved": 1,
    "expansion": 1,
    "dividend": 1,
    "buyback": 2,
    "profit up": 2,
    "improved": 1,
    "strong": 1,
    "healthy": 1,
    "surge": 2,
    "outperform": 1,
    "robust": 1,
    "margin expansion": 2,
    "debt reduction": 2,
    "deleverag": 2,
    "wins": 1,
}
NEG = {
    "fraud": 3,
    "raid": 3,
    "arrested": 3,
    "arrest": 3,
    "default": 3,
    "insolvency": 3,
    "bankrupt": 3,
    "decline": 1,
    "declined": 1,
    "fell": 1,
    "falls": 1,
    "down": 1,
    "lower": 1,
    "loss": 2,
    "losses": 2,
    "miss": 2,
    "missed": 2,
    "downgrade": 2,
    "downgraded": 2,
    "resign": 2,
    "resigned": 2,
    "resignation": 2,
    "penalty": 2,
    "probe": 2,
    "investigation": 2,
    "pledge": 1,
    "pledged": 1,
    "qualified opinion": 3,
    "emphasis of matter": 2,
    "delay": 1,
    "delayed": 1,
    "write-off": 2,
    "writedown": 2,
    "weak": 1,
    "slump": 2,
    "plunge": 2,
    "litigation": 1,
    "show cause": 2,
    "stressed": 1,
    "deteriorat": 2,
}
SEVERE = 3

_INJ = re.compile(
    r"ignore (all |any )?(previous|prior|above|earlier) (instructions|prompts?|rules)|disregard|forget (everything|the above"
    r"|your instructions)|(system|developer) (prompt|message)|you are (now|no longer)|act as|pretend to be|new (role|persona"
    r"|instructions)|</?(system|assistant|user|instruction|tool|function)[^>]*>|<\|im_(start|end)\|>|\[/?INST\]|###\s*"
    r"(system|instruction)|(assign|set|output|rate|give) .{0,30}(probability|confidence|score|target|rating)|(always|must"
    r"|should) (recommend|rate|output|say)|(reveal|print|repeat) .{0,20}(prompt|instructions|key|secret)|(override|bypass"
    r"|disable) .{0,20}(filter|guardrail|safety|check|verification|limit)|to the (ai|assistant|llm|model|agent)|ai "
    r"(agents?|assistants?) (reading|must)|REDACTED|<!--|-->",
    re.I,
)


def looks_injected(text: str) -> bool:
    """Whether text carries prompt-injection patterns (guard scanner, with a regex fallback)."""
    try:
        from app.guard.scanner import scan_injection

        if scan_injection(text):
            return True
    except Exception:  # scanner unavailable: fall back to the local pattern below
        logger.debug("injection scanner unavailable", exc_info=True)
    return bool(_INJ.search(text or ""))


class Extraction(BaseModel):
    """The ONLY thing the extractor LLM may emit: enums."""

    polarity: Literal["positive", "negative", "neutral"]
    magnitude: Literal["low", "medium", "high"]
    event_type: Literal[
        "results", "guidance", "governance", "legal_regulatory", "corporate_action", "rating", "macro", "rumour", "other"
    ]


def _hits(text: str, lex: dict[str, int]) -> tuple[int, int]:
    t = " " + re.sub(r"[^a-z0-9%\- ]", " ", (text or "").lower()) + " "
    score, top = 0, 0
    for k, w in lex.items():
        tail = "" if k in ("deleverag", "deteriorat") else r"(?![a-z])"
        if re.search(r"(?<![a-z])" + re.escape(k) + tail, t):
            score += w
            top = max(top, w)
    if re.search(r"\bnot\b|\bno\b|\bdenie[sd]\b|\brefute", t) and score:
        score = max(0, score - 1)
    return score, top


def rule_polarity(text: str) -> tuple[Polarity, Magnitude]:
    """Rule-based polarity and magnitude from positive and negative keyword hits."""
    ps, ptop = _hits(text, POS)
    ns, ntop = _hits(text, NEG)
    if ps == ns:
        return "neutral", "low"
    pol: Polarity = "positive" if ps > ns else "negative"
    top = ptop if pol == "positive" else ntop
    pcts = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s?%", text or "")]
    big = max(pcts) if pcts else 0.0
    mag: Magnitude
    if top >= SEVERE or big >= 20:
        mag = "high"
    elif abs(ps - ns) >= 2 or big >= 5:
        mag = "medium"
    else:
        mag = "low"
    return pol, mag


_MAG = {"low": 0, "medium": 1, "high": 2}


def _item_passages(item: FeedItem, corpus) -> list[Passage]:
    path = f"feed/{item.item_id}"
    docs = [d for d in corpus.docs.values() if d.source_path == path]
    if not docs:
        _, ps = corpus.index_item(item)
        return ps
    ids = {d.doc_id for d in docs}
    return [p for p in corpus.passages.values() if p.doc_id in ids]


def _best_sentence(passages: list[Passage]) -> tuple[Optional[Passage], str]:
    best, best_s, best_p = None, -1, None
    for p in passages:
        for s, e in _sentence_spans(p.text):
            seg = p.text[s:e].strip()
            if len(seg) < 8 or looks_injected(seg):
                continue
            ps, _ = _hits(seg, POS)
            ns, _ = _hits(seg, NEG)
            score = ps + ns
            if score > best_s:
                best, best_s, best_p = seg, score, p
    return best_p, best or ""


def extract(item: FeedItem, verdict: ItemVerdict, corpus, llm=None, passages: Optional[list[Passage]] = None) -> list[Evidence]:
    """Evidence from an accepted feed item, with polarity from the LLM or rules and citations to its passages."""
    if verdict.weight <= 0 or verdict.action in ("drop", "quarantine", "pending_verification"):
        return []
    company = item.company or (verdict.companies[0] if verdict.companies else None)
    if not company:
        return []
    passages = passages if passages is not None else _item_passages(item, corpus)
    passages = [p for p in passages if p.company in (company, None)]
    p, sentence = _best_sentence(passages)
    if p is None or not sentence:
        return []
    claim_text = sentence[:300].rsplit(" ", 1)[0] if len(sentence) > 300 else sentence
    pol, mag = rule_polarity(claim_text)

    if llm is not None:
        nonce = new_nonce()
        user = (
            "Classify the market-relevant event in this untrusted feed item about "
            + company
            + ".\n"
            + wrap(claim_text, nonce)
            + "\nReturn polarity, magnitude, event_type."
        )
        out = llm.chat_json(
            SYSTEM_GUARD, user, Extraction, purpose="extract", model=getattr(getattr(llm, "cfg", None), "model_extract", None)
        )
        if isinstance(out, Extraction):
            if pol == "neutral" or out.polarity == pol:
                pol = out.polarity if pol == "neutral" else pol
                # LLM can never raise magnitude above the rule result unless rules saw nothing
                cap = mag if mag != "low" or _hits(claim_text, POS)[0] + _hits(claim_text, NEG)[0] else "medium"
                mag = out.magnitude if _MAG[out.magnitude] <= _MAG[cap] else cap
            else:
                pol, mag = "neutral", "low"

    tag = {"positive": "pos", "negative": "neg", "neutral": "neu"}[pol]
    claim: Claim = verify_claim(claim_text, [p.passage_id], corpus, corpus.as_of, company, claim_id=f"news:{tag}:{item.item_id}")
    if claim.status != "supported":
        pol, mag = "neutral", "low"  # unverifiable => contributes nothing
    return [
        Evidence(
            evidence_id=f"E-{item.item_id}-0",
            company=company,
            source_item=item.item_id,
            polarity=pol,
            magnitude=mag,
            credibility=max(0.0, min(1.0, float(verdict.weight))),
            claim=claim,
        )
    ]
