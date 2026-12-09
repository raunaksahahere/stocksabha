import { describe, expect, it } from "vitest";
import { fmtDate, humanize, isExcludedAction, leanLabel, of100, pct, ppDelta } from "../format";

describe("format helpers", () => {
  it("formats percentages in Indian locale", () => {
    expect(pct(0.5234)).toBe("52.3%");
    expect(pct(0.5, 0)).toBe("50%");
    expect(of100(0.476)).toBe(48);
  });

  it("signs percentage-point deltas", () => {
    expect(ppDelta(0.5, 0.53)).toMatch(/^\+/);
    expect(ppDelta(0.53, 0.5)).toMatch(/^[−-]/);
  });

  it("humanizes snake_case keys", () => {
    expect(humanize("rate_hike_proxy")).toBe("Rate Hike Proxy");
  });

  it("treats only accept/downweight as admitted evidence", () => {
    expect(isExcludedAction("accept")).toBe(false);
    expect(isExcludedAction("downweight")).toBe(false);
    for (const a of ["quarantine", "drop", "pending_verification", "sanitise"]) expect(isExcludedAction(a)).toBe(true);
  });

  it("gives every lean a plain-language label", () => {
    for (const d of ["lean_outperform", "neutral", "lean_underperform"]) expect(leanLabel(d).length).toBeGreaterThan(0);
  });

  it("renders ISO dates readably", () => {
    expect(fmtDate("2026-12-09")).toMatch(/2026/);
  });
});
