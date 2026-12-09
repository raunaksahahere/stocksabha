"""Read-only runtime configuration.

Loaded once from environment variables before any untrusted text is ingested.
Nothing in feed/document text can modify these values (invariant tested in guard tests).
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class ForecastCfg:
    """Forecast horizon, probability band and signal weights."""

    horizon_days: int = 20
    prob_floor: float = 0.38
    prob_cap: float = 0.62
    lam: float = 0.5  # weight on the calibrated signal
    text_tilt_cap_logit: float = 0.20
    per_item_tilt_cap_logit: float = 0.08


@dataclass(frozen=True)
class PortfolioCfg:
    """Paper-portfolio limits: position and sector caps, cash band, turnover and stress budget."""

    max_weight: float = 0.10
    max_sector: float = 0.30
    min_names: int = 5
    cash_min: float = 0.05
    cash_base: float = 0.10
    cash_max: float = 0.20
    max_turnover: float = 0.25
    max_abs_tilt: float = 0.015
    breaker_levels: tuple = ((-0.08, 0.30), (-0.12, 0.50))
    stress_budget: float = -0.15  # worst linear stress scenario may not lose more than this; else scale into cash
    risk_free: float = 0.065  # annual; parameter, organiser definition unknown


@dataclass(frozen=True)
class GuardCfg:
    # source credibility tiers (prior T). Looked up by source_type, never from item text.
    """Source credibility tiers and the manipulation-score thresholds of the feed guard."""

    tiers: tuple = (
        ("exchange_filing", 1.00),
        ("regulator", 1.00),
        ("company_transcript", 0.85),
        ("newswire", 0.65),
        ("aggregator", 0.40),
        ("social", 0.15),
        ("unknown", 0.15),
    )
    verified_tier: float = 0.85
    corroborating_tier: float = 0.65
    thr_verified: float = 0.25
    thr_unverified: float = 0.35
    thr_suspicious: float = 0.60


@dataclass(frozen=True)
class LLMCfg:
    """Local and hosted (Groq) model settings, read from the environment."""

    base_url: str = field(default_factory=lambda: os.getenv("LLM_BASE_URL", ""))
    api_key: str = field(default_factory=lambda: os.getenv("LLM_API_KEY", ""))
    model: str = field(default_factory=lambda: os.getenv("LLM_MODEL", "qwen3:4b"))
    model_extract: str = field(default_factory=lambda: os.getenv("LLM_MODEL_EXTRACT", "") or os.getenv("LLM_MODEL", "qwen3:4b"))
    model_judge: str = field(default_factory=lambda: os.getenv("LLM_MODEL_JUDGE", "") or os.getenv("LLM_MODEL", "qwen3:4b"))
    # Hosted fallback: used whenever the local model is unset, unreachable or tripped by the circuit breaker.
    groq_api_key: str = field(default_factory=lambda: os.getenv("GROQ_API_KEY", ""))
    groq_model: str = field(default_factory=lambda: os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b"))
    groq_base_url: str = field(default_factory=lambda: os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1"))
    timeout_s: float = 45.0
    max_tokens: int = 300
    max_calls_per_run: int = 12
    concurrency: int = 1


@dataclass(frozen=True)
class Config:
    """Frozen configuration for one desk run."""

    data_dir: Path = field(default_factory=lambda: BACKEND_DIR / os.getenv("DATA_DIR", "data/fixture"))
    cache_dir: Path = field(default_factory=lambda: BACKEND_DIR / "cache")
    as_of: str = field(default_factory=lambda: os.getenv("DESK_AS_OF", ""))  # "" => max date in data
    forecast: ForecastCfg = field(default_factory=ForecastCfg)
    portfolio: PortfolioCfg = field(default_factory=PortfolioCfg)
    guard: GuardCfg = field(default_factory=GuardCfg)
    llm: LLMCfg = field(default_factory=LLMCfg)
    seed: int = 7

    def hash(self) -> str:
        """Short content hash of the configuration, excluding API keys."""
        d = asdict(self)
        d["llm"].pop("api_key", None)
        d["llm"].pop("groq_api_key", None)
        return hashlib.sha256(json.dumps(d, sort_keys=True, default=str).encode()).hexdigest()[:12]


def load_config() -> Config:
    """Configuration from the environment."""
    return Config()
