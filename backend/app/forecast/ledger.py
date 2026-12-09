"""Sealed forecast ledger: forecasts are committed (hash-chained) BEFORE their outcomes exist, then scored.

Each line of the JSONL ledger is one forecast:
  {seq, run_id, sealed_at, as_of, resolves_on, company, probability, base_rate, direction, event, prev_hash, hash}
`hash` = sha256 over the canonical JSON of every other field (including prev_hash), so editing, deleting
or reordering any earlier line breaks the chain. Committing the ledger to git adds an external timestamp.
`score()` resolves every forecast whose resolves_on date is covered by a price file and reports Brier
against the constant base rate and a coin flip.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

EVENT = "20-trading-day return beats the equal-weight average of the universe"
GENESIS = "0" * 64


def _h(row: dict) -> str:
    body = {k: v for k, v in row.items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def read(path: Path) -> list[dict]:
    """All sealed forecast entries in a ledger file (empty if it does not exist)."""
    p = Path(path)
    return [json.loads(line) for line in p.read_text().splitlines() if line.strip()] if p.exists() else []


def verify(path: Path) -> tuple[bool, int]:
    """(chain intact?, number of rows)."""
    prev = GENESIS
    rows = read(path)
    for i, r in enumerate(rows):
        if r.get("seq") != i or r.get("prev_hash") != prev or _h(r) != r.get("hash"):
            return False, len(rows)
        prev = r["hash"]
    return True, len(rows)


def seal(records: dict, base: dict, as_of: str, run_id: str, path: Path, horizon: int = 20) -> int:
    """Append one row per forecast; skips (company, as_of) pairs already sealed. Returns rows added."""
    from app.agents.forecaster import base_rate

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = read(path)
    ok, _ = verify(path)
    if not ok:
        raise ValueError(f"forecast ledger {path} failed verification; refusing to append")
    have = {(r["company"], r["as_of"]) for r in rows}
    prev = rows[-1]["hash"] if rows else GENESIS
    resolves = str((pd.Timestamp(as_of) + pd.offsets.BDay(horizon)).date())
    now = datetime.now(UTC).isoformat(timespec="seconds")
    added = 0
    with open(path, "a") as f:
        for c in sorted(records):
            if (c, as_of) in have:
                continue
            r = records[c]
            row = {
                "seq": len(rows) + added,
                "run_id": run_id,
                "sealed_at": now,
                "as_of": as_of,
                "resolves_on": resolves,
                "company": c,
                "probability": round(float(r.probability), 4),
                "base_rate": round(float(base_rate(base.get(c))), 4),
                "direction": r.direction,
                "event": EVENT,
                "prev_hash": prev,
            }
            row["hash"] = _h(row)
            prev = row["hash"]
            f.write(json.dumps(row, sort_keys=True) + "\n")
            added += 1
    return added


def score(path: Path, prices: pd.DataFrame, horizon: int = 20) -> dict:
    """Resolve forecasts whose horizon is covered by `prices` (date, company, close)."""
    ok, n = verify(path)
    rows = read(path)
    px = prices.assign(date=pd.to_datetime(prices["date"])).pivot(index="date", columns="company", values="close").sort_index()
    res = []
    for r in rows:
        t0 = pd.Timestamp(r["as_of"])
        idx = px.index[px.index <= t0]
        if not len(idx):
            continue
        i0 = px.index.get_loc(idx[-1])
        if i0 + horizon >= len(px.index):
            continue  # not resolved yet
        fwd = px.iloc[i0 + horizon] / px.iloc[i0] - 1
        if r["company"] not in fwd or pd.isna(fwd[r["company"]]):
            continue
        y = float(fwd[r["company"]] > fwd.mean())
        res.append({**r, "outcome": y})
    if not res:
        return {"chain_ok": ok, "rows": n, "resolved": 0, "pending": n}
    probs = np.array([x["probability"] for x in res])
    bases = np.array([x["base_rate"] for x in res])
    outcomes = np.array([x["outcome"] for x in res])
    return {
        "chain_ok": ok,
        "rows": n,
        "resolved": len(res),
        "pending": n - len(res),
        "brier": float(np.mean((probs - outcomes) ** 2)),
        "brier_base_rate": float(np.mean((bases - outcomes) ** 2)),
        "brier_coin": 0.25,
        "hit_rate_directional": float(
            np.mean(
                [(x["direction"] == "outperform") == bool(x["outcome"]) for x in res if x["direction"] != "neutral"] or [np.nan]
            )
        ),
    }
