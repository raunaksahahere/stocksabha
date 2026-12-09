# llm_server — optional LLM for the desk

The desk runs fully **without** an LLM (rule-based mode: template claims, enum vote judge,
i18n templates). An LLM only rephrases / classifies; probabilities never come from it.

| File | What |
|---|---|
| `proxy.py` | FastAPI bearer-key proxy for Ollama. Forwards only `POST /v1/chat/completions` and `GET /v1/models`; strips `tools`, forces `stream=false`; 64 KB body cap. |
| `run_local.sh` | `ollama serve` + `ollama pull $MODEL` + proxy + Cloudflare quick tunnel; prints `LLM_BASE_URL`. |
| `kaggle_notebook.py` | Same on a free Kaggle T4/P100 (`qwen3:8b`). |

## Local (laptop CPU, ~3 GB free RAM)
```bash
cd llm_server && ./run_local.sh            # MODEL=qwen3:1.7b ./run_local.sh for a lighter model
```
Copy the printed `LLM_BASE_URL` (`https://<random>.trycloudflare.com/v1`) and `LLM_API_KEY` into the
backend env, or hot-swap at runtime with `POST /admin/llm` (needs `X-Admin-Key`). The quick-tunnel
URL changes on every run.

## Backend settings (`app/core/config.py: LLMCfg`)
`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` (default `qwen3:4b`), optional `LLM_MODEL_EXTRACT`,
`LLM_MODEL_JUDGE`. Client behaviour (`backend/app/llm/client.py`): temperature 0, `max_tokens` 300,
`response_format=json_schema` (strict), `think:false` + `/no_think` for qwen3, `<think>` stripped,
pydantic validation + 1 retry, disk cache `backend/cache/<sha256>.json`, circuit breaker (2 failures
→ 60 s rule-based), 12 calls per run cap, never raises. `status()` → `live | cached | rule-based`.

## Safety
- No LLM in the desk has tools; untrusted text is shown only inside `<<DATA-nonce>>` delimiters.
- Extractor/judge outputs are enums; claim outputs are passage aliases (`P1..P8`) mapped by code;
  quotes are attached and verified by code (`app/agents/citations.py`).
- Do not expose Ollama's port directly; only the proxy goes through the tunnel.
