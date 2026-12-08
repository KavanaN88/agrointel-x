import { useEffect, useState } from "react";
import { ApiError } from "../../api";
import { useLoad } from "../../hooks";
import { Card, ErrorNote, Spinner } from "../common";
import { Bars, blobUrl, bytes, del, post, saveBlob, useC, when } from "./shared";

interface F { id: string; filename: string; category: string; content_type: string; size_bytes: number; sha256: string; source: string; status: string; integrity_ok: boolean | null; verified_at: string | null; created_at: string; farm_name?: string; owner?: string; trashed_at?: string | null }
interface List { items: F[]; total: number; page: number; size: number }
interface Usage { categories: { category: string; files: number; bytes: number }[]; farms: { farm: string; files: number; bytes: number }[]; trash: { files: number; bytes: number }; duplicates: { groups: number; wasted_bytes: number };
  quota: { used_bytes: number; limit_bytes: number }; linked_records: Record<string, { files: number; bytes: number }>; backend: string }
const CATS = ["farm_photos", "crop_photos", "soil_photos", "satellite_images", "ai_reports", "pdf_reports", "uploads", "exports", "documents", "other", "backups"];

export default function StorageTab({ admin }: { admin: boolean }) {
  const { c, lang } = useC();
  const [q, setQ] = useState(""); const [cat, setCat] = useState(""); const [farm, setFarm] = useState(""); const [status, setStatus] = useState<"active" | "trashed">("active");
  const [sort, setSort] = useState("new"); const [page, setPage] = useState(1); const [scope, setScope] = useState<"mine" | "all">("mine");
  const qs = `/cloud-center/files?status=${status}&sort=${sort}&page=${page}&size=15&scope=${scope}${q ? `&q=${encodeURIComponent(q)}` : ""}${cat ? `&category=${cat}` : ""}${farm ? `&farm_id=${farm}` : ""}`;
  const list = useLoad<List>(qs);
  const usage = useLoad<Usage>(`/cloud-center/storage/usage?scope=${scope}`);
  const farms = useLoad<{ id: string; name: string }[]>("/farms");
  const [msg, setMsg] = useState(""); const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  const [upCat, setUpCat] = useState(""); const [upFarm, setUpFarm] = useState("");
  const [preview, setPreview] = useState<{ f: F; url: string } | null>(null);
  useEffect(() => { setPage(1); }, [q, cat, farm, status, sort, scope]);
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview.url); }, [preview]);
  const reload = () => { list.reload(); usage.reload(); };
  const run = async (fn: () => Promise<unknown>, ok: string) => { setErr(""); setMsg(""); setBusy(true); try { await fn(); setMsg(ok); reload(); } catch (e) { setErr(e instanceof ApiError || e instanceof Error ? e.message : String(e)); } setBusy(false); };

  const upload = async (files: FileList | null) => {
    if (!files?.length) return;
    setErr(""); setMsg(""); setBusy(true); let dup = 0, n = 0;
    for (const f of Array.from(files)) {
      const fd = new FormData(); fd.append("file", f); if (upCat) fd.append("category", upCat); if (upFarm) fd.append("farm_id", upFarm);
      try { const r = await (await import("../../api")).api<{ duplicate: boolean }>("/cloud-center/files", { method: "POST", body: fd }); r.duplicate ? dup++ : n++; }
      catch (e) { setErr(`${f.name}: ${(e as Error).message}`); }
    }
    setMsg(c("cc.uploaded", "{n} uploaded, {d} already stored (not stored twice).", { n, d: dup })); setBusy(false); reload();
  };
  const open = async (f: F) => { try { setPreview({ f, url: await blobUrl(`/cloud-center/files/${f.id}/content`) }); } catch (e) { setErr((e as Error).message); } };
  const canPreview = (t: string) => t.startsWith("image/") || t === "application/pdf" || t.startsWith("text/");
  const u = usage.data; const pctUsed = u ? Math.min(100, (u.quota.used_bytes / u.quota.limit_bytes) * 100) : 0;

  return (
    <div className="cc-stack">
      {u && (
        <div className="cc-two">
          <Card title={c("cc.quota", "Your storage")}>
            <div className="cc-meter" role="progressbar" aria-valuenow={Math.round(pctUsed)} aria-valuemin={0} aria-valuemax={100}><i style={{ width: `${pctUsed}%` }} /></div>
            <p>{bytes(u.quota.used_bytes)} / {bytes(u.quota.limit_bytes)} · {c("cc.backend", "Backend")}: <b>{u.backend}</b></p>
            <small className="muted">{c("cc.trash_n", "Trash")}: {u.trash.files} ({bytes(u.trash.bytes)}) · {c("cc.dups", "Duplicate groups")}: {u.duplicates.groups} ({bytes(u.duplicates.wasted_bytes)})</small>
            <small className="muted">{c("cc.linked", "Also stored in the database (not counted above)")}: {c("cc.sat_img", "satellite NDVI images")} {u.linked_records.satellite_ndvi_images.files} ({bytes(u.linked_records.satellite_ndvi_images.bytes)}) · {c("cc.soil_img", "soil photos")} {u.linked_records.soil_photos.files} ({bytes(u.linked_records.soil_photos.bytes)})</small>
          </Card>
          <Card title={c("cc.by_cat", "By category")}>
            <Bars rows={u.categories.filter((x) => x.files).map((x) => ({ label: x.category, value: x.bytes, text: `${x.files} · ${bytes(x.bytes)}` }))} />
            {u.categories.every((x) => !x.files) && <p className="muted">{c("cc.empty", "No files yet.")}</p>}
          </Card>
        </div>)}
      <Card title={c("cc.upload", "Upload files")}>
        <div className="cc-form">
          <label>{c("cc.category", "Category")}<select value={upCat} onChange={(e) => setUpCat(e.target.value)}><option value="">{c("cc.auto_cat", "Detect automatically")}</option>{CATS.filter((x) => x !== "backups").map((x) => <option key={x}>{x}</option>)}</select></label>
          <label>{c("cc.farm", "Farm")}<select value={upFarm} onChange={(e) => setUpFarm(e.target.value)}><option value="">{c("cc.no_farm", "(none)")}</option>{(farms.data ?? []).map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</select></label>
          <label className="btn primary cc-file">{busy ? "…" : c("cc.choose", "Choose files")}<input type="file" multiple hidden disabled={busy} accept=".jpg,.jpeg,.png,.webp,.pdf,.csv,.txt,.json" onChange={(e) => { upload(e.target.files); e.target.value = ""; }} /></label>
        </div>
        <small className="muted">{c("cc.types", "JPG, PNG, WebP, PDF, CSV, TXT, JSON. The file type is checked from its content, not only its name.")}</small>
      </Card>
      <Card title={c("cc.explorer", "Storage Explorer")} actions={<button className="btn" onClick={() => run(() => saveBlob("/cloud-center/export", "agriagent-my-files.zip"), c("cc.exported", "Export downloaded."))}>{c("cc.export", "Export my files (ZIP)")}</button>}>
        <div className="cc-filters">
          <input type="search" placeholder={c("cc.search", "Search file name…")} value={q} onChange={(e) => setQ(e.target.value)} aria-label="search" />
          <select value={cat} onChange={(e) => setCat(e.target.value)} aria-label="category"><option value="">{c("cc.all_cat", "All categories")}</option>{CATS.map((x) => <option key={x}>{x}</option>)}</select>
          <select value={farm} onChange={(e) => setFarm(e.target.value)} aria-label="farm"><option value="">{c("cc.all_farms", "All farms")}</option>{(farms.data ?? []).map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</select>
          <select value={sort} onChange={(e) => setSort(e.target.value)} aria-label="sort"><option value="new">{c("cc.s_new", "Newest")}</option><option value="old">{c("cc.s_old", "Oldest")}</option><option value="big">{c("cc.s_big", "Largest")}</option><option value="name">{c("cc.s_name", "Name")}</option></select>
          <select value={status} onChange={(e) => setStatus(e.target.value as "active" | "trashed")} aria-label="status"><option value="active">{c("cc.active", "Files")}</option><option value="trashed">{c("cc.trash", "Trash")}</option></select>
          {admin && <select value={scope} onChange={(e) => setScope(e.target.value as "mine" | "all")} aria-label="scope"><option value="mine">{c("cc.mine", "My files")}</option><option value="all">{c("cc.everyone", "All users")}</option></select>}
        </div>
        {msg && <div className="note ok" role="status">{msg}</div>}<ErrorNote msg={err || list.error} />
        {list.loading && !list.data ? <Spinner /> : !list.data?.items.length ? <p className="muted">{status === "trashed" ? c("cc.trash_empty", "The trash is empty.") : c("cc.empty", "No files yet.")}</p> : (
          <div className="table-wrap"><table><thead><tr><th>{c("cc.name", "Name")}</th><th>{c("cc.category", "Category")}</th><th>{c("cc.size", "Size")}</th><th>{c("cc.farm", "Farm")}</th><th>{c("cc.when", "Added")}</th><th>{c("cc.integrity", "Integrity")}</th><th /></tr></thead>
            <tbody>{list.data.items.map((f) => (
              <tr key={f.id}><td title={f.sha256}>{f.filename}{f.source === "generated" && <small className="muted"> · {c("cc.generated", "generated")}</small>}{f.owner && <small className="muted"> · {f.owner}</small>}</td><td>{f.category}</td><td>{bytes(f.size_bytes)}</td><td>{f.farm_name ?? "—"}</td><td>{when(f.created_at, lang)}</td>
                <td>{f.integrity_ok == null ? <span className="muted">{c("cc.unchecked", "not checked")}</span> : f.integrity_ok ? <span className="cc-ok">✔ {c("cc.intact", "intact")}</span> : <span className="cc-bad">✖ {c("cc.damaged", "damaged or missing")}</span>}</td>
                <td className="cc-actions">{status === "active" ? <>
                  {canPreview(f.content_type) && <button className="btn" disabled={busy} onClick={() => open(f)}>{c("cc.preview", "Preview")}</button>}
                  <button className="btn" disabled={busy} onClick={() => run(() => saveBlob(`/cloud-center/files/${f.id}/content?download=true`, f.filename), c("cc.downloaded", "Downloaded."))}>{c("cc.download", "Download")}</button>
                  <button className="btn" disabled={busy} onClick={() => run(async () => { const r = await post<{ ok: boolean }>(`/cloud-center/files/${f.id}/verify`); if (!r.ok) throw new Error(c("cc.bad_file", "This file is missing or its content changed.")); }, c("cc.verified_ok", "File is intact."))}>{c("cc.verify", "Verify")}</button>
                  <button className="btn" disabled={busy} onClick={() => run(() => del(`/cloud-center/files/${f.id}`), c("cc.trashed", "Moved to trash."))}>{c("cc.delete", "Delete")}</button></> : <>
                  <button className="btn" disabled={busy} onClick={() => run(() => post(`/cloud-center/files/${f.id}/restore`), c("cc.restored", "Restored."))}>{c("cc.restore", "Restore")}</button>
                  <button className="btn danger" disabled={busy} onClick={() => { if (confirm(c("cc.purge_q", "Permanently delete this file? This cannot be undone."))) run(() => del(`/cloud-center/files/${f.id}?permanent=true`), c("cc.purged", "Permanently deleted.")); }}>{c("cc.purge", "Delete forever")}</button></>}</td></tr>))}</tbody></table></div>)}
        {list.data && list.data.total > list.data.size && <div className="cc-pager"><button className="btn" disabled={page <= 1} onClick={() => setPage(page - 1)}>‹</button><span>{page} / {Math.ceil(list.data.total / list.data.size)}</span><button className="btn" disabled={page * list.data.size >= list.data.total} onClick={() => setPage(page + 1)}>›</button></div>}
      </Card>
      {preview && (
        <div className="cc-modal" role="dialog" aria-modal="true" aria-label={preview.f.filename} onClick={() => setPreview(null)}>
          <div onClick={(e) => e.stopPropagation()}><header><b>{preview.f.filename}</b><button className="btn" onClick={() => setPreview(null)}>✕</button></header>
            {preview.f.content_type.startsWith("image/") ? <img src={preview.url} alt={preview.f.filename} /> : <iframe src={preview.url} title={preview.f.filename} sandbox="" />}</div>
        </div>)}
    </div>
  );
}
