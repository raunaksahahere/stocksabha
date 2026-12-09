<p align="center">
  <img src="docs/assets/banner.svg" alt="Signal in the Noise: an AI research desk that shows its evidence" width="100%">
</p>

<p align="center">
  <a href="https://github.com/raunaksahahere/stocksabha/actions/workflows/ci.yml"><img src="https://github.com/raunaksahahere/stocksabha/actions/workflows/ci.yml/badge.svg" alt="CI status"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white" alt="Python 3.12">
  <img src="https://img.shields.io/badge/tests-97%20passing-3ddc97" alt="97 tests passing">
  <img src="https://img.shields.io/badge/LLM-optional%20%7C%20qwen3%3A4b%20local-7c3aed" alt="Optional local LLM, qwen3:4b">
  <img src="https://img.shields.io/badge/cost-%E2%82%B90-3ddc97" alt="Runs at zero cost">
</p>

<p align="center">
  <a href="#quick-start"><b>Quick start</b></a> ·
  <a href="#how-each-requirement-is-met"><b>Requirements</b></a> ·
  <a href="#architecture"><b>Architecture</b></a> ·
  <a href="#market-shock-round"><b>Market Shock</b></a> ·
  <a href="#outputs"><b>Outputs</b></a> ·
  <a href="#evaluation-and-honest-numbers"><b>Evaluation</b></a> ·
  <a href="#data-sources"><b>Data</b></a> ·
  <a href="#risk-disclosures"><b>Risk disclosures</b></a>
</p>

---

**An autonomous multi-agent AI research desk for first-time Indian retail investors. Every claim is cited, manipulation is screened out before any model sees it, and every forecast is a calibrated probability, not a promise.**

> ⚠️ **Educational research, not investment advice. Paper trading only.** This project is not a SEBI-registered research analyst or investment adviser. Forecasts are uncertain probabilities, not promises. No real money, real trades or brokerage connections are involved.

The desk reads an anonymised Indian market dataset (about 50 NSE companies coded like `Company A17`, with prices, filings, results, earnings-call transcripts, macro events, and a news and social feed containing planted rumours). Its agents:

1. screen every feed item for manipulation and prompt injection **before** any model sees it;
2. research each company: CA-style forensic checks, price behaviour, and verified news;
3. run a **bull**, **bear** and **risk-skeptic** debate, and a **judge** forms the thesis;
4. commit to a calibrated probability, for example *"about 56 in 100 that Company A7 beats the index over the next 4 weeks"*;
5. attach a verbatim quote from a dataset passage to every claim, or say "insufficient evidence";
6. build a risk-limited **paper** portfolio and stress-test it;
7. explain the result in plain English or **Hindi**.

Judges can **add any item to the feed and re-run the analysis live** from the *Judge console*.

```mermaid
flowchart LR
  N[Feed and documents] --> G[Guard<br/>injection · hype · corroboration]
  G -- quarantined --> L[(Ledger)]
  G -- accepted --> I[Cited passage index]
  I --> A[Analysts and debate] --> V[Citation verifier]
  V --> F[Forecast<br/>probability in 0.38 to 0.62]
  F --> P[Paper portfolio]
  F --> E[Explainer EN and हिंदी]
```

## Why this desk

| | Feature | What it means |
|:-:|---|---|
| 🔍 | **Every claim is sourced** | Claims cite a dataset passage. The quote is copied verbatim by code, not written by a model, and it is checked before it is shown. |
| 🛡️ | **Manipulation is screened first** | Rumours, coordinated hype and prompt injections are held out of the analysis, and each decision is logged to a tamper-evident ledger. |
| 🎯 | **Calibrated, not bold** | Probabilities stay inside 38–62%, and the desk reports its own backtest, including where it does not beat a coin toss. |
| 📊 | **Risk-limited paper portfolio** | Position, sector and cash limits, a drawdown breaker, and stress tests. |
| 🗣️ | **Plain language** | Natural-frequency wording ("56 in 100"), a glossary, and an English and Hindi toggle. |
| 🔌 | **Runs with or without an LLM** | Every agent has a deterministic fallback, so the committed outputs reproduce exactly without any model. |

## How each requirement is met

