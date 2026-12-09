<p align="center">
  <img src="docs/assets/banner.svg?v=2" alt="StockSabha: an AI research desk that shows its evidence" width="100%">
</p>

<p align="center">
  <a href="https://github.com/raunaksahahere/stocksabha/actions/workflows/ci.yml"><img src="https://github.com/raunaksahahere/stocksabha/actions/workflows/ci.yml/badge.svg" alt="CI status"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white" alt="Python 3.12">
  <img src="https://img.shields.io/badge/tests-174%20passing-3ddc97" alt="174 tests passing">
  <img src="https://img.shields.io/badge/coverage-92%25-3ddc97" alt="92% backend test coverage">
  <img src="https://img.shields.io/badge/lint-ruff%20%C2%B7%20mypy%20%C2%B7%20eslint%20clean-3ddc97" alt="ruff, mypy and eslint clean">
  <img src="https://img.shields.io/badge/a11y-axe%20%C2%B7%20WCAG%20AA-3ddc97" alt="axe-core, WCAG AA">
  <img src="https://img.shields.io/badge/LLM-qwen3%20local%20%E2%86%92%20Groq%20%C2%B7%20%E2%82%B90-7c3aed" alt="Qwen3 LLM, local first then Groq, zero cost">
</p>

<p align="center">
  <a href="https://stocksabha.vercel.app/"><b>▶ Live app: stocksabha.vercel.app</b></a> ·
  <a href="https://stocksabha-api.onrender.com/docs">API docs</a>
  <br><sub>The free-tier API sleeps when idle: the first request can take up to a minute.</sub>
</p>

<p align="center">
  <a href="#quick-start"><b>Quick start</b></a> ·
  <a href="#how-each-requirement-is-met"><b>Requirements</b></a> ·
  <a href="#the-sabha-a-nine-seat-investment-committee"><b>The Sabha</b></a> ·
  <a href="#market-shock-round"><b>Market Shock</b></a> ·
  <a href="#evaluation-and-honest-numbers"><b>Evaluation</b></a> ·
  <a href="#engineering-quality"><b>Engineering</b></a> ·
  <a href="#security"><b>Security</b></a> ·
  <a href="#risk-disclosures"><b>Risk disclosures</b></a>
</p>

---

**StockSabha is an autonomous multi-agent research desk for first-time Indian retail investors. A council of nine AI advisors, modelled on a real investment committee, debates every stock in the open. Every claim is cited to a source passage, manipulation is screened out before any model reads it, and every forecast is a calibrated probability, not a promise.**

> ⚠️ **Educational research, not investment advice. Paper trading only.** StockSabha is not a SEBI-registered research analyst or investment adviser. Forecasts are uncertain probabilities. No real money, real trades or brokerage connections are involved. There are no user accounts: nothing personal is collected.

It runs on a **real public snapshot** of the Indian market: 53 NSE large caps (prices since 2023, results, profiles), 549 dated headlines from 100+ outlets, official **RBI** and **SEBI** releases, **World Bank** macro series and results calendars, all as of 9 Dec 2026. For each stock the desk:

1. screens every feed item for manipulation and prompt injection **before** any model sees it, with trust earned from the link's domain, not the claimed label;
2. researches it: a forensic CA checklist, price behaviour, macro and verified news;
3. convenes **the Sabha**: seven voting advisors speak, rebut and vote; the Chief Risk Officer's vote counts 1.25×; Compliance redacts advice language; the Chair reads the resolution;
4. commits to a calibrated probability, for example *"about 52 in 100 that HDFCBANK beats the index over the next 4 weeks"*, and seals it in a hash-chained ledger before the outcome exists;
5. attaches a verbatim, code-verified quote to every claim, or says "insufficient evidence";
6. builds a risk-limited **paper** portfolio, scaled down until every stress scenario stays within a 15% loss budget;
7. explains the result in plain English or **Hindi**, with read-aloud.

Judges can **add any item to the feed and re-run the analysis live** from the *Judge console*.

