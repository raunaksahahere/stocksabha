"""Bearer-key proxy in front of Ollama (Ollama itself has no auth).

Only the OpenAI-compatible read/infer endpoints are forwarded; model management
(/api/pull, /api/delete, /api/create ...) is never exposed through the tunnel.

    export LLM_API_KEY=$(openssl rand -hex 16)
    uvicorn proxy:app --host 127.0.0.1 --port 8080

Env: LLM_API_KEY (required), UPSTREAM (default http://127.0.0.1:11434), MAX_BODY (bytes, default 64k).
Non-streaming only (Cloudflare quick tunnels do not carry SSE reliably; the backend sends stream=false).
"""
from __future__ import annotations

import hmac
import json
import os

import httpx
from fastapi import FastAPI, HTTPException, Request, Response

UPSTREAM = os.getenv("UPSTREAM", "http://127.0.0.1:11434").rstrip("/")
KEY = os.environ.get("LLM_API_KEY", "")
MAX_BODY = int(os.getenv("MAX_BODY", "65536"))
ALLOWED = {("POST", "v1/chat/completions"), ("GET", "v1/models")}

if not KEY:
    raise SystemExit("LLM_API_KEY must be set (e.g. export LLM_API_KEY=$(openssl rand -hex 16))")

app = FastAPI(title="promptwaves llm proxy", docs_url=None, redoc_url=None, openapi_url=None)
client = httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=5.0))


@app.get("/")
async def health() -> dict:
    return {"ok": True}


@app.api_route("/{path:path}", methods=["GET", "POST"])
async def forward(path: str, request: Request) -> Response:
    auth = request.headers.get("authorization", "")
    if not hmac.compare_digest(auth.encode(), f"Bearer {KEY}".encode()):
        raise HTTPException(status_code=401, detail="bad key")
    if (request.method, path.strip("/")) not in ALLOWED:
        raise HTTPException(status_code=404, detail="not allowed")
    body = await request.body()
    if len(body) > MAX_BODY:
        raise HTTPException(status_code=413, detail="body too large")
    if body and path.strip("/") == "v1/chat/completions":
        try:
            payload = json.loads(body)
        except ValueError:
            raise HTTPException(status_code=400, detail="bad json")
        payload["stream"] = False
        payload.pop("tools", None)  # the desk never uses tools; refuse to forward them
        payload.pop("tool_choice", None)
        body = json.dumps(payload).encode()
    try:
        up = await client.request(request.method, f"{UPSTREAM}/{path}", content=body or None,
                                  headers={"content-type": "application/json"})
    except httpx.HTTPError as e:
        raise HTTPException(status_code=502, detail=f"upstream error: {type(e).__name__}")
    return Response(up.content, up.status_code, media_type=up.headers.get("content-type", "application/json"))
