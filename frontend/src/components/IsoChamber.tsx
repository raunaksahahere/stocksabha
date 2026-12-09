// Isometric council chamber. Pure SVG; seats are blocks on a dot-grid floor arranged in a
// horseshoe facing the Chair's dais. The speaking seat lifts; votes appear as tokens above seats.
import type { Stance } from "../types";

const C30 = Math.cos(Math.PI / 6);
const S30 = 0.5;
const U = 34; // px per grid unit

type Hue = { top: string; left: string; right: string; ink: string };
export const SEAT_HUE: Record<string, Hue> = {
  chair: { top: "#2b332e", left: "#0a0e0c", right: "#1a201c", ink: "#c6f135" },
  analyst: { top: "#cfe0ff", left: "#2f6fff", right: "#1546c2", ink: "#0c1b3f" },
  ca: { top: "#ffeaa6", left: "#ffc81f", right: "#d9a300", ink: "#2b2106" },
  technical: { top: "#bdf4e2", left: "#17d69e", right: "#0a7c5c", ink: "#06291f" },
  macro: { top: "#ead6ff", left: "#a45bff", right: "#6a22c9", ink: "#230f40" },
  news: { top: "#e6f8a0", left: "#c6f135", right: "#8fb81a", ink: "#222b05" },
  cro: { top: "#ffd3c7", left: "#ff6b4a", right: "#c2401f", ink: "#3a0f05" },
  pm: { top: "#eff3f0", left: "#9aa89f", right: "#4f5b54", ink: "#0a0e0c" },
  compliance: { top: "#ffffff", left: "#e1e8e3", right: "#c5d1ca", ink: "#0a0e0c" },
};

const ORDER = ["analyst", "ca", "technical", "macro", "news", "cro", "pm", "compliance"];
const LABEL: Record<string, string> = {
  chair: "CHAIR", analyst: "ANALYST", ca: "CA", technical: "TECHNICAL", macro: "MACRO",
  news: "NEWS", cro: "RISK", pm: "PORTFOLIO", compliance: "COMPLIANCE",
};

function iso(x: number, y: number, z = 0): [number, number] {
  return [(x - y) * C30 * U, (x + y) * S30 * U - z * U];
}
const pts = (a: [number, number][]) => a.map((p) => p.map((v) => v.toFixed(1)).join(",")).join(" ");

interface Block {
  id: string;
  x: number;
  y: number;
  w: number;
  d: number;
  h: number;
}

function layout(): Block[] {
  const cx = 5.6, cy = 5.6, r = 3.5;
  const blocks: Block[] = [{ id: "chair", x: 0.7, y: 0.7, w: 2, d: 2, h: 1.5 }];
  const start = 275, span = 260;
  ORDER.forEach((id, i) => {
    const a = ((start + (span * i) / (ORDER.length - 1)) * Math.PI) / 180;
    // direction to the chair is (-1,-1) => angle 225deg in grid space
    const x = cx + r * Math.cos(a) - 0.65;
    const y = cy + r * Math.sin(a) - 0.65;
    blocks.push({ id, x, y, w: 1.3, d: 1.3, h: id === "compliance" ? 0.7 : id === "pm" ? 1.15 : 0.95 });
  });
  return blocks;
}
const BLOCKS = layout();

const TOKEN: Record<string, string> = { lean_outperform: "#17d69e", lean_underperform: "#ff6b4a", neutral: "#c5d1ca" };

function Cube({ b, hue, lift, active, label }: { b: Block; hue: Hue; lift: number; active: boolean; label: boolean }) {
  const z0 = lift;
  const z1 = lift + b.h;
  const { x, y, w, d } = b;
  const top = [iso(x, y, z1), iso(x + w, y, z1), iso(x + w, y + d, z1), iso(x, y + d, z1)];
  const left = [iso(x, y + d, z1), iso(x + w, y + d, z1), iso(x + w, y + d, z0), iso(x, y + d, z0)];
  const right = [iso(x + w, y, z1), iso(x + w, y + d, z1), iso(x + w, y + d, z0), iso(x + w, y, z0)];
  const shadow = [iso(x + 0.15, y + 0.15, 0), iso(x + w + 0.25, y + 0.15, 0), iso(x + w + 0.25, y + d + 0.25, 0), iso(x + 0.15, y + d + 0.25, 0)];
  // label along the front-left face (x axis, z up)
  const [lx, ly] = iso(x + 0.12, y + d, z0 + b.h * 0.32);
  // window grid on the right face
  const wins: JSX.Element[] = [];
  const cols = 3, rows = Math.max(1, Math.round(b.h * 2));
  for (let r = 0; r < rows; r++)
    for (let c = 0; c < cols; c++) {
      const yy = y + 0.2 + (c * (d - 0.4)) / cols;
      const zz = z0 + 0.18 + (r * (b.h - 0.3)) / rows;
      const p = [iso(x + w, yy, zz + 0.16), iso(x + w, yy + 0.22, zz + 0.16), iso(x + w, yy + 0.22, zz), iso(x + w, yy, zz)];
      wins.push(<polygon key={`${r}-${c}`} points={pts(p)} className="iso-win" style={{ fill: hue.top, opacity: active ? 0.95 : 0.55 }} />);
    }
  return (
    <g className={`iso-block ${active ? "is-active" : ""}`}>
      <polygon points={pts(shadow)} fill="rgba(10,14,12,0.08)" />
      <polygon points={pts(left)} fill={hue.left} />
      <polygon points={pts(right)} fill={hue.right} />
      <polygon points={pts(top)} fill={hue.top} className="iso-top" />
      {wins}
      {active && <polygon points={pts(top)} fill="none" stroke="#c6f135" strokeWidth={2.5} className="iso-glow" />}
      {label && (
        <text transform={`matrix(${C30},${S30},0,1,${lx},${ly})`} className="iso-label" fill={hue.ink} fontSize={b.id === "chair" ? 11 : 8.5}>
          {LABEL[b.id]}
        </text>
      )}
    </g>
  );
}

