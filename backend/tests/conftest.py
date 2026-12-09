import pytest

from app.api.security import LIMITER


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    """Rate-limit windows are per process; tests must not inherit each other's request counts."""
    LIMITER.reset()
    yield
