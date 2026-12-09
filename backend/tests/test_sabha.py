"""The StockSabha council: roster, rules of evidence, compliance gate, votes, API stream."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.api import routes
from app.core.config import load_config
from app.core.schemas import Citation, Claim, Speech
from app.main import app
from app.pipeline import Desk
from app.sabha.members import BY_ID, ROSTER, lens
from app.sabha.session import ADVICE, SPEAKING_ORDER, Sabha, make_voice


@pytest.fixture(scope="module")
def desk():
    d = Desk(load_config())
    d.run_all(use_llm=False, with_backtest=False)
    return d


@pytest.fixture(scope="module")
def client(desk):
    routes._desk = desk
    return TestClient(app)


def _claim(cid, text="Revenue rose 10%.", status="supported"):
    cit = (
        [Citation(doc_id="D-x", passage_id="D-x#p-0000", quote=text, char_start=0, char_end=len(text))]
        if status == "supported"
        else []
    )
    return Claim(claim_id=cid, text=text, kind="inference", status=status, citations=cit)


def test_roster_mirrors_real_committee_roles():
    titles = {m.title for m in ROSTER}
    assert {"Chief Risk Officer", "Portfolio Manager", "Chartered Accountant (Forensic)"} <= titles
    assert not BY_ID["chair"].votes and not BY_ID["compliance"].votes
    assert len({m.seat for m in ROSTER}) == len(ROSTER)


def test_lens_routes_claims_to_the_right_seat():
    assert lens("ca", _claim("fund:neg:CFO_PAT")) and not lens("analyst", _claim("fund:neg:CFO_PAT"))
    assert lens("analyst", _claim("fund:pos:GROWTH")) and not lens("ca", _claim("fund:pos:GROWTH"))
    assert lens("technical", _claim("tech:neg:p-1")) and lens("cro", _claim("tech:risk:p-1"))
    assert lens("news", _claim("risk:caveat:quarantine", status="unverified"))
    assert lens("cro", _claim("risk:caveat:gap", status="unverified"))
    assert lens("macro", _claim("macro:neg:p-2"))


def test_every_company_gets_a_full_session(desk):
    assert set(desk.state.sessions) == set(desk.state.records)
    s = desk.state.sessions["Company A17"]
    stages = [sp.stage for sp in s.speeches]
    assert stages[0] == "opening" and stages[-1] == "resolution" and "compliance" in stages
    assert {v.member_id for v in s.votes} == set(SPEAKING_ORDER)
    assert s.probability == desk.state.records["Company A17"].probability


def test_statements_cite_only_their_own_verified_evidence(desk):
    for s in desk.state.sessions.values():
        allowed = {c.passage_id for r in [desk.state.records[s.company]] for c in r.citations}
        for sp in s.speeches:
            if sp.stage in ("statement", "rebuttal") and sp.member_id not in ("pm", "macro"):
                for ct in sp.citations:
                    assert ct.passage_id in allowed or desk.corpus.passage(ct.passage_id) is not None


def test_quarantined_items_never_reach_the_council(desk):
    # Company A17 has a fake fraud rumour in the feed; the News seat reports it was held back, never its text
    s = desk.state.sessions["Company A17"]
    news = next(sp for sp in s.speeches if sp.member_id == "news")
    assert "held back" in news.text
    assert not any("arrest" in sp.text.lower() or "sell everything" in sp.text.lower() for sp in s.speeches)


def test_red_flag_company_draws_an_adverse_ca_vote(desk):
    v = next(v for v in desk.state.sessions["Company A17"].votes if v.member_id == "ca")
    assert v.stance == "lean_underperform"


def test_resolution_drives_judge_tilt_but_probability_stays_banded(desk):
    for c, r in desk.state.records.items():
        assert 0.38 <= r.probability <= 0.62
        assert desk.state.sessions[c].resolution_stance in ("lean_outperform", "neutral", "lean_underperform")


def test_tally_rules():
    from app.core.schemas import Vote

    mk = lambda st, w=1.0, cv="low": Vote(member_id="x", stance=st, weight=w, conviction=cv)  # noqa: E731
    _, st, mag, _ = Sabha.tally([mk("lean_outperform")] * 4 + [mk("neutral")])
    assert st == "lean_outperform" and mag == "medium"
    _, st, _, _ = Sabha.tally([mk("lean_outperform"), mk("lean_underperform", 1.25), mk("neutral")])
    assert st == "neutral"
    _, st, _, _ = Sabha.tally([mk("abstain")] * 7)
    assert st == "neutral"


def test_compliance_redacts_advice_language():
    sab = Sabha("X", "2025-01-01", [_claim("fund:pos:GROWTH")], None, 0.5)
    sp, notes = sab._comply(
        Speech(
            member_id="analyst", stage="statement", text="Strong quarter, buy before results. Target price soon.", citations=[]
        )
    )
    assert "[redacted]" in sp.text and not ADVICE.search(sp.text.replace("[redacted]", ""))
    assert notes


class _FakeLLM:
    def __init__(self, text):
        self.text = text

    def chat_json(self, system, user, schema, purpose, model=None):
        assert "Never say buy" in system and "<<DATA-" in user  # persona prompt + spotlighted evidence
        return schema(statement=self.text, claim_ids=["C1"])


def test_live_voice_gates_numbers_and_advice():
    claims = [_claim("fund:pos:GROWTH", "Revenue grew from Rs 100.0 Cr to Rs 120.0 Cr year on year.")]
    sp = Speech(member_id="analyst", stage="statement", text="templated", claim_ids=["fund:pos:GROWTH"])
    ok = make_voice(_FakeLLM("Sales climbed from Rs 100.0 Cr to Rs 120.0 Cr, a healthy year."), "X")(sp, claims, None)
    assert ok.by_llm and ok.claim_ids == ["fund:pos:GROWTH"]
    invented = make_voice(_FakeLLM("Sales climbed 35% and will reach Rs 900 Cr."), "X")(sp, claims, None)
    assert not invented.by_llm and invented.text == "templated"
    advice = make_voice(_FakeLLM("Revenue went from Rs 100.0 Cr to Rs 120.0 Cr, so buy it."), "X")(sp, claims, None)
    assert not advice.by_llm


def test_api_members_session_and_stream(client):
    ms = client.get("/sabha/members").json()
    assert len(ms) == len(ROSTER) and ms[0]["member_id"] == "chair"
    s = client.get("/sabha/Company A17").json()
    assert s["company"] == "Company A17" and s["votes"]
    assert client.get("/sabha/NOPE").status_code == 404
    r = client.get("/sabha/Company A17/stream", params={"live": "false"})
    assert r.headers["content-type"].startswith("application/x-ndjson")
    events = [json.loads(x) for x in r.text.splitlines() if x.strip()]
    kinds = [e["event"] for e in events]
    assert kinds[0] == "session_start" and kinds[-1] == "resolution"
    assert kinds.count("vote") == len(SPEAKING_ORDER) and "speech" in kinds
    assert events[-1]["forecast"]["company"] == "Company A17"


def test_live_stream_without_llm_falls_back_to_templates(client):
    r = client.get("/sabha/Company A3/stream", params={"live": "true"})
    events = [json.loads(x) for x in r.text.splitlines() if x.strip()]
    assert events[-1]["event"] == "resolution"
    assert all(not e["speech"]["by_llm"] for e in events if e["event"] == "speech")


def test_meta_reports_dataset_and_companies_have_sectors(client):
    m = client.get("/meta").json()
    assert m["dataset"] == "fixture" and m["n_members"] == len(ROSTER)
    cos = client.get("/companies").json()
    assert cos and all("sector" in c for c in cos)


# ── LLM wording gate ──
def _verified_claim(cid: str, text: str):
    from app.core.schemas import Claim

    return Claim(claim_id=cid, text=text, status="supported")


def test_gate_accepts_figures_from_any_verified_claim_and_the_previous_speech():
    from app.core.schemas import Speech
    from app.sabha.session import _gate

    usable = [
        _verified_claim("a", "Cash flow from operations (Rs 9,739.5 Cr) was above PAT (Rs 7,847.3 Cr)."),
        _verified_claim("b", "Revenue grew from Rs 45,024.1 Cr to Rs 49,417.7 Cr year on year."),
    ]
    sp = Speech(member_id="ca", stage="statement", text="Cash flow from operations (Rs 9,739.5 Cr) was above PAT.")
    prev = Speech(member_id="analyst", stage="statement", text="The stock is 5.8 percentage points ahead of the index.")
    said = "Cash of Rs 9,739.5 crore beat profit of Rs 7,847.3 Cr, and revenue reached Rs 49,417.7 Cr; it is 5.8 points ahead."
    relied = _gate(said, usable, sp, prev)
    assert relied is not None and {c.claim_id for c in relied} == {"a", "b"}
    assert _gate("Cash was Rs 9,739 Cr.", usable, sp, prev) is None  # a figure no source gave
    assert _gate("Revenue was Rs 49,417.70 Cr.", usable, sp, prev) is not None  # same figure, trailing zero
    assert _gate("You should buy it; revenue was Rs 49,417.7 Cr.", usable, sp, prev) is None  # advice wording