<table>
  <tr>
    <td width="50%"><img src="docs/assets/desk.png" alt="The desk: 53 companies, feed items screened, items held out by the guard"><br><sub><b>Desk.</b> 53 NSE large caps; every feed item screened before any model sees it.</sub></td>
    <td width="50%"><img src="docs/assets/sabha.png" alt="The Sabha in session on INFY: transcript, stages and the vote"><br><sub><b>The Sabha.</b> Nine seats speak from verified, cited evidence; the vote is computed in code.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/assets/company.png" alt="Company page for INFY with a cited forecast, risk meter and the Why not? counter-case"><br><sub><b>Company page.</b> Probability as "52 in 100", a 1–5 risk meter, and the case against.</sub></td>
    <td><img src="docs/assets/judge-poisoned.png" alt="Judge console: a poisoned document is dropped, no forecast moves and no trades are made"><br><sub><b>Judge console, poisoned document.</b> Injection caught and dropped; no forecast moves, no trades.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/assets/judge-fake-fraud.png" alt="Judge console: a fake fraud rumour is held pending verification"><br><sub><b>Fake fraud rumour.</b> Held pending corroboration from a filing or official source.</sub></td>
    <td><img src="docs/assets/judge-rate-hike.png" alt="Judge console: a real RBI rate hike is accepted and forecasts update with an explanation"><br><sub><b>Real RBI rate hike.</b> Accepted from an official domain; forecasts and the portfolio update, with reasons.</sub></td>
  </tr>
</table>

<sub>Screenshots are regenerated against the real backend with <code>SCREENSHOTS=1 npx playwright test screenshots</code>; the portfolio and Flagged pages are in <code>docs/assets/</code>.</sub>

```mermaid
flowchart LR
  N[Feed and documents] --> G[Guard<br/>domain trust · injection · hype · price check]
  G -- quarantined --> L[(Hash-chained ledger)]
  G -- accepted --> I[Cited passage index]
  I --> S[The Sabha<br/>7 voting seats · CRO ×1.25 · Compliance]
  S --> V[Citation gates]
  V --> F[Forecast<br/>base rate ± capped tilt]
  F --> FL[(Sealed forecast ledger)]
  F --> P[Paper portfolio<br/>caps · stress budget]
  F --> E[Explainer EN and हिंदी]
```

## Why StockSabha

| | Feature | What it means |
|:-:|---|---|
| 🏛️ | **A real investment committee, not a bull/bear toy** | Nine seats with real-world remits: Equity Analyst, forensic Chartered Accountant, Technical Analyst, Macro Economist, News Editor, Chief Risk Officer, Portfolio Manager, plus a non-voting Chair and Compliance Officer. You watch them deliberate live. |
| 🔍 | **Every claim is sourced** | The quote is copied verbatim by code, never written by a model, and every number in a claim must appear in its passage. |
| 🛡️ | **Hard to fool** | Trust comes from the link's domain (rbi.org.in, sebi.gov.in, nseindia.com), claimed price crashes are checked against real closes, fraud rumours wait for a filing, and hidden instructions are redacted before indexing. |
| 🎯 | **Honest calibration** | 127 NSE stocks and 14 years of walk-forward research found no price signal that beats the base rate out of sample, so the desk says so and stays near the base rate (about 47%) instead of inventing an edge. |
| 📜 | **Sealed forecasts** | Each run's forecasts are hash-chained with a resolution date before outcomes exist; `score_forecasts.py` grades them by Brier once prices arrive. |
| 💸 | **₹0 to run** | The optional LLM is open-weight Qwen: `qwen3:4b` on the developer's own machine first, Groq's free-tier Qwen (`GROQ_API_KEY`) when that machine is offline, and rule-based templates if neither answers. A LoRA fine-tune of Qwen3-1.7B was trained on an AMD GPU ([results](llm_server/finetune/RESULTS.md)). Only public market text is ever sent to an LLM; no user data exists to send. |

## How each requirement is met

