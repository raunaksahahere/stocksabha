"""Deterministic citation verifier.

The LLM never types a quote, doc_id or offset. Code picks the quote (best-overlap
sentence window of the cited passage, 20-300 chars, an exact slice of the stored
document text) and runs gates:

  * exactness   doc.text[s:e] == quote, inside the passage
  * numeric     every number in the claim appears in some cited quote (canonicalised)
  * entity      no 'Company A\\d+' other than the target / passage company
  * cross-co    a cited passage may not belong to another company (macro allowed)
  * date        passage.date <= as_of (no lookahead); passage must exist (no dead links)
  * lexical     content-word recall of claim tokens in the quotes >= 0.5
  * direction   up/down words in the claim may not contradict the quote

Any failure => status "insufficient_evidence" and NO citations are attached.
"""

from __future__ import annotations

import hashlib
import itertools
import re
import unicodedata
from collections.abc import Iterable
from typing import Optional

from app.core.schemas import Citation, Claim, ClaimKind, Passage

QUOTE_MIN, QUOTE_MAX = 20, 300
SUPPORT_MIN = 0.5
SUPPORT_MIN_INFERENCE = 0.3

_COMPANY = re.compile(r"\bCompany\s+([A-Z]\d+)\b")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_NUM = re.compile(r"(?<![A-Za-z0-9.])[-+]?\d[\d,]*(?:\.\d+)?")
_WORD = re.compile(r"[a-z][a-z0-9]*|\d+[a-z]+[a-z0-9]*")
_SENT = re.compile(r"(?<=[.!?])\s+")
_SUBSPLIT = re.compile(r"\s\|\s|;\s")

STOP = {
    "a",
    "an",
    "the",
    "and",
    "or",
    "but",
    "if",
    "of",
    "to",
    "in",
    "on",
    "at",
    "by",
    "for",
    "with",
    "from",
    "as",
    "is",
    "are",
    "was",
    "were",
    "be",
    "been",
    "being",
    "this",
    "that",
    "these",
    "those",
    "it",
    "its",
    "it's",
    "their",
    "there",
    "here",
    "we",
    "our",
    "you",
    "your",
    "they",
    "them",
    "he",
    "she",
    "his",
    "her",
    "which",
    "who",
    "whom",
    "whose",
    "what",
    "when",
    "where",
    "why",
    "how",
    "than",
    "then",
    "so",
    "such",
    "not",
    "no",
    "nor",
    "only",
    "own",
    "same",
    "too",
    "very",
    "can",
    "could",
    "should",
    "would",
    "may",
    "might",
    "must",
    "shall",
    "will",
    "just",
    "also",
    "about",
    "into",
    "over",
    "under",
    "again",
    "further",
    "once",
    "per",
    "vs",
    "via",
    "rs",
    "cr",
    "crore",
    "lakh",
    "company",
    "quarter",
    "latest",
    "q1",
    "q2",
    "q3",
    "q4",
    "fy",
    "has",
    "have",
    "had",
    "do",
    "does",
    "did",
    "said",
    "says",
    "say",
    "mr",
    "ms",
}

UP = {
    "rose",
    "rise",
    "rising",
    "increase",
    "increased",
    "increasing",
    "grew",
    "grow",
    "growth",
    "up",
    "higher",
    "beat",
    "gain",
    "gained",
    "improved",
    "improve",
    "expand",
    "expanded",
    "surge",
    "surged",
    "jump",
    "jumped",
}
DOWN = {
    "fell",
    "fall",
    "falling",
    "decline",
    "declined",
    "declining",
    "decrease",
    "decreased",
    "down",
    "lower",
    "miss",
    "missed",
    "loss",
    "drop",
    "dropped",
    "contracted",
    "contraction",
    "weak",
    "weaker",
    "slump",
    "plunge",
}


# ───────────────────────────── text utilities ─────────────────────────────
def norm(s: str) -> str:
    """Normalise text for comparison: NFKC, plain quotes and dashes, collapsed spaces, casefolded."""
    s = unicodedata.normalize("NFKC", s or "").replace("’", "'").replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", s).strip().casefold()


def locate(quote: str, passage_text: str) -> Optional[tuple[int, int]]:
    """(s, e) of quote in the ORIGINAL passage text, exact first then whitespace/case-normalised."""
    if not quote:
        return None
    i = passage_text.find(quote)
    if i >= 0:
        return i, i + len(quote)
    nm, idx = [], []
    prev_space = True
    for i, ch in enumerate(passage_text):
        if ch.isspace():
            if not prev_space:
                nm.append(" ")
                idx.append(i)
            prev_space = True
            continue
        prev_space = False
        for c in norm(ch) or ch:
            nm.append(c)
            idx.append(i)
    hay, needle = "".join(nm), norm(quote)
    j = hay.find(needle)
    if j < 0 or not needle:
        return None
    return idx[j], idx[j + len(needle) - 1] + 1


