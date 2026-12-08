import { api, apiFetch } from "../../api";

export const bytes = (n: number | null | undefined) => {
  if (n == null) return "—";
  if (n < 1024) return `${n} B`;
  const u = ["KB", "MB", "GB", "TB"]; let v = n / 1024, i = 0;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(v < 10 ? 1 : 0)} ${u[i]}`;
};
export const when = (s: string | null | undefined, lang: string) => (s ? new Date(s).toLocaleString(lang === "kn" ? "kn-IN" : "en-IN") : "—");
export const dur = (s: number) => { const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60); return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`; };

/** Authenticated download (the API needs the bearer token, so a plain <a href> would not work). */
export async function saveBlob(path: string, fallbackName: string) {
  const res = await apiFetch(path);
  if (!res.ok) { const j = await res.json().catch(() => null); throw new Error(typeof j?.detail === "string" ? j.detail : `Download failed (${res.status})`); }
  const cd = res.headers.get("content-disposition") ?? ""; const m = /filename="?([^";]+)"?/.exec(cd);
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a"); a.href = url; a.download = m?.[1] ?? fallbackName; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
export async function blobUrl(path: string): Promise<string> {
  const res = await apiFetch(path);
  if (!res.ok) throw new Error(`Preview failed (${res.status})`);
  return URL.createObjectURL(await res.blob());
}
export const post = <T,>(path: string, json: unknown = {}) => api<T>(path, { json });
export const del = <T,>(path: string) => api<T>(path, { method: "DELETE" });

/** Minimal line chart of REAL samples. Draws nothing when there are fewer than two points. */
export function Line({ pts, label, unit = "%", max = 100, color = "var(--ac)" }: { pts: { t: string; v: number | null }[]; label: string; unit?: string; max?: number; color?: string }) {
  const p = pts.filter((x) => x.v != null) as { t: string; v: number }[];
  const W = 320, H = 90;
  if (p.length < 2) return <div className="cc-chart"><b>{label}</b><small className="muted">—</small></div>;
  const hi = Math.max(max, ...p.map((x) => x.v)); const x = (i: number) => (i / (p.length - 1)) * W; const y = (v: number) => H - (v / hi) * (H - 8) - 4;
  const d = p.map((q, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(q.v).toFixed(1)}`).join(" ");
  const last = p[p.length - 1].v;
  return (
    <div className="cc-chart">
      <div className="cc-chart-h"><b>{label}</b><span>{last.toFixed(unit === "%" ? 1 : 0)}{unit}</span></div>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${label}: ${last}${unit}`} preserveAspectRatio="none"><path d={d} fill="none" stroke={color} strokeWidth="2" vectorEffect="non-scaling-stroke" /></svg>
      <small className="muted">{new Date(p[0].t).toLocaleTimeString()} – {new Date(p[p.length - 1].t).toLocaleTimeString()} · {p.length}</small>
    </div>
  );
}
export function Bars({ rows }: { rows: { label: string; value: number; text: string }[] }) {
  const m = Math.max(1, ...rows.map((r) => r.value));
  return <div className="cc-bars">{rows.map((r) => <div key={r.label} className="cc-bar"><span>{r.label}</span><i style={{ width: `${(r.value / m) * 100}%` }} /><em>{r.text}</em></div>)}</div>;
}

import { useT } from "../../i18n";
/** Text lookup: uses the translation file when a key exists there (Kannada), otherwise the English text written in the code. */
export function useC() {
  const { t, lang } = useT();
  const c = (key: string, en: string, vars?: Record<string, string | number>) => {
    const s = t(key); let o = s === key ? en : s;
    if (vars) for (const [k, v] of Object.entries(vars)) o = o.replace(`{${k}}`, String(v));
    return o;
  };
  return { c, lang };
}
