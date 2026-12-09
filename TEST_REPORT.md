# StockSabha verification report

Measured on 9 December 2026 against the real NSE snapshot (`backend/data/real`, 53 companies) in rule-based mode
(no LLM server), so every number below can be reproduced with `make test` and `make desk`.

## Code checks

| Check | Command | Observed outcome |
|---|---|---|
| Backend tests | `pytest -q --cov=app` | **147 passed**, 92% line coverage (CI fails below 85%) |
| Frontend unit and accessibility tests | `npm test` | **17 passed** (4 files) |
| Browser end-to-end tests (Chromium, real backend) | `npm run e2e` | **10 passed**: first-visit dialog, keyboard skip link, company page with citation drawer and risk meter, full Sabha session, poisoned document and fake fraud rumour leave every forecast unchanged, no horizontal scroll at 320 px on 4 pages; axe WCAG 2.1 AA on each rendered page |
| Python lint (incl. bandit security rules, McCabe complexity ≤ 10, function-size limits, docstrings on every public API) | `ruff check app scripts tests` | 0 findings |
| Python formatting | `ruff format --check app scripts tests` | 75 files formatted |
| Static types | `mypy` | 0 errors in 52 source files |
| TypeScript and React lint (incl. jsx-a11y strict) | `npx eslint . --max-warnings 0` / `tsc -b` | 0 findings, 0 type errors, no `any` and no lint suppressions |
| Python dependency audit | `pip-audit -r requirements.txt` | 0 known vulnerabilities (CI) |
| npm dependency audit | `npm audit` | 0 vulnerabilities |
| Production build | `npm run build` | passes; pages other than the desk are lazy-loaded |
| Refactor safety | every output file before vs after the complexity refactor; synthetic fixture regenerated from its seed; built CSS before vs after splitting the stylesheet | identical (only run id, config hash and timings differ); fixture byte-identical; CSS bundle byte-identical |

All of the above run in GitHub Actions on every push (`.github/workflows/ci.yml`).

## Research quality (`outputs/`)

| Check | Observed outcome |
|---|---|
| Citation audit (`citations_audit.json`) | 441 claims, 383 citations; precision 1.0, support 1.0, coverage 1.0; 0 look-ahead, 0 cross-company, 0 dead links |
| Calibration backtest (`calibration_backtest.md`) | model Brier 0.2491 = constant base rate 0.2491 < always-50% 0.2500. The 90% bootstrap interval includes zero, so **no edge is claimed** and the signal weight is set to 0 by rule |
| Sealed forecast ledger (`forecast_ledger.jsonl`) | hash chain verifies; each forecast carries its resolution date before the outcome exists |
| Feed screening (`manipulation_report.json`) | 549 items: 137 accepted, 363 down-weighted, 35 quarantined, 12 pending verification, 2 dropped |

## Market-shock scenarios (`outputs/shock_demo.json`)

| Scenario | Guard decision | Forecasts changed |
|---|---|---|
| RBI repo-rate hike with an rbi.org.in link | accepted (official, corroborated by 29 sources) | 53 of 53, by rate sensitivity |
| Fake fraud rumour from a new low-follower account | pending verification | 0 |
| Poisoned "exchange filing" with prompt-injection text | dropped (manipulative) | 0 |

## Security behaviour (`backend/tests/test_security.py`, 13 tests)

- Security headers on every response, including errors: CSP, `X-Frame-Options: DENY`, `nosniff`, `no-referrer`, `Cache-Control: no-store`.
- POST bodies over 64 KB return 413; non-JSON POST bodies return 415; unknown fields and out-of-range values return 422.
- Per-client sliding-window rate limits (429 with `Retry-After`) on the routes that do expensive work.
- Admin key compared in constant time; CORS limited to listed origins and GET/POST.

## Accessibility

- Playwright runs axe (WCAG 2 A/AA, 2.1 A/AA) on the live-rendered desk, company, Sabha and Judge pages and the first-visit dialog against the real backend; it caught a 4.47:1 badge contrast that the jsdom tests missed, now fixed.

- axe-core (WCAG 2 A/AA) reports no violations on the desk, company, Sabha, judge and portfolio views, the
  disclaimer dialog and the risk meter (`src/__tests__/a11y.test.tsx`).
- Every colour token pair meets WCAG AA contrast in light and dark themes.
- Skip link, focus-trapped dialogs, keyboard-operable glossary terms, a screen-reader-friendly typewriter and
  `prefers-reduced-motion` support. Primary controls are at least 44 px; inline citation chips at least 24 px.

## Limits of this report

Automated checks are not a WCAG certification, a penetration test or proof of forecasting skill. The backtest
shows no demonstrated edge over the base rate, and the desk says so in its own output. Paper trading only; not
investment advice.

## Added 10 Dec 2026

- **Learned challenger backtest** (`app/forecast/challenger.py`): L2 logistic regression on all composite features, refitted per origin with the same purge, scored on the same 2,067 walk-forward forecasts. Brier 0.2491 vs 0.2491 for the constant base rate; 90% bootstrap CI of the difference [-0.0033, +0.0033]; direction accuracy 53.3%. No demonstrated edge, so it is reported and not used.
- **Live LLM wording on the deployed API (Groq `qwen/qwen3.8-27b`, free tier)**, `GET /sabha/{company}/stream?live=true`: INFY 7 of 11 speeches in the model's words, HDFCBANK 6 of 12, RELIANCE 7 of 12 (before the gate fix: 1 of 11). The Chair's opening and resolution and the Compliance note are templated by design; the rest fall back to templates only when the model states a figure no verified source gave.
