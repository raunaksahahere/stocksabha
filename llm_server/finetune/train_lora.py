"""LoRA fine-tune Qwen3-1.7B on the seat-voice set, sized for a 4 GB AMD GPU (ROCm).

    HSA_OVERRIDE_GFX_VERSION=10.3.0 .venv-train/bin/python llm_server/finetune/train_lora.py

* Base loaded in 4-bit (bitsandbytes) when available, otherwise fp16; LoRA r=16 on attention and MLP
  projections; gradient checkpointing; batch 1 x grad-accum 8; loss only on the assistant JSON.
* 10% of examples (by company) are held out; the script reports held-out loss before and after, and
  writes the adapter to llm_server/finetune/out/adapter.
The RX 6500M (gfx1034) is not on ROCm's official list; HSA_OVERRIDE_GFX_VERSION=10.3.0 makes ROCm
treat it as gfx1030, a widely used workaround.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import time
from pathlib import Path

import torch

HERE = Path(__file__).parent


def load_rows(path: Path):
    rows = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
    cos = sorted({(r["meta"]["dataset"], r["meta"]["company"]) for r in rows})
    random.Random(7).shuffle(cos)
    held = set(cos[: max(1, len(cos) // 10)])
    tr = [r for r in rows if (r["meta"]["dataset"], r["meta"]["company"]) not in held]
    te = [r for r in rows if (r["meta"]["dataset"], r["meta"]["company"]) in held]
    return tr, te


def encode(tok, row, max_len):
    msgs = row["messages"]
    prompt = tok.apply_chat_template(msgs[:2], tokenize=False, add_generation_prompt=True, enable_thinking=False)
    full = prompt + msgs[2]["content"] + tok.eos_token
    p_ids = tok(prompt, add_special_tokens=False)["input_ids"]
    ids = tok(full, add_special_tokens=False)["input_ids"][:max_len]
    labels = [-100] * min(len(p_ids), len(ids)) + ids[len(p_ids):]
    return torch.tensor(ids), torch.tensor(labels[: len(ids)])


# Set by main() when the vocabulary table lives on the CPU (fp16 model too large for the GPU).
CPU_VOCAB: dict = {}


def lm_loss(model, ids, lab):
    """Next-token loss on the response only, computing vocabulary logits just where labels exist.

    A full forward pass would materialise (sequence x 152k vocabulary) logits; on a 4 GB GPU that alone
    overflows. The prompt positions carry no loss, so we run the transformer body, keep the hidden states
    at labelled positions and apply the LM head to those rows only. On small GPUs the tied embedding /
    LM-head matrix (152k x 2048) stays on the CPU in fp32 and only the transformer layers sit on the GPU."""
    causal_lm = model.get_base_model()
    target = lab[1:]
    keep = target != -100
    if CPU_VOCAB:
        w = CPU_VOCAB["weight"]  # (vocab, hidden) fp32 on CPU, frozen
        emb = torch.nn.functional.embedding(ids.cpu(), w).to("cuda", torch.float16).requires_grad_(True)
        hidden = causal_lm.model(inputs_embeds=emb[None]).last_hidden_state[0, :-1]
        logits = hidden[keep].float().cpu() @ w.T
        return torch.nn.functional.cross_entropy(logits, target[keep].cpu())
    hidden = causal_lm.model(input_ids=ids[None]).last_hidden_state[0, :-1]
    logits = causal_lm.lm_head(hidden[keep]).float()
    return torch.nn.functional.cross_entropy(logits, target[keep])


@torch.no_grad()
def eval_loss(model, data):
    model.eval()
    tot, n, bad = 0.0, 0, 0
    for ids, lab in data:
        with torch.autocast("cuda", dtype=torch.float16):
            v = float(lm_loss(model, ids.cuda(), lab.cuda()))
        if math.isfinite(v):
            tot += v
            n += 1
        else:
            bad += 1  # fp16 activation overflow on this example
    model.train()
    if bad:
        print(f"  ({bad} of {len(data)} held-out examples overflowed in fp16 and were not averaged)", flush=True)
    return tot / max(n, 1)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="Qwen/Qwen3-1.7B")
    ap.add_argument("--data", default=str(HERE / "seat_voice.jsonl"))
    ap.add_argument("--out", default=str(HERE / "out" / "adapter"))
    ap.add_argument("--epochs", type=float, default=2.0)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--max-len", type=int, default=768)
    ap.add_argument("--accum", type=int, default=8)
    ap.add_argument("--no-4bit", action="store_true")
    a = ap.parse_args()

    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from transformers import AutoModelForCausalLM, AutoTokenizer

    assert torch.cuda.is_available(), "ROCm GPU not visible to PyTorch (try HSA_OVERRIDE_GFX_VERSION=10.3.0)"
    print("GPU:", torch.cuda.get_device_name(0), f"{torch.cuda.get_device_properties(0).total_memory / 2**30:.1f} GiB", flush=True)
    tok = AutoTokenizer.from_pretrained(a.base)
    quant = None
    if not a.no_4bit:
        try:
            from transformers import BitsAndBytesConfig
            import bitsandbytes  # noqa: F401

            quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.float16,
                                       bnb_4bit_use_double_quant=True)
        except Exception as e:
            print("4-bit unavailable, using fp16:", e, flush=True)
    vram = torch.cuda.get_device_properties(0).total_memory / 2**30
    split = quant is None and vram < 6  # fp16 weights (~4.1 GB) do not fit: keep the vocabulary table on the CPU
    if quant is not None:
        model = AutoModelForCausalLM.from_pretrained(a.base, dtype=torch.float16, quantization_config=quant,
                                                     device_map={"": 0}, low_cpu_mem_usage=True)
        model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
    elif split:
        print(f"{vram:.1f} GiB GPU: transformer layers on the GPU, 152k-token embedding/LM head on the CPU", flush=True)
        model = AutoModelForCausalLM.from_pretrained(a.base, dtype=torch.float16, low_cpu_mem_usage=True)
        model.gradient_checkpointing_enable()
    else:
        model = AutoModelForCausalLM.from_pretrained(a.base, dtype=torch.float16, device_map={"": 0}, low_cpu_mem_usage=True)
        model.gradient_checkpointing_enable()
        model.enable_input_require_grads()
    model.config.use_cache = False
    lcfg = LoraConfig(r=16, lora_alpha=32, lora_dropout=0.05, task_type="CAUSAL_LM",
                      target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"])
    model = get_peft_model(model, lcfg)
    for p in model.parameters():  # LoRA weights in fp32 for stable fp16 training
        if p.requires_grad:
            p.data = p.data.float()
    if split:
        body = model.get_base_model().model
        for part in (body.layers, body.norm, body.rotary_emb):
            part.to("cuda")
        CPU_VOCAB["weight"] = body.embed_tokens.weight.detach().float()  # tied with lm_head in Qwen3-1.7B
        body.embed_tokens.weight.data = torch.empty(0, dtype=torch.float16)  # free the fp16 CPU copy
        print(f"GPU memory after placement: {torch.cuda.memory_allocated() / 2**30:.2f} GiB", flush=True)
    model.print_trainable_parameters()

    tr_rows, te_rows = load_rows(Path(a.data))
    tr = [encode(tok, r, a.max_len) for r in tr_rows]
    te = [encode(tok, r, a.max_len) for r in te_rows]
    print(f"train {len(tr)} / held-out {len(te)} examples; max tokens {max(len(x[0]) for x in tr)}", flush=True)
    before = eval_loss(model, te)
    print(f"held-out loss before: {before:.4f}", flush=True)

    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=a.lr, weight_decay=0.0)
    steps = math.ceil(len(tr) * a.epochs / a.accum)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / 10) * max(0.05, 1 - s / steps))
    scaler = torch.amp.GradScaler("cuda")
    model.train()
    t0, step, run, run_n, skipped = time.time(), 0, 0.0, 0, 0
    order = []
    while len(order) < steps * a.accum:
        idx = list(range(len(tr)))
        random.shuffle(idx)
        order += idx
    for k, i in enumerate(order[: steps * a.accum]):
        ids, lab = tr[i]
        with torch.autocast("cuda", dtype=torch.float16):
            loss = lm_loss(model, ids.cuda(), lab.cuda()) / a.accum
        if not torch.isfinite(loss):
            skipped += 1  # fp16 overflow: never backpropagate a non-finite loss into the adapter
        else:
            scaler.scale(loss).backward()
            run += float(loss) * a.accum
            run_n += 1
        if (k + 1) % a.accum == 0:
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_([p for p in model.parameters() if p.requires_grad], 1.0)
            scaler.step(opt)
            scaler.update()
            opt.zero_grad(set_to_none=True)
            sched.step()
            step += 1
            if step % 5 == 0 or step == steps:
                print(f"step {step}/{steps} loss {run / max(run_n, 1):.4f} skipped {skipped} "
                      f"mem {torch.cuda.max_memory_allocated() / 2**30:.2f} GiB {time.time() - t0:.0f}s", flush=True)
                run, run_n = 0.0, 0
    after = eval_loss(model, te)
    print(f"held-out loss after: {after:.4f} (before {before:.4f})", flush=True)
    Path(a.out).mkdir(parents=True, exist_ok=True)
    model.save_pretrained(a.out)
    tok.save_pretrained(a.out)
    (Path(a.out) / "train_report.json").write_text(json.dumps(
        {"base": a.base, "train": len(tr), "held_out": len(te), "loss_before": before, "loss_after": after, "steps": steps,
         "epochs": a.epochs, "lr": a.lr, "four_bit": quant is not None, "skipped_nonfinite": skipped, "cpu_vocab": bool(CPU_VOCAB), "seconds": round(time.time() - t0)}, indent=2))
    print("saved", a.out)


if __name__ == "__main__":
    main()
