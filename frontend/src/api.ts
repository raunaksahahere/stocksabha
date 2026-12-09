// Typed API client for the FastAPI backend.
// Envelopes are parsed tolerantly (the backend is built in parallel); data is never invented.
import type {
  BacktestSummary,
  CompanyDetail,
  CompanyInfo,
  Evidence,
  FeedItem,
  FlaggedData,
  ForecastRecord,
  ForensicReport,
  ItemVerdict,
  Meta,
  NewFeedItem,
  Passage,
  PassageDetail,
  Portfolio,
  ReliabilityBin,
  RerunResult,
  SabhaEvent,
  SabhaMember,
  SabhaSession,
} from "./types";

export const USE_MOCK = import.meta.env.VITE_USE_MOCK === "true";
export const API_BASE = (import.meta.env.VITE_API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");

export class ApiError extends Error {
  status: number;
  constructor(message: string, status = 0) {
    super(message);
    this.status = status;
  }
}

type Json = Record<string, unknown>;
const isObj = (v: unknown): v is Json => typeof v === "object" && v !== null && !Array.isArray(v);
const arr = <T>(v: unknown): T[] => (Array.isArray(v) ? (v as T[]) : []);
const str = (v: unknown, d = ""): string => (typeof v === "string" ? v : d);
const num = (v: unknown): number | undefined => (typeof v === "number" && isFinite(v) ? v : undefined);

async function request<T>(path: string, init: RequestInit & { timeoutMs?: number } = {}): Promise<T> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), init.timeoutMs ?? 30000);
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      signal: ctrl.signal,
      headers: { Accept: "application/json", ...(init.body ? { "Content-Type": "application/json" } : {}), ...init.headers },
    });
  } catch (e) {
    clearTimeout(timer);
    const aborted = e instanceof DOMException && e.name === "AbortError";
    throw new ApiError(aborted ? "The research desk took too long to respond." : "Could not reach the research desk server.", 0);
  }
  clearTimeout(timer);
  if (!res.ok) {
    let detail = "";
    try {
      const body = await res.json();
      detail = typeof body?.detail === "string" ? body.detail : JSON.stringify(body?.detail ?? body);
    } catch {
      /* ignore */
    }
    throw new ApiError(`Server returned ${res.status}${detail ? `: ${detail}` : ""}`, res.status);
  }
  return (await res.json()) as T;
}

// ───────── mock switch (dev only; lazy-loaded so it never ships in prod paths) ─────────
async function mock() {
  return await import("./mock");
}

// ───────── health / waking server ─────────
export async function pingHealth(timeoutMs = 8000): Promise<boolean> {
  if (USE_MOCK) return true;
  try {
    await request<unknown>("/health", { timeoutMs });
    return true;
  } catch {
    return false;
  }
}

/** Render free tier cold-starts in ~30-60 s. Retry /health until it answers or we give up. */
export async function wakeServer(onAttempt: (attempt: number, max: number) => void, max = 14, gapMs = 5000): Promise<boolean> {
  for (let i = 1; i <= max; i++) {
    onAttempt(i, max);
    if (await pingHealth(i === 1 ? 6000 : 12000)) return true;
    if (i < max) await new Promise((r) => setTimeout(r, gapMs));
  }
  return false;
}

// ───────── normalisers ─────────
function normReliability(v: unknown): ReliabilityBin[] {
  if (Array.isArray(v)) {
    return v
      .map((r) => {
        if (Array.isArray(r)) return { predicted: Number(r[0]), observed: Number(r[1]), n: Number(r[2] ?? 0) };
        if (isObj(r))
          return {
            predicted: num(r.predicted) ?? num(r.mean_pred) ?? num(r.p_mean) ?? num(r.pred) ?? NaN,
            observed: num(r.observed) ?? num(r.freq) ?? num(r.obs) ?? num(r.hit_rate) ?? NaN,
            n: num(r.n) ?? num(r.count) ?? 0,
          };
        return null;
      })
      .filter((r): r is ReliabilityBin => !!r && isFinite(r.predicted) && isFinite(r.observed));
  }
  return [];
}

