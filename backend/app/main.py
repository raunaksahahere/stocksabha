"""FastAPI entrypoint (Render: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`)."""

from __future__ import annotations

import os
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.api.routes import desk, router
from app.api.security import SecurityMiddleware


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Build the research desk in the background at startup, so the first visitor after a deploy or restart does
    not wait for it (about a minute on a small CPU). The server answers /health immediately meanwhile.
    WARM_START=0 turns this off (tests)."""
    if os.getenv("WARM_START", "1") == "1":
        threading.Thread(target=desk, name="desk-warmup", daemon=True).start()
    yield


app = FastAPI(
    lifespan=lifespan,
    title="StockSabha: the AI research assembly",
    description="Multi-agent research desk for Indian retail investors. Educational research, not investment advice. "
    "Paper trading only.",
    version="1.0.0",
)
# NDJSON council streams must flush line by line, so they are never gzipped.
app.add_middleware(GZipMiddleware, minimum_size=1024, exclude_content_types=("text/event-stream", "application/x-ndjson"))
app.add_middleware(SecurityMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://localhost:4173").split(",") if o.strip()
    ],
    # Vercel production and preview URLs of this project only (override with CORS_ORIGIN_REGEX).
    allow_origin_regex=os.getenv("CORS_ORIGIN_REGEX", r"https://stocksabha[a-z0-9-]*\.vercel\.app"),
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-Admin-Key"],
    max_age=600,
)
app.include_router(router)