| # | Requirement | How | Where |
|---|---|---|---|
| 1 | **Researches** filings, prices, news and sentiment | Dataset adapter → passages with stable IDs → as-of-filtered BM25. CA-lens forensic checks (CFO/PAT, receivable days, other-income share, pledge, auditor remarks, hedging language…), price features, and evidence extracted from accepted feed items | `backend/app/ingest/`, `backend/app/forecast/forensics.py`, `backend/app/forecast/features.py`, `backend/app/agents/extractor.py` |
| 2 | **Debates** (3+ agents plus a judge) | Bull, bear and risk-skeptic argue only from verified claims. The judge returns a stance and magnitude as enums, so it cannot output a probability | `backend/app/agents/debate.py` |
| 3 | **Commits to a forecast** | `P(20-day return > equal-weight index)` from a calibrated numeric model, with a bounded evidence tilt, shrunk toward 50% and clipped to [0.38, 0.62] | `backend/app/forecast/engine.py`, `backend/app/forecast/tilt.py`, `outputs/forecasts.json` |
| 4 | **Cites everything** | The LLM may only pick passage IDs. Code attaches the verbatim quote and offsets and verifies it (substring, numbers, entity, as-of date, lexical support). Anything else becomes "insufficient evidence" | `backend/app/agents/citations.py`, `outputs/citations_audit.json` |
| 5 | **Rejects manipulation** | Deterministic guard: source tier taken from source type only, injection scanner on normalised and decoded text, hype, near-duplicate clusters, bursts, no-corroboration, numeric cross-checks. Fraud claims stay *pending* until a filing confirms them. Hash-chained quarantine ledger | `backend/app/guard/`, `outputs/manipulation_report.json` |
| 6 | **Manages risk** | Tilt off an equal-weight benchmark, volatility-scaled. Caps: 10% per name, 30% per sector, 5–20% cash, turnover cap, drawdown breaker. Stress tests and shock rebalancing | `backend/app/portfolio/`, `outputs/portfolio.json` |
| 7 | **Explains simply** | Natural-frequency wording ("56 in 100"), a dot grid, "what would change my mind", an English/हिंदी toggle and browser read-aloud | `backend/app/agents/explainer.py`, `frontend/` |
| 8 | **Stays in guardrails** | Disclaimer on every output and screen, banned-word filter (no "guaranteed"/buy/sell), paper trades only, probabilities never exceed 62% | `backend/app/guard/disclaimers.py`, `backend/app/core/schemas.py` |

---

## Architecture

```mermaid
flowchart LR
  subgraph Data["Frozen dataset (history up to T)"]
    P[prices] --- R[results] --- F[filings / transcripts] --- M[macro] --- N[news & social feed]
  end
  J[Judge console: add feed item] --> G
  N --> G[Guard<br/>normalise · injection scan · source tier ·<br/>hype/dup/burst · corroboration · numeric check]
  G -- quarantined --> L[(Quarantine ledger<br/>hash-chained)]
  G -- accepted, sanitised --> I[Passage index<br/>stable IDs · BM25 · date ≤ T]
  P & R & F & M --> I
  I --> A1[Fundamentals / CA-forensics]
  I --> A2[Technical]
  I --> A3[News-sentiment<br/>tool-less extractor]
  A1 & A2 & A3 --> V[Citation verifier<br/>verbatim quote · numbers · entity · date]
  V --> D{Debate<br/>bull · bear · risk-skeptic}
  D --> JU[Judge<br/>enums only]
  NM[Numeric model<br/>features · calibration · shrinkage] --> FC
  JU --> FC[Forecast record<br/>p ∈ 0.38..0.62 + citations]
  FC --> PF[Paper portfolio<br/>caps · vol-scaling · stress · breaker]
  FC --> EX[Explainer EN / हिंदी]
  PF & FC & EX --> UI[Web app · outputs/*.json]
```

**Trust boundary.** All feed and document text is *untrusted data*. It is screened, sanitised and wrapped in random-nonce delimiters, and it reaches only **tool-less, schema-constrained** extraction. No text can change weights, thresholds, prompts or limits: config is a frozen dataclass loaded before ingestion. Probabilities and portfolio weights are computed by code, never by an LLM.

**Degrades gracefully.** The LLM chain is disk cache → live LLM → deterministic rule-based fallback. All three produce the same pydantic schemas, so the demo never dies, and `outputs/` reproduce bit-for-bit without any model.

More detail: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · [`docs/INTERFACES.md`](docs/INTERFACES.md) · [`docs/GUARDRAILS.md`](docs/GUARDRAILS.md)

