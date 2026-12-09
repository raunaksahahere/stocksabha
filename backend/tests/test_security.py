"""HTTP hardening: headers, input bounds, rate limits, admin key, CORS."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api import routes
from app.api.security import MAX_BODY_BYTES, RateLimiter
from app.main import app
from app.pipeline import Desk


@pytest.fixture(scope="module")
def client():
    d = Desk()
    d.run_all(use_llm=False, with_backtest=False)
    routes._desk = d
    return TestClient(app)


def test_security_headers_on_every_response(client):
    r = client.get("/meta")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert client.get("/nope").headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store"


def test_post_bodies_must_be_json(client):
    r = client.post("/feed", content=b"body=hello", headers={"content-type": "application/x-www-form-urlencoded"})
    assert r.status_code == 415
    assert client.post("/feed", content=b'{"body": "x"}', headers={"content-type": "text/plain"}).status_code == 415
    assert client.post("/shock/preset/fake_fraud").status_code == 200  # bodiless POSTs are fine


@pytest.mark.parametrize(
    "bad",
    [
        {"body": ""},
        {"body": "x" * 4001},
        {"body": "ok", "followers": -1},
        {"body": "ok", "url": "javascript:alert(1)"},
        {"body": "ok", "ts": "tomorrow"},
        {"body": "ok", "is_admin": True},
        {"body": "ok", "company": "Company ZZ99"},
    ],
)
def test_feed_rejects_malformed_items(client, bad):
    assert client.post("/feed", json=bad).status_code == 422


def test_oversized_body_rejected_before_parsing(client):
    r = client.post("/feed", content=b"{" + b" " * (MAX_BODY_BYTES + 1) + b"}", headers={"content-type": "application/json"})
    assert r.status_code == 413


def test_admin_requires_key(client, monkeypatch):
    monkeypatch.setenv("ADMIN_KEY", "s3cret")
    assert client.post("/admin/llm", json={"base_url": "http://x"}).status_code == 401
    assert client.post("/admin/llm", json={"base_url": "http://x"}, headers={"X-Admin-Key": "wrong"}).status_code == 401
    monkeypatch.delenv("ADMIN_KEY")
    assert client.post("/admin/llm", json={"base_url": "http://x"}, headers={"X-Admin-Key": ""}).status_code == 401


def test_cors_allows_only_known_origins(client):
    ok = client.options("/meta", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"})
    bad = client.options("/meta", headers={"Origin": "https://evil.vercel.app", "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert "access-control-allow-origin" not in bad.headers


def test_rate_limiter_window():
    rl = RateLimiter({("POST", "/rerun"): (2, 60.0)})
    assert rl.check("a", "POST", "/rerun", now=0) == 0
    assert rl.check("a", "POST", "/rerun", now=1) == 0
    assert rl.check("a", "POST", "/rerun", now=2) > 0  # third in the window is refused
    assert rl.check("b", "POST", "/rerun", now=2) == 0  # per client
    assert rl.check("a", "GET", "/meta", now=2) == 0  # unlimited route
    assert rl.check("a", "POST", "/rerun", now=61) == 0  # window slid
