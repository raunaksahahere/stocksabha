"""Append-only, hash-chained quarantine ledger: h_i = sha256(h_{i-1} + canonical_json(record_i))."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from app.core.schemas import FeedItem, ItemVerdict
from app.guard import scanner

GENESIS = "0" * 64


def _canon(record: dict[str, Any]) -> str:
    return json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def _defang(text: str, limit: int = 160) -> str:
    t = text.replace("http://", "hxxp://").replace("https://", "hxxps://").replace("<", "‹").replace(">", "›")
    return t[:limit]


class Ledger:
    """In-memory list of rows, mirrored to an optional JSONL file. Rows are never edited."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else None
        self._rows: list[dict[str, Any]] = []
        if self.path and self.path.exists():
            self._rows = [json.loads(line) for line in self.path.read_text().splitlines() if line.strip()]

    @property
    def head(self) -> str:
        """Hash of the latest entry (the genesis hash when empty)."""
        return self._rows[-1]["hash"] if self._rows else GENESIS

    def append(
        self,
        item: FeedItem,
        verdict: ItemVerdict,
        run_id: str,
        *,
        config_hash: str = "",
        forecast_delta_applied: float = 0.0,
        nonce_id: str = "",
        release_event: str = "",
    ) -> dict[str, Any]:
        """Append a verdict to the hash chain and return the new entry."""
        raw = (item.headline + ". " if item.headline else "") + (item.body or "")
        record: dict[str, Any] = {
            "seq": len(self._rows),
            "ts": item.ts,
            "run_id": run_id,
            "item_id": item.item_id,
            "source": item.source_type,
            "handle": item.source,
            "tier": verdict.tier,
            "content_sha256": hashlib.sha256(raw.encode()).hexdigest(),
            "excerpt": _defang(scanner.sanitise(raw)[0]),
            "company": item.company,
            "companies": verdict.companies,
            "status": verdict.status,
            "M": verdict.manipulation_score,
            "features": verdict.features,
            "injection_patterns": verdict.injection_hits,
            "action": verdict.action,
            "weight": verdict.weight,
            "reason": verdict.reason,
            "release_condition": verdict.release_condition,
            "corroboration_ids": verdict.corroborating_passages,
            "forecast_delta_applied": 0.0 if verdict.weight == 0 else forecast_delta_applied,
            "nonce_id": nonce_id,
            "config_hash": config_hash,
            "release_event": release_event,
            "added_by": item.added_by,
            "prev_hash": self.head,
        }
        record["hash"] = hashlib.sha256((record["prev_hash"] + _canon(record)).encode()).hexdigest()
        self._rows.append(record)
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(_canon(record) + "\n")
        return dict(record)

    def rows(self) -> list[dict[str, Any]]:
        """A copy of every ledger entry."""
        return [dict(r) for r in self._rows]

    def verify_chain(self) -> bool:
        """Whether every entry's hash and link to the previous entry are intact."""
        prev = GENESIS
        for i, r in enumerate(self._rows):
            body = {k: v for k, v in r.items() if k != "hash"}
            if r.get("prev_hash") != prev or body.get("seq") != i:
                return False
            if hashlib.sha256((prev + _canon(body)).encode()).hexdigest() != r.get("hash"):
                return False
            prev = r["hash"]
        return True