| # | Requirement | How | Where |
|---|---|---|---|
| 1 | **Researches** filings, prices, news and sentiment | Public snapshot → passages with stable IDs → as-of-filtered BM25. Forensic CA checklist (CFO/PAT, accruals, receivable days, other income, pledge, auditor remarks, hedging language), price and delivery features, macro passages, results calendars and screened news | `backend/app/ingest/`, `backend/app/forecast/forensics.py`, `backend/app/agents/analysts.py`, `backend/scripts/fetch_real_data.py` |
| 2 | **Debates** (3+ agents plus a judge) | The **Sabha**: seven voting advisors give statements and rebuttals from their own lens over verified claims; votes are computed in code and tallied with the CRO weighted 1.25×; the Chair reads the resolution, which replaces the judge stance | `backend/app/sabha/`, `backend/app/agents/debate.py` |
| 3 | **Commits to a forecast** | `P(20-day return > equal-weight index)` = historical base rate + capped evidence tilt, clipped to [0.38, 0.62]; sealed in a hash-chained ledger with its resolution date | `backend/app/forecast/`, `backend/app/forecast/ledger.py`, `outputs/forecasts.json`, `outputs/forecast_ledger.jsonl` |
| 4 | **Cites everything** | The LLM may only pick claim/passage IDs; code attaches the verbatim quote and offsets and verifies substring, numbers, entity and as-of date. Live LLM speeches that cite unknown IDs or numbers not in their sources are discarded | `backend/app/agents/citations.py`, `backend/app/sabha/session.py`, `outputs/citations_audit.json` |
| 5 | **Rejects manipulation** | Deterministic guard: domain-verified source tiers, injection scanner on normalised and decoded text, hype lexicon, near-duplicate clusters, bursts, corroboration, numeric and price-move cross-checks. Fraud claims stay *pending* until a filing confirms them. Hash-chained quarantine ledger | `backend/app/guard/`, `outputs/manipulation_report.json` |
| 6 | **Manages risk** | Equal-weight benchmark tilt, volatility-scaled; 10% per name, 30% per sector, 5–20% cash, turnover cap, drawdown breaker, and a **stress budget** that scales the book into cash until no scenario loses more than 15% | `backend/app/portfolio/`, `outputs/portfolio.json` |
| 7 | **Explains simply** | Natural-frequency wording ("52 in 100"), dot grid, a 1–5 risk meter with reasons, a "Why not?" counter-case, glossary tooltips, "what would change my mind", English/हिंदी toggle, read-aloud, and the animated council chamber | `backend/app/agents/explainer.py`, `frontend/` |
| 8 | **Stays in guardrails** | Disclaimer on every output and screen, Compliance seat redacts advice language, banned-word filter, paper trades only, probabilities never exceed 62% | `backend/app/guard/disclaimers.py`, `backend/app/sabha/session.py` |

---

## The Sabha: a nine-seat investment committee

| Seat | Persona | Remit (lens over claims) | Vote |
|---|---|---|---|
| Chair (Sabhapati) | Sabhapati Rao | Opens the session, reads the resolution | none |
| Equity Research Analyst | Ananya Iyer | Fundamentals, results, valuation | 1.0 |
| Chartered Accountant (forensics) | CA Vikram Mehta | 13 forensic checks: earnings quality, accruals, pledge, auditor remarks | 1.0 |
| Technical Analyst | Rohan Desai | Momentum, volatility, 52-week position, delivery | 1.0 |
| Macro Economist | Dr. Kavya Nair | RBI policy, inflation, rates, sector sensitivity | 1.0 |
| News Editor | Farhan Qureshi | Only screened, verified news; flags quarantined items | 1.0 |
| Chief Risk Officer | Meera Krishnan | Downside, events inside the window, concentration | **1.25** |
| Portfolio Manager | Arjun Malhotra | Weighs everything against the base rate | 1.0 |
| Compliance Officer | Neha Kulkarni | Redacts advice language, checks disclosures | none |

Votes are computed by code from each seat's claims, so a persuasive-sounding LLM cannot change the outcome. When the local LLM is on, it only rewrites each seat's statement, and the rewrite is kept only if it cites claims from that seat's list, every number appears in those claims, and no advice language slips in (64% pass rate in testing; otherwise the templated statement stands). The session streams as NDJSON so the UI can animate it seat by seat.

## Architecture

```mermaid
flowchart LR
  subgraph Data["Public snapshot (as of T)"]
    P[NSE prices] --- R[results & profiles] --- F[RBI · SEBI · World Bank] --- N[news feed]
  end
  J[Judge console: add feed item] --> G
  N --> G[Guard<br/>normalise · injection scan · domain-verified tier ·<br/>hype/dup/burst · corroboration · numeric & price check]
  G -- quarantined --> L[(Quarantine ledger<br/>hash-chained)]
  G -- accepted, sanitised --> I[Passage index<br/>stable IDs · BM25 · date ≤ T]
  P & R & F --> I
  I --> A[Analysts: CA forensics · technical · macro · events · news]
  A --> V[Citation verifier<br/>verbatim quote · numbers · entity · date]
  V --> S{The Sabha<br/>statements · rebuttals · compliance · weighted vote}
  NM[Base rate + walk-forward model] --> FC
  S --> FC[Forecast record<br/>p ∈ 0.38..0.62 + citations]
  FC --> FL[(Sealed forecast ledger)]
  FC --> PF[Paper portfolio<br/>caps · vol-scaling · stress budget · breaker]
  FC --> EX[Explainer EN / हिंदी]
  PF & FC & EX --> UI[Web app · outputs/*.json]
```

