# Signal in the Noise · frontend

Vite + React + TypeScript single-page app for the AI research desk. It talks to the FastAPI backend (`backend/`) over JSON.

> Educational research, not investment advice. Paper trading only.

## Develop

```bash
cd frontend
npm install
cp .env.example .env.local        # set VITE_API_BASE_URL to your backend
npm run dev                       # http://localhost:5173
```

For UI-only work without a backend, use `VITE_USE_MOCK=true npm run dev`. Every screen then shows a striped **MOCK DATA** banner and badge. Never set this on Vercel.

## Build

```bash
npm run build      # tsc -b (strict, zero errors) + vite build → dist/
npm run preview
```

## Deploy on Vercel

1. Import the repo in Vercel and set **Root Directory = `frontend`**. The framework preset is Vite (auto-detected).
2. Add the environment variable `VITE_API_BASE_URL=https://<your-render-service>.onrender.com` with no trailing slash.
3. Deploy. `vercel.json` rewrites every non-asset path to `index.html`, so deep links like `/company/Company%20A17` work.
4. On the backend, allow the Vercel origin in CORS.

Render free instances sleep when idle. On load, the app pings `GET /health` with retries and shows "Warming up the desk…" until the server answers. If it never answers, it shows a clear error. It never shows made-up data.

## Screens

| Route | What it shows |
|---|---|
| `/` | Desk: every company with its probability (dot grid + "N in 100"), lean, confidence, quality score and flags. Sortable, searchable, filterable by sector. |
| `/company/:id` | Forecast card (natural-frequency wording, 10×10 dot grid, calibration note), thesis, bull/bear/risk-skeptic claims with citation chips that open a source drawer (exact quote highlight + "Verified quote" badge), what would change my mind, EN/हिंदी explanation with text-to-speech, excluded items. |
| `/flagged` | Screening verdicts with status chips (icon + word), reason, release condition, injection pattern ids. |
| `/portfolio` | Paper positions vs benchmark, cash, sector exposure vs cap, limit checks, stress tests, risk metrics. |
| `/judge` | Judge console: add a feed item (or use one of 3 presets) → `POST /feed` → verdict, before/after probabilities, trade diff, explanation. |
| `/method` | Pipeline, guardrails, models, calibration/backtest from `/meta`, and a synthetic-data banner. |

## API envelope assumptions

Types mirror `backend/app/core/schemas.py` (`src/types.ts`). The parsers in `src/api.ts` accept a few reasonable envelope shapes for the parts that `docs/INTERFACES.md` leaves open:

- `GET /meta` → `{ as_of, synthetic, llm_status | llm:{status, model}, disclaimer, models?: {name: id}, backtest?: { brier, brier_constant, brier_baseline, n, reliability: [{predicted, observed, n}], caveats: [] }, ledger_ok? }`
- `GET /companies` → `[{company, sector}]` or `["Company A1", ...]`
- `GET /forecasts` → `ForecastRecord[]` or `{company: ForecastRecord}`
- `GET /company/{id}` → `{ forecast: ForecastRecord, forensic: ForensicReport, evidence: Evidence[], sector?, excluded?: [ItemVerdict | {verdict, item}] }`
- `GET /passage/{id}` → `{ passage: Passage, doc: {doc_id, doc_type, title, source, date}, context?: {before, after} }`
- `GET /flagged` → `{ verdicts: [ItemVerdict | {verdict, item}], items?: FeedItem[], ledger?: rows[], ledger_ok?, total_items? }`
- `GET /explain/{company}?lang=en|hi` → `{ text }` or a plain string
- `POST /feed` body = `FeedItem` without `item_id` (`added_by: "judge"`) → `RerunResult`
