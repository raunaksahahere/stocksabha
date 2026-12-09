import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { getFlagged } from "../api";
import { useResource } from "../context";
import { ActionChip, ErrorState, Loading, PageHead, StatusChip, Term } from "../components/bits";
import { fmtDate, fmtInt, isExcludedAction, SOURCE_LABEL } from "../format";
import type { ItemStatus } from "../types";

const FILTERS: { key: "all" | "excluded" | ItemStatus; label: string }[] = [
  { key: "excluded", label: "Held out" },
  { key: "all", label: "All" },
  { key: "verified", label: "✓ Verified" },
  { key: "unverified", label: "? Unverified" },
  { key: "suspicious", label: "! Suspicious" },
  { key: "manipulative", label: "⛌ Manipulative" },
];

export default function Flagged() {
  const { data, error, loading, reload } = useResource(getFlagged);
  const [filter, setFilter] = useState<(typeof FILTERS)[number]["key"]>("excluded");
  const [openRaw, setOpenRaw] = useState<string | null>(null);

  const list = useMemo(() => {
    const v = data?.verdicts ?? [];
    const f = filter === "all" ? v : filter === "excluded" ? v.filter((x) => isExcludedAction(x.action) || x.weight === 0) : v.filter((x) => x.status === filter);
    return [...f].sort((a, b) => b.manipulation_score - a.manipulation_score);
  }, [data, filter]);

  const excludedCount = (data?.verdicts ?? []).filter((x) => isExcludedAction(x.action) || x.weight === 0).length;
  const total = data?.total_items ?? data?.verdicts.length ?? 0;

  return (
    <div className="page">
      <PageHead kicker="Flagged feed" title="What we refused to believe, and why">
        Every feed item is screened for source credibility, manipulation patterns and{" "}
        <Term tip="Text trying to trick the AI into obeying it.">prompt injection</Term> before it can touch a forecast.{" "}
        <Term tip="Held out of analysis because it looks unreliable.">Quarantined</Term> items carry zero weight.
      </PageHead>

      {loading && !data && <Loading />}
      {error && <ErrorState message={error} onRetry={reload} />}
      {data && (
        <>
          <div className="counter-strip">
            <div className="counter-big tabnum">
              {fmtInt(excludedCount)} <span className="muted">of {fmtInt(total)}</span>
            </div>
            <div className="small">
              feed items held out of the analysis
              {data.ledger_rows > 0 && (
                <>
                  {" "}
                  · {fmtInt(data.ledger_rows)} rows in the tamper-evident ledger
                  {data.ledger_ok === true && <span className="t-ok"> ✓ hash chain intact</span>}
                  {data.ledger_ok === false && <span className="t-bad"> ⛌ hash chain broken</span>}
                </>
              )}
            </div>
          </div>
          <div className="filter-row" role="group" aria-label="Filter by status">
            {FILTERS.map((f) => (
              <button key={f.key} className={`pill ${filter === f.key ? "on" : ""}`} aria-pressed={filter === f.key} onClick={() => setFilter(f.key)}>
                {f.label}
              </button>
            ))}
          </div>
          <ul className="verdict-list">
            {list.map((v) => {
              const item = data.items[v.item_id];
              return (
                <li key={v.item_id} className={`verdict-card st-${v.status}`}>
                  <div className="vc-head">
                    <StatusChip status={v.status} />
                    <ActionChip action={v.action} />
                    <span className="small muted mono">{v.item_id}</span>
                    {item?.added_by === "judge" && <span className="tag">added by judge</span>}
                  </div>
                  {item && (
                    <p className="vc-headline">
                      “{item.headline || item.body.slice(0, 120)}”
                      <span className="small muted">
                        {" "}
                        · {SOURCE_LABEL[item.source_type] ?? item.source_type}
                        {item.source ? ` · ${item.source}` : ""}
                        {item.ts ? ` · ${fmtDate(item.ts)}` : ""}
                      </span>
                    </p>
                  )}
                  <p className="vc-reason">
                    <strong>Why:</strong> {v.reason}
                  </p>
                  {v.release_condition && (
                    <p className="small">
                      <strong>Would be released if:</strong> {v.release_condition}
                    </p>
                  )}
                  {v.injection_hits.length > 0 && (
                    <p className="small">
                      <strong>Injection patterns:</strong>{" "}
                      {v.injection_hits.map((h) => (
                        <code key={h} className="pattern">
                          {h}
                        </code>
                      ))}
                    </p>
                  )}
                  <div className="vc-meters small">
                    <span>
                      Source credibility <span className="tabnum">{Math.round(v.tier * 100)}%</span>
                    </span>
                    <span>
                      Manipulation score <span className="tabnum">{Math.round(v.manipulation_score * 100)}%</span>
                    </span>
                    <span>
                      Forecast weight <span className="tabnum">{v.weight.toFixed(2)}</span>
                    </span>
                    {v.companies.length > 0 && (
                      <span>
                        Affects{" "}
                        {v.companies.map((c, i) => (
                          <span key={c}>
                            {i > 0 && ", "}
                            <Link to={`/company/${encodeURIComponent(c)}`}>{c}</Link>
                          </span>
                        ))}
                      </span>
                    )}
                  </div>
                  {item?.body && (
                    <>
                      <button className="link-btn small" onClick={() => setOpenRaw(openRaw === v.item_id ? null : v.item_id)} aria-expanded={openRaw === v.item_id}>
                        {openRaw === v.item_id ? "Hide raw text" : "See raw text (sandboxed)"}
                      </button>
                      {openRaw === v.item_id && (
                        <pre className="raw-text" aria-label="Raw item text, displayed as inert data">
                          {item.body}
                        </pre>
                      )}
                    </>
                  )}
                </li>
              );
            })}
          </ul>
          {!list.length && <p className="muted">Nothing in this category.</p>}
        </>
      )}
    </div>
  );
}