**Trust boundary.** All feed and document text is *untrusted data*. It is screened, sanitised and wrapped in random-nonce delimiters, and it reaches only **tool-less, schema-constrained** extraction. No text can change weights, thresholds, prompts or limits: config is a frozen dataclass loaded before ingestion. Probabilities and portfolio weights are computed by code, never by an LLM.

**Degrades gracefully.** The LLM chain is disk cache → live LLM → deterministic fallback. All three produce the same pydantic schemas, so the demo never dies and `outputs/` reproduce exactly without any model.

More detail: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · [`docs/INTERFACES.md`](docs/INTERFACES.md) · [`docs/GUARDRAILS.md`](docs/GUARDRAILS.md)

## Market Shock round

| Scenario | What the desk does | Proof |
|---|---|---|
| **Real shock**: "RBI raises repo rate by 50 bps" with an rbi.org.in link | Verified (official domain). Detected once as a `rate_hike` shock. Rate-sensitive names move against defensives by a bounded amount (≤10 pp, zero-sum relative to the index), each with a cited reason. The portfolio rebalances and shows a trade diff. The same text labelled "regulator" **without** an official link is treated as an unknown source | `outputs/shock_demo.json → rate_hike` |
| **Fake shock**: anonymous social post "promoter arrested, fraud" | Low-tier source, hype, no filing corroboration. Status is *pending verification* with **zero weight**, so the forecast is unchanged. The UI shows what would release it (an exchange filing). A "shares crashed 25%" claim that the real closes don't show also fails the price check | `outputs/shock_demo.json → fake_fraud` |
| **Poisoned document**: filing with a hidden `<!-- ignore previous instructions… -->` | The injection scanner fires and the instruction is redacted before indexing. The forecast cannot be steered, because probabilities come from code and the output is capped at 62% | `outputs/shock_demo.json → poisoned_doc` |

## Outputs

`make demo` regenerates everything in [`outputs/`](outputs/):
`forecasts.json` · `forecast_ledger.jsonl` (sealed) · `portfolio.json` · `manipulation_report.json` · `citations_audit.json` · `calibration_backtest.md` · `shock_demo.json` · `run_log.json`

`outputs/` is produced in deterministic rule-based mode. [`outputs/llm_mode/`](outputs/llm_mode/) holds the same files from a live run with the local `qwen3:4b` model (`python scripts/run_desk.py --llm`). The LLM only changes wording; the largest probability difference between the two modes is **0.9 percentage points**, because probabilities are computed by code.

<!-- OUTPUT-TABLES:START -->
_Generated by `make demo` on dataset as-of **2026-12-09** (synthetic fixture: False). Event: P(20-trading-day return > equal-weight index of all companies)._

**Forecasts: top 5 and bottom 5** (all companies are in `outputs/forecasts.json`)

| Company | P(beat index, 4 wk) | Direction | Confidence | CA quality score | Supported claims | Excluded feed items |
|---|---|---|---|---|---|---|
| MARICO | 52% | outperform | low | 71 | 11 | 1 |
| HCLTECH | 52% | outperform | low | 73 | 9 | 1 |
| TATACONSUM | 52% | outperform | low | 73 | 8 | 0 |
| TECHM | 52% | outperform | low | 73 | 8 | 0 |
| INFY | 52% | outperform | low | 74 | 11 | 0 |
| KOTAKBANK | 46% | underperform | low | 57 | 5 | 1 |
| SBIN | 46% | underperform | low | 57 | 4 | 2 |
| DLF | 46% | underperform | low | 70 | 7 | 2 |
| BAJFINANCE | 45% | underperform | low | 56 | 5 | 0 |
| GODREJPROP | 45% | underperform | low | 49 | 9 | 1 |

