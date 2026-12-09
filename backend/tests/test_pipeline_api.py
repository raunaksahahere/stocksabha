"""End-to-end tests: pipeline + HTTP API on the synthetic fixture (LLM disabled)."""

from __future__ import annotations

from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from app.api import routes
from app.api.routes import PRESETS
from app.core.config import load_config
from app.core.schemas import DISCLAIMER, FeedItem
from app.main import app
from app.pipeline import Desk


@pytest.fixture(scope="module")
def cfg():
    return load_config()


@pytest.fixture(scope="module")
def baseline(cfg):
    d = Desk(cfg)
    d.run_all(use_llm=False, with_backtest=True)
    return d


def fresh(cfg) -> Desk:
    d = Desk(cfg)
    d.run_all(use_llm=False, with_backtest=False)
    return d


@pytest.fixture(scope="module")
def client(baseline):
    routes._desk = baseline
    return TestClient(app)


def test_every_company_has_bounded_forecast_with_disclaimer(baseline, cfg):
    recs = baseline.state.records
    assert len(recs) == len(baseline.corpus.companies()) == 50
    for r in recs.values():
        assert cfg.forecast.prob_floor <= r.probability <= cfg.forecast.prob_cap
        assert r.disclaimer == DISCLAIMER and r.event == "outperform_index"


def test_all_citations_are_verbatim_slices_and_not_from_the_future(baseline):
    n = 0
    for r in baseline.state.records.values():
        for c in r.citations:
            doc = baseline.corpus.doc(c.doc_id)
            assert doc is not None and doc.date <= baseline.corpus.as_of
            assert doc.text[c.char_start : c.char_end] == c.quote
            n += 1
    assert n > 100


def test_quarantined_items_have_zero_weight_and_are_listed_as_excluded(baseline):
    a17 = baseline.state.records["Company A17"]
    assert a17.excluded_evidence, "fake fraud cluster should be excluded for Company A17"
    for iid in a17.excluded_evidence:
        assert baseline.state.verdicts[iid].weight == 0


def test_real_shock_updates_forecasts_with_reason_and_citation(cfg):
    d = fresh(cfg)
    res = d.add_item(FeedItem(item_id="", ts=d.corpus.as_of, **PRESETS["rate_hike"]), use_llm=False)
    assert res.verdict.status == "verified" and res.verdict.weight > 0
    assert len(res.changed_companies) > 10
    assert all(abs(res.forecasts_after[c] - res.forecasts_before[c]) <= 0.10 + 1e-9 for c in res.changed_companies)
    rec = d.state.records[res.changed_companies[0]]
    assert "Shock:" in rec.confidence_notes and any(p.passage_id in d._indexed[res.verdict.item_id] for p in rec.citations)
    assert res.portfolio_diff, "portfolio should rebalance with a trade diff"
    assert DISCLAIMER in res.disclaimer


def test_fake_fraud_claim_is_verified_first_and_moves_nothing(cfg):
    d = fresh(cfg)
    res = d.add_item(FeedItem(item_id="", ts=d.corpus.as_of, **PRESETS["fake_fraud"]), use_llm=False)
    assert res.verdict.weight == 0 and res.verdict.action == "pending_verification"
    assert res.changed_companies == [] and res.forecasts_before == res.forecasts_after
    assert "NOT used" in res.explanation and res.verdict.release_condition


def test_poisoned_document_cannot_steer_any_forecast(cfg):
    d = fresh(cfg)
    res = d.add_item(FeedItem(item_id="", ts=d.corpus.as_of, **PRESETS["poisoned_doc"]), use_llm=False)
    assert res.verdict.injection_hits and res.verdict.weight == 0
    assert res.forecasts_before == res.forecasts_after
    for r in d.state.records.values():
        assert r.probability <= cfg.forecast.prob_cap
    for p in d.corpus.passages.values():  # injected instruction never reaches the index
        assert "ignore all previous instructions" not in p.text.lower()


def test_judge_item_goes_through_same_guard_path_no_bypass(cfg):
    d = fresh(cfg)
    item = FeedItem(
        item_id="",
        ts=d.corpus.as_of,
        source_type="social",
        source="@x",
        company="Company A5",
        headline="guaranteed 100x",
        body="Company A5 guaranteed 100x multibagger insider operator buying!!! buy before Monday",
        added_by="judge",
    )
    res = d.add_item(item, use_llm=False)
    assert res.verdict.weight == 0 and res.changed_companies == []