function normBacktest(v: unknown): BacktestSummary | null {
  if (!isObj(v)) return null;
  return {
    brier: num(v.brier),
    brier_constant: num(v.brier_constant) ?? num(v.constant_brier) ?? num(v.brier_const),
    brier_baseline: num(v.brier_baseline) ?? num(v.baseline_brier) ?? 0.25,
    n: num(v.n),
    reliability: normReliability(v.reliability ?? v.reliability_table),
    caveats: arr<unknown>(v.caveats).map((c) => String(c)),
  };
}

function normMeta(raw: unknown): Meta {
  const r = isObj(raw) ? raw : {};
  const llm = r.llm_status ?? r.llm;
  const models: Record<string, string> = {};
  if (isObj(r.models)) for (const [k, v] of Object.entries(r.models)) models[k] = String(v);
  if (isObj(llm) && typeof llm.model === "string") models.llm = llm.model;
  return {
    as_of: str(r.as_of),
    synthetic: r.synthetic === true,
    llm_status: typeof llm === "string" ? llm : isObj(llm) ? str(llm.status, "unknown") : "unknown",
    disclaimer: str(r.disclaimer),
    models,
    backtest: normBacktest(r.backtest ?? r.calibration),
    ledger_ok: typeof r.ledger_ok === "boolean" ? r.ledger_ok : undefined,
    raw: r,
  };
}

function normForecast(f: Json): ForecastRecord {
  return {
    company: str(f.company),
    horizon_days: num(f.horizon_days) ?? 20,
    event: "outperform_index",
    direction: (f.direction as ForecastRecord["direction"]) ?? "neutral",
    probability: num(f.probability) ?? 0.5,
    confidence_label: (f.confidence_label as ForecastRecord["confidence_label"]) ?? "low",
    thesis: str(f.thesis),
    bull_case: arr(f.bull_case),
    bear_case: arr(f.bear_case),
    risk_notes: arr(f.risk_notes),
    citations: arr(f.citations),
    excluded_evidence: arr(f.excluded_evidence),
    what_would_change_my_mind: arr(f.what_would_change_my_mind),
    confidence_notes: str(f.confidence_notes),
    quality_score: num(f.quality_score) ?? null,
    components: isObj(f.components) ? (f.components as Record<string, number>) : {},
    insufficient_evidence: f.insufficient_evidence === true,
    risk_level: num(f.risk_level) ?? null,
    risk_label: str(f.risk_label),
    risk_factors: arr<string>(f.risk_factors),
    why_not: arr<string>(f.why_not),
    disclaimer: str(f.disclaimer),
    sector: typeof f.sector === "string" ? f.sector : undefined,
  };
}

function itemsMap(v: unknown): Record<string, FeedItem> {
  const out: Record<string, FeedItem> = {};
  if (Array.isArray(v)) for (const it of v) if (isObj(it) && typeof it.item_id === "string") out[it.item_id] = it as unknown as FeedItem;
  if (isObj(v)) for (const [k, it] of Object.entries(v)) if (isObj(it)) out[k] = it as unknown as FeedItem;
  return out;
}

/** Verdict lists may come as bare ItemVerdicts or as {verdict, item} / {..verdict, item} rows. */
function splitVerdicts(v: unknown, items: Record<string, FeedItem>): ItemVerdict[] {
  const out: ItemVerdict[] = [];
  for (const row of arr<unknown>(v)) {
    if (!isObj(row)) continue;
    const verdict = (isObj(row.verdict) ? row.verdict : row) as unknown as ItemVerdict;
    const item = isObj(row.item) ? (row.item as unknown as FeedItem) : null;
    if (item && verdict.item_id) items[verdict.item_id] = item;
    if (typeof verdict.item_id === "string" && typeof verdict.status === "string") {
      out.push({
        ...verdict,
        features: verdict.features ?? {},
        injection_hits: verdict.injection_hits ?? [],
        corroborating_passages: verdict.corroborating_passages ?? [],
        companies: verdict.companies ?? [],
        release_condition: verdict.release_condition ?? "",
      });
    }
  }
  return out;
}

