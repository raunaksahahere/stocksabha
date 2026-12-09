# LoRA fine-tune results: Qwen3-1.7B as a Sabha seat voice

Measured 9 Dec 2026 on a laptop AMD RX 6500M (4 GB VRAM, ROCm). Raw numbers: [`train_report.json`](train_report.json).

| | Value |
|---|---|
| Base model | Qwen/Qwen3-1.7B |
| Data | 702 seat-voice examples from `make_dataset.py`: 631 train, 71 held out (held-out companies never seen in training) |
| Method | LoRA, fp16, response-only loss; transformer layers on GPU, tied embedding/LM head on CPU in fp32 to fit 4 GB |
| Schedule | 2 epochs, 158 optimiser steps, lr 1e-4 |
| **Held-out loss before** | **2.1235** |
| **Held-out loss after** | **0.0834** |
| Skipped steps | 18 non-finite fp16 losses skipped (of 1,262 micro-steps) |
| Wall time | 4,063 s (~68 min) |
| Adapter size | 82 MB (not committed; regenerate with `train_lora.py`) |

## Caveats
- About two thirds of the targets are the desk's templated statements, which are highly regular, so part of the
  loss drop is the model learning that format rather than qwen3:4b's free wording.
- Loss is not a quality metric: the adapter has not been scored on the citation/number gate it would face live.
- The adapter is not served in the deployed app (no free GPU host). Live wording uses the local model when it is
  reachable (`LLM_BASE_URL`) and Groq otherwise (`GROQ_API_KEY`), then templates.
