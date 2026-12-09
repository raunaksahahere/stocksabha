"""One reproducible command that regenerates every committed output.

    cd backend && python scripts/run_desk.py [--llm] [--out ../outputs]

Writes: forecasts.json, portfolio.json, manipulation_report.json, citations_audit.json,
calibration_backtest.md, shock_demo.json, run_log.json.
Default is deterministic rule-based mode (no LLM) so anyone can reproduce the numbers.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.schemas import DISCLAIMER, FeedItem
from app.pipeline import Desk


def dump(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=str) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[2] / "outputs"))
    ap.add_argument("--llm", action="store_true", help="use the configured LLM (LLM_BASE_URL); default rule-based")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    desk = Desk()
    st = desk.run_all(use_llm=a.llm)
    header = {
        "as_of": desk.corpus.as_of,
        "synthetic_data": desk.corpus.raw.synthetic,
        "run_id": st.run_id,
        "config_hash": desk.cfg.hash(),
        "event": "P(20-trading-day return > equal-weight index of all companies)",
        "disclaimer": DISCLAIMER,
    }

    dump(out / "forecasts.json", {**header, "forecasts": [r.model_dump() for r in st.records.values()]})
    dump(out / "portfolio.json", {**header, "portfolio": st.portfolio.model_dump(), "walk_forward_simulation": st.simulation})
    items = {i.item_id: i for i in desk.items}
    dump(
        out / "manipulation_report.json",
        {
            **header,
            "items": [
                {
                    "item_id": v.item_id,
                    "source_type": items[v.item_id].source_type,
                    "source": items[v.item_id].source,
                    "status": v.status,
                    "action": v.action,
                    "weight": v.weight,
                    "manipulation_score": v.manipulation_score,
                    "injection_hits": v.injection_hits,
                    "reason": v.reason,
                    "release_condition": v.release_condition,
                    "companies": v.companies,
                }
                for v in st.verdicts.values()
            ],
            "ledger_chain_ok": desk.ledger.verify_chain(),
        },
    )

    from app.agents.citations import audit

    claims = [c for r in st.records.values() for c in (r.bull_case + r.bear_case + r.risk_notes)]
    dump(out / "citations_audit.json", {**header, **audit(claims, desk.corpus, desk.corpus.as_of)})

    from app.forecast.backtest import to_markdown

    (out / "calibration_backtest.md").write_text(to_markdown(st.backtest) + f"\n\n_{DISCLAIMER}_\n")

    # Market Shock dry-run: the three judge scenarios, each on a fresh desk state.
    shock = {}
    from app.api.routes import _presets

    for name, preset in _presets(desk).items():
        d = Desk()
        d.run_all(use_llm=a.llm, with_backtest=False)
        res = d.add_item(FeedItem(item_id="", ts=d.corpus.as_of, **preset), use_llm=a.llm)
        shock[name] = {
            "verdict": res.verdict.model_dump(),
            "changed_companies": res.changed_companies,
            "moves": {c: [round(res.forecasts_before[c], 4), round(res.forecasts_after[c], 4)] for c in res.changed_companies},
            "portfolio_diff": [t.model_dump() for t in res.portfolio_diff[:10]],
            "explanation": res.explanation,
        }
    dump(out / "shock_demo.json", {**header, "scenarios": shock})

    from app.forecast.ledger import seal, verify

    ledger_path = out / "forecast_ledger.jsonl"
    added = seal(st.records, st.base, desk.corpus.as_of, st.run_id, ledger_path, desk.cfg.forecast.horizon_days)
    ok, n = verify(ledger_path)
    print(f"forecast ledger: +{added} sealed, {n} total, chain {'OK' if ok else 'BROKEN'}")

    dump(
        out / "run_log.json",
        {
            **header,
            "llm_mode": desk.llm.status() if a.llm else "rule-based",
            "llm_model": desk.cfg.llm.model if a.llm else None,
            "timings_s": st.timings,
            "wall_time_s": round(time.time() - t0, 2),
        },
    )
    print(f"outputs written to {out} in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
