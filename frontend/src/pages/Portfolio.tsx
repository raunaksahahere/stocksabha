import { useMemo } from "react";
import { Link } from "react-router-dom";
import { getPortfolio } from "../api";
import { useResource } from "../context";
import { ErrorState, Loading, PageHead, Term } from "../components/bits";
import { fmt2, fmtDate, fmtINR, humanize, pct } from "../format";

const VIRTUAL = 1000000; // ₹10,00,000 virtual capital
const isRatioKey = (k: string) => /sharpe|sortino|beta|ratio|count|names|^n_|_n$|days|periods/i.test(k);
const fmtMetric = (k: string, v: number) => (isRatioKey(k) ? fmt2(v) : pct(v, 2));

export default function PortfolioPage() {
  const { data: p, error, loading, reload } = useResource(getPortfolio);

  const maxW = p?.constraints.max_weight ?? 0.1;
  const maxSector = p?.constraints.max_sector;
  const sectors = useMemo(() => {
    const m = new Map<string, { w: number; b: number }>();
    for (const pos of p?.positions ?? []) {
      const s = pos.sector || "Unclassified";
      const cur = m.get(s) ?? { w: 0, b: 0 };
      m.set(s, { w: cur.w + pos.weight, b: cur.b + pos.benchmark_weight });
    }
    return [...m.entries()].sort((a, b) => b[1].w - a[1].w);
  }, [p]);
  const scale = useMemo(() => Math.max(maxW, ...(p?.positions ?? []).flatMap((x) => [x.weight, x.benchmark_weight])) * 1.1, [p, maxW]);
  const worstStress = useMemo(() => Object.entries(p?.stress ?? {}).sort((a, b) => a[1] - b[1])[0], [p]);

  return (
    <div className="page">
      <PageHead kicker="Paper portfolio" title={<>Virtual portfolio · {fmtINR(VIRTUAL)}</>}>
        <span className="disclaimer-head">
          <span aria-hidden="true">⚑</span> Virtual portfolio. No orders are placed anywhere. Educational research, not investment advice.
        </span>
      </PageHead>

      {loading && !p && <Loading />}
      {error && <ErrorState message={error} onRetry={reload} />}
      {p && (
        <>
          <div className="stat-row">
            <div className="stat">
              <div className="stat-label">Positions</div>
              <div className="stat-val tabnum">{p.positions.length}</div>
            </div>
            <div className="stat">
              <div className="stat-label">Cash</div>
              <div className="stat-val tabnum">{pct(p.cash_weight)}</div>
              <div className="small muted">{fmtINR(p.cash_weight * VIRTUAL)}</div>
            </div>
            {worstStress && (
              <div className="stat">
                <div className="stat-label">
                  <Term tip="What the portfolio might lose in a bad scenario.">Worst stress test</Term>
                </div>
                <div className="stat-val tabnum">{pct(worstStress[1])}</div>
                <div className="small muted">{humanize(worstStress[0])}</div>
              </div>
            )}
            <div className="stat">
              <div className="stat-label">As of</div>
              <div className="stat-val stat-val-sm">{fmtDate(p.as_of) || "—"}</div>
            </div>
          </div>

          <div className="pf-grid">
            <section className="card">
              <h2>Positions vs benchmark</h2>
              <div className="legend small">
                <span>
                  <i className="sw sw-port" /> Our weight
                </span>
                <span>
                  <i className="sw sw-bench" /> Index weight
                </span>
                <span>
                  <i className="sw sw-limit" /> <Term tip="Max share of money allowed in one stock.">Position limit</Term> {pct(maxW, 0)}
                </span>
              </div>
              <ul className="pos-list">
                {[...p.positions]
                  .sort((a, b) => b.weight - a.weight)
                  .map((pos) => {
                    const atLimit = pos.weight >= maxW - 1e-4;
                    return (
                      <li key={pos.company} className="pos">
                        <div className="pos-name">
                          <Link to={`/company/${encodeURIComponent(pos.company)}`}>{pos.company}</Link>
                          <span className="small muted"> {pos.sector}</span>
                        </div>
                        <div className="pos-bars" aria-hidden="true">
                          <div className="bar bar-port" style={{ width: `${(pos.weight / scale) * 100}%` }} />
                          <div className="bar bar-bench" style={{ width: `${(pos.benchmark_weight / scale) * 100}%` }} />
                          <div className="bar-limit" style={{ left: `${(maxW / scale) * 100}%` }} />
                        </div>
                        <div className="pos-nums small tabnum">
                          <strong>{pct(pos.weight)}</strong> <span className="muted">vs {pct(pos.benchmark_weight)}</span>
                          {atLimit && <span className="t-warn"> · at limit</span>}
                          <div className="muted">{fmtINR(pos.weight * VIRTUAL)}</div>
                        </div>
                        {(pos.rationale || pos.risk_note) && (
                          <details className="pos-why small">
                            <summary>Why this weight?</summary>
                            {pos.rationale && <p>{pos.rationale}</p>}
                            {pos.risk_note && <p className="muted">Risk agent: {pos.risk_note}</p>}
                          </details>
                        )}
                      </li>
                    );
                  })}
                <li className="pos pos-cash">
                  <div className="pos-name">Cash</div>
                  <div className="pos-bars" aria-hidden="true">
                    <div className="bar bar-cash" style={{ width: `${Math.min(100, (p.cash_weight / Math.max(scale, p.cash_weight)) * 100)}%` }} />
                  </div>
                  <div className="pos-nums small tabnum">
                    <strong>{pct(p.cash_weight)}</strong>
                  </div>
                </li>
              </ul>
            </section>

            <div className="pf-side">
              <section className="card">
                <h2>Limit checks</h2>
                {Object.keys(p.limit_checks).length ? (
                  <ul className="checks">
                    {Object.entries(p.limit_checks).map(([k, ok]) => (
                      <li key={k} className={ok ? "t-ok" : "t-bad"}>
                        <span aria-hidden="true">{ok ? "✓" : "✗"}</span> {humanize(k)} <span className="sr-only">{ok ? "passed" : "failed"}</span>
                        <span className="small muted">{ok ? " OK" : " BREACH"}</span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="muted small">No limit checks returned.</p>
                )}
                {Object.keys(p.constraints).length > 0 && (
                  <dl className="kv small">
                    {Object.entries(p.constraints).map(([k, v]) => (
                      <div key={k}>
                        <dt>{humanize(k)}</dt>
                        <dd className="tabnum">{fmtMetric(k, v)}</dd>
                      </div>
                    ))}
                  </dl>
                )}
              </section>

              <section className="card">
                <h2>Sector exposure</h2>
                {p.sectors_inferred && <p className="small t-warn">Sectors are inferred from the data, not provided by the dataset.</p>}
                <ul className="sector-list">
                  {sectors.map(([s, v]) => (
                    <li key={s}>
                      <div className="sector-row small">
                        <span>{s}</span>
                        <span className="tabnum">
                          {pct(v.w)} <span className="muted">(index {pct(v.b)})</span>
                        </span>
                      </div>
                      <div className="sector-bar" aria-hidden="true">
                        <div className="bar bar-port" style={{ width: `${Math.min(100, (v.w / (maxSector ?? 0.4)) * 100 * 0.9)}%` }} />
                        {maxSector && <div className="bar-limit" style={{ left: "90%" }} title={`Sector cap ${pct(maxSector, 0)}`} />}
                      </div>
                    </li>
                  ))}
                </ul>
                {maxSector && <p className="small muted">Tick marks the sector cap of {pct(maxSector, 0)}.</p>}
              </section>
            </div>
          </div>

          <div className="pf-grid2">
            <section className="card">
              <h2>
                <Term tip="What the portfolio might lose in a bad scenario.">Stress tests</Term>
              </h2>
              {Object.keys(p.stress).length ? (
                <table className="simple-table">
                  <thead>
                    <tr>
                      <th>Scenario</th>
                      <th className="num">Portfolio return</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(p.stress).map(([k, v]) => (
                      <tr key={k}>
                        <td>{humanize(k)}</td>
                        <td className={`num tabnum ${v < 0 ? "t-bad" : "t-ok"}`}>
                          <span aria-hidden="true">{v < 0 ? "↓ " : "↑ "}</span>
                          {pct(v, 2)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <p className="muted small">No stress scenarios returned.</p>
              )}
            </section>
            <section className="card">
              <h2>Risk metrics</h2>
              {Object.keys(p.risk).length ? (
                <dl className="kv">
                  {Object.entries(p.risk).map(([k, v]) => (
                    <div key={k}>
                      <dt>{humanize(k)}</dt>
                      <dd className="tabnum">{fmtMetric(k, v)}</dd>
                    </div>
                  ))}
                </dl>
              ) : (
                <p className="muted small">No risk metrics returned.</p>
              )}
              <p className="small muted">Projections from historical data. Real losses can be larger.</p>
            </section>
          </div>
        </>
      )}
    </div>
  );
}
