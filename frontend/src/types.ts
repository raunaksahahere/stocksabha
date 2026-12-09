// TypeScript mirrors of backend/app/core/schemas.py. Keep in sync (additive only).

export const DISCLAIMER = "Educational research, not investment advice. Paper trading only.";

export interface Passage {
  passage_id: string;
  doc_id: string;
  company?: string | null;
  doc_type: string;
  date: string;
  title: string;
  section: string;
  speaker: string;
  char_start: number; // offsets into the DOCUMENT's canonical text
  char_end: number;
  text: string;
  derived: boolean;
}

export interface DocumentMeta {
  doc_id: string;
  doc_type: string;
  company?: string | null;
  date: string;
  title: string;
  source: string;
  source_path?: string;
  text?: string;
}

export interface Citation {
  doc_id: string;
  passage_id: string;
  quote: string;
  char_start: number; // offsets into the DOCUMENT
  char_end: number;
}

export type ClaimStatus = "supported" | "insufficient_evidence" | "unverified";

export interface Claim {
  claim_id: string;
  text: string;
  kind: "fact" | "numeric" | "opinion" | "inference";
  citations: Citation[];
  status: ClaimStatus;
}

export const SOURCE_TYPES = [
  "exchange_filing",
  "regulator",
  "company_transcript",
  "newswire",
  "aggregator",
  "social",
  "unknown",
] as const;
export type SourceType = (typeof SOURCE_TYPES)[number];

export interface FeedItem {
  item_id: string;
  ts: string;
  source_type: SourceType;
  source: string;
  handle_age_days?: number | null;
  followers?: number | null;
  company?: string | null;
  headline: string;
  body: string;
  url?: string | null;
  added_by: "dataset" | "judge";
}

/** What the Judge console sends; the server assigns the id and records the item as added by the judge. */
export type NewFeedItem = Omit<FeedItem, "item_id" | "added_by">;

export type ItemStatus = "verified" | "unverified" | "suspicious" | "manipulative";
export type ItemAction = "accept" | "downweight" | "quarantine" | "drop" | "sanitise" | "pending_verification";

export interface ItemVerdict {
  item_id: string;
  status: ItemStatus;
  action: ItemAction;
  tier: number;
  manipulation_score: number;
  weight: number;
  features: Record<string, number>;
  injection_hits: string[];
  corroborating_passages: string[];
  reason: string;
  release_condition: string;
  companies: string[];
}

export interface Evidence {
  evidence_id: string;
  company: string;
  source_item?: string | null;
  polarity: "positive" | "negative" | "neutral";
  magnitude: "low" | "medium" | "high";
  credibility: number;
  claim: Claim;
}

export interface ForecastRecord {
  company: string;
  horizon_days: number;
  event: "outperform_index";
  direction: "outperform" | "underperform" | "neutral";
  probability: number;
  confidence_label: "low" | "medium" | "high";
  thesis: string;
  bull_case: Claim[];
  bear_case: Claim[];
  risk_notes: Claim[];
  citations: Citation[];
  excluded_evidence: string[];
  what_would_change_my_mind: string[];
  confidence_notes: string;
  quality_score?: number | null;
  components: Record<string, number>;
  insufficient_evidence: boolean;
  risk_level?: number | null;
  risk_label?: string;
  risk_factors?: string[];
  why_not?: string[];
  disclaimer: string;
  // optional extras the API may attach
  sector?: string;
}

export interface Finding {
  item_id: string;
  company: string;
  metric: string;
  value?: number | null;
  severity: number;
  direction: "bullish" | "bearish" | "neutral";
  text: string;
  passage_ids: string[];
  confidence: number;
}

export interface ForensicReport {
  company: string;
  quality_score?: number | null;
  subscores: Record<string, number>;
  findings: Finding[];
  data_coverage: number;
}

export interface PortfolioPosition {
  company: string;
  weight: number;
  benchmark_weight: number;
  sector: string;
  rationale: string;
  risk_note: string;
}

export interface Portfolio {
  as_of: string;
  cash_weight: number;
  positions: PortfolioPosition[];
  constraints: Record<string, number>;
  risk: Record<string, number>;
  stress: Record<string, number>;
  limit_checks: Record<string, boolean>;
  sectors_inferred: boolean;
  disclaimer: string;
}

export interface TradeDiff {
  company: string;
  old_weight: number;
  new_weight: number;
  reason: string;
}

export interface RerunResult {
  added_item: FeedItem;
  verdict: ItemVerdict;
  forecasts_before: Record<string, number>;
  forecasts_after: Record<string, number>;
  changed_companies: string[];
  portfolio_diff: TradeDiff[];
  explanation: string;
  disclaimer: string;
}

// ───────── API envelopes (not in schemas.py; parsed tolerantly in api.ts) ─────────
export interface CompanyInfo {
  company: string;
  sector: string;
  name?: string;
}

export interface ReliabilityBin {
  predicted: number; // mean predicted probability in the bin (0-1)
  observed: number; // observed frequency (0-1)
  n: number;
}

export interface BacktestSummary {
  brier?: number;
  brier_constant?: number;
  brier_baseline?: number; // 0.25 coin flip
  n?: number;
  reliability: ReliabilityBin[];
  caveats: string[];
}

export interface Meta {
  as_of: string;
  synthetic: boolean;
  llm_status: string; // live | cached | rule-based
  disclaimer: string;
  models: Record<string, string>;
  backtest: BacktestSummary | null;
  ledger_ok?: boolean;
  raw: Record<string, unknown>;
}

export interface CompanyDetail {
  forecast: ForecastRecord;
  forensic: ForensicReport | null;
  evidence: Evidence[];
  sector: string;
  excluded: ItemVerdict[]; // verdicts affecting this company
  items: Record<string, FeedItem>;
}

export interface PassageDetail {
  passage: Passage;
  doc: DocumentMeta | null;
  context_before: string;
  context_after: string;
}

export interface FlaggedData {
  verdicts: ItemVerdict[];
  items: Record<string, FeedItem>;
  ledger_rows: number;
  ledger_ok?: boolean;
  total_items?: number;
}

// ───────── the StockSabha council ─────────
export type Stance = "lean_outperform" | "neutral" | "lean_underperform" | "abstain";

export interface SabhaMember {
  member_id: string;
  title: string;
  persona: string;
  mandate: string;
  avatar: string;
  seat: number;
  votes: boolean;
  vote_weight: number;
}

export interface Speech {
  member_id: string;
  stage: "opening" | "statement" | "rebuttal" | "compliance" | "resolution";
  text: string;
  claim_ids: string[];
  citations: Citation[];
  stance: Stance;
  by_llm: boolean;
}

export interface Vote {
  member_id: string;
  stance: Stance;
  conviction: "low" | "medium";
  weight: number;
  reason: string;
}

export interface SabhaSession {
  session_id: string;
  company: string;
  as_of: string;
  agenda: string[];
  members: SabhaMember[];
  speeches: Speech[];
  votes: Vote[];
  tally: Record<string, number>;
  resolution_stance: Stance;
  resolution_magnitude: "low" | "medium";
  resolution: string;
  compliance_passed: boolean;
  compliance_notes: string[];
  probability: number | null;
  llm_used: boolean;
  llm_calls: number;
  disclaimer: string;
}

export type SabhaEvent =
  | { event: "session_start"; session: SabhaSession }
  | { event: "speech"; speech: Speech }
  | { event: "vote"; vote: Vote }
  | { event: "resolution"; session: SabhaSession; forecast: ForecastRecord }
  | { event: "error"; message: string };
