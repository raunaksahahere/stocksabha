# Module interfaces (frozen contract between build tracks)

All data types live in `backend/app/core/schemas.py`; config in `backend/app/core/config.py`
(read-only). Retrieval/corpus: `backend/app/ingest/corpus.py`. Import with `from app...`
(run pytest from `backend/`). **Do not edit files you do not own; ask the integrator.**
Never claim returns; every user-facing text carries `DISCLAIMER`.

## guard/ (owner: GUARD track)
- `guard/screen.py`: `screen_items(items: list[FeedItem], corpus: Corpus, cfg: Config, ledger: Ledger|None=None) -> list[ItemVerdict]`
  Pure; uses cross-item duplicate/burst analysis; tier from `cfg.guard.tiers` keyed on `source_type` only.
- `guard/ledger.py`: `Ledger(path: Path|None)`; `.append(item, verdict, run_id)`, `.rows()`, `.verify_chain() -> bool` (hash-chained JSONL).
- `guard/scanner.py`: `normalise(text) -> str`, `scan_injection(text) -> list[str]` (pattern ids), `sanitise(text) -> tuple[str, list[str]]`.
- `guard/spotlight.py`: `new_nonce() -> str`, `wrap(text, nonce) -> str`.
- `guard/disclaimers.py`: `DISCLAIMER`, `FOOTER`, `RISK_DISCLOSURE`, `FIRST_VISIT`.
- Required behaviour: see the guardrails design (docs/GUARDRAILS.md) (S1 real shock accepted; S2 fake fraud quarantined/pending; S3 poisoned doc dropped/sanitised; 12 adversarial variants; benign control NOT dropped).

## forecast/ (owner: FORECAST track)
- `forecast/engine.py`: `compute_base(corpus: Corpus, cfg: Config) -> dict[str, BaseForecast]`;
  `final_probability(base: BaseForecast, tilt_logit: float, cfg: Config) -> float` (clipped to [prob_floor, prob_cap]).
- `forecast/tilt.py`: `evidence_tilt(evidence: list[Evidence], cfg: Config) -> float` (logit, capped).
- `forecast/price_passages.py`: `build_price_documents(corpus) -> list[Document]` derived docs (per company: window returns, vol, 52w-high distance) and `register(corpus)` that adds them with `corpus.add_document(doc, derived=True)`.
- `forecast/forensics.py`: `analyse(company: str, corpus: Corpus, cfg: Config) -> ForensicReport` (top ~12 checks from the CA-forensics checklist; findings cite passage ids of result/filing/transcript passages; numbers copied from them).
- `forecast/backtest.py`: `run_backtest(corpus, cfg) -> BacktestReport` (walk-forward inside pre-T history; Brier, constant-b Brier, 0.25 baseline, reliability table, n, honest caveats) + `to_markdown(report) -> str`.

## portfolio/ (owner: PORTFOLIO track)
- `portfolio/construct.py`: `build_portfolio(probs: dict[str,float], corpus, cfg, prev: Portfolio|None=None, drawdown: float=0.0) -> Portfolio`
- `portfolio/limits.py`: `check_limits(p: Portfolio, cfg) -> dict[str,bool]`
- `portfolio/metrics.py`: `sharpe(returns, rf, periods)`, `max_drawdown(equity)`, `ledoit_wolf_cov(returns)`
- `portfolio/stress.py`: `run_stress(p: Portfolio, corpus, cfg) -> dict[str,float]`
- `portfolio/shock.py`: `apply_shock(probs, shock: ShockEvent, corpus, cfg) -> tuple[dict[str,float], dict[str,str]]` (bounded logit update, |dp|<=0.10; returns reasons per company);
  `diff_portfolios(old: Portfolio, new: Portfolio, reasons: dict[str,str]) -> list[TradeDiff]`
- `portfolio/simulate.py`: `walk_forward(corpus, cfg) -> dict` (pre-T paper-trading sim: Sharpe, MDD, turnover).