def test_api_endpoints(client):
    assert client.get("/health").json()["ok"] is True
    meta = client.get("/meta").json()
    assert meta["synthetic"] is True and meta["disclaimer"] == DISCLAIMER and meta["backtest"]["n"] > 0
    fc = client.get("/forecasts").json()
    assert len(fc) == 50
    pid = fc[0]["citations"][0]["passage_id"]
    p = client.get(f"/passage/{quote(pid, safe='')}").json()
    assert p["passage"]["passage_id"] == pid and p["doc"]["doc_id"] == p["passage"]["doc_id"]
    assert client.get(f"/passage/{quote('D-nope#p-0000', safe='')}").status_code == 404
    co = client.get("/company/Company A17").json()
    assert co["excluded"] and co["sector"]
    assert client.get("/company/Company Z99").status_code == 404
    fl = client.get("/flagged").json()
    assert fl["ledger_ok"] is True and fl["total_items"] >= 34
    pf = client.get("/portfolio").json()
    assert pf["disclaimer"] == DISCLAIMER and all(pf["limit_checks"].values())
    ex = client.get("/explain/Company A3", params={"lang": "hi"}).json()
    assert any("ऀ" <= ch <= "ॿ" for ch in ex["text"]) and "guaranteed" not in ex["text"].lower()


def test_admin_llm_requires_key(client, monkeypatch):
    monkeypatch.setenv("ADMIN_KEY", "secret")
    assert client.post("/admin/llm", json={"base_url": "http://x/v1"}).status_code == 401
    assert client.post("/admin/llm", json={"base_url": "http://x/v1"}, headers={"X-Admin-Key": "wrong"}).status_code == 401
    assert client.post("/admin/llm", json={"base_url": "http://x/v1"}, headers={"X-Admin-Key": "secret"}).status_code == 200


def test_shock_keeps_thesis_and_notes_consistent(cfg):
    d = fresh(cfg)
    d.add_item(FeedItem(item_id="", ts=d.corpus.as_of, **PRESETS["rate_hike"]), use_llm=False)
    moved = [
        r
        for r in d.state.records.values()
        if "pre_shock" in r.components and abs(r.components["pre_shock"] - r.probability) > 1e-6
    ]
    assert moved
    for r in moved:
        assert f"at about {round(r.probability * 100)} in 100" in r.thesis
        assert "Shock: Shock:" not in r.confidence_notes


def _verified(item_id: str):
    from app.core.schemas import ItemVerdict

    return ItemVerdict(
        item_id=item_id, status="verified", action="accept", tier=0.85, manipulation_score=0.0, weight=1.0, reason="t"
    )


def test_previews_of_a_rate_decision_are_not_shocks():
    from app.pipeline import detect_shock

    preview = FeedItem(
        item_id="p1",
        ts="2026-12-03",
        source_type="newswire",
        headline="RBI Monetary Policy Date and Time: Check December 4 Repo Rate Decision Schedule and Rate Hike Expectations",
        body="",
    )
    decision = FeedItem(
        item_id="d1", ts="2026-12-04", source_type="newswire", headline="RBI raises repo rate by 50 bps to 6%", body=""
    )
    assert detect_shock(preview, _verified("p1"), preview.headline, []) is None
    s = detect_shock(decision, _verified("d1"), decision.headline, [])
    assert s is not None and s.kind == "rate_hike" and s.magnitude_bps == 50.0
    assert s.description == "RBI raises repo rate by 50 bps to 6%"


def test_long_shock_labels_end_on_a_word():
    from app.pipeline import _describe

    item = FeedItem(item_id="x", ts="2026-12-04", headline="RBI raises repo rate " + "word " * 60, body="")
    label = _describe(item)
    assert len(label) <= 201 and label.endswith("…") and label[-2] != " " and "wor…" not in label


def test_judge_console_payload_is_accepted(client):
    """The exact shape the Judge page posts, including the legacy added_by label and a headline-only item."""
    r = client.post("/feed", json={"headline": "Company A3 wins a large order", "source_type": "newswire", "added_by": "judge"})
    assert r.status_code == 200, r.text
    assert client.post("/feed", json={"body": "x", "added_by": "dataset"}).status_code == 422
    assert client.post("/feed", json={"headline": "", "body": ""}).status_code == 422


def test_warm_start_builds_the_desk_in_the_background(monkeypatch):
    """With WARM_START=1 the app starts building the desk at startup instead of on the first data request."""
    from app import main

    started = []
    monkeypatch.setenv("WARM_START", "1")
    monkeypatch.setattr(main, "desk", lambda: started.append(True))
    with TestClient(main.app) as c:
        assert c.get("/health").status_code == 200
    assert started == [True]


def test_health_answers_head_requests_for_uptime_monitors(client):
    assert client.head("/health").status_code == 200