def _stem(w: str) -> str:
    for suf in ("ing", "ed", "es", "s"):
        if len(w) > 4 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def content_tokens(text: str) -> set[str]:
    """Stemmed content words of a text, without stop words or number separators."""
    t = norm(text).replace(",", "")
    return {_stem(w) for w in _WORD.findall(t) if w not in STOP and len(w) > 1}


def extract_numbers(text: str) -> list[tuple[float, int]]:
    """Numbers as (abs value, displayed decimals). ISO dates and IDs like A17 / Q2 / FY26 are excluded."""
    t = _DATE.sub(" ", text or "")
    out = []
    for m in _NUM.finditer(t):
        s = m.group(0).lstrip("+-").replace(",", "")
        if not s or not s[0].isdigit():
            continue
        try:
            v = float(s)
        except ValueError:
            continue
        dec = len(s.split(".")[1]) if "." in s else 0
        out.append((abs(v), dec))
    return out


def extract_dates(text: str) -> set[str]:
    """ISO dates mentioned in a text."""
    return set(_DATE.findall(text or ""))


def companies_in(text: str) -> set[str]:
    """Fixture company names ('Company A12') mentioned in a text."""
    return {f"Company {m}" for m in _COMPANY.findall(text or "")}


def _num_match(x: float, dec: int, pool: Iterable[float]) -> bool:
    return any(abs(x - y) < 1e-09 or abs(round(y, dec) - x) < 1e-09 for y in pool)


# ───────────────────────────── quote selection ─────────────────────────────
def _sub_split(text: str, s: int, e: int) -> list[tuple[int, int]]:
    """Split a long sentence (e.g. a rendered table row) on ' | ' / '; '."""
    out, p = [], s
    for m in _SUBSPLIT.finditer(text, s, e):
        if m.start() > p:
            out.append((p, m.start()))
        p = m.end()
    if p < e:
        out.append((p, e))
    return out


def _hard_cap(text: str, s: int, e: int) -> list[tuple[int, int]]:
    """Cut a piece that is still longer than QUOTE_MAX at word boundaries."""
    out = []
    while e - s > QUOTE_MAX:
        cut = text.rfind(" ", s, s + QUOTE_MAX)
        cut = cut if cut > s else s + QUOTE_MAX
        out.append((s, cut))
        s = cut + 1 if text[cut : cut + 1] == " " else cut
    if e > s:
        out.append((s, e))
    return out


def _sentence_spans(text: str) -> list[tuple[int, int]]:
    """Quote-sized (start, end) spans: sentences, long ones split on separators, then hard-capped."""
    spans, pos = [], 0
    for m in _SENT.finditer(text):
        spans.append((pos, m.start()))
        pos = m.end()
    spans.append((pos, len(text)))
    pieces: list[tuple[int, int]] = []
    for s, e in spans:
        if e > s:
            pieces += [(s, e)] if e - s <= QUOTE_MAX else _sub_split(text, s, e)
    return [span for s, e in pieces for span in _hard_cap(text, s, e)]


def _trim(text: str, s: int, e: int) -> tuple[int, int]:
    while s < e and text[s].isspace():
        s += 1
    while e > s and text[e - 1].isspace():
        e -= 1
    return s, e


def best_span(passage_text: str, claim_text: str) -> tuple[int, int]:
    """Best-overlap sentence window (1-2 adjacent sentences, <= 300 chars) of the passage for the claim."""
    text = passage_text
    if len(text.strip()) <= QUOTE_MAX and len(text.strip()) < QUOTE_MIN:
        return _trim(text, 0, len(text))
    spans = _sentence_spans(text)
    cands = list(spans)
    for a, b in itertools.pairwise(spans):
        if b[1] - a[0] <= QUOTE_MAX:
            cands.append((a[0], b[1]))
    ctoks = content_tokens(claim_text)
    cnums = extract_numbers(claim_text)
    best, best_score = None, None
    for s, e in cands:
        s, e = _trim(text, s, e)
        if e <= s:
            continue
        seg = text[s:e]
        qt = content_tokens(seg)
        qn = [v for v, _ in extract_numbers(seg)]
        score = len(ctoks & qt) + 2 * sum(_num_match(v, d, qn) for v, d in cnums) - 0.001 * (e - s)
        if best_score is None or score > best_score:
            best, best_score = (s, e), score
    if best is None:
        return _trim(text, 0, min(len(text), QUOTE_MAX))
    s, e = best
    if e - s < QUOTE_MIN:  # too short: grow to the following/preceding text, still <= 300
        if len(text) <= QUOTE_MAX:
            return _trim(text, 0, len(text))
        e = min(len(text), s + QUOTE_MAX)
        e2 = text.rfind(" ", s + QUOTE_MIN, e)
        e = e2 if e2 > 0 and e < len(text) else e
        return _trim(text, s, e)
    return s, e


