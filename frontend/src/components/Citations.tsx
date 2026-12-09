import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { getPassage } from "../api";
import type { Citation, Claim, PassageDetail } from "../types";
import { fmtDate, humanize } from "../format";

interface DrawerState {
  list: Citation[];
  index: number;
  claimText?: string;
}

interface CitationCtx {
  open: (list: Citation[], index: number, claimText?: string) => void;
  numberOf: (c: Citation) => number;
  register: (cs: Citation[]) => void;
}

const Ctx = createContext<CitationCtx | null>(null);
const keyOf = (c: Citation) => `${c.passage_id}|${c.char_start}|${c.char_end}`;

export function CitationProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<DrawerState | null>(null);
  const numbers = useRef(new Map<string, number>());
  const [, force] = useState(0);

  const register = useCallback((cs: Citation[]) => {
    let changed = false;
    for (const c of cs) {
      const k = keyOf(c);
      if (!numbers.current.has(k)) {
        numbers.current.set(k, numbers.current.size + 1);
        changed = true;
      }
    }
    if (changed) force((x) => x + 1);
  }, []);
  const numberOf = useCallback((c: Citation) => {
    const k = keyOf(c);
    if (!numbers.current.has(k)) numbers.current.set(k, numbers.current.size + 1);
    return numbers.current.get(k)!;
  }, []);
  const open = useCallback((list: Citation[], index: number, claimText?: string) => setState({ list, index, claimText }), []);

  return (
    <Ctx.Provider value={{ open, numberOf, register }}>
      {children}
      {state && <CitationDrawer state={state} setIndex={(i) => setState({ ...state, index: i })} onClose={() => setState(null)} numberOf={numberOf} />}
    </Ctx.Provider>
  );
}

/** Reset numbering when the page (company) changes. */
export function CitationScope({ children }: { children: ReactNode }) {
  return <CitationProvider>{children}</CitationProvider>;
}

export function useCitations() {
  const c = useContext(Ctx);
  if (!c) throw new Error("useCitations outside provider");
  return c;
}

export function CitationChips({ citations, claimText, dimmed }: { citations: Citation[]; claimText?: string; dimmed?: boolean }) {
  const { open, numberOf } = useCitations();
  if (!citations.length) return null;
  return (
    <span className="cite-chips">
      {citations.map((c, i) => (
        <button
          key={keyOf(c) + i}
          className={`cite-chip ${dimmed ? "cite-unverified" : ""}`}
          onClick={() => open(citations, i, claimText)}
          aria-label={`Open source ${numberOf(c)}: ${c.doc_id}`}
          title={c.quote.slice(0, 140)}
        >
          [{numberOf(c)}]
        </button>
      ))}
    </span>
  );
}

export function ClaimRow({ claim, sign }: { claim: Claim; sign?: "+" | "−" | "!" }) {
  const verified = claim.status === "supported" && claim.citations.length > 0;
  return (
    <li className={`claim ${verified ? "" : "claim-unverified"}`}>
      {sign && (
        <span className="claim-sign" aria-hidden="true">
          {sign}
        </span>
      )}
      <span className="claim-text">
        {claim.text} <CitationChips citations={claim.citations} claimText={claim.text} dimmed={!verified} />
      </span>
      <span
        className={`claim-badge ${verified ? "t-ok" : "t-warn"}`}
        title={verified ? "Every cited quote matched the source word-for-word" : "We could not match this to the source; ignored in the forecast"}
      >
        {verified ? "✓ verified" : claim.status === "insufficient_evidence" ? "? insufficient evidence" : "? unverified"}
      </span>
    </li>
  );
}

interface Highlight {
  pre: string;
  mark: string;
  post: string;
  exact: boolean;
  docStart: number;
  docEnd: number;
}

/** Citation offsets are document offsets; Passage.char_start is the passage's offset in the document. */
export function computeHighlight(passageText: string, passageStart: number, c: Citation): Highlight | null {
  const rs = c.char_start - passageStart;
  const re = c.char_end - passageStart;
  if (!c.quote) return null;
  if (rs >= 0 && re <= passageText.length && re > rs) {
    const slice = passageText.slice(rs, re);
    if (slice === c.quote) {
      return { pre: passageText.slice(0, rs), mark: slice, post: passageText.slice(re), exact: true, docStart: c.char_start, docEnd: c.char_end };
    }
  }
  const at = passageText.indexOf(c.quote);
  if (at >= 0) {
    return {
      pre: passageText.slice(0, at),
      mark: c.quote,
      post: passageText.slice(at + c.quote.length),
      exact: false,
      docStart: passageStart + at,
      docEnd: passageStart + at + c.quote.length,
    };
  }
  return null;
}