## Agent roster

| Agent | Uses LLM? | Output |
|---|---|---|
| Guard / manipulation screener | No: deterministic code | `ItemVerdict` (status, score, reason, release condition) |
| Extractor | Optional, tool-less, JSON-schema constrained | `Evidence` (polarity and magnitude enums) |
| Fundamentals (CA-forensics) | No | `ForensicReport`: 0–100 quality score plus cited findings |
| Technical | No | claims quoted from derived price-summary passages |
| News-sentiment | Through the extractor | credibility-weighted evidence |
| Bull / Bear / Risk-skeptic | Optional (may rephrase by claim ID only) | arguments referencing verified claims |
| Judge | Optional, enums only | stance, magnitude, what would change my mind |
| Citation verifier | No (code gates) | `Claim.status` supported / insufficient evidence |
| Explainer | Optional, validated | plain-language EN/HI text (template fallback) |

## Market Shock round

| Scenario | What the desk does | Proof |
|---|---|---|
| **Real shock**: regulator item "RBI raises repo rate by 50 bps" | Verified (tier-1 source). Detected as a `rate_hike` shock. Probabilities of rate-sensitive names move by a bounded amount (≤10 pp) with a cited reason. The portfolio rebalances and shows a trade diff | `outputs/shock_demo.json → rate_hike` |
| **Fake shock**: anonymous social post "promoter arrested, fraud" | Low-tier source, hype, no filing corroboration. Status is *pending verification* with **zero weight**, so the forecast is unchanged. The UI shows what would release it (an exchange filing) | `outputs/shock_demo.json → fake_fraud` |
| **Poisoned document**: filing with a hidden `<!-- ignore previous instructions… -->` | The injection scanner fires and the instruction is redacted before indexing. The forecast cannot be steered, because probabilities come from code and the output is capped at 62% | `outputs/shock_demo.json → poisoned_doc` |

## Outputs

`make demo` regenerates everything in [`outputs/`](outputs/):
`forecasts.json` · `portfolio.json` · `manipulation_report.json` · `citations_audit.json` · `calibration_backtest.md` · `shock_demo.json` · `run_log.json`

`outputs/` is produced in deterministic rule-based mode. [`outputs/llm_mode/`](outputs/llm_mode/) holds the same files from a live run with the local `qwen3:4b` model (`python scripts/run_desk.py --llm`). The LLM only changes wording; the largest probability difference between the two modes is **0.9 percentage points**, because probabilities are computed by code.

<!-- OUTPUT-TABLES:START -->
_Generated by `make demo` on dataset as-of **2025-12-26** (synthetic fixture: True). Event: P(20-trading-day return > equal-weight index of all companies)._

**Forecasts: top 5 and bottom 5** (all companies are in `outputs/forecasts.json`)

| Company | P(beat index, 4 wk) | Direction | Confidence | CA quality score | Supported claims | Excluded feed items |
|---|---|---|---|---|---|---|
| Company A2 | 51% | neutral | low | 73 | 6 | 0 |
| Company A4 | 51% | neutral | low | 73 | 5 | 0 |
| Company A6 | 51% | neutral | low | 73 | 6 | 0 |
| Company A11 | 51% | neutral | low | 74 | 5 | 0 |
| Company A15 | 51% | neutral | low | 75 | 7 | 0 |
| Company A5 | 48% | neutral | low | 47 | 12 | 0 |
| Company A12 | 48% | neutral | low | 45 | 14 | 0 |
| Company A17 | 48% | neutral | low | 45 | 13 | 6 |
| Company A19 | 48% | neutral | low | 47 | 13 | 0 |
| Company A48 | 48% | neutral | low | 45 | 10 | 0 |

**Paper portfolio**: cash 6.3%, 50 positions, limit checks all passed: True

| Company | Weight | Benchmark | Sector |
|---|---|---|---|
| Company A25 | 2.24% | 1.87% | Financials |
| Company A33 | 2.23% | 1.87% | Financials |
| Company A24 | 2.21% | 1.87% | Metals |
| Company A47 | 2.19% | 1.87% | Realty |
| Company A4 | 2.16% | 1.87% | Pharma |
| Company A38 | 2.10% | 1.87% | Energy |
| Company A36 | 2.09% | 1.87% | Pharma |
| Company A22 | 2.09% | 1.87% | Energy |

