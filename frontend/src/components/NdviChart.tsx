import type { Observation } from "../types";
import { useT } from "../i18n";

/** Dependency-free SVG line chart: measured NDVI vs expected NDVI for the crop. */
export default function NdviChart({ obs }: { obs: Observation[] }) {
  const { t } = useT();
  const pts = obs.filter((o) => o.usable && o.ndvi_mean != null).sort((a, b) => +new Date(a.acquired_at) - +new Date(b.acquired_at));
  if (pts.length < 2) return <p className="muted">{t("obs.none")}</p>;
  const W = 640, H = 240, m = { l: 36, r: 12, t: 12, b: 28 };
  const x0 = +new Date(pts[0].acquired_at), x1 = +new Date(pts[pts.length - 1].acquired_at) || x0 + 1;
  const X = (d: string) => m.l + ((+new Date(d) - x0) / Math.max(1, x1 - x0)) * (W - m.l - m.r);
  const Y = (v: number) => m.t + (1 - v / 1) * (H - m.t - m.b);
  const line = (key: "ndvi_mean" | "expected_ndvi") => pts.filter((p) => p[key] != null).map((p, i) => `${i ? "L" : "M"}${X(p.acquired_at).toFixed(1)},${Y(p[key] as number).toFixed(1)}`).join(" ");
  const ticks = [0, .25, .5, .75, 1];
  const fmt = (d: number) => new Date(d).toLocaleDateString(undefined, { day: "numeric", month: "short" });
  return (
    <figure className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t("chart.title")}>
        {ticks.map((v) => (<g key={v}><line x1={m.l} x2={W - m.r} y1={Y(v)} y2={Y(v)} className="grid" /><text x={m.l - 6} y={Y(v) + 4} className="tick" textAnchor="end">{v}</text></g>))}
        <path d={line("expected_ndvi")} className="l-exp" />
        <path d={line("ndvi_mean")} className="l-act" />
        {pts.map((p) => <circle key={p.id} cx={X(p.acquired_at)} cy={Y(p.ndvi_mean as number)} r="3.5" className={`dot d-${p.health_status ?? "none"}`}><title>{`${new Date(p.acquired_at).toLocaleDateString()}: NDVI ${(p.ndvi_mean as number).toFixed(2)}`}</title></circle>)}
        <text x={m.l} y={H - 8} className="tick">{fmt(x0)}</text>
        <text x={W - m.r} y={H - 8} className="tick" textAnchor="end">{fmt(x1)}</text>
      </svg>
      <figcaption><span className="key act" />{t("chart.actual")} <span className="key exp" />{t("chart.expected")}</figcaption>
    </figure>
  );
}
