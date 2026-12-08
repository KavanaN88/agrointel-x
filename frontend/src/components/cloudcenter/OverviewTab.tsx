import { useState } from "react";
import { useLoad } from "../../hooks";
import { Card, ErrorNote, Spinner } from "../common";
import { Bars, Line, bytes, dur, useC, when } from "./shared";

interface Svc { name: string; state: string; detail: string }
interface Alert { severity: string; key: string; message: string }
interface Ev { ts: string; level: string; source: string; message: string }
interface Overview {
  environment: string; note: string; services: Svc[]; alerts: Alert[]; events: Ev[];
  cards: Record<string, number>; jobs: Record<string, number>;
  last_backup: { finished_at: string; kind: string; filename: string; verified_ok: boolean | null; age_h: number } | null;
  last_agent_run: string | null;
  system: { cpu_pct: number; mem_pct: number; mem_total: number; mem_used: number; disk_pct: number; disk_free: number; disk_total: number; api_uptime_s: number };
  database: { version: string; size_bytes: number; connections: number; tables: number; approx_rows: number; top_tables: { name: string; rows: number; bytes: number }[] };
  storage: { backend: string };
}
const cls = (s: string) => (["running", "ok", "configured"].includes(s) ? "ok" : ["not_used", "not_configured", "not_seen"].includes(s) ? "off" : "bad");

export default function OverviewTab() {
  const { c, lang } = useC();
  const o = useLoad<Overview>("/cloud-center/overview", { refreshMs: 15000 });
  const [auto] = useState(true);
  if (o.loading && !o.data) return <Spinner />;
  if (!o.data) return <ErrorNote msg={o.error || "Unavailable"} />;
  const d = o.data, k = d.cards;
  const label: Record<string, string> = { running: c("cc.st.running", "Running"), ok: "OK", stale: c("cc.st.stale", "Not responding"), not_seen: c("cc.st.not_seen", "Not seen"), not_used: c("cc.st.not_used", "Not used"), not_configured: c("cc.st.not_configured", "Not configured"), configured: c("cc.st.configured", "Configured"), unavailable: c("cc.st.unavailable", "Unavailable") };
  const cards: [string, string, string][] = [
    [c("cc.users", "Users"), String(k.users), ""], [c("cc.farms", "Farms"), String(k.farms), ""],
    [c("cc.sat_obs", "Satellite observations"), String(k.satellite_observations), ""], [c("cc.files", "Managed files"), String(k.managed_files), bytes(k.managed_bytes)],
    [c("cc.photos", "Farm / soil photos"), String(k.farm_photos), ""], [c("cc.ai", "AI analyses stored"), String(k.ai_analyses), ""],
    [c("cc.dbsize", "Database size"), bytes(k.database_size_bytes), `${k.tables} ${c("cc.tables", "tables")}`], [c("cc.disk", "Disk free"), bytes(k.disk_free_bytes), `${k.disk_used_pct}% ${c("cc.used", "used")}`],
  ];
  return (
    <div className="cc-stack">
      <div className="note info">{c("cc.local_note", d.note)} <b>{d.environment}</b></div>
      {d.alerts.length === 0 ? <div className="note ok">{c("cc.no_alerts", "No active alerts. These are checked live; they disappear when the problem is fixed.")}</div>
        : <div className="cc-alerts">{d.alerts.map((a) => <div key={a.key} className={`note ${a.severity === "error" ? "error" : "warn"}`} role="alert">{a.message}</div>)}</div>}
      <div className="cc-cards">{cards.map(([n, v, s]) => <div key={n} className="cc-card"><span>{n}</span><b>{v}</b><small>{s}</small></div>)}</div>
      <Card title={c("cc.services", "Services")} actions={<small className="muted">{auto ? c("cc.auto", "Refreshes every 15 s") : ""}</small>}>
        <div className="cl-grid">{d.services.map((s) => (
          <article key={s.name} className={`cl-svc ${cls(s.state)}`}><header><h3>{s.name}</h3><span className="cl-state">{label[s.state] ?? s.state}</span></header><p>{s.detail}</p></article>))}</div>
      </Card>
      <div className="cc-two">
        <Card title={c("cc.jobs", "Jobs")}>
          <Bars rows={(["queued", "running", "completed", "failed", "cancelled"] as const).map((n) => ({ label: c(`cc.job.${n}`, n), value: d.jobs[n] ?? 0, text: String(d.jobs[n] ?? 0) }))} />
          <small className="muted">{c("cc.last_agent", "Latest agent run")}: {when(d.last_agent_run, lang)}</small>
        </Card>
        <Card title={c("cc.last_backup", "Last successful backup")}>
          {d.last_backup ? <><p><b>{when(d.last_backup.finished_at, lang)}</b> · {d.last_backup.kind} · {d.last_backup.verified_ok ? c("cc.verified", "verified") : c("cc.unverified", "not yet verified")}</p><small className="muted">{d.last_backup.age_h} h {c("cc.ago", "ago")}</small></>
            : <p className="muted">{c("cc.no_backup", "No successful backup yet. Open Backup & Recovery to create one.")}</p>}
        </Card>
      </div>
      <div className="cc-two">
        <Card title={c("cc.sys", "This computer")}>
          <dl className="ai-meta"><dt>CPU</dt><dd>{d.system.cpu_pct}%</dd><dt>RAM</dt><dd>{d.system.mem_pct}% ({bytes(d.system.mem_used)} / {bytes(d.system.mem_total)})</dd>
            <dt>{c("cc.disk_used", "Disk")}</dt><dd>{d.system.disk_pct}% ({bytes(d.system.disk_free)} {c("cc.free", "free")})</dd><dt>API {c("cc.uptime", "uptime")}</dt><dd>{dur(d.system.api_uptime_s)}</dd>
            <dt>{c("cc.storage", "File storage")}</dt><dd>{d.storage.backend}</dd></dl>
        </Card>
        <Card title="PostgreSQL">
          <dl className="ai-meta"><dt>{c("cc.version", "Version")}</dt><dd>{d.database.version}</dd><dt>{c("cc.conn", "Connections")}</dt><dd>{d.database.connections}</dd><dt>{c("cc.rows", "Rows (approx.)")}</dt><dd>{d.database.approx_rows.toLocaleString()}</dd></dl>
        </Card>
      </div>
      <Card title={c("cc.events", "Recent events")}>
        {d.events.length === 0 ? <p className="muted">{c("cc.no_events", "No events recorded yet.")}</p>
          : <ul className="cc-events">{d.events.map((e, i) => <li key={i} className={e.level}><time>{when(e.ts, lang)}</time><span>{e.source}</span>{e.message}</li>)}</ul>}
      </Card>
    </div>
  );
}