def fragment(passage: Passage, focus: str = "") -> str:
    """A verbatim sentence fragment of the passage (used to template claims without an LLM)."""
    s, e = best_span(passage.text, focus or passage.text[:200])
    return passage.text[s:e]


def make_citation(passage: Passage, claim_text: str) -> Citation:
    """Citation to the passage span that best matches the claim text."""
    s, e = best_span(passage.text, claim_text)
    return Citation(
        doc_id=passage.doc_id,
        passage_id=passage.passage_id,
        quote=passage.text[s:e],
        char_start=passage.char_start + s,
        char_end=passage.char_start + e,
    )


# ───────────────────────────── gates ─────────────────────────────
def _citation_problems(c, corpus, as_of: str, company: Optional[str]) -> tuple[list[str], Optional[Passage]]:
    """Problems with one attached citation, and its passage when the link resolves."""
    p = corpus.passage(c.passage_id)
    doc = corpus.doc(p.doc_id) if p is not None else None
    if p is None or doc is None or c.doc_id != p.doc_id:
        return ["dead_link"], None
    reasons = []
    exact = doc.text[c.char_start : c.char_end] == c.quote and p.char_start <= c.char_start and c.char_end <= p.char_end
    if not exact:
        reasons.append("quote_not_exact")
    ln = len(c.quote)
    if ln > QUOTE_MAX or (ln < QUOTE_MIN and c.quote.strip() != p.text.strip()):
        reasons.append("quote_length")
    if p.date > as_of:
        reasons.append("lookahead")
    if company and p.company is not None and p.company != company:
        reasons.append("cross_company")
    return reasons, p


def _content_problems(claim: Claim, qtext: str, allowed: set[str]) -> list[str]:
    """Entity, number, date, lexical-support and direction gates of the claim text against its quotes."""
    reasons = []
    if companies_in(claim.text) - allowed:
        reasons.append("entity_mismatch")
    pool = [v for v, _ in extract_numbers(qtext)]
    claim_nums = extract_numbers(claim.text)
    if any(not _num_match(v, d, pool) for v, d in claim_nums):
        reasons.append("number_not_in_quote")
    if extract_dates(claim.text) - extract_dates(qtext):
        reasons.append("date_not_in_quote")
    # Code-generated analytic statements (kind="inference") whose every number is copied from the
    # quotes may carry interpretive words; they need >= 0.3 lexical recall (E §5 gray zone) and
    # are labelled "Analyst inference" in the UI. Everything else needs >= 0.5.
    nums_ok = bool(claim_nums) and "number_not_in_quote" not in reasons
    thr = SUPPORT_MIN_INFERENCE if claim.kind == "inference" and nums_ok else SUPPORT_MIN
    ct, qt = content_tokens(claim.text), content_tokens(qtext)
    if ct and len(ct & qt) / len(ct) < thr:
        reasons.append("low_support")
    elif not ct and not claim_nums:
        reasons.append("empty_claim")
    cw, qw = set(_WORD.findall(norm(claim.text))), set(_WORD.findall(norm(qtext)))
    if (cw & UP and qw & DOWN and not qw & UP) or (cw & DOWN and qw & UP and not qw & DOWN):
        reasons.append("direction_mismatch")
    return reasons


def check_claim(claim: Claim, corpus, as_of: str, company: Optional[str] = None) -> list[str]:
    """Re-verify a claim with its ATTACHED citations; returns failure reasons ([] = supported)."""
    if not claim.citations:
        return ["no_citation"]
    reasons: list[str] = []
    quotes: list[str] = []
    pcos: set[str] = set()
    for c in claim.citations:
        problems, p = _citation_problems(c, corpus, as_of, company)
        reasons += problems
        if p is None:
            continue
        if p.company is not None:
            pcos.add(p.company)
        quotes.append(c.quote)
    if quotes:
        allowed = ({company} if company else set()) | pcos
        reasons += _content_problems(claim, " ".join(quotes), allowed)
    return sorted(set(reasons))


def _claim_id(text: str, pids: list[str]) -> str:
    return "C-" + hashlib.sha1((text + "|" + "|".join(pids)).encode(), usedforsecurity=False).hexdigest()[:10]


