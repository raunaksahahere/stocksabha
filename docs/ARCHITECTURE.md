# Architecture

## Run flow (one `Desk.run_all()`)
1. **Ingest** (`app/ingest`). The adapter loads the dataset into `RawDataset`. Documents are chunked into sentence windows of ≤600 characters with stable IDs: `doc_id = D-sha1(type|company|date|text)[:10]`, `passage_id = {doc_id}#p-NNNN`, plus character offsets into the canonical document text. Each structured results row becomes one rendered passage. Price-window summaries are added as `derived` passages. Anything dated after T is never indexed.
2. **Guard** (`app/guard`). Every feed item gets an `ItemVerdict`. Only items with weight > 0 are sanitised and indexed. Quarantined items are listed per company as `excluded_evidence`.
3. **Evidence** (`app/agents/extractor.py`). Accepted items become `Evidence` with polarity and magnitude enums. Credibility equals the guard weight.
4. **Numeric model** (`app/forecast/engine.py`). Cross-sectional features are z-scored into a prior-signed composite S. A 2-parameter Platt calibration is fitted on pre-T history. The base rate is shrunk halfway to 0.5. The formula is `logit p = logit b + λ·c·S + tilt`, with λ chosen by the walk-forward backtest.
5. **CA lens** (`app/forecast/forensics.py`). Cited findings feed a 0–100 quality score.
6. **Analysts → citation verifier → debate → judge** (`app/agents`). Only verified claims enter the debate. The judge returns enums, which become a small capped tilt.
7. **Forecast record.** p is clipped to [0.38, 0.62]. Verified shocks (for example a rate hike) apply a bounded logit update (|Δp| ≤ 0.10) with a cited reason.
8. **Portfolio** (`app/portfolio`). Tilt off an equal-weight benchmark, volatility-scaled. Name cap 10%, sector cap 30%, cash 5–20%, turnover cap, drawdown breaker. Stress tests run on the result.
9. **Explainer.** Plain language in EN or HI, built only from verified claims, with a template fallback.

## Live re-run (`POST /feed`, `Desk.add_item`)
The new item takes the same guard path as dataset items, with no bypass. If it is accepted, it is indexed. Then only the affected companies are recomputed, shocks are re-detected from verified items, and the portfolio is rebuilt. The response contains the verdict, before/after probabilities, the trade diff and the explanation.

## LLM usage and cost
- Endpoint: OpenAI-compatible (`LLM_BASE_URL`), usually Ollama behind a bearer-key proxy and a Cloudflare tunnel.
- Constraints: JSON-schema output, temperature 0, ≤300 output tokens, ≤12 calls per run, 45 s timeout, circuit breaker, disk cache.
- Fallback: rule-based outputs with identical schemas. Cost is ₹0.

## Deploy topology
Vercel (static React app) → Render (FastAPI, 512 MB, data baked into the repo) → optional tunnel to a laptop or Kaggle LLM.
