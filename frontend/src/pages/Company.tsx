import { Link, useParams } from "react-router-dom";
import { getCompany } from "../api";
import { useApp, useResource } from "../context";
import { ActionChip, DotGrid, Empty, ErrorState, Loading, RiskMeter, StatusChip, Term, useT } from "../components/bits";
import { CitationChips, ClaimRow } from "../components/Citations";
import { ExplainPanel } from "../components/ExplainPanel";
import { fmtDate, fmt2, leanLabel, of100 } from "../format";
import type { BacktestSummary, Citation, Claim, ForecastRecord } from "../types";

function calibrationLine(p: number, bt: BacktestSummary | null | undefined): string | null {
  if (!bt || !bt.reliability.length) return null;
  const bin = [...bt.reliability].filter((b) => b.n > 0).sort((a, b) => Math.abs(a.predicted - p) - Math.abs(b.predicted - p))[0];
  if (!bin) return null;
  return `When this desk said about ${of100(bin.predicted)}%, it was right ${of100(bin.observed)} of 100 times in past tests (n=${bin.n}).`;
}

function ForecastCard({ f, sector }: { f: ForecastRecord; sector: string }) {
  const { meta } = useApp();
  const t = useT();
  const k = of100(f.probability);
  const weeks = Math.max(1, Math.round(f.horizon_days / 5));
  const calib = calibrationLine(f.probability, meta?.backtest);
  const nearCoin = f.probability >= 0.4 && f.probability <= 0.65;
  return (
    <section className={`card forecast-card ${f.insufficient_evidence ? "is-abstain" : ""}`} aria-labelledby="fc-h">
      <div className="fc-top">
        <div className="kicker" id="fc-h">
          Forecast · next {weeks} weeks · vs index{sector ? ` · ${sector}` : ""}
        </div>
      </div>
      <div className="fc-body">
        <DotGrid p={f.probability} label={`${k} of 100 dots filled`} />
        <div className="fc-words">
          <div className="fc-big">
            <span className="tabnum">{k}</span>
            <span className="fc-of"> in 100</span>
          </div>
          <p className={`fc-sentence ${t("", "lang-hi")}`}>
            {t(
              <>
                In about <strong>{k} of 100</strong> similar situations, a stock like this{" "}
                <Term tip="Did better than the market benchmark over the same period.">beat the index</Term> over the next {weeks} weeks. In about{" "}
                {100 - k} it did not.
              </>,
              <>
                पिछली 100 ऐसी स्थितियों में से लगभग <strong>{k}</strong> में ऐसा शेयर अगले {weeks} हफ़्तों में इंडेक्स से बेहतर रहा। लगभग {100 - k} में नहीं।
              </>,
            )}
          </p>
          <div className="fc-tags">
            <span className={`lean lean-${f.direction}`}>
              <span aria-hidden="true">{f.direction === "outperform" ? "↗" : f.direction === "underperform" ? "↘" : "→"}</span> Lean:{" "}
              {leanLabel(f.direction)}
            </span>
            <span className={`conf conf-${f.confidence_label}`}>
              <span className="conf-bars" aria-hidden="true">
                <i />
                <i />
                <i />
              </span>
              Confidence: {f.confidence_label}
            </span>
            {f.quality_score != null && (
              <span className="tag">
                <Term tip="0-100 accounting-quality lens from filings and results. Higher means cleaner books.">Quality</Term>{" "}
                {Math.round(f.quality_score)}/100
              </span>
            )}
          </div>
        </div>
      </div>
      {f.insufficient_evidence && (
        <p className="abstain-note">
          <span aria-hidden="true">?</span> Not enough verified evidence. Treat this as unknown; abstaining is a valid answer.
        </p>
      )}
      <p className="fc-disclose">
        {t(
          "A probability from past patterns, not a promise. You can lose money even when odds favour you.",
          "यह सिर्फ़ संभावना है, पक्का वादा नहीं। नुकसान तब भी हो सकता है जब संभावना आपके पक्ष में हो।",
        )}
      </p>
      {nearCoin && <p className="small muted">This is only a small edge over a coin toss.</p>}
      <p className="calib small">
        <span aria-hidden="true">◎</span>{" "}
        {calib ? (
          <>
            {calib} <Link to="/method">How sure?</Link>
          </>
        ) : (
          <>
            Calibration from past tests is not available from the server yet. <Link to="/method">How we measure this</Link>
          </>
        )}
      </p>
      {f.confidence_notes && (
        <ul className="small muted conf-notes">
          {f.confidence_notes
            .split(" | ")
            .filter((n) => n && !(nearCoin && n.startsWith("This is only a small edge")))
            .map((n) => (
              <li key={n}>{n}</li>
            ))}
        </ul>
      )}
      {Object.keys(f.components).length > 0 && (
        <details className="components">
          <summary className="small">How the number was built</summary>
          <ul className="small mono">
            {Object.entries(f.components).map(([k2, v]) => (
              <li key={k2}>
                {k2}: {fmt2(v)}
              </li>
            ))}
          </ul>
          <p className="small muted">Logit units. Base rate from history, plus a capped numeric signal, plus a small capped text tilt.</p>
        </details>
      )}
    </section>
  );
}