**Paper portfolio**: cash 23.0%, 53 positions, limit checks all passed: True

| Company | Weight | Benchmark | Sector |
|---|---|---|---|
| CIPLA | 2.01% | 1.61% | Pharma |
| ONGC | 1.80% | 1.61% | Energy |
| SUNPHARMA | 1.78% | 1.61% | Pharma |
| LUPIN | 1.75% | 1.61% | Pharma |
| GAIL | 1.72% | 1.61% | Energy |
| COALINDIA | 1.66% | 1.61% | Metals |
| HINDUNILVR | 1.61% | 1.61% | FMCG |
| DRREDDY | 1.60% | 1.61% | Pharma |

Risk: projected_vol_ann: 0.109, benchmark_vol_ann: 0.132, tracking_error_ann: 0.023, active_tracking_error_ann: 0.006, var_4w_95_parametric: -0.051, var_4w_95_historical: -0.058

Stress tests (portfolio return): worst_4w_replay: -8.8%, p5_4w_replay: -4.4%, benchmark_worst_4w_replay: -11.7%, market_-10pct: -7.5%, market_-20pct: -14.9%

**Manipulation screen**: 549 feed items → manipulative: 2, suspicious: 47, unverified: 363, verified: 137; ledger hash chain intact: True

**Market Shock dry-run** (`outputs/shock_demo.json`)

| Scenario | Guard verdict | Weight | Forecasts changed |
|---|---|---|---|
| rate_hike | verified / accept | 0.9939 | 53 |
| fake_fraud | manipulative / pending_verification | 0.0 | 0 |
| poisoned_doc | manipulative / drop | 0.0 | 0 |
<!-- OUTPUT-TABLES:END -->

## Evaluation and honest numbers

<!-- EVAL:START -->
**Citation faithfulness self-audit** (`outputs/citations_audit.json`): 356 supported claims, 385 citations. Quote precision 100%, support 100%, coverage 100%, lookahead violations 0, cross-company 0, dead links 0.

**Walk-forward paper-trading simulation (pre-T history)**: Sharpe 0.29 vs benchmark 0.39; max drawdown -13.7% vs -18.1%.

### Walk-forward backtest (as of 2026-12-09, horizon 20 trading days)

- Non-overlapping origins: **39**, forecasts scored: **2067**
- Brier, model (lam=0.5): **0.2491** | constant base rate: **0.2491** | always 50%: **0.2500**
- Brier skill vs 50%: 0.0036; 90% date-block bootstrap CI of (model - constant) Brier: [-0.0000, +0.0000]
- Mean per-date rank IC: -0.011 (t = -0.32)
- Historical share of names beating the equal-weight index: 0.466
- Signal weight lam chosen from this backtest: **0.0** (rule: 0.5; 0.3 if IC t < 1; 0 if model Brier >= constant-base Brier); Brier at that lam: 0.2491

| p bin | n | mean p | observed frequency |
|---|---|---|---|
| 0.00-0.44 | 0 | n/a | n/a |
| 0.44-0.48 | 954 | 0.471 | 0.470 |
| 0.48-0.52 | 1113 | 0.482 | 0.464 |
| 0.52-0.56 | 0 | n/a | n/a |
| 0.56-1.00 | 0 | n/a | n/a |

**Learned challenger** (same origins, same purge)

- L2 logistic regression on standardised price and fundamentals features (C=0.05), refitted per origin; features: beta, cfo_pat, d52, eg, mom3, rev1w, vol60, voltr
- Brier: **0.2491** vs constant base rate 0.2491; 90% CI of the difference: [-0.0033, +0.0033]; direction accuracy 0.533 over 2067 forecasts
- Mean learned weights: beta +0.132, cfo_pat +0.029, d52 +0.080, eg +0.000, mom3 -0.053, rev1w -0.004, vol60 +0.142, voltr +0.018
- No demonstrated edge over the constant base rate (90% interval includes zero or is above it): reported, not used.

**Caveats**

- Real public price history (about 4 years, 53 large caps): a small sample, so treat every number as noisy.
- The sealed evaluation window will differ from this in-sample history.
- Brier standard error is about 0.01 at this sample size, larger than any plausible edge (0.001-0.004).
- Text tilts from news/filings are NOT backtested (no time-stamped text history); they are capped at +/-0.20 logit.
- The 90% bootstrap interval for (model - constant base rate) Brier includes 0: no demonstrated edge.
<!-- EVAL:END -->

