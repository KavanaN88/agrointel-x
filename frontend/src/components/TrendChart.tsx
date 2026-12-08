import { useT } from "../i18n";
import type { TrendSeries } from "../types";

const COLORS = ["#4ade80", "#38bdf8", "#fbbf24", "#f472b6", "#a78bfa", "#fb923c"];

/** Multi-farm NDVI trend from real stored observations (dependency-free SVG). */
export default function TrendChart({ series }: { series: TrendSeries[] }) {
  const { t } = useT();
  const all = series.flatMap((s) => s.points);
  if (all.length < 2) return <div className="empty"><b>🛰</b>{t("dash.trend_empty")}</div>;
  const W = 720, H = 250, m = { l: 36, r: 14, t: 12, b: 28 };
  const x0 = Math.min(...all.map((p) => +new Date(p.t))), x1 = Math.max(...all.map((p) => +new Date(p.t)));
  const X = (d: string) => m.l + ((+new Date(d) - x0) / Math.max(1, x1 - x0)) * (W - m.l - m.r);
  const Y = (v: number) => m.t + (1 - v) * (H - m.t - m.b);
  const fmt = (d: number) => new Date(d).toLocaleDateString(undefined, { day: "numeric", month: "short" });
  return (
    <figure className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t("dash.trend")}>
        {[0, .25, .5, .75, 1].map((v) => <g key={v}><line x1={m.l} x2={W - m.r} y1={Y(v)} y2={Y(v)} className="grid" /><text x={m.l - 6} y={Y(v) + 4} className="tick" textAnchor="end">{v}</text></g>)}
        {series.map((s, i) => {
          const c = COLORS[i % COLORS.length];
          return (
            <g key={s.farm_id}>
              <path d={s.points.map((p, j) => `${j ? "L" : "M"}${X(p.t).toFixed(1)},${Y(p.ndvi).toFixed(1)}`).join(" ")} fill="none" stroke={c} strokeWidth="2.5" strokeLinejoin="round" />
              {s.points.map((p) => <circle key={p.t} cx={X(p.t)} cy={Y(p.ndvi)} r="3.5" fill={c} stroke="#10261b" strokeWidth="1.5"><title>{`${s.name} · ${new Date(p.t).toLocaleDateString()} · NDVI ${p.ndvi.toFixed(2)}${p.source === "synthetic" ? " (demo)" : ""}`}</title></circle>)}
            </g>
          );
        })}
        <text x={m.l} y={H - 8} className="tick">{fmt(x0)}</text>
        <text x={W - m.r} y={H - 8} className="tick" textAnchor="end">{fmt(x1)}</text>
      </svg>
      <figcaption className="trend-legend">{series.map((s, i) => <span key={s.farm_id}><i style={{ background: COLORS[i % COLORS.length] }} />{s.name}</span>)}</figcaption>
    </figure>
  );
}
