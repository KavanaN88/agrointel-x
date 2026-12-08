import { useEffect, useState } from "react";
import { api } from "../../api";
import { useLoad } from "../../hooks";
import { Card, ErrorNote, Spinner } from "../common";
import { Bars, bytes, post, saveBlob, useC, when } from "./shared";

/* ------------------------------------------------------------ AI data pipeline */
interface Pipe { stages: { key: string; label: string; count: number; last: string | null; breakdown?: Record<string, number> }[]; agent_events_7d: Record<string, number>; decisions_7d: { decision: string; n: number }[];
  jobs_7d: Record<string, number>; recent_errors: { at: string; agent: string; event: string; detail: string | null }[]; ai: { language_model: { configured: boolean; provider: string | null; model: string | null }; answers_without_llm: string | null }; note: string }
export function PipelineTab() {
  const { c, lang } = useC();
  const p = useLoad<Pipe>("/cloud-center/pipeline", { refreshMs: 20000 });
  if (p.loading && !p.data) return <Spinner />;
  if (!p.data) return <ErrorNote msg={p.error} />;
  const d = p.data;
  return (
    <div className="cc-stack">
      <div className="note info">{d.note}</div>
      <div className="cc-flow">{d.stages.map((s, i) => (
        <div key={s.key} className="cc-stage"><b>{s.label}</b><span className="cc-big">{s.count.toLocaleString()}</span>
          <small>{c("cc.last", "Latest")}: {when(s.last, lang)}</small>
          {s.breakdown && Object.entries(s.breakdown).map(([k, v]) => <small key={k}>{k}: {v}</small>)}
          {i < d.stages.length - 1 && <i aria-hidden="true">→</i>}</div>))}</div>
      <div className="cc-two">
        <Card title={c("cc.lm", "Language model")}>
          <p>{d.ai.language_model.configured ? `${d.ai.language_model.provider} · ${d.ai.language_model.model}` : c("cc.lm_off", "Not configured")}</p>
          {d.ai.answers_without_llm && <small className="muted">{d.ai.answers_without_llm}</small>}
        </Card>
        <Card title={c("cc.week", "Last 7 days")}>
          <Bars rows={Object.entries(d.jobs_7d).map(([k, v]) => ({ label: k, value: v, text: String(v) }))} />
          <small className="muted">{c("cc.agent_ev", "Agent events")}: {Object.entries(d.agent_events_7d).map(([k, v]) => `${k} ${v}`).join(" · ") || "—"}</small>
        </Card>
      </div>
      <Card title={c("cc.decisions", "Agent decisions (7 days)")}>
        {d.decisions_7d.length ? <Bars rows={d.decisions_7d.map((x) => ({ label: x.decision.slice(0, 18), value: x.n, text: String(x.n) }))} /> : <p className="muted">{c("cc.none", "Nothing recorded.")}</p>}
      </Card>
      <Card title={c("cc.errors", "Recent pipeline errors")}>
        {d.recent_errors.length ? <ul className="cc-events">{d.recent_errors.map((e, i) => <li key={i} className="error"><time>{when(e.at, lang)}</time><span>{e.agent}</span>{e.event}{e.detail ? ` — ${e.detail}` : ""}</li>)}</ul> : <p className="muted">{c("cc.no_err", "No errors recorded.")}</p>}
      </Card>
    </div>
  );
}

