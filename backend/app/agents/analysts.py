"""Analyst agents: fundamentals, technical, news -> verified Claims.

Deterministic: every claim is either the forensic finding text (if it passes all
citation gates) or a verbatim sentence fragment of a cited passage. No LLM needed.

Claim-id convention (read by debate.py): "<agent>:<pol>:<suffix>" where pol is
pos | neg | neu | risk.
"""

from __future__ import annotations

import re
from typing import Optional

from app.agents.citations import _sentence_spans, content_tokens, fragment, verify_claim
from app.core.schemas import BaseForecast, Claim, Evidence, ForensicReport

_POL = {"bullish": "pos", "bearish": "neg", "neutral": "neu"}


def claim_polarity(claim: Claim) -> str:
    """Polarity (pos/neg/neu/risk) encoded in a claim id; neutral when absent."""
    parts = claim.claim_id.split(":")
    if len(parts) >= 2 and parts[1] in ("pos", "neg", "neu", "risk"):
        return parts[1]
    return "neu"


def _as_of(corpus, as_of: Optional[str]) -> str:
    return as_of or corpus.as_of


def _row_fragment(p, focus: str) -> Optional[str]:
    """For rendered table rows ('A | B | k: v | ...'): '<A> <B>: <best cell>; <2nd cell>.' (cells verbatim)."""
    cells = [x.strip().rstrip(".") for x in p.text.split(" | ")]
    if len(cells) < 3:
        return None
    ft = content_tokens(focus)
    scored = sorted(cells[2:], key=lambda x: -len(content_tokens(x) & ft))
    pick = [x for x in scored[:2] if content_tokens(x) & ft] or scored[:1]
    pick.sort(key=cells.index)
    return f"{cells[0]} {cells[1]}: " + "; ".join(pick) + "."


def fundamentals(company: str, forensic: ForensicReport, corpus, as_of: Optional[str] = None) -> list[Claim]:
    """Cited fundamental claims for one company from its forensic findings."""
    out: list[Claim] = []
    for _i, f in enumerate(forensic.findings):
        if f.company != company or not f.passage_ids:
            continue
        pol = _POL.get(f.direction, "neu")
        if f.severity >= 4 and pol == "neu":
            pol = "risk"
        cid = f"fund:{pol}:{f.item_id}"
        c = verify_claim(f.text, f.passage_ids, corpus, _as_of(corpus, as_of), company, claim_id=cid, kind="inference")
        if c.status != "supported":
            # fall back to verbatim facts from the cited passages (table cells or a sentence)
            for pid in f.passage_ids:
                p = corpus.passage(pid)
                if p is None:
                    continue
                frag = _row_fragment(p, f"{f.metric} {f.text}") or fragment(p, f"{f.metric} {f.text}")
                c2 = verify_claim(frag, [p.passage_id], corpus, _as_of(corpus, as_of), company, claim_id=cid)
                if c2.status == "supported":
                    c = c2
                    break
        out.append(c)
    return out


_NUMV = re.compile(r"(?<![A-Za-z0-9.])[-+]?\d+(?:\.\d+)?")


def _clause_pol(clause: str) -> Optional[str]:
    low = clause.lower()
    nums = [float(x) for x in _NUMV.findall(re.sub(r"\d+-(day|week|month)", "", low))]
    v = nums[0] if nums else None
    if "volatil" in low:
        return "risk"
    if "beta" in low:
        return "risk" if v is not None and v >= 1.2 else None
    if "below" in low and "high" in low:
        return "risk" if v is not None and v >= 30 else None
    if ("versus" in low or "relative" in low or "vs" in low.split()) and "return" in low and v is not None:
        return "pos" if v > 0 else "neg" if v < 0 else None
    return None


def technical(company: str, base: BaseForecast, corpus, as_of: Optional[str] = None) -> list[Claim]:
    """Claims templated from the derived price_summary passage: '<company> <verbatim clause>'."""
    ps = [
        p
        for p in corpus.passages.values()
        if p.company == company and p.doc_type == "price_summary" and p.date <= _as_of(corpus, as_of)
    ]
    ps.sort(key=lambda p: (p.date, p.passage_id), reverse=True)
    out: list[Claim] = []
    for p in ps[:1]:
        for k, (s, e) in enumerate(_sentence_spans(p.text)):
            for j, clause in enumerate(re.split(r":\s|,\s|;\s", p.text[s:e])):
                clause = clause.strip().rstrip(".")
                pol = _clause_pol(clause)
                if pol is None or len(clause) < 8:
                    continue
                c = verify_claim(
                    f"{company} {clause}",
                    [p.passage_id],
                    corpus,
                    _as_of(corpus, as_of),
                    company,
                    claim_id=f"tech:{pol}:{p.passage_id.split('#')[-1]}-{k}-{j}",
                )
                if c.status == "supported":
                    out.append(c)
    return out[:4]


