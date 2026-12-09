"""Derived, citable price-summary documents (one per company, dated as_of).

Numbers are formatted exactly as downstream claims will cite them (features.fmt_pct), so the
citation verifier can match them verbatim. Source is "derived:prices.csv"; passages are
flagged derived=True when registered.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd

from app.core.config import Config
from app.core.schemas import Document, Passage
from app.forecast.features import fmt_pct, fmt_pp, get_panels
from app.ingest.corpus import doc_id_for


def _val(df: pd.DataFrame, t, c):
    v = df.at[t, c] if (t in df.index and c in df.columns) else np.nan
    return None if pd.isna(v) else float(v)


def _window_ret(s: pd.Series, n: int) -> float | None:
    return float(s.iloc[-1] / s.iloc[-1 - n] - 1) if len(s) > n else None


def _phrases(pairs: list[tuple[float | None, Callable[[float], str]]]) -> list[str]:
    """Render each (value, formatter) pair whose value is present."""
    return [fmt(v) for v, fmt in pairs if v is not None]


def _text(company: str, as_of: str, P, t) -> str | None:
    """A code-written price summary whose numbers forecasts and seats can cite verbatim."""
    s = P.px[company].dropna()
    if len(s) < 2:
        return None
    r5, r20, r60 = _window_ret(s, 5), _window_ret(s, 20), _window_ret(s, 60)
    idx_gap = r20 - float(P.idx.iloc[-1] / P.idx.iloc[-21] - 1) if r20 is not None and len(P.idx) > 20 else None
    parts = _phrases(
        [
            (r20, lambda v: f"20-day return {fmt_pct(v)}"),
            (r60, lambda v: f"60-day return {fmt_pct(v)}"),
            (_val(P.raw["vol60"], t, company), lambda v: f"60-day volatility {fmt_pct(v)} annualised"),
            (
                _val(P.raw["d52"], t, company),
                lambda v: f"{fmt_pct(-v)} below its 52-week high" if round(v * 100, 1) < 0 else "at its 52-week high",
            ),
            (idx_gap, lambda v: f"20-day return versus equal-weight index {fmt_pp(v)} percentage points"),
        ]
    )
    if not parts:
        return None
    text = f"{company} price summary as of {as_of}: " + ", ".join(parts) + "."
    extra = _phrases(
        [
            (r5, lambda v: f"5-day return {fmt_pct(v)}"),
            (_val(P.raw["mom3"], t, company), lambda v: f"3-month return excluding the last week {fmt_pct(v)}"),
            (_val(P.raw["beta"], t, company), lambda v: f"120-day beta to the equal-weight index {v:.2f}"),
        ]
    )
    if extra:
        text += " " + "Also: " + ", ".join(extra) + "."
    return text + " Derived by code from the price file; past returns do not predict future returns."


def build_price_documents(corpus, cfg: Config | None = None) -> list[Document]:
    """One code-written price-summary document per company."""
    cfg = cfg or Config()
    P = get_panels(corpus, cfg)
    if len(P.px) == 0:
        return []
    t = P.px.index[-1]
    docs = []
    for c in P.px.columns:
        text = _text(c, corpus.as_of, P, t)
        if not text:
            continue
        docs.append(
            Document(
                doc_id=doc_id_for(text, c, corpus.as_of, "price_summary"),
                doc_type="price_summary",
                company=c,
                date=corpus.as_of,
                title=f"{c} price summary",
                source="derived:prices.csv",
                source_path="derived/prices.csv",
                text=text,
            )
        )
    return docs


def register(corpus, cfg: Config | None = None) -> list[Passage]:
    """Add the price-summary documents to the corpus as derived, citable passages."""
    out: list[Passage] = []
    for d in build_price_documents(corpus, cfg):
        out.extend(corpus.add_document(d, derived=True))
    return out