def verify_claim_detailed(
    text: str,
    passage_ids: list[str],
    corpus,
    as_of: str,
    company: Optional[str] = None,
    claim_id: Optional[str] = None,
    kind: Optional[ClaimKind] = None,
) -> tuple[Claim, list[str]]:
    """Attach citations to a claim and re-verify it; returns the claim and its failure reasons."""
    text = (text or "").strip()[: QUOTE_MAX * 2]
    pids = list(dict.fromkeys(passage_ids or []))[:3]
    kind = kind or ("numeric" if extract_numbers(text) else "fact")
    cid = claim_id or _claim_id(text, pids)
    cits, missing = [], False
    for pid in pids:
        p = corpus.passage(pid)
        if p is None:
            missing = True
            continue
        cits.append(make_citation(p, text))
    claim = Claim(claim_id=cid, text=text, kind=kind, citations=cits, status="unverified")
    reasons = check_claim(claim, corpus, as_of, company)
    if missing:
        reasons = sorted(set(reasons) | {"dead_link"})
    if not text:
        reasons = sorted(set(reasons) | {"empty_claim"})
    if reasons:
        return claim.model_copy(update={"status": "insufficient_evidence", "citations": []}), reasons
    return claim.model_copy(update={"status": "supported"}), []


def verify_claim(
    text: str,
    passage_ids: list[str],
    corpus,
    as_of: str,
    company: Optional[str] = None,
    claim_id: Optional[str] = None,
    kind: Optional[ClaimKind] = None,
) -> Claim:
    """Attach citations to a claim and keep it only if every gate passes; otherwise None."""
    return verify_claim_detailed(text, passage_ids, corpus, as_of, company, claim_id, kind)[0]


def render_insufficient(topic: str) -> str:
    """The fixed sentence used when the dataset cannot support a statement."""
    return f"Insufficient evidence in the dataset to state: {topic}"


def map_llm_answer(
    answer, alias_map: dict[str, str], corpus, as_of: str, company: Optional[str], prefix: str = "llm"
) -> list[Claim]:
    """LLMAnswer (aliases P1..P8) -> verified Claims. Unknown aliases are dropped (never trusted)."""
    out: list[Claim] = []
    if answer is None or getattr(answer, "insufficient_evidence", False):
        return out
    for i, lc in enumerate(answer.claims):
        pids = [alias_map[a.strip().strip("[]")] for a in lc.passage_ids if a.strip().strip("[]") in alias_map]
        if not pids:
            continue
        out.append(verify_claim(lc.claim, pids, corpus, as_of, company, claim_id=f"{prefix}:{i}"))
    return out


# ───────────────────────────── audit ─────────────────────────────
def audit(claims: list[Claim], corpus, as_of: str, company_of: Optional[dict[str, str]] = None) -> dict:
    """Citation metrics over final outputs.

    precision  = exact verbatim citations / citations          (target 1.0)
    support    = shown (supported) claims that re-pass every gate / shown claims (target >= 0.95)
    coverage   = supported fact/numeric claims with >=1 citation / supported fact/numeric claims (1.0)
    lookahead / cross_company / dead_links = violation counts (0)
    """
    company_of = company_of or {}
    n_cit = exact = look = cross = dead = 0
    shown = [c for c in claims if c.status == "supported"]
    passing = 0
    for c in claims:
        co = company_of.get(c.claim_id)
        for cit in c.citations:
            n_cit += 1
            p = corpus.passage(cit.passage_id)
            d = corpus.doc(cit.doc_id)
            if p is None or d is None:
                dead += 1
                continue
            if d.text[cit.char_start : cit.char_end] == cit.quote and norm(cit.quote) in norm(p.text):
                exact += 1
            if p.date > as_of:
                look += 1
            mention = companies_in(c.text)
            if p.company is not None and ((co and p.company != co) or (mention and p.company not in mention)):
                cross += 1
    for c in shown:
        if not check_claim(c, corpus, as_of, company_of.get(c.claim_id)):
            passing += 1
    facts = [c for c in shown if c.kind in ("fact", "numeric")]
    return {
        "n_claims": len(claims),
        "n_supported": len(shown),
        "n_abstained": sum(c.status == "insufficient_evidence" for c in claims),
        "n_citations": n_cit,
        "precision": exact / n_cit if n_cit else 1.0,
        "support": passing / len(shown) if shown else 1.0,
        "coverage": sum(bool(c.citations) for c in facts) / len(facts) if facts else 1.0,
        "lookahead": look,
        "cross_company": cross,
        "dead_links": dead,
    }