def news(company: str, evidence: list[Evidence]) -> list[Claim]:
    """Cited news claims from supported, credible evidence about one company."""
    out = []
    for ev in evidence:
        if ev.company != company or ev.claim.status != "supported" or ev.credibility <= 0:
            continue
        pol = {"positive": "pos", "negative": "neg", "neutral": "neu"}[ev.polarity]
        out.append(ev.claim.model_copy(update={"claim_id": f"news:{pol}:{ev.evidence_id}"}))
    return out


_HIKE = re.compile(r"\b(hike[sd]?|rais(e|es|ed|ing)|increas(e|es|ed)|tighten\w*)\b", re.I)
_CUT = re.compile(r"\b(cut[s]?|reduc(e|es|ed)|lower(s|ed)?|eas(e|es|ed|ing))\b", re.I)
_RATE = re.compile(r"\b(repo|policy rate|interest rate|rate hike|rate cut|basis points|bps)\b", re.I)


def macro(company: str, sector: str, corpus, as_of: Optional[str] = None, k: int = 2) -> list[Claim]:
    """Market-wide passages (RBI, macro snapshot, verified macro headlines) -> claims for the Macro seat.
    Polarity: a rate hike is negative and a cut positive for rate-sensitive sectors; neutral otherwise."""
    from app.portfolio.sectors import is_defensive, is_rate_sensitive

    t = _as_of(corpus, as_of)
    q = f"RBI repo rate policy inflation market {sector}"
    ps = [p for p in corpus.retrieve(q, company, k=20, doc_types=["macro", "news"], include_macro=True) if p.company is None]

    def _trust(p) -> int:
        d = corpus.docs.get(p.doc_id)
        src = ((d.source if d else "") or "").lower()
        return (
            2
            if p.doc_type == "macro" or "reserve bank" in src
            else 1
            if any(
                k in src
                for k in ("times", "mint", "standard", "reuters", "bloomberg", "hindu", "express", "ndtv", "cnbc", "dd news")
            )
            else 0
        )

    ps.sort(key=lambda p: (bool(_RATE.search(p.text)), _trust(p), p.date), reverse=True)
    out: list[Claim] = []
    for p in ps:
        frag = fragment(p, q)
        if len(frag) < 40:
            continue
        pol = "neu"
        if _RATE.search(frag):
            sens = is_rate_sensitive(sector)
            if _HIKE.search(frag):
                pol = "neg" if sens else ("neu" if is_defensive(sector) else "risk")
            elif _CUT.search(frag):
                pol = "pos" if sens else "neu"
        c = verify_claim(
            frag, [p.passage_id], corpus, t, company, claim_id=f"macro:{pol}:{p.passage_id.split('#')[-1]}-{len(out)}"
        )
        if c.status == "supported" and all(c.text != o.text for o in out):
            out.append(c)
        if len(out) >= k:
            break
    return out


_RESULTS_ON = re.compile(r"report results on (\d{4}-\d{2}-\d{2})")


def events(company: str, corpus, as_of: Optional[str] = None, horizon_days: int = 28) -> list[Claim]:
    """Company calendar documents -> claims: results due inside the forecast window (Risk seat),
    dividends (Analyst seat), aggregated analyst ratings (News seat, neutral: sell-side views never vote)."""
    import pandas as pd

    t = _as_of(corpus, as_of)
    out: list[Claim] = []
    docs = [
        d
        for d in corpus.docs.values()
        if d.company == company
        and d.date <= t
        and d.title.endswith((": results calendar", ": dividends", ": analyst ratings summary"))
    ]
    for d in docs:
        ps = [p for p in corpus.passages.values() if p.doc_id == d.doc_id]
        if not ps:
            continue
        p = ps[0]
        if d.title.endswith("results calendar"):
            m = _RESULTS_ON.search(p.text)
            if not m:
                continue
            days = (pd.Timestamp(m.group(1)) - pd.Timestamp(t)).days
            cid = "risk:event:results" if 0 <= days <= horizon_days else "fund:neu:RESULTS_DATE"
        elif d.title.endswith("dividends"):
            cid = "fund:neu:DIVIDEND"
        else:
            cid = "news:neu:ratings"
        frag = p.text.split(";")[0].rstrip(".") + "."
        c = verify_claim(frag, [p.passage_id], corpus, t, company, claim_id=cid)
        if c.status == "supported":
            out.append(c)
    return out
