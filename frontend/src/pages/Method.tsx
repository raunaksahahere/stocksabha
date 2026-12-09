import { useApp } from "../context";
import { PageHead } from "../components/bits";
import { fmtDate, fmtInt, of100 } from "../format";
import type { BacktestSummary } from "../types";

const PIPE = [
  { t: "Ingest", d: "Filings, results, transcripts, macro notes, news & social feed. Split into passages with exact character offsets." },
  { t: "Guard", d: "Source tier by type, manipulation score, duplicate/burst checks, prompt-injection scan. Bad items get weight 0." },
  { t: "Numbers", d: "Base rate + price/quality signals → a base probability, shrunk toward history." },
  { t: "Agents", d: "Extractor, then bull, bear and risk-skeptic argue. Claims must cite passages; quotes are attached by code." },
  { t: "Judge", d: "Picks a stance from fixed options. Text can tilt the number only a little (capped)." },
  { t: "Portfolio", d: "Paper weights with position, sector and cash limits; stress tests." },
];

const GUARDS = [
  ["Code attaches every quote", "The model only names passage ids. Code copies the exact text and offsets, so a quote cannot be invented."],
  ["Unmatched claims are ignored", "If a claim's numbers, names or dates are not in the cited passage, it is marked unverified and carries no weight."],
  ["Source credibility from type only", "A post cannot promote itself by claiming to be official. Tier comes from the source type field."],
  ["Prompt injection is data, not orders", "Feed text is wrapped in a random-nonce spotlight, scanned for instruction patterns, and sanitised or dropped."],
  ["Bounded moves", "Probabilities are clipped to a narrow band and text can move them only by a capped amount. One news item cannot swing a forecast."],
  ["Tamper-evident ledger", "Every screening decision is written to a hash-chained log, so verdicts cannot be quietly edited later."],
  ["No look-ahead", "Only passages dated on or before the as-of date can be cited."],
  ["Abstain is allowed", "With too little verified evidence the desk says so instead of guessing."],
];

function ReliabilityPlot({ bt }: { bt: BacktestSummary }) {
  const W = 260;
  const pad = 30;
  const s = (v: number) => pad + v * (W - pad * 2);
  const y = (v: number) => W - s(v);
  const maxN = Math.max(1, ...bt.reliability.map((b) => b.n));
  return (
    <svg viewBox={`0 0 ${W} ${W}`} className="rel-plot" role="img" aria-label="Reliability diagram: predicted probability against observed frequency">
      <rect x={pad} y={pad} width={W - pad * 2} height={W - pad * 2} className="rel-frame" />
      <line x1={s(0)} y1={y(0)} x2={s(1)} y2={y(1)} className="rel-diag" />
      {[0, 0.25, 0.5, 0.75, 1].map((t) => (
        <g key={t}>
          <text x={s(t)} y={W - 10} className="rel-tick" textAnchor="middle">
            {of100(t)}
          </text>
          <text x={12} y={y(t) + 3} className="rel-tick" textAnchor="middle">
            {of100(t)}
          </text>
        </g>
      ))}
      {bt.reliability.map((b, i) => (
        <circle key={i} cx={s(b.predicted)} cy={y(b.observed)} r={3 + 6 * Math.sqrt(b.n / maxN)} className="rel-pt">
          <title>
            Said {of100(b.predicted)}%, happened {of100(b.observed)}% (n={b.n})
          </title>
        </circle>
      ))}
    </svg>
  );
}