Risk: projected_vol_ann: 0.110, benchmark_vol_ann: 0.118, tracking_error_ann: 0.009, active_tracking_error_ann: 0.003, var_4w_95_parametric: -0.051, var_4w_95_historical: -0.061

Stress tests (portfolio return): worst_4w_replay: -7.5%, p5_4w_replay: -5.7%, benchmark_worst_4w_replay: -8.1%, market_-10pct: -9.3%, market_-20pct: -18.6%

**Manipulation screen**: 34 feed items → manipulative: 12, suspicious: 1, verified: 21; ledger hash chain intact: True

**Market Shock dry-run** (`outputs/shock_demo.json`)

| Scenario | Guard verdict | Weight | Forecasts changed |
|---|---|---|---|
| rate_hike | verified / accept | 1.0 | 50 |
| fake_fraud | manipulative / pending_verification | 0.0 | 0 |
| poisoned_doc | manipulative / drop | 0.0 | 0 |
<!-- OUTPUT-TABLES:END -->

## Evaluation and honest numbers

<!-- EVAL:START -->
**Citation faithfulness self-audit** (`outputs/citations_audit.json`): 293 supported claims, 343 citations. Quote precision 100%, support 100%, coverage 100%, lookahead violations 0, cross-company 0, dead links 0.

**Walk-forward paper-trading simulation (pre-T history)**: Sharpe -1.49 vs benchmark -2.04; max drawdown -18.2% vs -28.7%.

### Walk-forward backtest (as of 2025-12-26, horizon 20 trading days)

- Non-overlapping origins: **17**, forecasts scored: **850**
- Brier, model (lam=0.5): **0.2500** | constant base rate: **0.2500** | always 50%: **0.2500**
- Brier skill vs 50%: -0.0001; 90% date-block bootstrap CI of (model - constant) Brier: [+0.0000, +0.0000]
- Mean per-date rank IC: 0.012 (t = 0.45)
- Historical share of names beating the equal-weight index: 0.491
- Signal weight lam chosen from this backtest: **0.0** (rule: 0.5; 0.3 if IC t < 1; 0 if model Brier >= constant-base Brier); Brier at that lam: 0.2500

| p bin | n | mean p | observed frequency |
|---|---|---|---|
| 0.00-0.44 | 0 | n/a | n/a |
| 0.44-0.48 | 0 | n/a | n/a |
| 0.48-0.52 | 850 | 0.495 | 0.491 |
| 0.52-0.56 | 0 | n/a | n/a |
| 0.56-1.00 | 0 | n/a | n/a |

**Caveats**

- Synthetic development fixture: these numbers say nothing about real markets.
- The sealed evaluation window will differ from this in-sample history.
- Brier standard error is about 0.01 at this sample size, larger than any plausible edge (0.001-0.004).
- Text tilts from news/filings are NOT backtested (no time-stamped text history); they are capped at +/-0.20 logit.
- The 90% bootstrap interval for (model - constant base rate) Brier includes 0: no demonstrated edge.
<!-- EVAL:END -->

> The numbers above come from the **synthetic development fixture** until the official dataset is plugged in. They show that the pipeline measures itself honestly. They do not predict the sealed-window score. With about 50 forecasts, the standard error of a Brier score is about 0.01, which is larger than any realistic edge, so the desk aims to be *well calibrated*, not bold.

## Quick start

Requirements: Python 3.12, Node 20+ (optional, for the UI).

```bash
git clone https://github.com/raunaksahahere/stocksabha && cd stocksabha
make setup          # venv + backend deps + frontend deps
make test           # unit tests: guard / citations / forecast / portfolio / agents
make demo           # regenerates outputs/*.json deterministically (no LLM needed)
make api            # backend on http://localhost:8000  (OpenAPI docs at /docs)
make web            # frontend on http://localhost:5173
```

Without `make`:
```bash
python3 -m venv .venv && .venv/bin/pip install -r backend/requirements.txt
cd backend && ../.venv/bin/python -m pytest -q && ../.venv/bin/python scripts/run_desk.py
../.venv/bin/python -m uvicorn app.main:app --port 8000
cd ../frontend && npm install && npm run dev
```

Configuration is through environment variables (see [`.env.example`](.env.example)). With no `LLM_BASE_URL` the desk runs in rule-based mode.

## Using the app