/* ------------------------------------------------------------ farm data explorer */
interface FarmRow { id: string; name: string; crop_type: string; owner: string }
export function ExplorerTab() {
  const { c, lang } = useC();
  const [q, setQ] = useState(""); const [farm, setFarm] = useState(""); const [ds, setDs] = useState(""); const [page, setPage] = useState(1); const [err, setErr] = useState("");
  const farms = useLoad<FarmRow[]>(`/cloud-center/explorer/farms?q=${encodeURIComponent(q)}`);
  const sum = useLoad<{ farm: FarmRow & { area_ha: number | null }; datasets: { dataset: string; rows: number; last: string | null }[]; managed_files: number }>(farm ? `/cloud-center/explorer/${farm}` : null);
  const rows = useLoad<{ total: number; size: number; rows: Record<string, unknown>[] }>(farm && ds ? `/cloud-center/explorer/${farm}/${ds}?page=${page}&size=10` : null);
  useEffect(() => { setDs(""); setPage(1); }, [farm]);
  const cols = rows.data?.rows[0] ? Object.keys(rows.data.rows[0]).slice(0, 8) : [];
  return (
    <div className="cc-stack">
      <Card title={c("cc.pick_farm", "Choose a farm")}>
        <div className="cc-filters"><input type="search" placeholder={c("cc.search_farm", "Search farm or owner e-mail…")} value={q} onChange={(e) => setQ(e.target.value)} aria-label="search farm" />
          <select value={farm} onChange={(e) => setFarm(e.target.value)} aria-label="farm"><option value="">{c("cc.select", "Select…")}</option>{(farms.data ?? []).map((f) => <option key={f.id} value={f.id}>{f.name} · {f.owner}</option>)}</select></div>
      </Card>
      {sum.data && (
        <Card title={`${sum.data.farm.name} · ${sum.data.farm.crop_type}`}>
          <div className="cc-cards">{sum.data.datasets.map((d) => (
            <button key={d.dataset} className={`cc-card cc-btn ${ds === d.dataset ? "on" : ""}`} onClick={() => { setDs(d.dataset); setPage(1); }}><span>{d.dataset}</span><b>{d.rows}</b><small>{d.last ? when(d.last, lang) : c("cc.no_rows", "no data")}</small></button>))}
            <div className="cc-card"><span>{c("cc.files", "Managed files")}</span><b>{sum.data.managed_files}</b><small>{sum.data.farm.owner}</small></div></div>
        </Card>)}
      {ds && (
        <Card title={ds} actions={<button className="btn" onClick={() => saveBlob(`/cloud-center/explorer/${farm}/${ds}/csv`, `${ds}.csv`).catch((e) => setErr(e.message))}>CSV</button>}>
          <ErrorNote msg={err || rows.error} />
          {rows.loading && !rows.data ? <Spinner /> : !rows.data?.rows.length ? <p className="muted">{c("cc.no_rows", "No data for this farm.")}</p> : <>
            <div className="table-wrap"><table><thead><tr>{cols.map((k) => <th key={k}>{k}</th>)}</tr></thead>
              <tbody>{rows.data.rows.map((r, i) => <tr key={i}>{cols.map((k) => <td key={k}>{typeof r[k] === "object" ? JSON.stringify(r[k]).slice(0, 60) : String(r[k] ?? "—").slice(0, 60)}</td>)}</tr>)}</tbody></table></div>
            <small className="muted">{c("cc.cols", "First 8 columns shown. Images and binary data are never shown here; the CSV has all other columns.")}</small>
            <div className="cc-pager"><button className="btn" disabled={page <= 1} onClick={() => setPage(page - 1)}>‹</button><span>{page} / {Math.max(1, Math.ceil(rows.data.total / rows.data.size))}</span><button className="btn" disabled={page * rows.data.size >= rows.data.total} onClick={() => setPage(page + 1)}>›</button></div></>}
        </Card>)}
    </div>
  );
}

/* ------------------------------------------------------------ integrations */
interface Integ { key: string; name: string; configured: boolean; detail: string; testable: boolean }
export function IntegrationsTab() {
  const { c } = useC();
  const l = useLoad<{ items: Integ[]; note: string }>("/cloud-center/integrations");
  const [res, setRes] = useState<Record<string, { ok: boolean; message: string; ms: number }>>({}); const [busy, setBusy] = useState(""); const [err, setErr] = useState("");
  const test = async (k: string) => { setBusy(k); setErr(""); try { const r = await post<{ ok: boolean; message: string; ms: number }>(`/cloud-center/integrations/${k}/test`); setRes((x) => ({ ...x, [k]: r })); } catch (e) { setErr((e as Error).message); } setBusy(""); };
  if (l.loading && !l.data) return <Spinner />;
  if (!l.data) return <ErrorNote msg={l.error} />;
  return (
    <div className="cc-stack"><div className="note info">{l.data.note}</div><ErrorNote msg={err} />
      <div className="cl-grid">{l.data.items.map((i) => (
        <article key={i.key} className={`cl-svc ${i.configured ? "ok" : "off"}`}><header><h3>{i.name}</h3><span className="cl-state">{i.configured ? c("cc.st.configured", "Configured") : ["redis", "aws"].includes(i.key) ? c("cc.st.not_used", "Not used") : c("cc.st.not_configured", "Not configured")}</span></header>
          <p>{i.detail}</p>
          {i.testable && <div className="sc-row"><button className="btn" disabled={busy === i.key} onClick={() => test(i.key)}>{busy === i.key ? "…" : c("cc.test", "Test connection")}</button></div>}
          {res[i.key] && <div className={`note ${res[i.key].ok ? "ok" : "error"}`} role="status">{res[i.key].ok ? "✔ " : "✖ "}{res[i.key].message} ({res[i.key].ms} ms)</div>}</article>))}</div>
    </div>
  );
}

