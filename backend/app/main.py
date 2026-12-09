"""FastAPI entrypoint (Render: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`)."""
from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.api.routes import router
from app.api.security import SecurityMiddleware

app = FastAPI(
    title="StockSabha: the AI research assembly",
    description="Multi-agent research desk for Indian retail investors. Educational research, not investment advice. "
                "Paper trading only.",
    version="1.0.0",
)
# NDJSON council streams must flush line by line, so they are never gzipped.
app.add_middleware(GZipMiddleware, minimum_size=1024,
                   exclude_content_types=("text/event-stream", "application/x-ndjson"))
app.add_middleware(SecurityMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://localhost:4173").split(",") if o.strip()],
    # Vercel production and preview URLs of this project only (override with CORS_ORIGIN_REGEX).
    allow_origin_regex=os.getenv("CORS_ORIGIN_REGEX", r"https://stocksabha[a-z0-9-]*\.vercel\.app"),
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-Admin-Key"],
    max_age=600,
)
app.include_router(router)
