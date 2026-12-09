import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { getCompanies, getForecasts } from "../api";
import { useApp, useResource } from "../context";
import { DotGrid, ErrorState, Loading, PageHead, Term } from "../components/bits";
import IsoChamber from "../components/IsoChamber";
import { fmtDate, leanLabel, of100 } from "../format";
import type { ForecastRecord } from "../types";

type SortKey = "company" | "probability" | "direction" | "confidence" | "quality" | "flags";
const CONF_RANK = { low: 0, medium: 1, high: 2 } as const;
const DIR_RANK = { underperform: 0, neutral: 1, outperform: 2 } as const;
const companyNum = (c: string) => {
  const m = c.match(/([A-Z]+)(\d+)\s*$/);
  return m ? m[1].charCodeAt(0) * 10000 + Number(m[2]) : 0;
};

interface Row extends ForecastRecord {
  sectorName: string;
}

export default function Desk() {
  const { meta } = useApp();
  const nav = useNavigate();
  const { data, error, loading, reload } = useResource(async () => {
    const [forecasts, companies] = await Promise.all([getForecasts(), getCompanies().catch(() => [])]);
    const sectors = new Map(companies.map((c) => [c.company, c.sector]));
    return forecasts.map((f) => ({ ...f, sectorName: f.sector || sectors.get(f.company) || "" })) as Row[];
  });
  const [q, setQ] = useState("");
  const [sector, setSector] = useState("");
  const [attention, setAttention] = useState(false);
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "probability", dir: -1 });

  const sectors = useMemo(() => [...new Set((data ?? []).map((r) => r.sectorName).filter(Boolean))].sort(), [data]);

  const rows = useMemo(() => {
    let r = data ?? [];
    const needle = q.trim().toLowerCase();
    if (needle) r = r.filter((x) => x.company.toLowerCase().includes(needle) || x.sectorName.toLowerCase().includes(needle));
    if (sector) r = r.filter((x) => x.sectorName === sector);
    if (attention) r = r.filter((x) => x.excluded_evidence.length > 0 || x.insufficient_evidence);
    const val = (x: Row): number | string => {
      switch (sort.key) {
        case "company":
          return companyNum(x.company);
        case "probability":
          return x.probability;
        case "direction":
          return DIR_RANK[x.direction] ?? 1;
        case "confidence":
          return CONF_RANK[x.confidence_label] ?? 0;
        case "quality":
          return x.quality_score ?? -1;
        case "flags":
          return x.excluded_evidence.length;
      }
    };
    return [...r].sort((a, b) => {
      const va = val(a);
      const vb = val(b);
      return (va < vb ? -1 : va > vb ? 1 : 0) * sort.dir;
    });
  }, [data, q, sector, attention, sort]);

  const mood = useMemo(() => {
    const all = data ?? [];
    return {
      up: all.filter((f) => f.direction === "outperform").length,
      down: all.filter((f) => f.direction === "underperform").length,
      flat: all.filter((f) => f.direction === "neutral").length,
      flagged: all.reduce((s, f) => s + f.excluded_evidence.length, 0),
    };
  }, [data]);

  const th = (key: SortKey, label: string, cls = "") => {
    const active = sort.key === key;
    return (
      <th className={cls} aria-sort={active ? (sort.dir === 1 ? "ascending" : "descending") : "none"}>
        <button className="th-btn" onClick={() => setSort({ key, dir: active ? (sort.dir === 1 ? -1 : 1) : key === "company" ? 1 : -1 })}>
          {label}
          <span className="sort-ind" aria-hidden="true">
            {active ? (sort.dir === 1 ? "▲" : "▼") : "↕"}
          </span>
        </button>
      </th>
    );
  };

  const spotlight = useMemo(() => {
    const all = data ?? [];
    if (!all.length) return null;
    return [...all].sort((a, b) => Math.abs(b.probability - 0.5) - Math.abs(a.probability - 0.5))[0];
  }, [data]);
  const raw = (meta?.raw ?? {}) as Record<string, unknown>;
  const dataset = raw.dataset === "market" ? "NSE · public market data" : meta?.synthetic ? "Synthetic fixture" : "Dataset";

  return (
    <div className="page">
      <section className="hero">
        <div className="hero-copy">
          <div className="mono-label kicker">
            <span className="sq" /> {dataset}
            {meta?.as_of ? ` · record closed ${fmtDate(meta.as_of)}` : ""}
          </div>
          <h1 className="two-tone hero-title">
            Nine advisors debate every stock.
            <span className="tt-grey">Every claim is on the record.</span>
          </h1>
          <p className="lede">
            StockSabha is an AI research assembly for Indian retail investors. An equity analyst, a forensic CA, a risk officer and six more seats
            argue from verified filings, prices and news. Rumours are quarantined, each sentence links to its source, and the paper portfolio stays
            inside SEBI-style guardrails.
          </p>
          <div className="hero-ctas">
            <Link className="btn btn-ink btn-lg" to={spotlight ? `/sabha/${encodeURIComponent(spotlight.company)}` : "/sabha"}>
              Enter the Sabha <span aria-hidden="true">→</span>
            </Link>
            <a className="btn btn-lg btn-ghost" href="#desk-table">
              Browse all {data?.length ?? ""} forecasts <span aria-hidden="true">↓</span>
            </a>
          </div>
          <dl className="hero-stats">
            <div>
              <dt className="mono-label">Companies</dt>
              <dd>{String(raw.n_companies ?? data?.length ?? "—")}</dd>
            </div>
            <div>
              <dt className="mono-label">Feed items screened</dt>
              <dd>{String(raw.n_feed_items ?? "—")}</dd>
            </div>
            <div>
              <dt className="mono-label">Held out by the guard</dt>
              <dd>{data ? mood.flagged : "—"}</dd>
            </div>
            <div>
              <dt className="mono-label">Council seats</dt>
              <dd>{String(raw.n_members ?? 9)}</dd>
            </div>
          </dl>
        </div>
        <div className="hero-art">
          <IsoChamber />
          {spotlight && (
            <Link className="brief-card" to={`/sabha/${encodeURIComponent(spotlight.company)}`}>
              <div className="brief-top">
                <span className="mono-label">Latest from the floor</span>
                <span className="brief-dots" aria-hidden="true">
                  <i className="on" />
                  <i />
                  <i />
                </span>
              </div>
              <div className="brief-tag">
                <span className="pill">■ {spotlight.sector || spotlight.company}</span>
                <span className="mono-label muted">{meta?.as_of ? fmtDate(meta.as_of) : ""}</span>
              </div>
              <div className="brief-title">
                {spotlight.company}: {of100(spotlight.probability)} in 100 to beat the index. {leanLabel(spotlight.direction)}.
              </div>
              <div className="mono-label brief-link">Watch the council debate ↗</div>
            </Link>
          )}
        </div>
      </section>

      <div id="desk-table" />
      <PageHead kicker={`The desk${meta?.as_of ? ` · as of ${fmtDate(meta.as_of)}` : ""}`} title="Which way is each stock leaning?">
        Every company gets a probability of{" "}
        <Term tip="Did better than the market benchmark over the same period.">beating the index</Term> over the next 4 weeks, with sources you can
        open. These are small edges, not certainties.
      </PageHead>

      {data && (
        <div className="mood-strip">
          <div>
            <span className="mood-num">{mood.up}</span> lean positive
          </div>
          <div>
            <span className="mood-num">{mood.flat}</span> neutral
          </div>
          <div>
            <span className="mood-num">{mood.down}</span> lean negative
          </div>
          <div>
            <span className="mood-num">{mood.flagged}</span> feed items held out
          </div>
          <p className="mood-guard small">Guardrail: rumours and instruction-like text are quarantined before they can move a number.</p>
        </div>
      )}

      <div className="toolbar">
        <label className="search">
          <span className="sr-only">Search companies</span>
          <input type="search" placeholder="Search “A17” or a sector…" value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
        <select value={sector} onChange={(e) => setSector(e.target.value)} aria-label="Filter by sector">
          <option value="">All sectors</option>
          {sectors.map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
        <label className="check">
          <input type="checkbox" checked={attention} onChange={(e) => setAttention(e.target.checked)} /> Needs attention
        </label>
      </div>

      {loading && !data && <Loading />}
      {error && <ErrorState message={error} onRetry={reload} />}
      {data && (
        <div className="table-wrap">
          <table className="desk-table">
            <thead>
              <tr>
                {th("company", "Company")}
                {th("probability", "Chance to beat index", "num")}
                {th("direction", "Lean")}
                {th("confidence", "Confidence")}
                {th("quality", "Quality score", "num hide-sm")}
                {th("flags", "Flags", "num hide-sm")}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.company} onClick={() => nav(`/company/${encodeURIComponent(r.company)}`)} className={r.insufficient_evidence ? "row-dim" : ""}>
                  <td>
                    <Link to={`/company/${encodeURIComponent(r.company)}`} onClick={(e) => e.stopPropagation()} className="co-link">
                      {r.company}
                    </Link>
                    {r.sectorName && <div className="small muted">{r.sectorName}</div>}
                  </td>
                  <td className="num">
                    <div className="prob-cell">
                      <DotGrid p={r.probability} size="sm" />
                      <span>
                        <strong className="tabnum">{of100(r.probability)}</strong>
                        <span className="muted small"> in 100</span>
                      </span>
                    </div>
                  </td>
                  <td>
                    <span className={`lean lean-${r.direction}`}>
                      <span aria-hidden="true">{r.direction === "outperform" ? "↗" : r.direction === "underperform" ? "↘" : "→"}</span>{" "}
                      {leanLabel(r.direction)}
                    </span>
                  </td>
                  <td>
                    <span className={`conf conf-${r.confidence_label}`}>
                      <span className="conf-bars" aria-hidden="true">
                        <i />
                        <i />
                        <i />
                      </span>
                      {r.insufficient_evidence ? "abstain" : r.confidence_label}
                    </span>
                  </td>
                  <td className="num hide-sm tabnum">{r.quality_score == null ? <span className="muted">—</span> : Math.round(r.quality_score)}</td>
                  <td className="num hide-sm tabnum">
                    {r.excluded_evidence.length ? <span className="flag-count">⛨ {r.excluded_evidence.length}</span> : <span className="muted">0</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {!rows.length && <p className="muted pad">No companies match.</p>}
          <p className="small muted pad">
            Showing {rows.length} of {data.length}. Quality score is a 0–100 accounting-quality lens (higher = cleaner books); “—” means too little
            data.
          </p>
        </div>
      )}
    </div>
  );
}