export default function IsoChamber({
  active,
  votes,
  labels = true,
  className = "",
  title = "Isometric illustration of the StockSabha council chamber",
}: {
  active?: string | null;
  votes?: Record<string, Stance>;
  labels?: boolean;
  className?: string;
  title?: string;
}) {
  // floor tiles
  const tiles: JSX.Element[] = [];
  for (let i = 0; i < 11; i++)
    for (let j = 0; j < 11; j++) {
      const p = [iso(i, j), iso(i + 1, j), iso(i + 1, j + 1), iso(i, j + 1)];
      const hot = (i + j) % 7 === 0 || (i * 3 + j) % 11 === 0;
      tiles.push(<polygon key={`${i}-${j}`} points={pts(p)} className={hot ? "iso-tile hot" : "iso-tile"} />);
    }
  // draw back-to-front: sort by x+y
  const sorted = [...BLOCKS].sort((a, b) => a.x + a.y - (b.x + b.y));
  const [bx, by] = iso(5.6, 5.6, 0);
  const minX = iso(0, 11)[0] - 10, maxX = iso(11, 0)[0] + 10;
  const minY = iso(0, 0, 3.2)[1], maxY = iso(11, 11)[1] + 10;
  return (
    <svg className={`iso-chamber ${className}`} viewBox={`${minX} ${minY} ${maxX - minX} ${maxY - minY}`} role="img" aria-label={title}>
      <g>{tiles}</g>
      {/* ballot plate in the well of the house */}
      <polygon points={pts([iso(4.9, 4.9), iso(6.3, 4.9), iso(6.3, 6.3), iso(4.9, 6.3)])} className="iso-well" />
      {active && active !== "chair" && (() => {
        const b = BLOCKS.find((x) => x.id === active);
        if (!b) return null;
        const [sx, sy] = iso(b.x + b.w / 2, b.y + b.d / 2, 0);
        return <line x1={sx} y1={sy} x2={bx} y2={by} className="iso-beam" />;
      })()}
      {sorted.map((b) => {
        const isActive = active === b.id;
        const v = votes?.[b.id];
        const [tx, ty] = iso(b.x + b.w / 2, b.y + b.d / 2, b.h + (isActive ? 0.35 : 0) + 0.55);
        return (
          <g key={b.id}>
            <g style={{ transform: `translateY(${isActive ? -0.35 * U : 0}px)`, transition: "transform .45s cubic-bezier(.22,1,.36,1)" }}>
              <Cube b={b} hue={SEAT_HUE[b.id]} lift={0} active={isActive} label={labels} />
            </g>
            {v && v !== "abstain" && (
              <g className="iso-token" style={{ transform: `translate(${tx}px, ${ty}px)` }}>
                <polygon points="0,-9 8,-4.5 0,0 -8,-4.5" fill={TOKEN[v]} stroke="#0a0e0c" strokeWidth={0.8} />
                <polygon points="-8,-4.5 0,0 0,7 -8,2.5" fill={TOKEN[v]} filter="brightness(.8)" stroke="#0a0e0c" strokeWidth={0.8} />
                <polygon points="8,-4.5 0,0 0,7 8,2.5" fill={TOKEN[v]} filter="brightness(.65)" stroke="#0a0e0c" strokeWidth={0.8} />
              </g>
            )}
            {v === "abstain" && (
              <g className="iso-token" style={{ transform: `translate(${tx}px, ${ty}px)` }}>
                <polygon points="0,-9 8,-4.5 0,0 -8,-4.5" fill="none" stroke="#9aa89f" strokeWidth={1} strokeDasharray="2 2" />
              </g>
            )}
          </g>
        );
      })}
      {/* floating evidence bits */}
      <g className="iso-bits" aria-hidden="true">
        {[[8.6, 1.4, 1.2], [9.4, 2.2, 1.7], [10, 1.1, 2.1], [1.5, 9.6, 1.1], [0.8, 10.2, 1.6]].map(([x, y, z], i) => {
          const s = 0.42;
          const top = [iso(x, y, z + s), iso(x + s, y, z + s), iso(x + s, y + s, z + s), iso(x, y + s, z + s)];
          const l = [iso(x, y + s, z + s), iso(x + s, y + s, z + s), iso(x + s, y + s, z), iso(x, y + s, z)];
          const r = [iso(x + s, y, z + s), iso(x + s, y + s, z + s), iso(x + s, y + s, z), iso(x + s, y, z)];
          const hue = i < 3 ? SEAT_HUE.macro : SEAT_HUE.news;
          return (
            <g key={i} className="iso-bit" style={{ animationDelay: `${i * 0.6}s` }}>
              <polygon points={pts(l)} fill={hue.left} />
              <polygon points={pts(r)} fill={hue.right} />
              <polygon points={pts(top)} fill={hue.top} />
            </g>
          );
        })}
      </g>
    </svg>
  );
}
