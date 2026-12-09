"""Derived, citable price-summary documents (one per company, dated as_of).

Numbers are formatted exactly as downstream claims will cite them (features.fmt_pct), so the
citation verifier can match them verbatim. Source is "derived:prices.csv"; passages are
flagged derived=True when registered.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from app.core.config import Config
from app.core.schemas import Document, Passage
from app.forecast.features import fmt_pct, fmt_pp, get_panels
from app.ingest.corpus import doc_id_for


def _val(df: pd.DataFrame, t, c):
    v = df.at[t, c] if (t in df.index and c in df.columns) else np.nan
    return None if pd.isna(v) else float(v)


def _text(company: str, as_of: str, P, t) -> str | None:
    px = P.px
    s = px[company].dropna()
    if len(s) < 2:
        return None
    parts = []

    def window_ret(n):
        if len(s) <= n:
            return None
        return float(s.iloc[-1] / s.iloc[-1 - n] - 1)

    r5, r20, r60 = window_ret(5), window_ret(20), window_ret(60)
    if r20 is not None:
        parts.append(f"20-day return {fmt_pct(r20)}")
    if r60 is not None:
        parts.append(f"60-day return {fmt_pct(r60)}")
    vol = _val(P.raw["vol60"], t, company)
    if vol is not None:
        parts.append(f"60-day volatility {fmt_pct(vol)} annualised")
    d52 = _val(P.raw["d52"], t, company)
    if d52 is not None:
        parts.append(f"{fmt_pct(-d52)} below its 52-week high" if round(d52 * 100, 1) < 0 else "at its 52-week high")
    if r20 is not None and len(P.idx) > 20:
        idx20 = float(P.idx.iloc[-1] / P.idx.iloc[-21] - 1)
        parts.append(f"20-day return versus equal-weight index {fmt_pp(r20 - idx20)} percentage points")
    if not parts:
        return None
    text = f"{company} price summary as of {as_of}: " + ", ".join(parts) + "."
    extra = []
    if r5 is not None:
        extra.append(f"5-day return {fmt_pct(r5)}")
    m3 = _val(P.raw["mom3"], t, company)
    if m3 is not None:
        extra.append(f"3-month return excluding the last week {fmt_pct(m3)}")
    beta = _val(P.raw["beta"], t, company)
    if beta is not None:
        extra.append(f"120-day beta to the equal-weight index {beta:.2f}")
    if extra:
        text += " " + "Also: " + ", ".join(extra) + "."
    text += " Derived by code from the price file; past returns do not predict future returns."
    return text


def build_price_documents(corpus, cfg: Config | None = None) -> list[Document]:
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
    out: list[Passage] = []
    for d in build_price_documents(corpus, cfg):
        out.extend(corpus.add_document(d, derived=True))
    return out
