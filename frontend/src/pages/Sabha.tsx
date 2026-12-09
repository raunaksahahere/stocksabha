// The StockSabha chamber: watch the advisory council deliberate on one company.
// Events stream from the backend (NDJSON) and are revealed at reading pace.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { getCompanies, getSabhaMembers, streamSabha, USE_MOCK } from "../api";
import { useApp } from "../context";
import IsoChamber, { SEAT_HUE } from "../components/IsoChamber";
import { CitationChips } from "../components/Citations";
import { DotGrid } from "../components/bits";
import { fmtDate, of100 } from "../format";
import type { CompanyInfo, ForecastRecord, SabhaEvent, SabhaMember, SabhaSession, Speech, Stance, Vote } from "../types";

const STANCE_TEXT: Record<Stance, string> = {
  lean_outperform: "Lean to outperform",
  lean_underperform: "Lean to underperform",
  neutral: "Stay neutral",
  abstain: "Abstain",
};
const STAGE_TEXT: Record<Speech["stage"], string> = {
  opening: "Opening",
  statement: "Statement",
  rebuttal: "Rebuttal",
  compliance: "Compliance review",
  resolution: "Resolution",
};

type Phase = "idle" | "streaming" | "done" | "error";

const reducedMotion = () => typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

/** Types the statement out visually. Assistive tech gets the whole sentence at once (no per-letter announcements),
 * and users who ask for reduced motion see it instantly. */
function Typewriter({ text, onDone, instant: instantProp }: { text: string; onDone?: () => void; instant?: boolean }) {
  const instant = instantProp || reducedMotion();
  const [n, setN] = useState(instant ? text.length : 0);
  const done = useRef(false);
  const onDoneRef = useRef(onDone);
  useEffect(() => {
    onDoneRef.current = onDone;
  });
  useEffect(() => {
    const finish = () => onDoneRef.current?.();
    if (instant) {
      setN(text.length);
      if (!done.current) {
        done.current = true;
        finish();
      }
      return;
    }
    const step = Math.max(1, Math.round(text.length / 90));
    const t = setInterval(() => {
      setN((k) => {
        const next = Math.min(text.length, k + step);
        if (next >= text.length) {
          clearInterval(t);
          if (!done.current) {
            done.current = true;
            setTimeout(finish, 420);
          }
        }
        return next;
      });
    }, 16);
    return () => clearInterval(t);
  }, [text, instant]);
  return (
    <>
      <span className="sr-only">{text}</span>
      <span aria-hidden="true">
        {text.slice(0, n)}
        {n < text.length && <span className="caret" />}
      </span>
    </>
  );
}

function SpeechCard({ sp, member, instant, onDone, live }: { sp: Speech; member?: SabhaMember; instant: boolean; onDone: () => void; live: boolean }) {
  const hue = SEAT_HUE[sp.member_id] ?? SEAT_HUE.pm;
  return (
    <article className={`speech speech-${sp.stage}`} style={{ ["--seat" as string]: hue.left, ["--seat-light" as string]: hue.top }}>
      <header className="speech-head">
        <span className="seat-swatch" aria-hidden="true">
          {member?.avatar}
        </span>
        <div>
          <div className="speech-who">{member?.persona ?? sp.member_id}</div>
          <div className="speech-title">{member?.title}</div>
        </div>
        <span className="speech-stage">{STAGE_TEXT[sp.stage]}</span>
      </header>
      <p className="speech-text" aria-live={live ? "polite" : undefined}>
        <Typewriter text={sp.text} instant={instant} onDone={onDone} />
      </p>
      {(sp.citations.length > 0 || sp.by_llm) && (
        <footer className="speech-foot">
          {sp.citations.length > 0 && <CitationChips citations={sp.citations} claimText={sp.text} />}
          {sp.by_llm && <span className="tag tag-llm">voiced by local LLM · gated</span>}
        </footer>
      )}
    </article>
  );
}

