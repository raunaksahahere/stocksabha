"""Plain-language explainer (English / Hindi) for a ForecastRecord.

Template-first (data/i18n/{en,hi}.json): natural frequencies, no 'will' / 'guaranteed' /
buy / sell, always ends with the disclaimer. The optional LLM only rewrites (en) or
translates (hi) the TEMPLATE text — never raw feed text — and its output is accepted only if:
  * no banned words, * every number is one already in the template,
  * Hindi output is mostly Devanagari. Otherwise the template is returned.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, Field

from app.core.config import BACKEND_DIR
from app.core.schemas import ForecastRecord

I18N_DIR = BACKEND_DIR / "data" / "i18n"
DISCLAIMER_HI = "शैक्षिक शोध, निवेश सलाह नहीं। केवल पेपर ट्रेडिंग।"

BANNED_EN = re.compile(
    r"\b(will|won't|guarantee[sd]?|guaranteed|assured|certain(ly)?|sure[- ]shot|buy|buying|sell|"
    r"selling|target price|expected return|multibagger)\b",
    re.I,
)
BANNED_HI = re.compile(r"गारंटी|पक्का|पक्की|ज़रूर बढ़ेगा|जरूर बढ़ेगा|खरीद|ख़रीद|बेच|निश्चित")
DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_NUM = re.compile(r"\d+(?:[.,]\d+)*")


@lru_cache(maxsize=4)
def load_templates(lang: str) -> dict:
    """Explanation templates for one language from the i18n folder."""
    return json.loads((I18N_DIR / f"{lang}.json").read_text(encoding="utf-8"))


def template_text(record: ForecastRecord, lang: Literal["en", "hi"] = "en") -> str:
    """Deterministic plain-language explanation of a forecast, filled from its fields."""
    t = load_templates(lang)
    p = round(record.probability * 100)
    weeks = max(1, round(record.horizon_days / 5))
    n = len({c.claim_id for c in record.bull_case + record.bear_case + record.risk_notes if c.status == "supported"})
    parts = [
        t["headline"].format(company=record.company, lean=t["lean"][record.direction], weeks=weeks),
        t["frequency"].format(company=record.company, p=p, q=100 - p),
    ]
    if record.insufficient_evidence:
        parts.append(t["insufficient"])
    else:
        parts.append(t["evidence"].format(n=n))
    if 35 <= p <= 65:
        parts.append(t["coin_flip"])
    if record.excluded_evidence:
        parts.append(t["excluded"].format(k=len(record.excluded_evidence)))
    parts.append(t["disclaimer"])
    return " ".join(parts)


class ExplainOut(BaseModel):
    """Schema for an LLM-written explanation."""

    text: str = Field(max_length=900)


def _numbers(s: str) -> set[str]:
    return {x.replace(",", "") for x in _NUM.findall(s)}


def validate_explanation(text: str, template: str, lang: str) -> bool:
    """Whether an LLM explanation is safe to show: long enough, no advice words, same numbers as the template."""
    if not text or len(text) < 40:
        return False
    if BANNED_EN.search(text) or BANNED_HI.search(text):
        return False
    if not _numbers(text) <= _numbers(template):
        return False
    if lang == "hi":
        letters = [ch for ch in text if ch.isalpha()]
        dev = sum(bool(DEVANAGARI.match(ch)) for ch in letters)
        if not letters or dev / len(letters) < 0.6:
            return False
    return True


def _with_disclaimer(text: str, lang: str) -> str:
    disc = load_templates(lang)["disclaimer"]
    text = text.replace(disc, "").strip()
    return f"{text} {disc}".strip()


def explain(forecast: ForecastRecord, lang: Literal["en", "hi"] = "en", llm=None) -> str:
    """Explanation in English or Hindi: the LLM rewording if it validates, else the template."""
    lang = "hi" if lang == "hi" else "en"
    tpl = template_text(forecast, lang)
    if llm is None:
        return tpl
    disc = load_templates(lang)["disclaimer"]
    body = template_text(forecast, "en").replace(load_templates("en")["disclaimer"], "").strip()
    if lang == "en":
        system = (
            "Rewrite the text for a first-time Indian retail investor in at most 4 short sentences. Keep every "
            "number exactly; add no new numbers or facts. Never say will, guaranteed, buy or sell. JSON only."
        )
    else:
        system = (
            "Translate the text into simple spoken Hindi in Devanagari script (आप form, short sentences). Keep "
            "numbers as Western digits and keep 'Company A..' codes unchanged. Add no new numbers or facts. Never "
            "use गारंटी, पक्का, खरीदें, बेचें. JSON only."
        )
    out = llm.chat_json(system, body, ExplainOut, purpose=f"explain_{lang}")
    if isinstance(out, ExplainOut):
        cand = out.text.replace(disc, "").strip()
        if validate_explanation(cand, body, lang):
            return _with_disclaimer(cand, lang)
    return tpl