function CitationDrawer({
  state,
  setIndex,
  onClose,
  numberOf,
}: {
  state: DrawerState;
  setIndex: (i: number) => void;
  onClose: () => void;
  numberOf: (c: Citation) => number;
}) {
  const c = state.list[state.index];
  const [data, setData] = useState<PassageDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const markRef = useRef<HTMLElement | null>(null);
  const closeRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    let cancel = false;
    setData(null);
    setErr(null);
    getPassage(c.passage_id)
      .then((d) => !cancel && setData(d))
      .catch((e: unknown) => !cancel && setErr(e instanceof Error ? e.message : String(e)));
    return () => {
      cancel = true;
    };
  }, [c.passage_id]);

  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      if (e.key === "ArrowRight" && state.index < state.list.length - 1) setIndex(state.index + 1);
      if (e.key === "ArrowLeft" && state.index > 0) setIndex(state.index - 1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [state.index, state.list.length, onClose, setIndex]);

  useEffect(() => {
    markRef.current?.scrollIntoView({ block: "center", behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }, [data]);

  const hl = data ? computeHighlight(data.passage.text, data.passage.char_start, c) : null;
  const doc = data?.doc;

  const copy = () => {
    const text = `"${c.quote}" — ${doc?.title || c.doc_id} (${c.doc_id}, chars ${c.char_start}-${c.char_end})`;
    navigator.clipboard?.writeText(text).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  };

  return (
    <div className="drawer-layer">
      <button type="button" className="drawer-backdrop" tabIndex={-1} aria-label="Close source drawer" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-modal="true" aria-label={`Source ${numberOf(c)}`}>
        <div className="drawer-head">
          <div>
            <div className="kicker">Source [{numberOf(c)}]</div>
            <h2 className="drawer-title">{doc?.title || data?.passage.title || c.doc_id}</h2>
          </div>
          <button ref={closeRef} className="icon-btn" onClick={onClose} aria-label="Close source drawer (Esc)">
            ✕
          </button>
        </div>
        {state.claimText && (
          <p className="drawer-claim">
            <span className="muted small">Claim</span>
            <br />
            {state.claimText}
          </p>
        )}
        {!data && !err && <div className="skeleton" style={{ height: 160 }} />}
        {err && (
          <div className="state state-error">
            <p>Could not load this passage: {err}</p>
          </div>
        )}
        {data && (
          <>
            <dl className="doc-meta">
              <div>
                <dt>Type</dt>
                <dd>{humanize(doc?.doc_type || data.passage.doc_type)}</dd>
              </div>
              <div>
                <dt>Date</dt>
                <dd>{fmtDate(doc?.date || data.passage.date)}</dd>
              </div>
              {doc?.source && (
                <div>
                  <dt>Publisher</dt>
                  <dd>{doc.source}</dd>
                </div>
              )}
              <div>
                <dt>Doc id</dt>
                <dd className="mono">{c.doc_id}</dd>
              </div>
              {data.passage.section && (
                <div>
                  <dt>Section</dt>
                  <dd>{data.passage.section}</dd>
                </div>
              )}
              {data.passage.speaker && (
                <div>
                  <dt>Speaker</dt>
                  <dd>{data.passage.speaker}</dd>
                </div>
              )}
            </dl>
            {!c.quote ? (
              <div className="verify-badge t-info">
                <span aria-hidden="true">¶</span> Whole passage cited (no specific quote span).
              </div>
            ) : hl ? (
              <div className={`verify-badge ${hl.exact ? "t-ok" : "t-warn"}`}>
                <span aria-hidden="true">{hl.exact ? "✓" : "≈"}</span>{" "}
                {hl.exact ? (
                  <>
                    <strong>Verified quote</strong>: exact match, chars {hl.docStart}–{hl.docEnd}
                  </>
                ) : (
                  <>
                    <strong>Quote found</strong> in passage, but offsets differ (chars {hl.docStart}–{hl.docEnd})
                  </>
                )}
              </div>
            ) : (
              <div className="verify-badge t-bad">
                <span aria-hidden="true">?</span> Quote could not be located in this passage. Treat as unverified.
              </div>
            )}
            {data.passage.derived && <p className="small muted">Code-computed passage (derived from price data), not a published document.</p>}
            <div className="passage">
              {data.context_before && <p className="ctx">…{data.context_before.slice(-400)}</p>}
              <p>
                {hl ? (
                  <>
                    {hl.pre}
                    <mark ref={(el) => (markRef.current = el)}>{hl.mark}</mark>
                    {hl.post}
                  </>
                ) : (
                  data.passage.text
                )}
              </p>
              {data.context_after && <p className="ctx">{data.context_after.slice(0, 400)}…</p>}
            </div>
            {!hl && c.quote && (
              <blockquote className="cited-quote">
                <span className="small muted">Quote as cited:</span> “{c.quote}”
              </blockquote>
            )}
          </>
        )}
        <div className="drawer-foot">
          <button className="btn btn-ghost" disabled={state.index === 0} onClick={() => setIndex(state.index - 1)} aria-label="Previous source">
            ← Prev
          </button>
          <span className="small muted">
            {state.index + 1} / {state.list.length}
          </span>
          <button
            className="btn btn-ghost"
            disabled={state.index >= state.list.length - 1}
            onClick={() => setIndex(state.index + 1)}
            aria-label="Next source"
          >
            Next →
          </button>
          <button className="btn" onClick={copy}>
            {copied ? "Copied" : "Copy citation"}
          </button>
        </div>
      </aside>
    </div>
  );
}
