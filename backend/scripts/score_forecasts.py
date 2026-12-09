"""Verify the sealed forecast ledger and score every forecast whose 20-day horizon has passed.

    python scripts/score_forecasts.py [--ledger ../outputs/forecast_ledger.jsonl] [--prices data/real/prices.csv]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.forecast.ledger import score  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger", default=str(Path(__file__).resolve().parents[2] / "outputs" / "forecast_ledger.jsonl"))
    ap.add_argument("--prices", default="data/real/prices.csv")
    a = ap.parse_args()
    print(json.dumps(score(Path(a.ledger), pd.read_csv(a.prices)), indent=2))


if __name__ == "__main__":
    main()
