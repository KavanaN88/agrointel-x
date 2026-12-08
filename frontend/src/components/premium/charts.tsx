import { useId } from "react";

export interface Pt { x: string; y: number | null }

/** Responsive area/line chart (dependency-free SVG). Draws itself when it scrolls into view via CSS. */
export function AreaChart({ points, color = "#22C55E", unit = "", min, max, height = 150, band, label }: {
  points: Pt[]; color?: string; unit?: string; min?: number; max?: number; height?: number; label: string;
  band?: { lo: number; hi: number; label: string };
}) {
  const id = useId().replace(/:/g, "");
  const pts = points.filter((p): p is { x: string; y: number } => p.y != null && Number.isFinite(p.y));
  if (pts.length < 2) return <div className="pf-empty small">Not enough data points to draw a trend yet.</div>;
  const W = 600, H = height, m = { l: 34, r: 8, t: 10, b: 22 };
  const ys = pts.map((p) => p.y);
  const lo = min ?? Math.min(...ys, band?.lo ?? Infinity), hi = max ?? Math.max(...ys, band?.hi ?? -Infinity);
  const span = hi - lo || 1;
  const X = (i: number) => m.l + (i / (pts.length - 1)) * (W - m.l - m.r);
  const Y = (v: number) => m.t + (1 - (v - lo) / span) * (H - m.t - m.b);
  const d = pts.map((p, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(p.y).toFixed(1)}`).join(" ");
  const area = `${d} L${X(pts.length - 1)},${H - m.b} L${X(0)},${H - m.b} Z`;
  const fmtX = (s: string) => { const t = new Date(s); return Number.isNaN(+t) ? s : t.toLocaleDateString(undefined, { day: "numeric", month: "short" }); };
  return (
    <figure className="pf-chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} preserveAspectRatio="none" style={{ height }}>
        <defs><linearGradient id={`g${id}`} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={color} stopOpacity=".38" /><stop offset="1" stopColor={color} stopOpacity="0" /></linearGradient></defs>
        {[0, 0.5, 1].map((f) => { const v = lo + span * f; return <g key={f}><line x1={m.l} x2={W - m.r} y1={Y(v)} y2={Y(v)} className="pf-grid" /><text x={m.l - 5} y={Y(v) + 3} className="pf-tick" textAnchor="end">{Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(1)}</text></g>; })}
        {band && <rect x={m.l} y={Y(band.hi)} width={W - m.l - m.r} height={Math.max(2, Y(band.lo) - Y(band.hi))} fill={color} opacity=".1"><title>{band.label}</title></rect>}
        <path d={area} fill={`url(#g${id})`} className="pf-area" />
        <path d={d} fill="none" stroke={color} strokeWidth="2.4" strokeLinejoin="round" strokeLinecap="round" pathLength={1} className="pf-line" />
        {pts.map((p, i) => <circle key={i} cx={X(i)} cy={Y(p.y)} r={pts.length > 30 ? 0 : 3} fill={color} stroke="#061D17" strokeWidth="1.5"><title>{`${fmtX(p.x)} · ${p.y.toFixed(2)}${unit}`}</title></circle>)}
        <text x={m.l} y={H - 5} className="pf-tick">{fmtX(pts[0].x)}</text>
        <text x={W - m.r} y={H - 5} className="pf-tick" textAnchor="end">{fmtX(pts[pts.length - 1].x)}</text>
      </svg>
    </figure>
  );
}

export function BarChart({ bars, color = "#22C55E", unit = "", height = 150, label }: { bars: { label: string; value: number; note?: string }[]; color?: string; unit?: string; height?: number; label: string }) {
  if (!bars.length) return <div className="pf-empty small">No values to chart.</div>;
  const W = 600, H = height, m = { l: 34, r: 8, t: 10, b: 24 };
  const hi = Math.max(...bars.map((b) => b.value), 0.0001);
  const bw = (W - m.l - m.r) / bars.length;
  return (
    <figure className="pf-chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} preserveAspectRatio="none" style={{ height }}>
        {[0, 0.5, 1].map((f) => <g key={f}><line x1={m.l} x2={W - m.r} y1={m.t + (1 - f) * (H - m.t - m.b)} y2={m.t + (1 - f) * (H - m.t - m.b)} className="pf-grid" /><text x={m.l - 5} y={m.t + (1 - f) * (H - m.t - m.b) + 3} className="pf-tick" textAnchor="end">{(hi * f).toFixed(1)}</text></g>)}
        {bars.map((b, i) => { const h = (b.value / hi) * (H - m.t - m.b); return (
          <g key={i}><rect x={m.l + i * bw + bw * 0.18} y={H - m.b - h} width={bw * 0.64} height={Math.max(h, 1)} rx="3" fill={color} opacity={0.85} className="pf-bar" style={{ animationDelay: `${i * 60}ms` }}><title>{`${b.label}: ${b.value.toFixed(2)}${unit}${b.note ? ` · ${b.note}` : ""}`}</title></rect>
            <text x={m.l + i * bw + bw / 2} y={H - 7} className="pf-tick" textAnchor="middle">{b.label.length > 9 ? `${b.label.slice(0, 8)}…` : b.label}</text></g>); })}
      </svg>
    </figure>
  );
}

/** Stacked horizontal distribution bar (healthy / moderate / stress). */
export function Distribution({ parts }: { parts: { label: string; pct: number; color: string }[] }) {
  return (
    <div className="pf-dist">
      <div className="pf-dist-bar" role="img" aria-label={parts.map((p) => `${p.label} ${p.pct.toFixed(0)}%`).join(", ")}>{parts.map((p) => <i key={p.label} style={{ width: `${Math.max(p.pct, 0)}%`, background: p.color }} />)}</div>
      <ul>{parts.map((p) => <li key={p.label}><i style={{ background: p.color }} />{p.label} <b>{p.pct.toFixed(0)}%</b></li>)}</ul>
    </div>
  );
}