function DebateColumn({ title, tip, claims, sign, cls }: { title: string; tip: string; claims: Claim[]; sign: "+" | "−" | "!"; cls: string }) {
  return (
    <div className={`debate-col ${cls}`}>
      <h3>
        <Term tip={tip}>{title}</Term> <span className="muted small">({claims.length})</span>
      </h3>
      {claims.length ? (
        <ul className="claims">
          {claims.map((c) => (
            <ClaimRow key={c.claim_id} claim={c} sign={sign} />
          ))}
        </ul>
      ) : (
        <p className="muted small">No arguments with verifiable sources.</p>
      )}
    </div>
  );
}

export default function Company() {
  const { id = "" } = useParams();
  const company = decodeURIComponent(id);
  const { data, error, loading, reload } = useResource(() => getCompany(company), [company]);

  if (loading && !data) return <Loading text={`Loading ${company}…`} />;
  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!data) return null;
  const { forecast: f, forensic, evidence, excluded, items } = data;
  const verdictIds = new Set(excluded.map((v) => v.item_id));
  const orphanIds = f.excluded_evidence.filter((x) => !verdictIds.has(x));

  return (
    <div className="page">
      <nav className="crumbs small">
        <Link to="/">← Desk</Link>
      </nav>
      <header className="page-head">
        <div className="kicker mono-label">
          <span className="sq" /> Evidence file
        </div>
        <h1 className="two-tone">
          {f.company}
          {data.sector && <span className="tt-grey">{data.sector}</span>}
        </h1>
        <Link className="btn btn-ink" to={`/sabha/${encodeURIComponent(f.company)}`}>
          Convene the Sabha on {f.company} <span aria-hidden="true">→</span>
        </Link>
      </header>

      <div className="co-grid">
        <div className="co-main">
          <ForecastCard f={f} sector={data.sector} />

          <section className="card">
            <h2>Thesis</h2>
            <p className="thesis">
              {f.thesis || <span className="muted">No thesis returned.</span>}{" "}
              {f.citations.length > 0 && <CitationChips citations={f.citations} claimText={f.thesis} />}
            </p>
          </section>

          {(f.why_not?.length ?? 0) > 0 && (
            <section className="card why-not">
              <h2>Why not? The case against this view</h2>
              <p className="small muted">The strongest verified points pointing the other way. Read these before trusting the lean.</p>
              <ul className="flip-list">
                {f.why_not!.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            </section>
          )}

          <section className="card">
            <h2>The debate, by side</h2>
            <p className="small muted">
              The verified claims the Sabha argued over, grouped for and against. Claims marked <span className="t-warn">? unverified</span> could not be
              matched to a source word-for-word and are ignored in the forecast. <Link to={`/sabha/${encodeURIComponent(f.company)}`}>Watch the full session</Link>.
            </p>
            <div className="debate">
              <DebateColumn title="Bull case" tip="Best arguments for the stock." claims={f.bull_case} sign="+" cls="bull" />
              <DebateColumn title="Bear case" tip="Best arguments against the stock." claims={f.bear_case} sign="−" cls="bear" />
              <DebateColumn title="Risk skeptic" tip="Agent that looks for what could go wrong." claims={f.risk_notes} sign="!" cls="risk" />
            </div>
          </section>

          {evidence.length > 0 && (
            <section className="card">
              <h2>News evidence used ({evidence.length})</h2>
              <ul className="claims">
                {evidence.map((e) => (
                  <li key={e.evidence_id} className={`claim ${e.claim.status === "supported" ? "" : "claim-unverified"}`}>
                    <span className="claim-sign" aria-hidden="true">
                      {e.polarity === "positive" ? "+" : e.polarity === "negative" ? "−" : "·"}
                    </span>
                    <span className="claim-text">
                      {e.claim.text} <CitationChips citations={e.claim.citations} claimText={e.claim.text} />
                    </span>
                    <span className="claim-badge small muted">
                      {e.polarity} · {e.magnitude} · credibility {Math.round(e.credibility * 100)}%
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {forensic && forensic.findings.length > 0 && (
            <section className="card">
              <h2>
                Accounting-quality checks{" "}
                {forensic.quality_score != null && <span className="muted small">score {Math.round(forensic.quality_score)}/100</span>}
              </h2>
              <ul className="claims">
                {forensic.findings.map((fd) => {
                  const cites: Citation[] = fd.passage_ids.map((pid) => ({ doc_id: pid.split("#")[0], passage_id: pid, quote: "", char_start: -1, char_end: -1 }));
                  return (
                    <li key={fd.item_id} className="claim">
                      <span className="claim-sign" aria-hidden="true">
                        {fd.direction === "bullish" ? "+" : fd.direction === "bearish" ? "−" : "·"}
                      </span>
                      <span className="claim-text">
                        {fd.text} <CitationChips citations={cites} claimText={fd.text} />
                      </span>
                      <span className="claim-badge small muted">
                        {fd.metric} · severity {fd.severity}/5
                      </span>
                    </li>
                  );
                })}
              </ul>
            </section>
          )}
        </div>

        <aside className="co-side">
          {f.risk_level != null && (
            <section className="card">
              <h2>
                <Term tip="A 1–5 scale built from price swings, market sensitivity, distance from the 52-week high, accounting quality, upcoming results and rumour activity.">
                  Risk meter
                </Term>
              </h2>
              <RiskMeter level={f.risk_level} label={f.risk_label || ""} factors={f.risk_factors ?? []} />
            </section>
          )}
          <section className="card">
            <h2>What would change my mind</h2>
            {f.what_would_change_my_mind.length ? (
              <ol className="flip-list">
                {f.what_would_change_my_mind.map((w, i) => (
                  <li key={i}>{w}</li>
                ))}
              </ol>
            ) : (
              <p className="muted small">No flip conditions returned.</p>
            )}
          </section>

          <ExplainPanel company={f.company} />

          <section className="card excluded-card">
            <h2>
              Excluded for this company <span className="muted small">({excluded.length + orphanIds.length})</span>
            </h2>
            {excluded.length + orphanIds.length === 0 ? (
              <Empty>
                <p className="small muted">No feed items were held out for this company.</p>
              </Empty>
            ) : (
              <ul className="excluded-list">
                {excluded.map((v) => (
                  <li key={v.item_id}>
                    <div className="ex-head">
                      <StatusChip status={v.status} /> <ActionChip action={v.action} />
                    </div>
                    {items[v.item_id] && <p className="ex-headline">“{items[v.item_id].headline}”</p>}
                    <p className="small">{v.reason}</p>
                    {v.injection_hits.length > 0 && <p className="small mono t-bad">patterns: {v.injection_hits.join(", ")}</p>}
                    <p className="small muted mono">
                      {v.item_id}
                      {items[v.item_id]?.ts ? ` · ${fmtDate(items[v.item_id].ts)}` : ""}
                    </p>
                  </li>
                ))}
                {orphanIds.map((x) => (
                  <li key={x}>
                    <span className="chip chip-outline t-bad">⛨ Quarantined</span> <span className="mono small">{x}</span>
                  </li>
                ))}
              </ul>
            )}
            <Link to="/flagged" className="small">
              See all flagged items →
            </Link>
          </section>
        </aside>
      </div>
    </div>
  );
}