/* ------------------------------------------------------------ database center (read-only) */
interface Db { database: { version: string; name: string; size_bytes: number; connections: number; active_connections: number; tables: number; approx_rows: number };
  tables: { name: string; rows: number; dead: number; bytes: number; index_bytes: number }[]; extensions: { name: string; version: string }[]; missing_tables: string[]; long_queries: { pid: number; seconds: number; query: string }[]; note: string }
export function DatabaseTab() {
  const { c } = useC();
  const d = useLoad<Db>("/cloud-center/database", { refreshMs: 30000 });
  if (d.loading && !d.data) return <Spinner />;
  if (!d.data) return <ErrorNote msg={d.error} />;
  const x = d.data;
  return (
    <div className="cc-stack">
      {x.missing_tables.length > 0 && <div className="note error" role="alert">{c("cc.missing", "Missing tables")}: {x.missing_tables.join(", ")}. {x.note}</div>}
      <div className="cc-cards"><div className="cc-card"><span>{c("cc.dbsize", "Database size")}</span><b>{bytes(x.database.size_bytes)}</b><small>{x.database.name}</small></div>
        <div className="cc-card"><span>{c("cc.tables", "Tables")}</span><b>{x.database.tables}</b></div><div className="cc-card"><span>{c("cc.rows", "Rows (approx.)")}</span><b>{x.database.approx_rows.toLocaleString()}</b></div>
        <div className="cc-card"><span>{c("cc.conn", "Connections")}</span><b>{x.database.connections}</b><small>{x.database.active_connections} {c("cc.active_q", "active")}</small></div></div>
      <Card title={x.database.version}><small className="muted">{c("cc.ext", "Extensions")}: {x.extensions.map((e) => `${e.name} ${e.version}`).join(" · ")}</small></Card>
      <Card title={c("cc.tabs", "Tables")}>
        <div className="table-wrap"><table><thead><tr><th>{c("cc.name", "Name")}</th><th>{c("cc.rows", "Rows")}</th><th>{c("cc.size", "Size")}</th><th>{c("cc.idx", "Indexes")}</th><th>{c("cc.dead", "Dead rows")}</th></tr></thead>
          <tbody>{x.tables.map((t) => <tr key={t.name}><td>{t.name}</td><td>{t.rows.toLocaleString()}</td><td>{bytes(t.bytes)}</td><td>{bytes(t.index_bytes)}</td><td>{t.dead}</td></tr>)}</tbody></table></div>
        <small className="muted">{c("cc.ro", "Read-only overview. There is no SQL console here by design.")}</small>
      </Card>
      {x.long_queries.length > 0 && <Card title={c("cc.slow", "Queries running longer than 5 s")}><ul className="cc-events">{x.long_queries.map((q) => <li key={q.pid} className="warning"><span>{q.seconds}s</span>{q.query}</li>)}</ul></Card>}
    </div>
  );
}