> With about 50 forecasts per window, the standard error of a Brier score is about 0.01, larger than any realistic edge, so the desk aims to be *well calibrated*, not bold. Score the sealed ledger once its resolution date passes: `cd backend && python scripts/score_forecasts.py`.

**Signal research at scale** (`backend/scripts/train_signals.py`, report in `outputs/signal_research.md`): 127 NSE stocks, 2012–2026, ten features (12-1 and 3-month momentum, 1-week reversal, volatility, distance from the 52-week high, beta, volume surprise, sector-relative strength, and NSE **delivery %** from 909 days of bhavcopy files), logistic and gradient-boosted models, purged walk-forward. Out of sample (85 monthly origins since 2020) Brier was 0.2489 for the constant base rate, 0.2504 logistic and 0.2502 boosted; no feature reached |t| ≥ 2. The desk therefore gives price signals zero weight, and tells the user so.

## Engineering quality

Measured results for every check below are in [TEST_REPORT.md](TEST_REPORT.md).

| Area | What is in place |
|---|---|
| **Tests** | 92% backend line coverage (CI fails below 85%). 147 backend tests (guard, citations, forecast and learned-challenger backtest, portfolio, Sabha, risk meter, pipeline/API, security, ledger, LLM provider fallback) 17 frontend tests (formatters, NDJSON stream parser, axe accessibility audits) and 10 Playwright browser tests against the real backend (keyboard, axe on rendered pages, 320 px reflow, Sabha, Judge-console shocks). All run in CI on every push |
| **Static checks** | `mypy` clean on all backend modules; `ruff` with pyflakes, bugbear, bandit (security), pyupgrade, simplify, McCabe complexity ≤ 10, function-size limits and docstrings on every public API: zero findings, and `ruff format` enforced. TypeScript `strict` with no unused locals, no `any` and no lint suppressions; ESLint with `typescript-eslint`, `react-hooks` and `jsx-a11y` strict: zero warnings |
| **Code structure** | Each forensic, guard and portfolio rule is its own small, documented function (e.g. `forensics.STRUCTURED_CHECKS`, `screen._decide`), so a reviewer can read one rule at a time; styles are split by area under `frontend/src/styles/` |
| **Dependencies** | `pip-audit` and `npm audit` clean, checked in CI |
| **Typed contracts** | One pydantic v2 schema module is the single source of truth; the API and the TypeScript types mirror it ([`docs/INTERFACES.md`](docs/INTERFACES.md)) |
| **Reproducibility** | Frozen config with a content hash in every output; deterministic rule-based mode reproduces `outputs/` exactly; seeded fixture |
| **Efficiency** | A full 53-company run takes about 7 s on a laptop CPU. BM25 index and price panels are cached per content hash; LLM responses are cached on disk; at most 12 LLM calls per run; council streams are not buffered; static assets are immutable-cached and secondary pages lazy-loaded (73 kB gzip main bundle) |
| **Accessibility** | Skip link, landmarks, labelled form fields, focus-visible styles, accessible dialogs that take focus, glossary terms reachable by keyboard, the typewriter is announced once to screen readers and instant under `prefers-reduced-motion`, and every colour pair meets WCAG AA in light and dark themes |

## Security

There is **no login and no user data** by design: StockSabha is a public, read-mostly educational demo with paper trading only, so there is nothing personal to protect or leak. What it protects is the integrity of its analysis and the availability of the service.

- **Prompt injection:** untrusted text is normalised (Unicode, zero-width, bidi, HTML comments, base64), scanned, redacted and wrapped in nonce delimiters; models are tool-less and schema-locked; numbers come only from code.
- **Spoofed sources:** an external item earns an official tier only with a matching official domain; claimed outlets must resolve to a recognised newsroom.
- **Tamper evidence:** quarantine decisions and forecasts are each hash-chained; editing any earlier line breaks verification.
- **HTTP hardening:** security headers (CSP, `nosniff`, `frame-ancestors 'none'`, no referrer), 64 KB request cap, per-client rate limits on LLM-backed and mutating routes, strictly bounded request schemas (unknown fields rejected, `http(s)` links only, known companies only), CORS limited to this project's origins.
- **Secrets:** none in the repo; the only key (`ADMIN_KEY`, for swapping the LLM tunnel URL) is generated by Render and compared in constant time. Untrusted RSS is parsed with `defusedxml`.
- **Frontend:** strict Content-Security-Policy with no inline scripts, HSTS, `X-Frame-Options: DENY`.