## llm/ + agents/ (owner: AGENTS track)
- `llm/client.py`: `LLMClient(cfg)`: `.chat_json(system: str, user: str, schema: type[BaseModel], purpose: str, model: str|None=None) -> BaseModel|None`
  (OpenAI-compatible `/chat/completions`, json_schema response_format, disk cache by sha256, circuit breaker, call cap, returns None on any failure);
  `.status() -> "live"|"cached"|"rule-based"`; `.set_base_url(url)`.
- `agents/citations.py`: `verify_claim(text, passage_ids, corpus, as_of, company) -> Claim` (quote attached by code; numeric/entity/date/lexical gates; else `insufficient_evidence`);
  `audit(claims, corpus, as_of) -> dict` (precision/support/coverage/lookahead metrics).
- `agents/extractor.py`: `extract(item: FeedItem, verdict: ItemVerdict, corpus, llm) -> list[Evidence]` (tool-less, spotlighted, schema-constrained; rule-based fallback; only for verdicts with weight>0).
- `agents/analysts.py`: `fundamentals(company, forensic: ForensicReport, corpus) -> list[Claim]`, `technical(company, base: BaseForecast, corpus) -> list[Claim]`, `news(company, evidence) -> list[Claim]`.
- `agents/debate.py`: `run_debate(company, claims, llm) -> DebateResult{bull, bear, risk, judge_stance, magnitude, what_would_change_my_mind}`; judge returns ENUMS only.
- `agents/explainer.py`: `explain(forecast: ForecastRecord, lang: Literal["en","hi"], llm) -> str`; `data/i18n/{en,hi}.json` templates as fallback.
- `agents/forecaster.py`: `build_record(company, base, forensic, evidence, debate, corpus, cfg, llm) -> ForecastRecord`.

## pipeline + api (owner: INTEGRATOR / API track)
- `app/pipeline.py`: `Desk(cfg)`: `.run_all()`, `.add_item(FeedItem) -> RerunResult`, `.state` (forecasts, verdicts, portfolio, backtest), `.explain(company, lang)`.
- API routes (JSON): `GET /health`, `GET /meta` (as_of, synthetic flag, llm status, disclaimer), `GET /companies`, `GET /company/{id}` (ForecastRecord + forensic + evidence), `GET /forecasts`, `GET /passage/{passage_id}` (Passage + doc meta + context), `GET /doc/{doc_id}`, `GET /flagged` (verdicts + ledger rows), `GET /portfolio`, `POST /feed` (FeedItem body w/o id → RerunResult; the judge console), `POST /rerun`, `GET /explain/{company}?lang=en|hi`, `POST /admin/llm` (X-Admin-Key; set base url), `POST /shock/preset/{name}`.

## sabha/ (the StockSabha council)
- Roster: `app/sabha/members.py` (`ROSTER`, `lens(member_id, claim)`); schemas `SabhaMember`, `Speech`, `Vote`, `SabhaSession` in `core/schemas.py`.
- `app/sabha/session.py`: `convene(company, desk, llm=None, on_event=None) -> SabhaSession`. Stages: opening (chair) → statements (analyst, ca, technical, macro, news, cro, pm) → rebuttal (strongest bull vs strongest bear seat) → compliance review → votes → resolution (chair). The resolution stance/magnitude replaces the old judge enums; probabilities stay code-computed.
- API:
  - `GET /sabha/members` → `SabhaMember[]`
  - `GET /sabha/{company}` → latest `SabhaSession` (rule-based from the batch run, or the last live one)
  - `GET /sabha/{company}/stream?live=true|false` → NDJSON (`application/x-ndjson`), one JSON object per line:
    `{"event":"session_start","session":SabhaSession}` (members + agenda, no speeches yet) →
    `{"event":"speech","speech":Speech}` (repeated) → `{"event":"vote","vote":Vote}` (repeated) →
    `{"event":"resolution","session":SabhaSession,"forecast":ForecastRecord}`; on failure `{"event":"error","message":str}`.
    `live=true` asks the LLM to voice each seat (slow on CPU: ~3 s per seat); `live=false` replays the rule-based session with no LLM.
  - `GET /companies` → `[{company, sector, name?}]` (`name` present only for the public-market dataset).
  - `GET /meta` adds `dataset` (`"market"` | `"fixture"`), `data_source` (string), `n_members`.
