"""Build a seat-voice fine-tuning set by distilling the local qwen3:4b teacher through the desk's gates.

    cd backend && LLM_BASE_URL=http://localhost:11434/v1 ../.venv/bin/python ../llm_server/finetune/make_dataset.py

For each council seat the exact production prompt (persona system prompt + spotlighted, aliased
verified claims) is recorded. Target = the teacher's JSON if it passed the number/advice gates,
otherwise the templated statement (always grounded). Output: chat-format JSONL.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from app.core.config import BACKEND_DIR, load_config  # noqa: E402
from app.pipeline import Desk  # noqa: E402
from app.sabha.session import make_voice  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-dataset", type=int, default=30, help="companies sampled per dataset")
    ap.add_argument("--out", default=str(Path(__file__).parent / "seat_voice.jsonl"))
    a = ap.parse_args()
    random.seed(7)
    out = open(a.out, "a")
    n_llm = n_tpl = 0
    for ds in ("data/real", "data/fixture"):
        cfg = load_config()
        cfg = replace(cfg, data_dir=BACKEND_DIR / ds)
        desk = Desk(cfg)
        desk.run_all(use_llm=False, with_backtest=False)
        cos = sorted(desk.state.records)
        random.shuffle(cos)
        for c in cos[: a.per_dataset]:
            desk.llm.new_run()
            rec: list[dict] = []
            real_chat = desk.llm.chat_json

            def spy(system, user, schema, purpose, model=None):
                res = real_chat(system, user, schema, purpose, model)
                rec.append({"system": system, "user": user, "raw": res})
                return res

            desk.llm.chat_json = spy
            council = desk.council_for(c)
            base_voice = make_voice(desk.llm, c)
            pairs = []

            def voice(sp, claims, prev):
                k = len(rec)
                new = base_voice(sp, claims, prev)
                if len(rec) > k:  # an LLM call happened for this seat
                    pairs.append((rec[-1], sp, new, claims))
                return new

            for _ in council.run(voice):
                pass
            desk.llm.chat_json = real_chat
            for call, templ, final, claims in pairs:
                alias = {c_.claim_id: f"C{i}" for i, c_ in enumerate([x for x in claims if x.status == "supported"][:6], 1)}
                target = {"statement": final.text, "claim_ids": [alias[x] for x in final.claim_ids if x in alias][:3]}
                n_llm += final.by_llm
                n_tpl += not final.by_llm
                out.write(json.dumps({"messages": [
                    {"role": "system", "content": call["system"]}, {"role": "user", "content": call["user"]},
                    {"role": "assistant", "content": json.dumps(target, ensure_ascii=False)}],
                    "meta": {"dataset": ds, "company": c, "seat": templ.member_id, "stage": templ.stage, "teacher_passed": final.by_llm}},
                    ensure_ascii=False) + "\n")
            out.flush()
            print(f"{ds} {c}: {len(pairs)} seats (teacher passed so far {n_llm}, templated {n_tpl})", flush=True)
    print(f"done: {n_llm} teacher examples, {n_tpl} templated fallbacks -> {a.out}")


if __name__ == "__main__":
    main()
