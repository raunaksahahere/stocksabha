"""Forensic lens: planted red flags are caught, numbers in findings are verbatim from citations."""

from __future__ import annotations

import json
import re

import pytest

from app.core.config import load_config
from app.core.schemas import FeedItem
from app.forecast.forensics import analyse
from app.ingest.corpus import load_corpus

NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


@pytest.fixture(scope="module")
def cfg():
    return load_config()


@pytest.fixture(scope="module")
def corpus(cfg):
    return load_corpus(cfg)


@pytest.fixture(scope="module")
def red(cfg):
    # TEST-ONLY ground truth; the desk never reads labels.json
    return set(json.loads((cfg.data_dir / "labels.json").read_text())["red_flag_companies"])


@pytest.fixture(scope="module")
def reports(corpus, cfg):
    return {c: analyse(c, corpus, cfg) for c in corpus.companies()}


def _bear_weight(r):
    return sum(f.severity for f in r.findings if f.direction == "bearish")


def test_red_flags_score_worse_than_clean(reports, red):
    assert red
    rq = [reports[c].quality_score for c in red]
    cq = [r.quality_score for c, r in reports.items() if c not in red]
    assert max(rq) < min(cq)
    assert sum(rq) / len(rq) < sum(cq) / len(cq) - 15
    assert min(_bear_weight(reports[c]) for c in red) > max(_bear_weight(r) for c, r in reports.items() if c not in red)


def test_red_flag_companies_have_tier1_findings(reports, red):
    for c in red:
        ids = {f.item_id for f in reports[c].findings if f.direction == "bearish" and f.severity >= 3}
        assert {"CFO_PAT", "PLEDGE"} <= ids, (c, ids)
        assert any(f.item_id == "AUDITOR" for f in reports[c].findings)
        assert any(f.item_id == "HEDGING" for f in reports[c].findings)


def test_scores_and_subscores_in_range(reports):
    for r in reports.values():
        assert r.quality_score is not None and 0 <= r.quality_score <= 100
        assert 0 <= r.data_coverage <= 1
        assert all(0 <= v <= 100 for v in r.subscores.values())


def test_every_number_in_finding_text_is_in_cited_passages(reports, corpus):
    n_checked = 0
    for r in reports.values():
        for f in r.findings:
            assert f.passage_ids, f
            ps = [corpus.passage(pid) for pid in f.passage_ids]
            assert all(p is not None for p in ps), f.passage_ids
            assert all(p.company == r.company and p.doc_type in ("result", "filing", "transcript") for p in ps)
            assert all(p.date <= corpus.as_of for p in ps)
            blob = " ".join(p.text for p in ps)
            for n in NUM.findall(f.text):
                assert n in blob, (r.company, f.item_id, n, f.text)
                n_checked += 1
    assert n_checked > 50


def test_findings_ignore_news_and_social(cfg):
    c = load_corpus(cfg)
    before = analyse("Company A1", c, cfg)
    c.index_item(
        FeedItem(
            item_id="X1",
            ts=c.as_of,
            source_type="social",
            source="@anon",
            company="Company A1",
            headline="fraud",
            body="Company A1 fraud, auditor resigned, NCLT insolvency, promoter pledge 90.0% invoked",
        )
    )
    after = analyse("Company A1", c, cfg)
    assert before.model_dump() == after.model_dump()


def test_missing_columns_degrade_gracefully(cfg):
    c = load_corpus(cfg)
    c.raw.results = c.raw.results.drop(columns=["cfo", "promoter_pledge_pct", "receivables", "inventory", "net_worth"])
    r = analyse("Company A17", c, cfg)
    assert r.quality_score is not None
    assert r.data_coverage < 1.0
    assert not any(f.item_id == "CFO_PAT" for f in r.findings)


def test_unknown_company_returns_empty_report(corpus, cfg):
    r = analyse("Company Z999", corpus, cfg)
    assert r.quality_score is None and r.findings == []
