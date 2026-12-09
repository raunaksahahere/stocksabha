"""Optional LLM client (OpenAI-compatible /chat/completions).

The desk works with NO LLM at all: every caller has a deterministic fallback, and this
client never raises — any failure returns None.

Safety properties:
  * no tools are ever sent; the model can only answer with JSON matching a pydantic schema
  * temperature 0, small max_tokens, json_schema response_format (Ollama maps it to `format`)
  * qwen3 thinking disabled ("think": false + "/no_think"), <think> blocks stripped anyway
  * disk cache keyed by sha256(model+system+user+schema) -> deterministic demo replays
  * two providers, tried in order: the local model (LLM_BASE_URL, e.g. Ollama or a tunnel) and, when
    GROQ_API_KEY is set, Groq's hosted Qwen. Each has its own circuit breaker, so a laptop that is off
    costs one failed call and then every request goes straight to Groq.
  * circuit breaker: 2 consecutive failures => 60 s without that provider; with none left, rule-based mode
  * per-run call cap (cfg.max_calls_per_run); reset with .new_run()
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from dataclasses import dataclass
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
MAX_RATE_WAIT_S = 12.0  # wait out a short 429 (Groq free tier: tokens per minute) instead of failing the call


def _strip_json(text: str) -> str:
    text = _THINK.sub("", text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", text).strip()
    i, j = text.find("{"), text.rfind("}")
    return text[i : j + 1] if i >= 0 and j > i else text


def _retry_after(r: httpx.Response) -> float | None:
    """Seconds a rate-limited provider asks us to wait (Retry-After header), if it says."""
    try:
        return max(0.0, float(r.headers.get("retry-after", "")))
    except ValueError:
        return None


@dataclass
class Provider:
    """One model endpoint with its own circuit-breaker state."""

    name: Literal["local", "groq"]
    base_url: str
    api_key: str
    model: str | None  # None => use the model the caller asked for (local Ollama names)
    fail_streak: int = 0
    breaker_until: float = 0.0


class LLMClient:
    """JSON-only chat client with local and hosted providers, a disk cache and circuit breakers; never raises."""

    def __init__(
        self,
        cfg: Config | LLMCfg | None = None,
        cache_dir: Path | None = None,
        transport: httpx.BaseTransport | None = None,
        now=time.monotonic,
        sleep=time.sleep,
    ):
        if isinstance(cfg, Config):
            self.cfg: LLMCfg = cfg.llm
            cache_dir = cache_dir or cfg.cache_dir
        else:
            self.cfg = cfg or LLMCfg()
        self.local = Provider("local", (self.cfg.base_url or "").rstrip("/"), self.cfg.api_key, None)
        self.groq = Provider("groq", (self.cfg.groq_base_url or "").rstrip("/"), self.cfg.groq_api_key, self.cfg.groq_model)
        self.cache_dir = Path(cache_dir or BACKEND_DIR / "cache")
        self._transport = transport
        self._now = now
        self._sleep = sleep
        self._lock = threading.Lock()
        self.calls_this_run = 0
        self.cache_hits = 0
        self.live_ok = 0
        self.last_error = ""
        self.last_provider = ""

    # ------------------------------------------------------------------ admin
    @property
    def base_url(self) -> str:
        """URL of the local model ('' when unset)."""
        return self.local.base_url

    @property
    def fail_streak(self) -> int:
        """Consecutive failures of the local model."""
        return self.local.fail_streak

    def set_base_url(self, url: str) -> None:
        """Point the local provider at a new URL and reset its breaker."""
        self.local.base_url = (url or "").rstrip("/")
        self.local.fail_streak, self.local.breaker_until = 0, 0.0

    def _configured(self) -> list[Provider]:
        out = [self.local] if self.local.base_url else []
        if self.groq.api_key and self.groq.base_url:
            out.append(self.groq)
        return out

    def _available(self) -> list[Provider]:
        now = self._now()
        return [p for p in self._configured() if now >= p.breaker_until]

    def active_provider(self) -> str:
        """Which provider the next call would use: 'local', 'groq' or '' (rule-based)."""
        av = self._available()
        return av[0].name if av else ""

    def new_run(self) -> None:
        """Reset the per-run call counter."""
        self.calls_this_run = 0

    def breaker_open(self) -> bool:
        """True when providers are configured but every one of them is tripped."""
        return bool(self._configured()) and not self._available()

    def status(self) -> Literal["live", "cached", "rule-based"]:
        """'live' if a provider is reachable, 'cached' if replies are cached, else 'rule-based'."""
        if self._available():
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
    def _fail(self, p: Provider, err: str) -> None:
        self.last_error = f"{p.name}: {err}"[:200]
        p.fail_streak += 1
        if p.fail_streak >= BREAKER_FAILS:
            p.breaker_until = self._now() + BREAKER_SECONDS
            log.warning("LLM circuit breaker open for %s (%ss): %s", p.name, BREAKER_SECONDS, self.last_error)

    def _post(self, p: Provider, model: str, messages: list[dict], schema: dict, name: str) -> Optional[str]:
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0,
            "max_tokens": self.cfg.max_tokens,
            "stream": False,
        }
        if p.name == "local":
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": name, "schema": schema, "strict": True}}
            if "qwen3" in model.lower():
                body["think"] = False  # native Ollama flag
                body["reasoning_effort"] = "none"  # honoured by Ollama's OpenAI-compatible endpoint
        else:
            # Groq: best-effort schema mode (strict mode demands every field be required); thinking off.
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": name, "schema": schema, "strict": False}}
            if "qwen" in model.lower():
                body["reasoning_effort"] = "none"
        headers = {"Content-Type": "application/json"}
        if p.api_key:
            headers["Authorization"] = f"Bearer {p.api_key}"
        timeout = httpx.Timeout(self.cfg.timeout_s, connect=min(5.0, self.cfg.timeout_s))
        try:
            with httpx.Client(timeout=timeout, transport=self._transport) as c:
                r = c.post(f"{p.base_url}/chat/completions", json=body, headers=headers)
                wait = _retry_after(r)
                if r.status_code == 429 and wait is not None and wait <= MAX_RATE_WAIT_S:
                    self._sleep(wait)
                    r = c.post(f"{p.base_url}/chat/completions", json=body, headers=headers)
            if r.status_code != 200:
                self._fail(p, f"HTTP {r.status_code}")
                return None
            return r.json()["choices"][0]["message"]["content"] or ""
        except Exception as e:  # network, timeout, bad JSON envelope
            self._fail(p, f"{type(e).__name__}: {e}")
            return None

    def chat_json(
        self, system: str, user: str, schema: type[BaseModel], purpose: str, model: str | None = None
    ) -> Optional[BaseModel]:
        """Ask for JSON matching `schema`; returns the parsed model or None on any failure."""
        try:
            return self._chat_json(system, user, schema, purpose, model)
        except Exception as e:  # never raise
            self.last_error = f"{type(e).__name__}: {e}"[:200]
            return None

    def _chat_json(self, system, user, schema, purpose, model):
        model = model or self.cfg.model
        js = schema.model_json_schema()
        providers = self._configured()
        # a cached answer from any configured provider replays deterministically, with no network call
        for m in dict.fromkeys([model] + [p.model for p in providers if p.model]):
            cached = self._cache_get(self._key(m, system, user, js))
            if cached is not None:
                try:
                    out = schema.model_validate_json(_strip_json(cached))
                    self.cache_hits += 1
                    return out
                except ValidationError:
                    pass
        available = self._available()
        if not available:
            return None
        with self._lock:
            if self.calls_this_run >= self.cfg.max_calls_per_run:
                return None
            self.calls_this_run += 1
        for p in available:  # local first; on failure fall through to Groq within the same call
            out = self._ask(p, p.model or model, system, user, schema, js, purpose)
            if out is not None:
                return out
        return None

    def _ask(self, p, model, system, user, schema, js, purpose):
        u = ("/no_think\n" + user) if (p.name == "local" and "qwen3" in model.lower()) else user
        messages = [{"role": "system", "content": system}, {"role": "user", "content": u}]
        name = re.sub(r"[^a-zA-Z0-9_-]", "_", schema.__name__)[:60]
        for attempt in range(2):
            content = self._post(p, model, messages, js, name)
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
                # the provider answered; the content was unusable. That is not an outage, so no breaker strike.
                self.last_error = f"{p.name}: schema validation failed twice"
                return None
            p.fail_streak = 0
            self.live_ok += 1
            self.last_provider = p.name
            self._cache_put(self._key(model, system, user, js), raw, purpose, model)
            return out
        return None


_default: LLMClient | None = None


def get_client(cfg: Config | None = None) -> LLMClient:
    """The process-wide LLM client."""
    global _default
    if _default is None:
        _default = LLMClient(cfg or Config())
    return _default
