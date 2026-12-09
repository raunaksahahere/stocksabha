"""Corpus: documents, stable passage IDs, as-of-aware BM25 retrieval.

Contract used by every other module:
    corpus = load_corpus(cfg)
    corpus.as_of                      -> "YYYY-MM-DD" (T; nothing after it is ever retrievable)
    corpus.retrieve(query, company, k=8, doc_types=None) -> list[Passage]
    corpus.passage(pid) / corpus.doc(doc_id)
    corpus.index_item(feed_item)      -> (Document, [Passage])  # only for items the guard accepted
    corpus.feed                       -> list[FeedItem]  (raw, UNTRUSTED, NOT indexed)
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
from rank_bm25 import BM25Okapi

from app.core.config import Config
from app.core.schemas import Document, FeedItem, Passage
from app.ingest.adapters.base import FixtureAdapter, RawDataset

_TOKEN = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?")
_SENT = re.compile(r"(?<=[.!?])\s+")
MAX_CHARS = 600


def tokenize(text: str) -> list[str]:
    """Lowercase word and number tokens for BM25 retrieval."""
    return _TOKEN.findall(text.lower().replace(",", ""))


def doc_id_for(text: str, company: str | None, date: str, doc_type: str) -> str:
    """Stable document id from its type, company, date and text."""
    return "D-" + hashlib.sha1(f"{doc_type}|{company}|{date}|{text}".encode(), usedforsecurity=False).hexdigest()[:10]


def chunk(doc: Document) -> list[Passage]:
    """Sentence windows <= MAX_CHARS; offsets index into doc.text (verbatim, never re-normalised)."""
    text = doc.text
    spans, pos = [], 0
    for m in _SENT.finditer(text):
        spans.append((pos, m.start()))
        pos = m.end()
    spans.append((pos, len(text)))
    windows: list[tuple[int, int]] = []
    cur_s: int | None = None
    cur_e = 0
    for s, e in spans:
        if e <= s:
            continue
        if cur_s is None:
            cur_s, cur_e = s, e
        elif e - cur_s <= MAX_CHARS:
            cur_e = e
        else:
            windows.append((cur_s, cur_e))
            cur_s, cur_e = s, e
    if cur_s is not None:
        windows.append((cur_s, cur_e))  # last window
    return [
        Passage(
            passage_id=f"{doc.doc_id}#p-{i:04d}",
            doc_id=doc.doc_id,
            company=doc.company,
            doc_type=doc.doc_type,
            date=doc.date,
            title=doc.title,
            char_start=s,
            char_end=e,
            text=text[s:e],
        )
        for i, (s, e) in enumerate(windows)
    ]


def _render_result(r: pd.Series) -> str:
    def f(k, label):
        return f"{label}: Rs {r[k]:,.1f} Cr" if k in r and pd.notna(r[k]) else ""

    parts = [
        f("revenue", "Revenue"),
        f("ebitda", "EBITDA"),
        f("pat", "PAT"),
        f("cfo", "Cash flow from operations"),
        f("receivables", "Receivables"),
        f("total_debt", "Total debt"),
        f("other_income", "Other income"),
    ]
    if "promoter_pledge_pct" in r and pd.notna(r["promoter_pledge_pct"]):
        parts.append(f"Promoter pledge: {r['promoter_pledge_pct']:.1f}%")
    return (
        f"{r['company']} | {r['quarter']} results (period ending {r['period_end']}) | " + " | ".join(p for p in parts if p) + "."
    )


@dataclass
class Corpus:
    """Indexed documents and passages with BM25 retrieval, frozen at an as-of date."""

    as_of: str
    raw: RawDataset
    docs: dict[str, Document] = field(default_factory=dict)
    passages: dict[str, Passage] = field(default_factory=dict)
    feed: list[FeedItem] = field(default_factory=list)
    _bm25: BM25Okapi | None = None
    _order: list[str] = field(default_factory=list)

    # ---- building ----
    def _add_doc(self, doc: Document, derived: bool = False) -> list[Passage]:
        if doc.date > self.as_of:
            return []  # strict no-lookahead
        ps = chunk(doc)
        for p in ps:
            p.derived = derived
        self.docs[doc.doc_id] = doc
        for p in ps:
            self.passages[p.passage_id] = p
        self._bm25 = None
        return ps

    def add_document(self, doc: Document, derived: bool = False) -> list[Passage]:
        """Public hook for code-computed (derived) documents, e.g. price-window summaries."""
        return self._add_doc(doc, derived=derived)

    def index_item(self, item: FeedItem) -> tuple[Document, list[Passage]]:
        """Index an accepted feed item as a news document and return its passages."""
        text = (item.headline + ". " if item.headline else "") + item.body
        doc = Document(
            doc_id=doc_id_for(text, item.company, item.ts[:10], "news"),
            doc_type="news" if item.source_type != "social" else "social",
            company=item.company,
            date=item.ts[:10],
            title=item.headline,
            source=item.source,
            source_path=f"feed/{item.item_id}",
            text=text,
        )
        return doc, self._add_doc(doc)

    def _build(self) -> None:
        self._order = list(self.passages)
        self._bm25 = BM25Okapi([tokenize(self.passages[i].text + " " + self.passages[i].title) for i in self._order] or [["_"]])

    # ---- lookups ----
    def passage(self, pid: str) -> Passage | None:
        """A passage by id, or None."""
        return self.passages.get(pid)

    def doc(self, did: str) -> Document | None:
        """A document by id, or None."""
        return self.docs.get(did)

    def companies(self) -> list[str]:
        """Every company code in the dataset."""
        return list(self.raw.companies["company"])

    def retrieve(
        self, query: str, company: str | None, k: int = 8, doc_types: list[str] | None = None, include_macro: bool = True
    ) -> list[Passage]:
        """BM25 with hard filters applied BEFORE scoring: company (+macro) and date <= as_of."""
        if self._bm25 is None:
            self._build()
        assert self._bm25 is not None
        q = tokenize(query)
        scores = self._bm25.get_scores(q) if q else [0.0] * len(self._order)
        out = []
        for pid, _s in sorted(zip(self._order, scores), key=lambda t: -t[1]):
            p = self.passages[pid]
            if p.date > self.as_of:
                continue
            if company is not None and p.company != company and not (include_macro and p.company is None):
                continue
            if doc_types and p.doc_type not in doc_types:
                continue
            out.append(p)
            if len(out) >= k:
                break
        return out


def load_corpus(cfg: Config, adapter=None, data_dir: Path | None = None) -> Corpus:
    """Load a dataset and index its documents up to the as-of date."""
    raw = (adapter or FixtureAdapter()).load(data_dir or cfg.data_dir)
    as_of = cfg.as_of or str(raw.prices["date"].max())
    c = Corpus(as_of=as_of, raw=raw, feed=list(raw.feed))
    for d in raw.documents:
        c._add_doc(
            Document(
                doc_id=doc_id_for(d["text"], d.get("company"), d["date"], d["doc_type"]),
                doc_type=d["doc_type"],
                company=d.get("company"),
                date=d["date"],
                title=d.get("title", ""),
                source=d.get("source", ""),
                source_path=f"documents/{d['doc_type']}",
                text=d["text"],
            )
        )
    for _, r in raw.results.iterrows():
        text = _render_result(r)
        pub = str((pd.Timestamp(r["period_end"]) + pd.Timedelta(days=20)).date())
        c._add_doc(
            Document(
                doc_id=doc_id_for(text, r["company"], pub, "result"),
                doc_type="result",
                company=r["company"],
                date=pub,
                title=f"{r['company']} {r['quarter']} results",
                source="exchange_filing",
                source_path="results.csv",
                text=text,
            )
        )
    return c
