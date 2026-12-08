import { useState } from "react";
import { useLoad } from "../../hooks";
import { Card, ErrorNote, Spinner } from "../common";
import { post, useC, when } from "./shared";

interface J { id: string; kind: string; status: string; farm?: string | null; trigger?: string; attempts?: number; created_at: string; finished_at?: string | null; error?: string | null; duration_s?: number | null; mode?: string }
interface Detail extends J { logs?: { at: string; agent: string; event: string; status: string; duration_ms: number | null }[]; note?: string | null; result?: unknown; max_attempts?: number }
const ST = ["", "QUEUED", "RUNNING", "COMPLETED", "FAILED", "CANCELLED", "RETRYING"];

export default function JobsTab({ admin }: { admin: boolean }) {
  const { c, lang } = useC();
  const [st, setSt] = useState(""); const [q, setQ] = useState(""); const [kind, setKind] = useState(""); const [page, setPage] = useState(1);
  const list = useLoad<{ items: J[]; total: number; size: number }>(`/cloud-center/jobs?status=${st}&q=${encodeURIComponent(q)}&kind=${kind}&page=${page}&size=15`, { refreshMs: 5000 });
  const stats = useLoad<{ by_status: Record<string, number>; avg_duration_s: number | null; failure_rate_pct: number | null; window: string }>("/cloud-center/jobs/stats", { refreshMs: 10000 });
  const [sel, setSel] = useState<string | null>(null);
  const det = useLoad<Detail>(sel ? `/cloud-center/jobs/${sel}` : null, { refreshMs: 4000 });
  const [msg, setMsg] = useState(""); const [err, setErr] = useState("");
  const act = async (id: string, what: "retry" | "cancel") => { setErr(""); setMsg(""); try { const r = await post<{ message: string }>(`/cloud-center/jobs/${id}/${what}`); setMsg(r.message); list.reload(); stats.reload(); det.reload(); } catch (e) { setErr((e as Error).message); } };
  const s = stats.data;
  return (
    <div className="cc-stack">
      {s && <div className="cc-cards">{["QUEUED", "RUNNING", "COMPLETED", "FAILED", "RETRYING", "CANCELLED"].map((k) => <div key={k} className="cc-card"><span>{c(`cc.job.${k.toLowerCase()}`, k.toLowerCase())}</span><b>{s.by_status[k] ?? 0}</b><small>{s.window}</small></div>)}
        <div className="cc-card"><span>{c("cc.avg", "Average duration")}</span><b>{s.avg_duration_s != null ? `${s.avg_duration_s}s` : "—"}</b><small>{s.failure_rate_pct != null ? `${c("cc.fail_rate", "failure rate")} ${s.failure_rate_pct}%` : ""}</small></div></div>}
      <Card title={c("cc.jobs_title", "Jobs")}>
        <div className="cc-filters">
          <select value={st} onChange={(e) => { setSt(e.target.value); setPage(1); }} aria-label="status">{ST.map((x) => <option key={x} value={x}>{x || c("cc.all_status", "All statuses")}</option>)}</select>
          {admin && <select value={kind} onChange={(e) => { setKind(e.target.value); setPage(1); }} aria-label="kind"><option value="">{c("cc.all_kinds", "All kinds")}</option><option value="monitoring">monitoring</option><option value="backup">backup</option></select>}
          <input type="search" placeholder={c("cc.job_search", "Search id, farm or error…")} value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} aria-label="search" />
        </div>
        {msg && <div className="note ok" role="status">{msg}</div>}<ErrorNote msg={err || list.error} />
        {list.loading && !list.data ? <Spinner /> : !list.data?.items.length ? <p className="muted">{c("cc.no_jobs", "No jobs match.")}</p> : (
          <div className="table-wrap"><table><thead><tr><th>ID</th><th>{c("cc.kind", "Kind")}</th><th>{c("cc.farm", "Farm")}</th><th>{c("cc.status", "Status")}</th><th>{c("cc.when", "Created")}</th><th /></tr></thead>
            <tbody>{list.data.items.map((j) => (
              <tr key={j.kind + j.id}><td><code>{j.id.slice(0, 8)}</code></td><td>{j.kind}{j.mode === "synthetic" && <small> · SYNTHETIC DEMO</small>}</td><td>{j.farm ?? "—"}</td><td><span className={`cl-j ${j.status.toLowerCase()}`}>{j.status}</span></td><td>{when(j.created_at, lang)}</td>
                <td className="cc-actions"><button className="btn" onClick={() => setSel(j.id)}>{c("cc.details", "Details")}</button>
                  {j.kind === "monitoring" && ["FAILED", "CANCELLED"].includes(j.status) && <button className="btn" onClick={() => act(j.id, "retry")}>{c("cc.retry", "Retry")}</button>}
                  {j.kind === "monitoring" && j.status === "QUEUED" && <button className="btn" onClick={() => act(j.id, "cancel")}>{c("cc.cancel", "Cancel")}</button>}</td></tr>))}</tbody></table></div>)}
        {list.data && list.data.total > list.data.size && <div className="cc-pager"><button className="btn" disabled={page <= 1} onClick={() => setPage(page - 1)}>‹</button><span>{page} / {Math.ceil(list.data.total / list.data.size)}</span><button className="btn" disabled={page * list.data.size >= list.data.total} onClick={() => setPage(page + 1)}>›</button></div>}
      </Card>
      {sel && (
        <Card title={`${c("cc.job", "Job")} ${sel.slice(0, 8)}`} actions={<button className="btn" onClick={() => setSel(null)}>✕</button>}>
          {!det.data ? <Spinner /> : <>
            <dl className="ai-meta"><dt>{c("cc.status", "Status")}</dt><dd>{det.data.status}</dd><dt>{c("cc.attempts", "Attempts")}</dt><dd>{det.data.attempts ?? 0}{det.data.max_attempts ? ` / ${det.data.max_attempts}` : ""}</dd>
              <dt>{c("cc.started", "Started")}</dt><dd>{when(det.data.created_at, lang)}</dd><dt>{c("cc.finished", "Finished")}</dt><dd>{when(det.data.finished_at, lang)}</dd></dl>
            {det.data.error && <div className="note error">{det.data.error}</div>}
            <h4>{c("cc.logs", "Log")}</h4>
            {det.data.logs?.length ? <ul className="cc-events">{det.data.logs.map((l, i) => <li key={i} className={l.status === "error" || l.status === "failed" ? "error" : "info"}><time>{when(l.at, lang)}</time><span>{l.agent}</span>{l.event}{l.duration_ms != null ? ` (${l.duration_ms} ms)` : ""}</li>)}</ul> : <p className="muted">{det.data.note ?? c("cc.no_logs", "No log lines were recorded for this job.")}</p>}</>}
        </Card>)}
    </div>
  );
}
