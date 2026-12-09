"""HTTP hardening with no extra dependencies: security headers, a request-size cap and per-client rate limits.

There are no user accounts by design: the desk is a public, read-mostly demo with paper trading only.
What needs protecting is availability (LLM-backed routes are slow and costly) and the browser context.
"""

from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

MAX_BODY_BYTES = 64 * 1024

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "cross-origin",
    "Cache-Control": "no-store",  # research output changes on every re-run; never serve a stale forecast  # the SPA on another origin reads this JSON API
    # The API serves JSON only; the interactive docs page needs its CDN assets.
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
}
DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")

# (method, path prefix) -> (requests, per seconds). Most specific prefix wins.
RATE_LIMITS: dict[tuple[str, str], tuple[int, float]] = {
    ("POST", "/rerun"): (2, 60.0),
    ("GET", "/sabha/"): (20, 60.0),  # live=1 streams call the LLM
    ("POST", "/feed"): (20, 60.0),
    ("POST", "/shock/"): (20, 60.0),
    ("POST", "/admin/"): (5, 60.0),
}


def client_id(request: Request) -> str:
    """Client address. Behind a proxy (Render), trust the first X-Forwarded-For hop only when TRUST_PROXY=1."""
    if os.getenv("TRUST_PROXY", "0") == "1":
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


class RateLimiter:
    """Sliding-window limiter, in memory (one process on the free tier)."""

    def __init__(self, limits: dict[tuple[str, str], tuple[int, float]]):
        self.limits = sorted(limits.items(), key=lambda kv: -len(kv[0][1]))
        self.hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self.lock = threading.Lock()

    def rule(self, method: str, path: str) -> tuple[str, int, float] | None:
        """The (prefix, limit, window) rule that applies to a request, if any."""
        for (m, prefix), (n, per) in self.limits:
            if m == method and path.startswith(prefix):
                return prefix, n, per
        return None

    def reset(self) -> None:
        """Forget every client's request history."""
        with self.lock:
            self.hits.clear()

    def check(self, key: str, method: str, path: str, now: float | None = None) -> float:
        """0.0 if allowed, else seconds until the next request is allowed."""
        r = self.rule(method, path)
        if r is None:
            return 0.0
        prefix, n, per = r
        now = time.monotonic() if now is None else now
        with self.lock:
            q = self.hits[(key, prefix)]
            while q and now - q[0] >= per:
                q.popleft()
            if len(q) >= n:
                return per - (now - q[0])
            q.append(now)
            if len(self.hits) > 10_000:  # bound memory under address churn
                for k in [k for k, v in self.hits.items() if not v][:5_000]:
                    del self.hits[k]
            return 0.0


LIMITER = RateLimiter(RATE_LIMITS)


class SecurityMiddleware(BaseHTTPMiddleware):
    """Body-size cap, JSON-only POSTs, per-client rate limits and security headers on every response."""

    def __init__(self, app, limiter: RateLimiter | None = None):
        super().__init__(app)
        self.limiter = limiter or LIMITER

    async def dispatch(self, request: Request, call_next) -> Response:
        """Reject oversized, non-JSON or rate-limited requests, then add security headers."""
        if request.method != "OPTIONS":
            length = request.headers.get("content-length")
            if length and (not length.isdigit() or int(length) > MAX_BODY_BYTES):
                return self._headers(JSONResponse({"detail": "request body too large"}, status_code=413), request)
            ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
            if request.method == "POST" and length not in (None, "0") and ctype != "application/json":
                return self._headers(JSONResponse({"detail": "request body must be application/json"}, status_code=415), request)
            wait = self.limiter.check(client_id(request), request.method, request.url.path)
            if wait > 0:
                resp = JSONResponse({"detail": "rate limit exceeded, try again shortly"}, status_code=429)
                resp.headers["Retry-After"] = str(max(1, int(wait + 0.999)))
                return self._headers(resp, request)
        return self._headers(await call_next(request), request)

    @staticmethod
    def _headers(resp: Response, request: Request) -> Response:
        for k, v in SECURITY_HEADERS.items():
            if k == "Content-Security-Policy" and request.url.path.startswith(DOCS_PATHS):
                continue
            resp.headers.setdefault(k, v)
        return resp
