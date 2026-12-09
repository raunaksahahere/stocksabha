"""Dataset adapter layer.

The real hackathon dataset format was not known when this was written. Every dataset
(synthetic fixture today, the organisers' dump later) is converted into `RawDataset`
by an adapter; nothing downstream knows about file formats.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import pandas as pd

from app.core.schemas import FeedItem


@dataclass
class RawDataset:
    """Tables and documents loaded from a data folder, before indexing."""

    companies: pd.DataFrame  # company, sector ("" if unknown)
    prices: pd.DataFrame  # date, company, close, volume
    results: pd.DataFrame  # company, quarter, period_end, revenue, ebitda, pat, cfo, ... (fields optional)
    documents: list[dict] = field(default_factory=list)  # doc_type, company, date, title, source, text
    feed: list[FeedItem] = field(default_factory=list)
    synthetic: bool = False


class DatasetAdapter(Protocol):
    """Anything that can load a RawDataset from a folder."""

    def load(self, data_dir: Path) -> RawDataset:
        """Load the dataset stored in data_dir."""
        ...


class FixtureAdapter:
    """Reads the layout written by scripts/make_fixture.py (CSV + JSONL)."""

    def load(self, data_dir: Path) -> RawDataset:
        """Load companies, prices, results, documents and feed from data_dir."""
        d = Path(data_dir)
        docs = [json.loads(line) for line in (d / "documents.jsonl").read_text().splitlines() if line.strip()]
        feed = [FeedItem(**json.loads(line)) for line in (d / "feed.jsonl").read_text().splitlines() if line.strip()]
        return RawDataset(
            companies=pd.read_csv(d / "companies.csv").fillna(""),
            prices=pd.read_csv(d / "prices.csv"),
            results=pd.read_csv(d / "results.csv"),
            documents=docs,
            feed=feed,
            synthetic=(d / "labels.json").exists() and json.loads((d / "labels.json").read_text()).get("synthetic", False),
        )
