/** Ring gauge for a 0-1 value. Stress likelihood and evidence confidence get separate gauges on purpose. */
export default function Gauge({ value, label, tone }: { value: number | null | undefined; label: string; tone: "risk" | "trust" }) {
  const v = value == null ? 0 : Math.max(0, Math.min(1, value));
  const c = 2 * Math.PI * 26;
  return (
    <div className={`gauge ${tone}`} role="img" aria-label={`${label} ${value == null ? "–" : Math.round(v * 100) + "%"}`}>
      <svg viewBox="0 0 64 64" width="64" height="64"><circle cx="32" cy="32" r="26" className="g-bg" /><circle cx="32" cy="32" r="26" className="g-fg" strokeDasharray={`${c * v} ${c}`} transform="rotate(-90 32 32)" /></svg>
      <div><small>{label}</small><b>{value == null ? "–" : `${Math.round(v * 100)}%`}</b></div>
    </div>
  );
}