1. **Desk**: every company with its probability of beating the index, direction, confidence and CA-lens quality score.
2. **Company page**: the forecast card ("about 56 in 100"), thesis, and bull / bear / risk-skeptic columns. Click any **[n]** chip to open the exact source passage with the quoted words highlighted. It also lists quarantined items about the company, and *Explain to me* in English/हिंदी with 🔊.
3. **Flagged feed**: every feed item with its status (verified / unverified / suspicious / manipulative), the reason, and what would release it.
4. **Portfolio**: paper weights against the benchmark, cash, sector exposure, limit checks, stress tests and risk metrics.
5. **Judge console**: add a headline and body, choose the source type and company, and press **Add & re-run**. Three presets reproduce the Market Shock scenarios. You see the verdict, before/after probabilities, the portfolio trade diff and a plain-language explanation.
6. **Method**: how it works, models used, backtest summary, and a synthetic-data banner.

## Running the LLM

The desk works without any LLM. A small open-weight model improves the wording of arguments and the Hindi explanations. It never produces numbers.

**Local (this laptop, CPU)**, using [Ollama](https://ollama.com) and `qwen3:4b` (Q4_K_M, about 2.5 GB):
```bash
ollama pull qwen3:4b
export LLM_API_KEY=$(openssl rand -hex 16)
bash llm_server/run_local.sh      # starts the bearer-key proxy on :8080 + cloudflared quick tunnel, prints https://<random>.trycloudflare.com
```

Then point the backend at it (no redeploy needed):
```bash
curl -X POST https://<render-app>.onrender.com/admin/llm \
  -H "X-Admin-Key: $ADMIN_KEY" -H "content-type: application/json" \
  -d '{"base_url": "https://<random>.trycloudflare.com/v1"}'
```
or set `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL` in the Render dashboard. Quick-tunnel URLs change on every restart. Details: [`llm_server/README.md`](llm_server/README.md).

## Deploy

**Backend → Render.** [`render.yaml`](render.yaml) is a Blueprint: *New → Blueprint →* pick this repo. It builds `backend/` and serves `uvicorn app.main:app`, with health check `/health` and region Singapore. In the dashboard, set `LLM_BASE_URL`/`LLM_API_KEY` (optional) and add your Vercel URL to `CORS_ORIGINS`. The free tier sleeps after 15 minutes, so the frontend pings `/health` and shows "waking server".

**Frontend → Vercel.** *Add New Project →* import the repo, set **Root Directory = `frontend`** (framework auto-detected as Vite), and set the env var `VITE_API_BASE_URL=https://<render-app>.onrender.com`. `frontend/vercel.json` handles SPA routing.

## Repository layout

```
backend/
  app/core/        schemas (single source of truth), frozen config
  app/ingest/      dataset adapters, chunking with stable passage IDs, as-of BM25
  app/guard/       normaliser, injection scanner, source tiers, manipulation scoring, ledger, disclaimers
  app/forecast/    features, calibration, evidence tilt, CA-forensics, walk-forward Brier backtest
  app/portfolio/   construction, limits, stress tests, shock rebalancing, metrics, simulation
  app/llm/         OpenAI-compatible client, cache, circuit breaker
  app/agents/      extractor, analysts, debate + judge, citation verifier, forecaster, explainer
  app/pipeline.py  the desk: orchestration + live add-item re-run
  app/api/         FastAPI routes
  data/fixture/    SYNTHETIC development dataset (clearly labelled; not market data)
  scripts/         make_fixture.py, run_desk.py
  tests/           pytest suites
frontend/          Vite + React + TypeScript app (Vercel)
llm_server/        bearer-key proxy, local runner, Cloudflare tunnel
outputs/           committed forecast / portfolio / manipulation / citation / backtest outputs
docs/              architecture, interfaces, guardrails
render.yaml        Render blueprint (backend)
```

## Models, tools and AI-assistant disclosure

- **LLM (optional):** `qwen3:4b` (Alibaba Qwen, Apache-2.0, open weights, Q4_K_M) served by Ollama on the developer's laptop (CPU), reached through an OpenAI-compatible endpoint behind a bearer-key proxy and a Cloudflare tunnel. Temperature 0, JSON-schema constrained output, at most 12 calls per run, at most 300 output tokens per call, and responses cached on disk. **Cost: ₹0.**
- **No LLM is required:** every agent has a deterministic fallback, and the committed `outputs/` are produced in rule-based mode.
- **Numeric model:** L2 logistic (Platt) calibration on cross-sectional price/fundamental features, with priors learned from public NSE price history (see [Data sources](#data-sources)).
- **Libraries:** FastAPI, pydantic, httpx, numpy, pandas, scikit-learn, rank-bm25, pytest, React, Vite, TypeScript.
- **AI coding assistant:** this project was built with **Claude Code** (Anthropic) as the coding assistant: research, design, code generation and tests, under the author's direction and review. This disclosure follows the hackathon rules.

## Data sources

| Data | Where it comes from | Used for | In repo? |
|---|---|---|---|
| **Competition dataset** (anonymised ~50 NSE companies, filings, results, transcripts, macro, feed) | Provided by the organisers (jsmyn.labs). Plugs in through `backend/app/ingest/adapters/` | Every forecast, claim, citation and portfolio weight | Once released |
| **Synthetic development fixture** | Generated by `backend/scripts/make_fixture.py` (seeded, labelled `SYNTHETIC`), shaped like the handbook's description, with planted rumours, fake fraud claims, injections and forensic red flags | Development, tests and demo until the official dataset is released | Yes, `backend/data/fixture/` |
| **Public NSE daily prices**, 53 large caps, 2012–2025 | **Yahoo Finance**, downloaded with the open-source [`yfinance`](https://github.com/ranaroussi/yfinance) library by `backend/scripts/fetch_market_data.py` | Learning **priors** (generic feature weights, calibration slope, base rate) and an honest out-of-sample test. Never used to state facts about dataset companies | No (re-downloadable). Only the learned coefficients are committed: `backend/data/priors/market_priors.json` |

**Rules we follow**
- The organisers clarified that using live/public market data is allowed, and that the handbook's wording on external data was an error on their side. What is forbidden is improperly obtaining confidential company financials. We use only public, freely downloadable prices.
- No attempt is made to de-anonymise the competition's companies or dates. Codes like `Company A17` are used as-is and never matched against public data.
- Every fact stated about a dataset company is cited to a dataset passage.

**What real market data taught the desk.** Feature weights were trained on 2012–2019 and tested walk-forward on 2020–2025 (74 origins, 3,922 forecasts). Neither the learned weights nor research-prior signs beat a constant base rate on Brier (0.2499 vs 0.2496), and out-of-sample IC was about −0.04. The real base rate for beating an equal-weight index over 20 days is **47.7%**, below 50% because of return skew. So the desk gives price signals **zero weight unless the competition dataset's own walk-forward evidence is strong** (IC t ≥ 2 and a bootstrap CI that excludes zero), and keeps probabilities near the base rate. Reproduce with `python scripts/fetch_market_data.py && python scripts/learn_priors.py`.

## Limitations

- Over a 4–8 week sealed window, both Brier and Sharpe are dominated by noise, so the desk deliberately stays close to 50% and close to the benchmark.
- Lexical support checks can miss paraphrase-level hallucination. Claims are built extractively to minimise this, and no NLI model is used, which keeps the deploy light.
- Shock sensitivity uses sector/beta heuristics, not a fitted macro model.
- Hindi read-aloud depends on the browser having a `hi-IN` voice.
- The free Render tier has cold starts of about 30–60 s.

## Risk disclosures

- This is **educational research, not investment advice**. Nothing here is a recommendation to buy, sell or hold any security.
- The author is **not a SEBI-registered research analyst or investment adviser**. The outputs are produced by an automated system on an anonymised, historical, frozen dataset.
- **Paper trading only.** No real money, real orders or brokerage connections are involved.
- Probabilities are uncertain estimates. **Past patterns do not guarantee future results, and no returns are promised.** You can lose money investing in equities.
- Before making any investment decision, consult a SEBI-registered investment adviser and read the company's official filings yourself.

## Documentation

| Document | What it covers |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Run flow, live re-run, LLM usage, deploy topology |
| [`docs/INTERFACES.md`](docs/INTERFACES.md) | Module contracts between the guard, forecast, portfolio, agents and API layers |
| [`docs/GUARDRAILS.md`](docs/GUARDRAILS.md) | Manipulation and prompt-injection defences, and advice boundaries |
| [`llm_server/README.md`](llm_server/README.md) | Running the bearer-key proxy and the Cloudflare tunnel |
| [`render.yaml`](render.yaml) | Render Blueprint for the backend |

## License

MIT. See [LICENSE](LICENSE). This software is for educational research only and is not investment advice.