/* ------------------------------------------------------------ security & audit */
interface Sec { checks: { key: string; ok: boolean; text: string; fix: string }[]; admins: { email: string; full_name: string }[]; last_24h: { failed_logins: number; logins: number; admin_actions: number }; note: string }
export function SecurityTab() {
  const { c, lang } = useC();
  const s = useLoad<Sec>("/cloud-center/security");
  const [ev, setEv] = useState(""); const [em, setEm] = useState(""); const [page, setPage] = useState(1);
  const a = useLoad<{ total: number; size: number; items: { created_at: string; event: string; email: string | null; ip_address: string | null; detail: unknown }[] }>(`/cloud-center/audit?event=${encodeURIComponent(ev)}&email=${encodeURIComponent(em)}&page=${page}`);
  return (
    <div className="cc-stack">
      {s.data && <>
        <div className="cc-cards"><div className="cc-card"><span>{c("cc.logins", "Sign-ins (24 h)")}</span><b>{s.data.last_24h.logins}</b></div><div className="cc-card"><span>{c("cc.failed", "Failed sign-ins (24 h)")}</span><b>{s.data.last_24h.failed_logins}</b></div>
          <div className="cc-card"><span>{c("cc.adm_act", "Admin actions (24 h)")}</span><b>{s.data.last_24h.admin_actions}</b></div><div className="cc-card"><span>{c("cc.admins", "Administrators")}</span><b>{s.data.admins.length}</b><small>{s.data.admins.map((x) => x.email).join(", ")}</small></div></div>
        <Card title={c("cc.checks", "Security checks")}><ul className="cc-events">{s.data.checks.map((k) => <li key={k.key} className={k.ok ? "info" : "warning"}><span>{k.ok ? "✔" : "!"}</span>{k.text}{!k.ok && <small className="muted"> — {k.fix}</small>}</li>)}</ul><small className="muted">{s.data.note}</small></Card></>}
      <Card title={c("cc.audit", "Audit log")}>
        <div className="cc-filters"><input placeholder={c("cc.ev_prefix", "Event starts with… (e.g. cloud.)")} value={ev} onChange={(e) => { setEv(e.target.value); setPage(1); }} aria-label="event" /><input placeholder={c("cc.by_user", "User e-mail…")} value={em} onChange={(e) => { setEm(e.target.value); setPage(1); }} aria-label="user" /></div>
        {!a.data ? <Spinner /> : !a.data.items.length ? <p className="muted">{c("cc.none", "Nothing recorded.")}</p> : <>
          <div className="table-wrap"><table><thead><tr><th>{c("cc.when", "When")}</th><th>{c("cc.event", "Event")}</th><th>{c("cc.user", "User")}</th><th>IP</th><th>{c("cc.detail", "Detail")}</th></tr></thead>
            <tbody>{a.data.items.map((r, i) => <tr key={i}><td>{when(r.created_at, lang)}</td><td>{r.event}</td><td>{r.email ?? "—"}</td><td>{r.ip_address ?? "—"}</td><td><small>{JSON.stringify(r.detail).slice(0, 90)}</small></td></tr>)}</tbody></table></div>
          <div className="cc-pager"><button className="btn" disabled={page <= 1} onClick={() => setPage(page - 1)}>‹</button><span>{page} / {Math.max(1, Math.ceil(a.data.total / a.data.size))}</span><button className="btn" disabled={page * a.data.size >= a.data.total} onClick={() => setPage(page + 1)}>›</button></div></>}
      </Card>
    </div>
  );
}

/* ------------------------------------------------------------ cloud settings */
interface Setting { value: unknown; source?: string; [k: string]: unknown }
export function SettingsTab() {
  const { c } = useC();
  const s = useLoad<Record<string, unknown>>("/cloud-center/settings");
  const [vals, setVals] = useState<Record<string, string>>({}); const [msg, setMsg] = useState(""); const [err, setErr] = useState("");
  const keys = ["backup_schedule", "backup_keep", "backup_dir", "storage_quota_mb", "max_upload_mb"];
  const val = (k: string) => { const v = s.data?.[k] as Setting | string | number | undefined; return v && typeof v === "object" ? String((v as Setting).value ?? "") : String(v ?? ""); };
  useEffect(() => { if (s.data) setVals(Object.fromEntries(keys.map((k) => [k, val(k)]))); }, [s.data]);   // eslint-disable-line react-hooks/exhaustive-deps
  const save = async (k: string) => {
    setMsg(""); setErr(""); const raw = vals[k]; const v = ["backup_keep", "storage_quota_mb", "max_upload_mb"].includes(k) ? Number(raw) : raw;
    try { await api("/cloud-center/settings", { method: "PUT", json: { key: k, value: v } }); setMsg(c("cc.saved", "Saved.")); s.reload(); } catch (e) { setErr((e as Error).message); }
  };
  if (s.loading && !s.data) return <Spinner />;
  const L: Record<string, string> = { backup_schedule: c("cc.freq", "Backup schedule"), backup_keep: c("cc.keep", "Scheduled backups to keep"), backup_dir: c("cc.where", "Backup folder (full path)"), storage_quota_mb: c("cc.quota_mb", "Storage per user (MB)"), max_upload_mb: c("cc.max_up", "Largest upload (MB)") };
  return (
    <div className="cc-stack"><div className="note info">{c("cc.set_note", "Passwords, API keys and database credentials are never shown or changed here. Set them in the .env file.")}</div>
      {msg && <div className="note ok" role="status">{msg}</div>}<ErrorNote msg={err || s.error} />
      <Card title={c("cc.tab.settings", "Settings")}>
        <div className="cc-settings">{keys.map((k) => (
          <label key={k}>{L[k]}
            <span className="cc-row">{k === "backup_schedule" ? <select value={vals[k] ?? ""} onChange={(e) => setVals({ ...vals, [k]: e.target.value })}>{["manual", "daily", "weekly", "monthly"].map((o) => <option key={o}>{o}</option>)}</select>
              : <input value={vals[k] ?? ""} onChange={(e) => setVals({ ...vals, [k]: e.target.value })} />}
              <button className="btn" type="button" onClick={() => save(k)} disabled={(vals[k] ?? "") === val(k)}>{c("cc.save", "Save")}</button></span></label>))}</div>
      </Card>
    </div>
  );
}
