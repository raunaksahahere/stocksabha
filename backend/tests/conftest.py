import pytest

from app.api.security import LIMITER


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    """Rate-limit windows are per process; tests must not inherit each other's request counts."""
    LIMITER.reset()
    yield


@pytest.fixture(autouse=True)
def _no_hosted_llm(monkeypatch):
    """A developer's GROQ_API_KEY must never make the test suite call the real Groq API."""
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("WARM_START", "0")  # tests build the desk on demand, not in a startup thread