function Tally({ votes, members }: { votes: Vote[]; members: Map<string, SabhaMember> }) {
  const w = (s: Stance) => votes.filter((v) => v.stance === s).reduce((a, v) => a + v.weight, 0);
  const total = votes.reduce((a, v) => a + v.weight, 0) || 1;
  const parts: [Stance, string][] = [
    ["lean_outperform", "out"],
    ["neutral", "neu"],
    ["lean_underperform", "under"],
    ["abstain", "abs"],
  ];
  return (
    <div className="tally">
      <div className="tally-bar" role="img" aria-label="Weighted vote tally">
        {parts.map(([s, k]) => (w(s) > 0 ? <span key={s} className={`tb tb-${k}`} style={{ flexGrow: w(s) / total }} /> : null))}
      </div>
      <ul className="vote-list">
        {votes.map((v) => {
          const m = members.get(v.member_id);
          return (
            <li key={v.member_id} className="vote-row">
              <span className="seat-dot" style={{ background: SEAT_HUE[v.member_id]?.left }} aria-hidden="true" />
              <span className="vote-who">{m?.title ?? v.member_id}</span>
              <span className={`vote-stance vs-${v.stance}`}>
                {STANCE_TEXT[v.stance]}
                {v.weight !== 1 && <em> ×{v.weight}</em>}
              </span>
              <span className="vote-why">{v.reason}</span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export default function SabhaPage() {
  const { id } = useParams();
  const nav = useNavigate();
  const { meta, backend } = useApp();
  const [companies, setCompanies] = useState<CompanyInfo[]>([]);
  const [members, setMembers] = useState<SabhaMember[]>([]);
  const [company, setCompany] = useState<string>(id ? decodeURIComponent(id) : "");
  const [live, setLive] = useState(false);
  const [phase, setPhase] = useState<Phase>("idle");
  const [err, setErr] = useState("");
  const [session, setSession] = useState<SabhaSession | null>(null);
  const [queue, setQueue] = useState<SabhaEvent[]>([]);
  const [shown, setShown] = useState<Speech[]>([]);
  const [votes, setVotes] = useState<Vote[]>([]);
  const [final, setFinal] = useState<{ session: SabhaSession; forecast: ForecastRecord } | null>(null);
  const [fast, setFast] = useState(false);
  const [busy, setBusy] = useState(false); // a speech is being typed
  const abort = useRef<AbortController | null>(null);
  const railEnd = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (USE_MOCK || backend !== "ready") return;
    getCompanies().then(setCompanies).catch(() => undefined);
    getSabhaMembers().then(setMembers).catch(() => undefined);
  }, [backend]);

  useEffect(() => {
    if (!company && companies.length) setCompany(companies[0].company);
  }, [companies, company]);

  const memberMap = useMemo(() => new Map(members.concat(session?.members ?? []).map((m) => [m.member_id, m])), [members, session]);
  const info = companies.find((c) => c.company === company);

  const convene = useCallback(async () => {
    if (!company) return;
    abort.current?.abort();
    const ctrl = new AbortController();
    abort.current = ctrl;
    setPhase("streaming");
    setErr("");
    setSession(null);
    setQueue([]);
    setShown([]);
    setVotes([]);
    setFinal(null);
    setFast(false);
    setBusy(false);
    nav(`/sabha/${encodeURIComponent(company)}`, { replace: true });
    try {
      await streamSabha(company, live, (e) => setQueue((q) => [...q, e]), ctrl.signal);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
      setPhase("error");
    }
  }, [company, live, nav]);

  // auto-convene when arriving with a company in the URL
  const started = useRef(false);
  useEffect(() => {
    if (!started.current && id && backend === "ready") {
      started.current = true;
      convene();
    }
  }, [id, backend, convene]);

  // reveal queued events at reading pace
  useEffect(() => {
    if (busy || !queue.length) return;
    const e = queue[0];
    const next = () => setQueue((q) => q.slice(1));
    if (e.event === "session_start") {
      setSession(e.session);
      next();
    } else if (e.event === "speech") {
      setShown((s) => [...s, e.speech]);
      setBusy(true);
      next();
    } else if (e.event === "vote") {
      const t = setTimeout(
        () => {
          setVotes((v) => [...v, e.vote]);
          next();
        },
        fast ? 0 : 260,
      );
      return () => clearTimeout(t);
    } else if (e.event === "resolution") {
      setFinal({ session: e.session, forecast: e.forecast });
      setPhase("done");
      next();
    } else if (e.event === "error") {
      setErr(e.message);
      setPhase("error");
      next();
    }
  }, [queue, busy, fast]);

  useEffect(() => {
    if (phase === "streaming" && shown.length > 1) railEnd.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [shown.length, votes.length, phase]);

  const activeSeat = busy && shown.length ? shown[shown.length - 1].member_id : final ? "chair" : null;
  const voteMap = useMemo(() => Object.fromEntries(votes.map((v) => [v.member_id, v.stance])) as Record<string, Stance>, [votes]);
  const stageIdx = final ? 4 : votes.length ? 3 : shown.some((s) => s.stage === "compliance") ? 2 : shown.some((s) => s.stage === "rebuttal") ? 1 : shown.length ? 0 : -1;
  const llmLive = meta?.llm_status === "live";

  return (
    <div className="page sabha-page">
      <section className="sabha-hero">
        <div className="sabha-hero-copy">
          <div className="kicker mono-label">
            <span className="sq" /> Fig. 1 · The Sabha in session{meta?.as_of ? ` · record closed ${fmtDate(meta.as_of)}` : ""}
          </div>
          <h1 className="two-tone">
            {company || "Pick a company"}
            {info?.name && info.name !== company ? <span className="tt-sub"> {info.name}</span> : null}
            <span className="tt-grey">in session.</span>
          </h1>
          <p className="lede">
            Nine AI advisors, modelled on a real investment committee, debate one stock. Each seat may only speak from verified, cited evidence
            in its own remit. Compliance checks every word. The vote nudges the forecast; the probability itself comes from the quant model.
          </p>

          <div className="convene-bar">
            <label className="field">
              <span className="mono-label">Company</span>
              <select value={company} onChange={(e) => setCompany(e.target.value)} disabled={phase === "streaming" && !final}>
                {companies.map((c) => (
                  <option key={c.company} value={c.company}>
                    {c.company}
                    {c.name && c.name !== c.company ? ` · ${c.name}` : ""}
                    {c.sector ? ` · ${c.sector}` : ""}
                  </option>
                ))}
              </select>
            </label>
            <div className="field">
              <span className="mono-label">Voices</span>
              <div className="chips" role="group" aria-label="Voice mode">
                <button className={`chip-btn ${!live ? "on" : ""}`} aria-pressed={!live} onClick={() => setLive(false)}>
                  Replay
                </button>
                <button
                  className={`chip-btn ${live ? "on" : ""}`}
                  aria-pressed={live}
                  onClick={() => setLive(true)}
                  title={llmLive ? "Each seat is voiced by the local LLM (slower)" : "LLM offline: seats fall back to templated statements"}
                >
                  Live LLM {llmLive ? "" : "· offline"}
                </button>
              </div>
            </div>
            <button className="btn btn-ink btn-lg" onClick={convene} disabled={!company || backend !== "ready"}>
              {phase === "streaming" && !final ? "In session…" : final ? "Convene again" : "Convene the Sabha"} <span aria-hidden="true">→</span>
            </button>
          </div>
          {USE_MOCK && <p className="banner inline">The Sabha needs the real backend; mock mode has no council data.</p>}
        </div>
        <div className="sabha-stage">
          <IsoChamber active={activeSeat} votes={voteMap} />
          <ol className="agenda">
            {["Statements", "Rebuttals", "Compliance", "Vote", "Resolution"].map((a, i) => (
              <li key={a} className={i < stageIdx ? "done" : i === stageIdx ? "now" : ""}>
                <span className="mono">{String(i + 1).padStart(2, "0")}</span> {a}
              </li>
            ))}
          </ol>
        </div>
      </section>

      {(session || phase !== "idle") && (
        <section className="sabha-grid">
          <div className="rail">
            <div className="rail-head">
              <span className="mono-label">Transcript</span>
              <span className="mono-label muted">
                {shown.length}/{session ? session.members.length + 3 : "…"} · {live ? "live voices" : "replay"}
              </span>
              {phase === "streaming" && !final && (
                <button className="link-btn small" onClick={() => setFast(true)}>
                  Skip ahead
                </button>
              )}
            </div>
            {shown.map((sp, i) => (
              <SpeechCard
                key={`${i}-${sp.member_id}-${sp.stage}`}
                sp={sp}
                member={memberMap.get(sp.member_id)}
                instant={fast || i < shown.length - 1}
                live={i === shown.length - 1}
                onDone={() => setBusy(false)}
              />
            ))}
            {phase === "streaming" && !final && !busy && (
              <div className="speech speech-wait">
                <span className="pulse-dots" aria-hidden="true">
                  <i />
                  <i />
                  <i />
                </span>{" "}
                {live ? "The next seat is composing (local LLM)…" : "Next speaker…"}
              </div>
            )}
            {err && (
              <div className="banner banner-down" role="alert">
                {err}
              </div>
            )}
            <div ref={railEnd} />
          </div>

          <aside className="sabha-side">
            <div className="panel">
              <div className="panel-head">
                <span className="mono-label">Fig. 2 · The vote</span>
                <span className="mono-label muted">Risk ×1.25</span>
              </div>
              {votes.length ? <Tally votes={votes} members={memberMap} /> : <p className="muted small">Votes are cast after the compliance review.</p>}
            </div>

            {final && (
              <div className={`panel resolution res-${final.session.resolution_stance}`}>
                <div className="panel-head">
                  <span className="mono-label">Fig. 3 · Resolution</span>
                  <span className={`mono-label ${final.session.compliance_passed ? "t-ok" : "t-warn"}`}>
                    {final.session.compliance_passed ? "■ compliance passed" : "■ compliance flags"}
                  </span>
                </div>
                <div className="res-stance">
                  <span className="hl">{STANCE_TEXT[final.session.resolution_stance]}</span>
                  {final.session.resolution_stance !== "neutral" && <span className="muted"> · {final.session.resolution_magnitude} conviction</span>}
                </div>
                <div className="res-prob">
                  <DotGrid p={final.forecast.probability} />
                  <div>
                    <div className="big-num">{of100(final.forecast.probability)}</div>
                    <div className="small muted">in 100 chance to beat the index over 4 weeks (quant model, 38–62 band)</div>
                  </div>
                </div>
                <p className="small">{final.session.resolution}</p>
                <div className="res-actions">
                  <Link className="btn btn-sm" to={`/company/${encodeURIComponent(final.session.company)}`}>
                    Full evidence file →
                  </Link>
                  <Link className="btn btn-sm btn-ghost" to="/judge">
                    Throw a shock at it
                  </Link>
                </div>
                <p className="micro muted">{final.session.disclaimer}</p>
              </div>
            )}

            <div className="panel">
              <div className="panel-head">
                <span className="mono-label">The bench</span>
                <span className="mono-label muted">{memberMap.size || 9} seats</span>
              </div>
              <ul className="bench">
                {[...memberMap.values()]
                  .sort((a, b) => a.seat - b.seat)
                  .map((m) => (
                    <li key={m.member_id} className={activeSeat === m.member_id ? "speaking" : ""}>
                      <span className="seat-dot" style={{ background: SEAT_HUE[m.member_id]?.left }} aria-hidden="true" />
                      <div>
                        <strong>{m.title}</strong> <span className="muted small">· {m.persona}</span>
                        <div className="small muted">{m.mandate}</div>
                      </div>
                    </li>
                  ))}
              </ul>
              <p className="micro muted">Personas are fictional. Roles mirror Indian buy-side investment committees.</p>
            </div>
          </aside>
        </section>
      )}
    </div>
  );
}