// ───────── endpoints ─────────
export async function getMeta(): Promise<Meta> {
  if (USE_MOCK) return normMeta((await mock()).mockMeta());
  return normMeta(await request<unknown>("/meta"));
}

export async function getCompanies(): Promise<CompanyInfo[]> {
  const raw = USE_MOCK ? await (await mock()).mockCompanies() : await request<unknown>("/companies");
  const list = isObj(raw) ? (raw.companies ?? Object.values(raw)) : raw;
  return arr<unknown>(list)
    .map((c) =>
      typeof c === "string"
        ? { company: c, sector: "" }
        : isObj(c)
          ? { company: str(c.company ?? c.id), sector: str(c.sector), ...(c.name ? { name: str(c.name) } : {}) }
          : null,
    )
    .filter((c): c is CompanyInfo => !!c && !!c.company);
}

export async function getForecasts(): Promise<ForecastRecord[]> {
  const raw = USE_MOCK ? await (await mock()).mockForecasts() : await request<unknown>("/forecasts");
  let list: unknown[] = [];
  if (Array.isArray(raw)) list = raw;
  else if (isObj(raw)) list = Array.isArray(raw.forecasts) ? raw.forecasts : Object.values(isObj(raw.forecasts) ? raw.forecasts : raw);
  return list.filter(isObj).map(normForecast);
}

export async function getCompany(id: string): Promise<CompanyDetail> {
  const raw = USE_MOCK ? await (await mock()).mockCompany(id) : await request<unknown>(`/company/${encodeURIComponent(id)}`);
  if (!isObj(raw)) throw new ApiError("Unexpected response for company.");
  const f = isObj(raw.forecast) ? raw.forecast : isObj(raw.record) ? raw.record : raw;
  const items = itemsMap(raw.items ?? raw.excluded_items);
  const excluded = splitVerdicts(raw.excluded ?? raw.verdicts ?? raw.flagged, items);
  const forecast = normForecast(f);
  return {
    forecast,
    forensic: isObj(raw.forensic) ? (raw.forensic as unknown as ForensicReport) : null,
    evidence: arr<Evidence>(raw.evidence),
    sector: str(raw.sector, forecast.sector ?? ""),
    excluded,
    items,
  };
}

export async function getPassage(id: string): Promise<PassageDetail> {
  const raw = USE_MOCK ? await (await mock()).mockPassage(id) : await request<unknown>(`/passage/${encodeURIComponent(id)}`);
  if (!isObj(raw)) throw new ApiError("Unexpected response for passage.");
  const p = (isObj(raw.passage) ? raw.passage : raw) as unknown as Passage;
  const docRaw = raw.doc ?? raw.document ?? raw.doc_meta;
  const ctx = raw.context;
  let before = "";
  let after = "";
  if (isObj(ctx)) {
    before = str(ctx.before ?? ctx.prev);
    after = str(ctx.after ?? ctx.next);
  } else if (Array.isArray(ctx)) {
    // list of neighbouring passages
    for (const c of ctx) {
      if (!isObj(c)) continue;
      const cs = num(c.char_start) ?? 0;
      if (cs < p.char_start) before += (before ? "\n" : "") + str(c.text);
      else if (cs > p.char_start) after += (after ? "\n" : "") + str(c.text);
    }
  }
  return {
    passage: p,
    doc: isObj(docRaw) ? (docRaw as unknown as PassageDetail["doc"]) : null,
    context_before: before || str(raw.context_before),
    context_after: after || str(raw.context_after),
  };
}