export default function Method() {
  const { meta, backend } = useApp();
  const bt = meta?.backtest;
  return (
    <div className="page">
      <PageHead kicker="Method & trust" title="How the desk works, and where it can be wrong">
        An autonomous team of AI agents reads an anonymised dataset (companies appear only as codes like “Company A17”, so no brand fame biases the
        analysis), screens the noise, and gives each company a probability of beating the index over about 4 weeks.
      </PageHead>

      {meta?.synthetic && (
        <div className="banner banner-synthetic inline">
          <strong>SYNTHETIC DATA.</strong> The server reports it is running on a synthetic fixture. Numbers below describe that fixture, not real markets.
        </div>
      )}

      <section className="card">
        <h2>The pipeline</h2>
        <ol className="pipeline">
          {PIPE.map((p, i) => (
            <li key={p.t}>
              <div className="pipe-n">{String(i + 1).padStart(2, "0")}</div>
              <div className="pipe-t">{p.t}</div>
              <p className="small">{p.d}</p>
            </li>
          ))}
        </ol>
      </section>

      <div className="method-grid">
        <section className="card">
          <h2>Guardrails</h2>
          <ul className="guard-list">
            {GUARDS.map(([t, d]) => (
              <li key={t}>
                <strong>{t}.</strong> <span className="muted">{d}</span>
              </li>
            ))}
          </ul>
        </section>

        <div>
          <section className="card">
            <h2>Run status</h2>
            {meta ? (
              <dl className="kv">
                <div>
                  <dt>Data as of</dt>
                  <dd>{fmtDate(meta.as_of) || "—"}</dd>
                </div>
                <div>
                  <dt>Dataset</dt>
                  <dd>{meta.synthetic ? "Synthetic fixture" : "Competition dataset"}</dd>
                </div>
                <div>
                  <dt>Language model mode</dt>
                  <dd>
                    {meta.llm_status}
                    <div className="small muted">
                      {meta.llm_status === "rule-based"
                        ? "LLM offline: deterministic rule-based fallback in use."
                        : meta.llm_status === "cached"
                          ? "Replaying cached model answers."
                          : meta.llm_status === "live"
                            ? "Model answering live."
                            : ""}
                    </div>
                  </dd>
                </div>
                {Object.entries(meta.models).map(([k, v]) => (
                  <div key={k}>
                    <dt>Model ({k})</dt>
                    <dd className="mono small">{v}</dd>
                  </div>
                ))}
                {meta.ledger_ok !== undefined && (
                  <div>
                    <dt>Ledger hash chain</dt>
                    <dd className={meta.ledger_ok ? "t-ok" : "t-bad"}>{meta.ledger_ok ? "✓ intact" : "✗ broken"}</dd>
                  </div>
                )}
              </dl>
            ) : (
              <p className="muted small">{backend === "down" ? "Server unreachable." : "Loading run status…"}</p>
            )}
          </section>

          <section className="card">
            <h2>How sure? Calibration from past tests</h2>
            {bt && (bt.brier != null || bt.reliability.length) ? (
              <>
                <p className="small">
                  Walk-forward backtest on history before the as-of date. Lower Brier score is better; a coin flip scores 0.25.
                </p>
                <dl className="kv">
                  {bt.brier != null && (
                    <div>
                      <dt>Desk Brier score</dt>
                      <dd className="tabnum">{bt.brier.toFixed(4)}</dd>
                    </div>
                  )}
                  {bt.brier_constant != null && (
                    <div>
                      <dt>Always-say-base-rate</dt>
                      <dd className="tabnum">{bt.brier_constant.toFixed(4)}</dd>
                    </div>
                  )}
                  <div>
                    <dt>Coin flip</dt>
                    <dd className="tabnum">{(bt.brier_baseline ?? 0.25).toFixed(4)}</dd>
                  </div>
                  {bt.n != null && (
                    <div>
                      <dt>Forecasts tested</dt>
                      <dd className="tabnum">{fmtInt(bt.n)}</dd>
                    </div>
                  )}
                </dl>
                {bt.reliability.length > 0 && (
                  <figure className="rel-fig">
                    <ReliabilityPlot bt={bt} />
                    <figcaption className="small muted">
                      Each dot: what the desk said (across) vs how often it happened (up). On the diagonal = honest odds. Dot size = number of
                      forecasts.
                    </figcaption>
                  </figure>
                )}
                {bt.caveats.length > 0 && (
                  <ul className="small muted">
                    {bt.caveats.map((c, i) => (
                      <li key={i}>{c}</li>
                    ))}
                  </ul>
                )}
              </>
            ) : (
              <p className="muted small">The server has not published a backtest summary yet, so no calibration numbers are shown.</p>
            )}
          </section>
        </div>
      </div>

      <section className="card">
        <h2>Limitations</h2>
        <ul className="guard-list">
          <li>Forecasts are relative to the index over ~4 weeks. They say nothing about absolute prices.</li>
          <li>Probabilities stay close to 50%: real edges in markets are small. A 58 means “slightly better than a coin flip”, not “likely to win big”.</li>
          <li>Anonymised data hides context a human analyst would use (brand, management history). That is deliberate, but it limits accuracy.</li>
          <li>Rule-based fallbacks keep the desk running when the language model is down; their explanations are simpler.</li>
          <li>This is not SEBI-registered investment advice. Paper trading only.</li>
        </ul>
      </section>
    </div>
  );
}