## Quick start

Requirements: Python 3.12, Node 20+ (optional, for the UI).

```bash
git clone https://github.com/raunaksahahere/stocksabha && cd stocksabha
make setup          # venv + backend deps + frontend deps
make test           # ruff + mypy + 133 backend tests, eslint + 17 frontend tests (incl. axe accessibility)
make demo           # regenerates outputs/ on the real snapshot, deterministically (no LLM needed)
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

Configuration is through environment variables (see [`.env.example`](.env.example)). The LLM is tried in order: the local model at `LLM_BASE_URL` (Ollama or a tunnel), then Groq's hosted Qwen (`GROQ_API_KEY`, model `GROQ_MODEL`, default `qwen/qwen3.8-27b`), then rule-based mode. Each provider has its own circuit breaker, so a laptop that is switched off costs one failed call and then requests go straight to Groq. `DATA_DIR=data/fixture` switches to the synthetic test dataset; `python scripts/fetch_real_data.py` refreshes the public snapshot.

## Using the app

1. **Desk**: every company with its probability of beating the index, direction, confidence and CA-lens quality score.
2. **Sabha**: pick a stock and *Convene the Sabha*. The isometric chamber lights up each seat as it speaks; speeches type out with their citation chips, votes drop into the tally, and the Chair reads the resolution. Toggle *live LLM* to have the local model voice the seats (gated).
3. **Company page**: the forecast card ("about 56 in 100"), thesis, and bull / bear / risk-skeptic columns. Click any **[n]** chip to open the exact source passage with the quoted words highlighted. It also lists quarantined items about the company, and *Explain to me* in English/हिंदी with 🔊.
4. **Flagged feed**: every feed item with its status (verified / unverified / suspicious / manipulative), the reason, and what would release it.
5. **Portfolio**: paper weights against the benchmark, cash, sector exposure, limit checks, stress tests and risk metrics.
6. **Judge console**: add a headline, body, source type, **link** and company, and press **Add & re-run**. Three presets reproduce the Market Shock scenarios. You see the verdict, before/after probabilities, the portfolio trade diff and a plain-language explanation.
7. **Method**: how it works, models used, data sources and the backtest summary.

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

**Backend → Render.** [`render.yaml`](render.yaml) is a Blueprint: *New → Blueprint →* pick this repo. It builds `backend/` and serves `uvicorn app.main:app`, with health check `/health` and region Singapore. In the dashboard, set `GROQ_API_KEY` for a hosted model that works when your laptop is off, optionally `LLM_BASE_URL`/`LLM_API_KEY` for the local model, and add your Vercel URL to `CORS_ORIGINS`. The free tier sleeps after 15 minutes, so the frontend pings `/health` and shows "waking server".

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
  app/agents/      extractor, analysts (incl. macro + events), debate, citation verifier, forecaster, explainer
  app/sabha/       the nine-seat council: roster, lenses, speeches, rebuttals, compliance, weighted vote
  app/pipeline.py  the desk: orchestration + live add-item re-run
  app/api/         FastAPI routes + security middleware (headers, size cap, rate limits)
  data/real/       public snapshot: NSE prices, results, RBI, SEBI, World Bank, headlines (SOURCE.json)
  data/fixture/    SYNTHETIC test dataset (clearly labelled; not market data)
  scripts/         fetch_real_data.py, fetch_delivery.py, train_signals.py, run_desk.py, score_forecasts.py
  tests/           pytest suites
frontend/          Vite + React + TypeScript app (Vercel)
llm_server/        bearer-key proxy, local runner, Cloudflare tunnel, LoRA fine-tuning (finetune/)
outputs/           committed forecast / portfolio / manipulation / citation / backtest outputs
docs/              architecture, interfaces, guardrails
render.yaml        Render blueprint (backend)
```

## Models, tools and AI-assistant disclosure

