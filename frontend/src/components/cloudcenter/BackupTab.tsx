import { useEffect, useState } from "react";
import { api } from "../../api";
import { useLoad } from "../../hooks";
import { Card, ErrorNote, Spinner } from "../common";
import { bytes, del, post, saveBlob, useC, when } from "./shared";

interface B { id: string; kind: string; trigger: string; status: string; filename: string | null; size_bytes: number | null; location: string | null; verified_ok: boolean | null; verified_at: string | null; error: string | null; created_at: string; finished_at: string | null }
interface Data { items: B[]; tools: Record<string, { available: boolean; version: string | null; hint?: string }>; schedule: string; keep: number; folder: { path: string; independent: boolean; label: string; free_bytes?: number };
  restores: { id: string; backup_id: string; status: string; error: string | null; started_at: string }[]; storage_note: string | null }

export default function BackupTab() {
  const { c, lang } = useC();
  const [running, setRunning] = useState(false);
  const d = useLoad<Data>("/cloud-center/backups", { refreshMs: running ? 2000 : 15000 });
  const [kind, setKind] = useState("full"); const [msg, setMsg] = useState(""); const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  const [rest, setRest] = useState<B | null>(null); const [word, setWord] = useState("");
  const [exp, setExp] = useState<B | null>(null); const [dir, setDir] = useState("");
  const [sched, setSched] = useState(""); const [keep, setKeep] = useState("");
  useEffect(() => { setRunning(!!d.data?.items.some((b) => b.status === "running") || !!d.data?.restores.some((r) => r.status === "running")); }, [d.data]);
  useEffect(() => { if (d.data) { setSched((s) => s || d.data!.schedule); setKeep((k) => k || String(d.data!.keep)); } }, [d.data]);
  const go = async (fn: () => Promise<string | void>) => { setErr(""); setMsg(""); setBusy(true); try { const m = await fn(); if (m) setMsg(m); d.reload(); } catch (e) { setErr((e as Error).message); } setBusy(false); };
  if (d.loading && !d.data) return <Spinner />;
  if (!d.data) return <ErrorNote msg={d.error} />;
  const x = d.data; const toolsOk = x.tools.pg_dump?.available && x.tools.pg_restore?.available;
  return (
    <div className="cc-stack">
      {!toolsOk && <div className="note error" role="alert">{c("cc.no_tools", "pg_dump / pg_restore were not found, so backups cannot be created. Install the PostgreSQL client tools (they are included in the Docker image) or set PG_BIN_DIR.")}</div>}
      <div className={`note ${x.folder.independent ? "ok" : "warn"}`}><b>{c("cc.where", "Backup folder")}:</b> <code>{x.folder.path}</code><br />{x.folder.label}.{!x.folder.independent && " " + c("cc.copy_away", "Copy backups to another drive or computer with “Copy to folder” or Download.")}</div>
      {x.storage_note && <div className="note info">{x.storage_note}</div>}
      <Card title={c("cc.create", "Create a backup")}>
        <div className="cc-form">
          <label>{c("cc.what", "What to include")}<select value={kind} onChange={(e) => setKind(e.target.value)}><option value="full">{c("cc.full", "Everything (database + files)")}</option><option value="database">{c("cc.db_only", "Database only")}</option><option value="files">{c("cc.files_only", "Uploaded files only")}</option></select></label>
          <button className="btn primary" disabled={busy || running || !toolsOk} onClick={() => go(async () => { await post("/cloud-center/backups", { kind }); return c("cc.started", "Backup started. This page updates when it finishes."); })}>{running ? c("cc.working", "Working…") : c("cc.backup_now", "Back up now")}</button>
        </div>
        <small className="muted">{c("cc.tools", "Tools")}: {Object.entries(x.tools).map(([k, v]) => `${k} ${v.available ? v.version ?? "✔" : "✖"}`).join(" · ")}</small>
      </Card>
      <Card title={c("cc.schedule", "Automatic backups")}>
        <div className="cc-form">
          <label>{c("cc.freq", "How often")}<select value={sched} onChange={(e) => setSched(e.target.value)}>{["manual", "daily", "weekly", "monthly"].map((s) => <option key={s} value={s}>{s}</option>)}</select></label>
          <label>{c("cc.keep", "Scheduled backups to keep")}<input type="number" min={1} max={90} value={keep} onChange={(e) => setKeep(e.target.value)} /></label>
          <button className="btn" disabled={busy} onClick={() => go(async () => { await api("/cloud-center/settings", { method: "PUT", json: { key: "backup_schedule", value: sched } }); await api("/cloud-center/settings", { method: "PUT", json: { key: "backup_keep", value: Number(keep) } }); return c("cc.saved", "Saved."); })}>{c("cc.save", "Save")}</button>
        </div>
        <small className="muted">{c("cc.sched_note", "Only the API/worker process running keeps the schedule; if the computer is off, the backup happens when it is next on. Manual backups are never deleted automatically.")}</small>
      </Card>
      {msg && <div className="note ok" role="status">{msg}</div>}<ErrorNote msg={err} />
      <Card title={c("cc.history_b", "Backups")}>
        {!x.items.length ? <p className="muted">{c("cc.no_backup", "No backups yet.")}</p> : (
          <div className="table-wrap"><table><thead><tr><th>{c("cc.when", "Created")}</th><th>{c("cc.kind", "Kind")}</th><th>{c("cc.size", "Size")}</th><th>{c("cc.status", "Status")}</th><th>{c("cc.integrity", "Integrity")}</th><th /></tr></thead>
            <tbody>{x.items.map((b) => (
              <tr key={b.id}><td>{when(b.created_at, lang)}</td><td>{b.kind} · {b.trigger}</td><td>{bytes(b.size_bytes)}</td>
                <td><span className={`cl-j ${b.status === "completed" ? "succeeded" : b.status === "failed" ? "failed" : "running"}`}>{b.status}</span>{b.error && <small className="cc-bad"> {b.error}</small>}</td>
                <td>{b.verified_ok == null ? <span className="muted">{c("cc.unchecked", "not checked")}</span> : b.verified_ok ? <span className="cc-ok">✔ {c("cc.verified", "verified")} {when(b.verified_at, lang)}</span> : <span className="cc-bad">✖ {c("cc.damaged", "damaged or missing")}</span>}</td>
                <td className="cc-actions">{b.status === "completed" && <>
                  <button className="btn" disabled={busy} onClick={() => go(async () => { const r = await post<{ ok: boolean; problems?: string[] }>(`/cloud-center/backups/${b.id}/verify`); if (!r.ok) throw new Error((r.problems ?? []).join("; ") || c("cc.bad_backup", "Verification failed.")); return c("cc.verify_ok", "Backup verified: every file matches its checksum."); })}>{c("cc.verify", "Verify")}</button>
                  <button className="btn" disabled={busy} onClick={() => go(async () => { await saveBlob(`/cloud-center/backups/${b.id}/download`, b.filename ?? "backup.tar.gz"); return c("cc.downloaded", "Downloaded."); })}>{c("cc.download", "Download")}</button>
                  <button className="btn" disabled={busy} onClick={() => { setExp(b); setDir(""); }}>{c("cc.copy", "Copy to folder")}</button>
                  <button className="btn danger" disabled={busy || running} onClick={() => { setRest(b); setWord(""); }}>{c("cc.restore", "Restore")}</button></>}
                  <button className="btn" disabled={busy || b.status === "running"} onClick={() => { if (confirm(c("cc.del_q", "Delete this backup permanently?"))) go(async () => { await del(`/cloud-center/backups/${b.id}`); return c("cc.deleted", "Deleted."); }); }}>{c("cc.delete", "Delete")}</button></td></tr>))}</tbody></table></div>)}
      </Card>
      {x.restores.length > 0 && <Card title={c("cc.restores", "Restore history")}><ul className="cc-events">{x.restores.map((r) => <li key={r.id} className={r.status === "failed" ? "error" : "info"}><time>{when(r.started_at, lang)}</time>{r.status}{r.error ? ` — ${r.error}` : ""}</li>)}</ul></Card>}
      {exp && (
        <div className="cc-modal" role="dialog" aria-modal="true" onClick={() => setExp(null)}><div onClick={(e) => e.stopPropagation()}>
          <header><b>{c("cc.copy", "Copy to folder")}</b><button className="btn" onClick={() => setExp(null)}>✕</button></header>
          <p>{c("cc.copy_help", "Type the full path of a folder on the computer where the API runs (for example an external drive: E:\\AgriBackups). The copy is checked against the original.")}</p>
          <input value={dir} onChange={(e) => setDir(e.target.value)} placeholder="E:\AgriBackups" aria-label="folder" />
          <div className="sc-row"><button className="btn primary" disabled={!dir.trim() || busy} onClick={() => go(async () => { const r = await post<{ destination: string; label: string }>(`/cloud-center/backups/${exp.id}/export`, { target_dir: dir.trim() }); setExp(null); return `${c("cc.copied", "Copied to")} ${r.destination} — ${r.label}`; })}>{c("cc.copy_go", "Copy")}</button></div></div></div>)}
      {rest && (
        <div className="cc-modal" role="dialog" aria-modal="true" onClick={() => setRest(null)}><div onClick={(e) => e.stopPropagation()}>
          <header><b>{c("cc.restore_title", "Restore this backup?")}</b><button className="btn" onClick={() => setRest(null)}>✕</button></header>
          <div className="note error">{c("cc.restore_warn", "This REPLACES the current database and uploaded files with the state from {d}. Anything added since then will be lost, and you may be signed out because accounts and sessions come from the backup. The archive is verified first and a safety backup of the current data is taken before anything changes.", { d: when(rest.created_at, lang) })}</div>
          <label>{c("cc.type", "Type RESTORE to confirm")}<input value={word} onChange={(e) => setWord(e.target.value)} autoComplete="off" aria-label="confirm" /></label>
          <div className="sc-row"><button className="btn danger" disabled={word !== "RESTORE" || busy} onClick={() => go(async () => { await post(`/cloud-center/backups/${rest.id}/restore`, { confirm: word }); setRest(null); return c("cc.restore_started", "Restore started. Check “Restore history” below; sign in again if asked."); })}>{c("cc.restore_go", "Restore now")}</button></div></div></div>)}
    </div>
  );
}
