"""Sanity checks on the committed real-data snapshot and the fetch script's currency handling."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pandas as pd
import pytest

BACKEND = Path(__file__).resolve().parents[1]
REAL = BACKEND / "data" / "real"


def _fetch_module():
    spec = importlib.util.spec_from_file_location("fetch_real_data", BACKEND / "scripts" / "fetch_real_data.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_usd_statements_are_converted_to_rupees():
    pytest.importorskip("defusedxml")
    fx = _fetch_module().fx_to_inr
    macro = pd.DataFrame({"USDINR=X": [83.0, 85.0]}, index=["2026-06-28", "2026-09-29"])
    to_inr = fx("USD", macro)
    assert to_inr(100.0, "2026-09-30") == 8500.0  # rate on or before the period end
    assert to_inr(100.0, "2026-07-15") == 8300.0
    assert to_inr(None, "2026-09-30") is None
    assert fx("INR", macro)(123.4, "2026-09-30") == 123.4
    with pytest.raises(ValueError):
        fx("EUR", macro)


@pytest.mark.skipif(not (REAL / "results.csv").exists(), reason="real snapshot not present")
def test_snapshot_financials_are_in_rupee_crore():
    """Large caps report quarterly revenue in the thousands of crore; a figure ~85x too small means USD slipped in."""
    r = pd.read_csv(REAL / "results.csv")
    latest = r.sort_values("period_end").groupby("company").tail(1).set_index("company")
    assert latest["revenue"].min() > 1000, latest["revenue"].nsmallest(3).to_dict()
    assert latest.loc["INFY", "revenue"] > 30_000