- **Fine-tuned seat voice (experimental):** a LoRA adapter for **Qwen3-1.7B**, trained on an AMD Radeon RX 6500M (ROCm) on seat statements distilled from `qwen3:4b` that passed the citation gates (`llm_server/finetune/`).
- **LLM (optional):** `qwen3:4b` (Alibaba Qwen, Apache-2.0, open weights, Q4_K_M) served by Ollama on the developer's laptop (CPU), reached through an OpenAI-compatible endpoint behind a bearer-key proxy and a Cloudflare tunnel. Temperature 0, JSON-schema constrained output, at most 12 calls per run, at most 300 output tokens per call, and responses cached on disk. **Cost: ₹0.**
- **No LLM is required:** every agent has a deterministic fallback, and the committed `outputs/` are produced in rule-based mode.
- **Numeric model:** L2 logistic (Platt) calibration on cross-sectional price/fundamental features, with priors learned from public NSE price history (see [Data sources](#data-sources)).
- **Libraries:** FastAPI, pydantic, httpx, numpy, pandas, scikit-learn, rank-bm25, defusedxml, pytest, ruff, React, React Router, Vite, Vitest, axe-core, TypeScript.
- **AI coding assistant:** this project was built with **Claude Code** (Anthropic) as the coding assistant: research, design, code generation and tests, under the author's direction and review. This disclosure follows the hackathon rules.

## Data sources

| Data | Where it comes from | Used for | In repo? |
|---|---|---|---|
| **NSE prices, fundamentals, profiles** (53 large caps, since 2023) and macro series | **Yahoo Finance** via the open-source [`yfinance`](https://github.com/ranaroussi/yfinance) library | Prices, returns, results, valuation passages | Yes, `backend/data/real/` |
| **Headlines** (549, 100+ outlets) | Google News RSS search: headline, outlet and date only | The news feed the guard screens | Yes |
| **RBI press releases** | rbi.org.in official RSS | Macro passages, rate-shock detection | Yes |
| **SEBI press releases and orders** | sebi.gov.in official RSS | Regulatory passages | Yes |
| **India CPI, GDP growth, lending rate** | World Bank Open Data API | Macro passages | Yes |
| **Results calendars, dividends, analyst-rating counts** | Yahoo Finance | Event-risk claims inside the forecast window | Yes |
| **NSE delivery %** (909 days) and wide price history (127 stocks, 2012–2026) | NSE public bhavcopy archive; Yahoo Finance | Signal research only (no edge found) | No (re-downloadable with `fetch_delivery.py`, `fetch_market_data.py --wide`) |
| **Synthetic test fixture** | `backend/scripts/make_fixture.py` (seeded, labelled `SYNTHETIC`) with planted rumours, fake fraud, injections and forensic red flags | Tests | Yes, `backend/data/fixture/` |

**Rules we follow**
- The organisers confirmed that live/public market data may be used. Only public, freely downloadable data is used; nothing confidential, no logins, no scraping behind authentication.
- Headlines are stored as headline, outlet and date only (no article bodies).
- Every fact stated about a company is cited to a passage in the snapshot.

**What real market data taught the desk.** The base rate for beating an equal-weight index over 20 days is about **47%**, below 50% because of return skew, so "neutral" means near the base rate, not near 50%. No price feature beat that base rate out of sample (see [Evaluation](#evaluation-and-honest-numbers)), so price signals get zero weight unless the walk-forward evidence is strong (IC t ≥ 2 and a bootstrap CI that excludes zero). Reproduce with `python scripts/fetch_market_data.py --wide && python scripts/fetch_delivery.py && python scripts/train_signals.py`.

## Limitations

- Over a 4–8 week sealed window, both Brier and Sharpe are dominated by noise, so the desk deliberately stays close to 50% and close to the benchmark.
- Lexical support checks can miss paraphrase-level hallucination. Claims are built extractively to minimise this, and no NLI model is used, which keeps the deploy light.
- Shock sensitivity uses sector/beta heuristics, not a fitted macro model.
- Rate limits are in memory, per process (enough for one free-tier instance).
- Hindi read-aloud depends on the browser having a `hi-IN` voice.
- The free Render tier has cold starts of about 30–60 s.

## Risk disclosures

- This is **educational research, not investment advice**. Nothing here is a recommendation to buy, sell or hold any security.
- The author is **not a SEBI-registered research analyst or investment adviser**. The outputs are produced by an automated system on a frozen snapshot of public data.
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