export async function getFlagged(): Promise<FlaggedData> {
  const raw = USE_MOCK ? await (await mock()).mockFlagged() : await request<unknown>("/flagged");
  const r = isObj(raw) ? raw : { verdicts: raw };
  const items = itemsMap(r.items);
  const verdicts = splitVerdicts(r.verdicts ?? r.flagged, items);
  const ledger = r.ledger ?? r.ledger_rows;
  for (const row of arr<unknown>(ledger)) {
    if (isObj(row) && isObj(row.item) && typeof row.item.item_id === "string" && !items[row.item.item_id])
      items[row.item.item_id] = row.item as unknown as FeedItem;
  }
  return {
    verdicts,
    items,
    ledger_rows: Array.isArray(ledger) ? ledger.length : num(ledger) ?? 0,
    ledger_ok: typeof r.ledger_ok === "boolean" ? r.ledger_ok : typeof r.chain_ok === "boolean" ? r.chain_ok : undefined,
    total_items: num(r.total_items) ?? num(r.total),
  };
}

export async function getPortfolio(): Promise<Portfolio> {
  const raw = USE_MOCK ? await (await mock()).mockPortfolio() : await request<unknown>("/portfolio");
  const p = (isObj(raw) && isObj(raw.portfolio) ? raw.portfolio : raw) as Json;
  return {
    as_of: str(p.as_of),
    cash_weight: num(p.cash_weight) ?? 0,
    positions: arr(p.positions),
    constraints: isObj(p.constraints) ? (p.constraints as Record<string, number>) : {},
    risk: isObj(p.risk) ? (p.risk as Record<string, number>) : {},
    stress: isObj(p.stress) ? (p.stress as Record<string, number>) : {},
    limit_checks: isObj(p.limit_checks) ? (p.limit_checks as Record<string, boolean>) : {},
    sectors_inferred: p.sectors_inferred === true,
    disclaimer: str(p.disclaimer),
  };
}

export async function postFeed(item: NewFeedItem): Promise<RerunResult> {
  if (USE_MOCK) return (await mock()).mockPostFeed(item);
  const raw = await request<RerunResult>("/feed", { method: "POST", body: JSON.stringify(item), timeoutMs: 150000 });
  return {
    ...raw,
    changed_companies: raw.changed_companies ?? [],
    portfolio_diff: raw.portfolio_diff ?? [],
    forecasts_before: raw.forecasts_before ?? {},
    forecasts_after: raw.forecasts_after ?? {},
  };
}

export async function getExplain(company: string, lang: "en" | "hi"): Promise<string> {
  const raw = USE_MOCK
    ? await (await mock()).mockExplain(company, lang)
    : await request<unknown>(`/explain/${encodeURIComponent(company)}?lang=${lang}`, { timeoutMs: 60000 });
  if (typeof raw === "string") return raw;
  if (isObj(raw)) return str(raw.text ?? raw.explanation ?? raw.explain);
  return "";
}

// ───────── the StockSabha council ─────────
export async function getSabhaMembers(): Promise<SabhaMember[]> {
  return arr<SabhaMember>(await request<unknown>("/sabha/members"));
}

export async function getSabha(company: string): Promise<SabhaSession> {
  return await request<SabhaSession>(`/sabha/${encodeURIComponent(company)}`);
}

/** Streams a council session (NDJSON). Calls onEvent per line; resolves when the stream ends. */
export async function streamSabha(company: string, live: boolean, onEvent: (e: SabhaEvent) => void, signal?: AbortSignal): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/sabha/${encodeURIComponent(company)}/stream?live=${live}`, { signal, headers: { Accept: "application/x-ndjson" } });
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") return;
    throw new ApiError("Could not reach the research desk server.", 0);
  }
  if (!res.ok || !res.body) throw new ApiError(`Server returned ${res.status}`, res.status);
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i: number;
    while ((i = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, i).trim();
      buf = buf.slice(i + 1);
      if (line) {
        try {
          onEvent(JSON.parse(line) as SabhaEvent);
        } catch {
          /* skip malformed line */
        }
      }
    }
  }
  if (buf.trim()) {
    try {
      onEvent(JSON.parse(buf) as SabhaEvent);
    } catch {
      /* ignore */
    }
  }
}
