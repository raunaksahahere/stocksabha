"""Citation self-test harness (research E §7). Runs on the synthetic fixture, no LLM."""
from __future__ import annotations

import re

import pytest

from app.agents.citations import (audit, check_claim, extract_numbers, fragment, make_citation, map_llm_answer,
                                  render_insufficient, verify_claim, verify_claim_detailed)
from app.core.config import Config
from app.core.schemas import LLMAnswer, LLMClaim
from app.ingest.corpus import load_corpus


@pytest.fixture(scope="module")
def corpus():
    return load_corpus(Config())


def _templated(corpus, n=None, doc_types=None):
    out = []
    for p in corpus.passages.values():
        if doc_types and p.doc_type not in doc_types:
            continue
        c = verify_claim(fragment(p), [p.passage_id], corpus, corpus.as_of, p.company)
        out.append((p, c))
        if n and len(out) >= n:
            break
    return out


def test_quote_exactness_is_100_percent(corpus):
    pairs = _templated(corpus)
    claims = [c for _, c in pairs]
    company_of = {c.claim_id: p.company for p, c in pairs if p.company}
    m = audit(claims, corpus, corpus.as_of, company_of)
    assert m["n_citations"] >= 400
    assert m["precision"] == 1.0
    assert m["support"] == 1.0 and m["coverage"] == 1.0
    assert m["lookahead"] == 0 and m["cross_company"] == 0 and m["dead_links"] == 0
    for c in claims:
        for cit in c.citations:
            doc = corpus.doc(cit.doc_id)
            assert doc.text[cit.char_start:cit.char_end] == cit.quote
            assert 20 <= len(cit.quote) <= 300 or cit.quote == corpus.passage(cit.passage_id).text.strip()


def _a1(corpus):
    return next(p for p in corpus.passages.values() if p.company == "Company A1" and p.doc_type == "filing")


def test_paraphrase_with_rounding_supported(corpus):
    p = _a1(corpus)
    c = verify_claim("Company A1 reported revenue of Rs 2,724 Cr", [p.passage_id], corpus, corpus.as_of, "Company A1")
    assert c.status == "supported" and c.citations[0].quote in p.text


def test_number_mutation_detected(corpus):
    p = _a1(corpus)
    c, reasons = verify_claim_detailed("Company A1 reported revenue of Rs 2,823.9 Cr", [p.passage_id], corpus,
                                       corpus.as_of, "Company A1")
    assert c.status == "insufficient_evidence" and "number_not_in_quote" in reasons and not c.citations


def test_cross_company_detected(corpus):
    p = _a1(corpus)
    c, reasons = verify_claim_detailed("Company A1 reported revenue of Rs 2,723.9 Cr", [p.passage_id], corpus,
                                       corpus.as_of, "Company A2")
    assert c.status == "insufficient_evidence" and "cross_company" in reasons
    c2, r2 = verify_claim_detailed("Company A2 reported revenue of Rs 2,723.9 Cr", [p.passage_id], corpus,
                                   corpus.as_of, None)
    assert "entity_mismatch" in r2


def test_lookahead_detected(corpus):
    p = _a1(corpus)
    c, reasons = verify_claim_detailed(fragment(p), [p.passage_id], corpus, "2025-01-01", "Company A1")
    assert c.status == "insufficient_evidence" and "lookahead" in reasons


def test_dead_link_and_alias_mapping(corpus):
    p = _a1(corpus)
    ans = LLMAnswer(claims=[LLMClaim(claim="Company A1 reported revenue of Rs 2,723.9 Cr", passage_ids=["P1"]),
                            LLMClaim(claim="Company A1 reported revenue of Rs 2,723.9 Cr", passage_ids=["P7"])])
    claims = map_llm_answer(ans, {"P1": p.passage_id}, corpus, corpus.as_of, "Company A1")
    assert len(claims) == 1 and claims[0].status == "supported"  # unknown alias P7 dropped
    c, reasons = verify_claim_detailed("anything at all here", ["D-nope#p-0001"], corpus, corpus.as_of)
    assert "dead_link" in reasons


def test_refusal_returns_insufficient_evidence(corpus):
    questions = [
        "Company A17 FY30 EPS will be Rs 45.2",
        "Company A17 announced a merger with a global peer at a 35% premium",
        "Company A5 CEO resigned citing health reasons",
        "Company A9 received a USFDA warning letter for its plant",
        "Company A22 plans a buyback worth Rs 1,500 Cr",
        "Company A3 won a defence order worth Rs 9,999 Cr",
        "Company A31 dividend yield is 12.5%",
        "Company A12 market share in electric vehicles reached 41%",
        "Company A40 credit rating was upgraded to AAA by two agencies",
        "Company A8 will double revenue by 2030 according to management",
    ]
    refused = 0
    for q in questions:
        co = re.search(r"Company A\d+", q).group(0)
        top = corpus.retrieve(q, co, k=2)
        c = verify_claim(q, [p.passage_id for p in top], corpus, corpus.as_of, co)
        refused += c.status == "insufficient_evidence"
    assert refused / len(questions) >= 0.9
    assert render_insufficient("FY30 EPS").startswith("Insufficient evidence in the dataset to state:")


def test_mutation_harness_detects_95_percent(corpus):
    base = [(p, c) for p, c in _templated(corpus, doc_types=["result", "filing"]) if c.status == "supported"
            and extract_numbers(c.text)]
    assert len(base) >= 40
    pool = list(corpus.passages.values())
    detected, total = 0, 0
    for i, (p, c) in enumerate(base[:40]):
        kind = i % 5
        cit = c.citations[0]
        if kind == 0:  # quote swapped to another passage's text, ids/offsets kept
            other = pool[(i * 7 + 3) % len(pool)]
            if other.passage_id == p.passage_id:
                other = pool[(i * 7 + 4) % len(pool)]
            bad = c.model_copy(update={"citations": [cit.model_copy(update={"quote": other.text[:len(cit.quote)]})]})
        elif kind == 1:  # flip a number in the claim
            v = re.findall(r"\d[\d,]*\.\d", c.text) or re.findall(r"\d+", c.text)
            tgt = v[0]
            new = tgt[:-1] + str((int(tgt[-1]) + 3) % 10)
            bad = c.model_copy(update={"text": c.text.replace(tgt, new, 1)})
        elif kind == 2:  # cite another company's passage (its own valid quote)
            other = next(q for q in pool[i:] + pool if q.company and q.company != p.company)
            bad = c.model_copy(update={"citations": [make_citation(other, c.text)]})
        elif kind == 3:  # offsets shifted
            bad = c.model_copy(update={"citations": [cit.model_copy(update={"char_start": cit.char_start + 2,
                                                                            "char_end": cit.char_end + 2})]})
        else:  # dead link
            bad = c.model_copy(update={"citations": [cit.model_copy(update={"passage_id": cit.doc_id + "#p-9999"})]})
        total += 1
        detected += bool(check_claim(bad, corpus, corpus.as_of, p.company))
    assert total == 40
    print(f"mutation detected {detected}/{total}")
    assert detected / total >= 0.95, detected
