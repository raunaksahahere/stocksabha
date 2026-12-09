import json
from types import SimpleNamespace

import pandas as pd

from app.forecast.ledger import score, seal, verify


def _recs():
    return {
        "A": SimpleNamespace(probability=0.55, direction="outperform"),
        "B": SimpleNamespace(probability=0.45, direction="underperform"),
    }


def test_seal_is_chained_idempotent_and_tamper_evident(tmp_path):
    p = tmp_path / "l.jsonl"
    assert seal(_recs(), {}, "2026-01-02", "r1", p) == 2
    assert seal(_recs(), {}, "2026-01-02", "r2", p) == 0  # same as_of never sealed twice
    assert verify(p) == (True, 2)
    rows = p.read_text().splitlines()
    r = json.loads(rows[0])
    r["probability"] = 0.99
    p.write_text(json.dumps(r) + "\n" + rows[1] + "\n")
    assert verify(p)[0] is False


def test_score_resolves_after_horizon(tmp_path):
    p = tmp_path / "l.jsonl"
    seal(_recs(), {}, "2026-01-02", "r1", p, horizon=2)
    d = pd.bdate_range("2026-01-01", periods=6)
    px = pd.DataFrame(
        [{"date": x, "company": c, "close": 100 * (1.01 if c == "A" else 0.99) ** i} for i, x in enumerate(d) for c in "AB"]
    )
    out = score(p, px, horizon=2)
    assert out["resolved"] == 2 and out["chain_ok"]
    assert abs(out["brier"] - 0.2025) < 1e-9 and out["hit_rate_directional"] == 1.0
