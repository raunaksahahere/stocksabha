import { useId, type ReactNode } from "react";
import { useApp } from "../context";
import type { ItemAction, ItemStatus } from "../types";
import { ACTION_LABEL } from "../format";

const STATUS_META: Record<ItemStatus, { icon: string; label: string; cls: string }> = {
  verified: { icon: "✓", label: "Verified", cls: "ok" },
  unverified: { icon: "?", label: "Unverified", cls: "warn" },
  suspicious: { icon: "!", label: "Suspicious", cls: "warn-strong" },
  manipulative: { icon: "⛌", label: "Manipulative", cls: "bad" },
};

export function StatusChip({ status }: { status: ItemStatus }) {
  const m = STATUS_META[status] ?? { icon: "?", label: status, cls: "warn" };
  return (
    <span className={`chip chip-${m.cls}`}>
      <span aria-hidden="true" className="chip-icon">
        {m.icon}
      </span>
      {m.label}
    </span>
  );
}

export function ActionChip({ action }: { action: ItemAction }) {
  const bad = action === "quarantine" || action === "drop" || action === "pending_verification";
  const mid = action === "sanitise" || action === "downweight";
  const icon = action === "accept" ? "→" : bad ? "⛨" : "≈";
  return (
    <span className={`chip chip-outline ${bad ? "t-bad" : mid ? "t-warn" : "t-ok"}`}>
      <span aria-hidden="true" className="chip-icon">
        {icon}
      </span>
      {ACTION_LABEL[action] ?? action}
    </span>
  );
}

export function DotGrid({ p, size = "md", label }: { p: number; size?: "sm" | "md"; label?: string }) {
  const k = Math.round(p * 100);
  return (
    <div className={`dotgrid dotgrid-${size}`} role="img" aria-label={label ?? `${k} of 100 dots filled`}>
      {Array.from({ length: 100 }, (_, i) => (
        <span key={i} className={i < k ? "dot on" : "dot"} style={{ animationDelay: `${(i % 10) * 18 + Math.floor(i / 10) * 18}ms` }} />
      ))}
    </div>
  );
}

export function Loading({ text = "Loading the desk…" }: { text?: string }) {
  return (
    <div className="state state-loading" role="status" aria-live="polite">
      <div className="pulse-bars" aria-hidden="true">
        <span />
        <span />
        <span />
        <span />
      </div>
      <p>{text}</p>
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="state state-error" role="alert">
      <div className="state-glyph" aria-hidden="true">
        ⛌
      </div>
      <h3>We could not load this from the research desk</h3>
      <p className="muted">{message}</p>
      <p className="muted small">No data is shown rather than showing made-up data.</p>
      {onRetry && (
        <button className="btn" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="state state-empty">{children}</div>;
}

export function MockBadge() {
  return (
    <span className="mock-badge" title="VITE_USE_MOCK=true: data is fabricated locally for UI development">
      MOCK DATA
    </span>
  );
}

export function PageHead({ kicker, title, children }: { kicker: ReactNode; title: ReactNode; children?: ReactNode }) {
  return (
    <header className="page-head">
      <div className="kicker">{kicker}</div>
      <h1>{title}</h1>
      {children && <div className="page-sub">{children}</div>}
    </header>
  );
}

/** Dotted-underline glossary term with tap/hover tooltip. */
export function Term({ children, tip }: { children: ReactNode; tip: string }) {
  const id = useId();
  return (
    <button type="button" className="term" aria-describedby={id}>
      {children}
      <span className="term-tip" role="tooltip" id={id}>
        {tip}
      </span>
    </button>
  );
}

export function useT() {
  const { lang } = useApp();
  return <T,>(en: T, hi: T) => (lang === "hi" ? hi : en);
}

/** 1–5 beginner risk meter. Relative to the stocks the desk covers; every point has a stated reason. */
export function RiskMeter({ level, label, factors }: { level: number; label: string; factors: string[] }) {
  const id = useId();
  return (
    <div className="risk-meter">
      <div className="risk-row">
        <div className="risk-bars" role="meter" aria-valuemin={1} aria-valuemax={5} aria-valuenow={level} aria-valuetext={`${level} of 5: ${label}`} aria-labelledby={id}>
          {[1, 2, 3, 4, 5].map((i) => (
            <span key={i} className={`risk-bar ${i <= level ? `on lvl-${level}` : ""}`} aria-hidden="true" />
          ))}
        </div>
        <span id={id} className="risk-label">
          {level}/5 · {label}
        </span>
      </div>
      <ul className="risk-factors small">
        {factors.map((f) => (
          <li key={f}>{f}</li>
        ))}
      </ul>
      <p className="muted small">Compared with the other large caps the desk covers. Not a measure of safety.</p>
    </div>
  );
}
