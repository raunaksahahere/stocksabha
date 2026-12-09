const nf = new Intl.NumberFormat("en-IN");
const nf1 = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 1, minimumFractionDigits: 1 });
const nf2 = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2, minimumFractionDigits: 2 });
const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });

export const fmtInt = (n: number) => nf.format(Math.round(n));
export const fmt1 = (n: number) => nf1.format(n);
export const fmt2 = (n: number) => nf2.format(n);
export const fmtINR = (n: number) => inr.format(n);
/** 0.0834 -> "8.3%" */
export const pct = (w: number, digits = 1) => `${new Intl.NumberFormat("en-IN", { maximumFractionDigits: digits, minimumFractionDigits: digits }).format(w * 100)}%`;
/** signed percentage-point delta of two probabilities */
export const ppDelta = (a: number, b: number) => {
  const d = Math.round((b - a) * 1000) / 10;
  return `${d > 0 ? "+" : d < 0 ? "−" : "±"}${nf1.format(Math.abs(d))} pts`;
};
export const of100 = (p: number) => Math.round(p * 100);

export function fmtDate(iso: string): string {
  if (!iso) return "";
  const d = new Date(iso.length <= 10 ? `${iso}T00:00:00` : iso);
  if (isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
}

export const humanize = (k: string) => k.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());

export function leanLabel(direction: string): string {
  if (direction === "outperform") return "Mild positive";
  if (direction === "underperform") return "Mild negative";
  return "Neutral";
}

export const SOURCE_LABEL: Record<string, string> = {
  exchange_filing: "Exchange filing",
  regulator: "Regulator",
  company_transcript: "Company transcript",
  newswire: "News wire",
  aggregator: "Aggregator / blog",
  social: "Social media",
  unknown: "Unknown",
};

export const ACTION_LABEL: Record<string, string> = {
  accept: "Accepted",
  downweight: "Down-weighted",
  quarantine: "Quarantined",
  drop: "Dropped",
  sanitise: "Sanitised",
  pending_verification: "Pending verification",
};

export const isExcludedAction = (a: string) => a !== "accept" && a !== "downweight";
