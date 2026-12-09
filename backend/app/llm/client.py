"""Optional LLM client (OpenAI-compatible /chat/completions).

The desk works with NO LLM at all: every caller has a deterministic fallback, and this
client never raises — any failure returns None.

Safety properties:
  * no tools are ever sent; the model can only answer with JSON matching a pydantic schema
  * temperature 0, small max_tokens, json_schema response_format (Ollama maps it to `format`)
  * qwen3 thinking disabled ("think": false + "/no_think"), <think> blocks stripped anyway
  * disk cache keyed by sha256(model+system+user+schema) -> deterministic demo replays
  * circuit breaker: 2 consecutive failures => 60 s of rule-based mode
  * per-run call cap (cfg.max_calls_per_run); reset with .new_run()
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any, Literal, Optional

import httpx
from pydantic import BaseModel, ValidationError

from app.core.config import BACKEND_DIR, Config, LLMCfg

logger = logging.getLogger(__name__)

log = logging.getLogger(__name__)

_THINK = re.compile(r"<think>.*?</think>|^.*?</think>", re.S | re.I)
BREAKER_FAILS = 2
BREAKER_SECONDS = 60.0


def _strip_json(text: str) -> str:
    text = _THINK.sub("", text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", text).strip()
    i, j = text.find("{"), text.rfind("}")
    return text[i : j + 1] if i >= 0 and j > i else text


class LLMClient:
    def __init__(
        self,
        cfg: Config | LLMCfg | None = None,
        cache_dir: Path | None = None,
        transport: httpx.BaseTransport | None = None,
        now=time.monotonic,
    ):
        if isinstance(cfg, Config):
            self.cfg: LLMCfg = cfg.llm
            cache_dir = cache_dir or cfg.cache_dir
        else:
            self.cfg = cfg or LLMCfg()
        self.base_url = (self.cfg.base_url or "").rstrip("/")
        self.cache_dir = Path(cache_dir or BACKEND_DIR / "cache")
        self._transport = transport
        self._now = now
        self._lock = threading.Lock()
        self.fail_streak = 0
        self.breaker_until = 0.0
        self.calls_this_run = 0
        self.cache_hits = 0
        self.live_ok = 0
        self.last_error = ""

    # ------------------------------------------------------------------ admin
    def set_base_url(self, url: str) -> None:
        self.base_url = (url or "").rstrip("/")
        self.fail_streak, self.breaker_until = 0, 0.0

    def new_run(self) -> None:
        self.calls_this_run = 0

    def breaker_open(self) -> bool:
        return self._now() < self.breaker_until

    def status(self) -> Literal["live", "cached", "rule-based"]:
        if self.base_url and not self.breaker_open():
            return "live"
        if self.cache_hits or (self.cache_dir.exists() and any(self.cache_dir.glob("*.json"))):
            return "cached"
        return "rule-based"

    # ------------------------------------------------------------------ cache
    def _key(self, model: str, system: str, user: str, schema: dict) -> str:
        blob = json.dumps({"m": model, "s": system, "u": user, "schema": schema, "t": 0}, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()

    def _cache_get(self, key: str) -> Optional[str]:
        p = self.cache_dir / f"{key}.json"
        try:
            return json.loads(p.read_text())["content"] if p.exists() else None
        except Exception:
            return None

    def _cache_put(self, key: str, content: str, purpose: str, model: str) -> None:
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            (self.cache_dir / f"{key}.json").write_text(json.dumps({"purpose": purpose, "model": model, "content": content}))
        except OSError:  # read-only disk (e.g. Render) is fine: the cache is an optimisation
            logger.debug("LLM cache write skipped", exc_info=True)

    # ------------------------------------------------------------------ call
    def _fail(self, err: str) -> None:
        self.last_error = err[:200]
        self.fail_streak += 1
        if self.fail_streak >= BREAKER_FAILS:
            self.breaker_until = self._now() + BREAKER_SECONDS
            log.warning("LLM circuit breaker open for %ss: %s", BREAKER_SECONDS, self.last_error)

    def _post(self, model: str, messages: list[dict], schema: dict, name: str) -> Optional[str]:
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0,
            "max_tokens": self.cfg.max_tokens,
            "stream": False,
            "response_format": {"type": "json_schema", "json_schema": {"name": name, "schema": schema, "strict": True}},
        }
        if "qwen3" in model.lower():
            body["think"] = False  # native Ollama flag
            body["reasoning_effort"] = "none"  # honoured by Ollama's OpenAI-compatible endpoint
        headers = {"Content-Type": "application/json"}
        if self.cfg.api_key:
            headers["Authorization"] = f"Bearer {self.cfg.api_key}"
        timeout = httpx.Timeout(self.cfg.timeout_s, connect=min(5.0, self.cfg.timeout_s))
        try:
            with httpx.Client(timeout=timeout, transport=self._transport) as c:
                r = c.post(f"{self.base_url}/chat/completions", json=body, headers=headers)
            if r.status_code != 200:
                self._fail(f"HTTP {r.status_code}")
                return None
            return r.json()["choices"][0]["message"]["content"] or ""
        except Exception as e:  # network, timeout, bad JSON envelope
            self._fail(f"{type(e).__name__}: {e}")
            return None

    def chat_json(
        self, system: str, user: str, schema: type[BaseModel], purpose: str, model: str | None = None
    ) -> Optional[BaseModel]:
        try:
            return self._chat_json(system, user, schema, purpose, model)
        except Exception as e:  # never raise
            self.last_error = f"{type(e).__name__}: {e}"[:200]
            return None

    def _chat_json(self, system, user, schema, purpose, model):
        model = model or self.cfg.model
        js = schema.model_json_schema()
        key = self._key(model, system, user, js)
        cached = self._cache_get(key)
        if cached is not None:
            try:
                out = schema.model_validate_json(_strip_json(cached))
                self.cache_hits += 1
                return out
            except ValidationError:
                pass
        if not self.base_url or self.breaker_open():
            return None
        with self._lock:
            if self.calls_this_run >= self.cfg.max_calls_per_run:
                return None
            self.calls_this_run += 1
        u = ("/no_think\n" + user) if "qwen3" in model.lower() else user
        messages = [{"role": "system", "content": system}, {"role": "user", "content": u}]
        name = re.sub(r"[^a-zA-Z0-9_-]", "_", schema.__name__)[:60]
        for attempt in range(2):
            content = self._post(model, messages, js, name)
            if content is None:
                return None
            raw = _strip_json(content)
            try:
                out = schema.model_validate_json(raw)
            except ValidationError as e:
                if attempt == 0:
                    messages = messages + [
                        {"role": "assistant", "content": raw[:1500]},
                        {
                            "role": "user",
                            "content": "Your JSON did not validate: "
                            + str(e)[:600]
                            + "\nReturn ONLY corrected JSON matching the schema.",
                        },
                    ]
                    continue
                self._fail("schema validation failed twice")
                return None
            self.fail_streak = 0
            self.live_ok += 1
            self._cache_put(key, raw, purpose, model)
            return out
        return None


_default: LLMClient | None = None


def get_client(cfg: Config | None = None) -> LLMClient:
    global _default
    if _default is None:
        _default = LLMClient(cfg or Config())
    return _default