interface Hist { hours: number; enough: boolean; note: string | null; points: { ts: string; cpu_pct: number | null; mem_pct: number | null; disk_pct: number | null; db_connections: number | null; queue_depth: number | null }[] }
export function MonitoringTab() {
  const { c, lang } = useC();
  const [hours, setHours] = useState(6);
  const h = useLoad<Hist>(`/cloud-center/monitoring/history?hours=${hours}`, { refreshMs: 30000 });
  const ev = useLoad<{ items: Ev[]; total: number }>("/cloud-center/events?size=40", { refreshMs: 30000 });
  const series = (k: keyof Hist["points"][number]) => (h.data?.points ?? []).map((p) => ({ t: p.ts, v: p[k] as number | null }));
  return (
    <div className="cc-stack">
      <Card title={c("cc.history", "History (real samples)")} actions={<select value={hours} onChange={(e) => setHours(+e.target.value)} aria-label="range">{[1, 6, 24, 168].map((x) => <option key={x} value={x}>{x < 24 ? `${x} h` : `${x / 24} d`}</option>)}</select>}>
        {h.loading && !h.data ? <Spinner /> : h.data && !h.data.enough ? <div className="note info">{c("cc.few", "Not enough measurements yet to draw a chart. A sample is recorded about every minute while the API or worker is running.")}</div>
          : <div className="cc-charts"><Line pts={series("cpu_pct")} label="CPU" /><Line pts={series("mem_pct")} label="RAM" /><Line pts={series("disk_pct")} label={c("cc.disk_used", "Disk")} />
            <Line pts={series("db_connections")} label={c("cc.conn", "DB connections")} unit="" max={10} /><Line pts={series("queue_depth")} label={c("cc.queue", "Queued jobs")} unit="" max={5} /></div>}
        <ErrorNote msg={h.error} />
      </Card>
      <Card title={c("cc.events_all", "Events and errors")}>
        {!ev.data ? <Spinner /> : ev.data.items.length === 0 ? <p className="muted">{c("cc.no_events", "No events recorded yet.")}</p>
          : <ul className="cc-events">{ev.data.items.map((e, i) => <li key={i} className={e.level}><time>{when(e.ts, lang)}</time><span>{e.source}</span>{e.message}</li>)}</ul>}
      </Card>
    </div>
  );
}
