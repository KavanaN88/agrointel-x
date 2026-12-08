"""Cloud Control Center API (local-first). Everyone signed in can manage THEIR OWN files and jobs; infrastructure pages (overview, backups,
restore, settings, events) need an admin role. Every state-changing infrastructure action is written to the audit log."""
from __future__ import annotations

import csv
import io
import time
import zipfile
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from ..audit import audit
from ..cloud import backup, events, files, jobcenter, metrics, storage
from ..config import settings
from ..db import q_all, q_one
from ..deps import current_user, rate_limit
from ..services import satellite

router = APIRouter(prefix="/api/cloud-center", tags=["cloud-center"])


def is_admin(user: dict) -> bool:
    return user["role"] in {r.strip() for r in settings.cloud_admin_roles.split(",")}


def admin(user: dict = Depends(current_user)) -> dict:
    if not is_admin(user):
        raise HTTPException(403, "This page is for administrators.")
    return user


def _fe(e: files.FileError):
    return HTTPException(e.status, e.message)


@router.get("/me")
def me(user: dict = Depends(current_user)):
    return {"admin": is_admin(user), "role": user["role"], "environment": "LOCAL DEVELOPMENT / LOCAL INFRASTRUCTURE" if not settings.is_production else settings.environment,
            "categories": list(files.CATEGORIES)}


# ------------------------------------------------------------------ files
@router.get("/files")
def list_files(q: str = Query("", max_length=80), category: str = "", farm_id: str = "", status: Literal["active", "trashed"] = "active", kind: str = "",
               date_from: str = "", date_to: str = "", sort: str = "new", scope: Literal["mine", "all"] = "mine", page: int = 1, size: int = 25, user: dict = Depends(current_user)):
    return files.listing(user, is_admin(user), scope == "all", q, category, farm_id, status, kind, date_from, date_to, sort, page, size)


@router.get("/storage/usage")
def storage_usage(scope: Literal["mine", "all"] = "mine", user: dict = Depends(current_user)):
    return files.usage(user, is_admin(user), scope == "all")


@router.post("/files", status_code=201, dependencies=[Depends(rate_limit("cloud-upload", 30))])
def upload(request: Request, file: UploadFile = File(...), category: str = Form(""), farm_id: str = Form(""), user: dict = Depends(current_user)):
    cap = int(events.get("max_upload_mb")) * 1024 * 1024
    data = file.file.read(cap + 1)
    if farm_id and not q_one("SELECT 1 AS x FROM farms WHERE id=%s AND user_id=%s", (farm_id, user["id"])):
        raise HTTPException(404, "Farm not found")
    try:
        r = files.save(user, file.filename or "file", data, category or None, farm_id or None)
    except files.FileError as e:
        raise _fe(e)
    audit("cloud.file.upload", str(user["id"]), request, file_id=str(r["id"]), duplicate=r["duplicate"], category=r["category"])
    return files.public(r)


def _own(fid: UUID, user: dict) -> dict:
    try:
        return files.fetch(str(fid), user, is_admin(user))
    except files.FileError as e:
        raise _fe(e)


@router.get("/files/{fid}")
def file_info(fid: UUID, user: dict = Depends(current_user)):
    return files.public(_own(fid, user))


@router.get("/files/{fid}/content")
def file_content(fid: UUID, request: Request, download: bool = False, user: dict = Depends(current_user)):
    r = _own(fid, user)
    try:
        data = files.read(r)
    except files.FileError as e:
        raise _fe(e)
    inline = r["content_type"] in files.INLINE and not download
    name = files.clean_name(r["filename"])
    if download:
        audit("cloud.file.download", str(user["id"]), request, file_id=str(fid))
    return Response(data, media_type=r["content_type"], headers={"Content-Disposition": f'{"inline" if inline else "attachment"}; filename="{name}"',
                                                                 "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox; default-src 'none'; img-src data:; style-src 'unsafe-inline'",
                                                                 "Cache-Control": "private, no-store"})


@router.post("/files/{fid}/verify")
def file_verify(fid: UUID, user: dict = Depends(current_user)):
    return files.verify(_own(fid, user))


@router.post("/files/verify-all", dependencies=[Depends(admin)])
def verify_all(limit: int = 500):
    res = [files.verify(r) for r in q_all("SELECT * FROM cloud_files WHERE status='active' ORDER BY coalesce(verified_at,'epoch') LIMIT %s", (min(limit, 2000),))]
    return {"checked": len(res), "failed": [x for x in res if not x["ok"]]}


@router.delete("/files/{fid}")
def file_delete(fid: UUID, request: Request, permanent: bool = False, user: dict = Depends(current_user)):
    r = _own(fid, user)
    if str(r["user_id"]) != str(user["id"]) and not is_admin(user):
        raise HTTPException(404, "File not found")
    try:
        if permanent:
            files.purge(r)
        else:
            files.trash(r)
    except files.FileError as e:
        raise _fe(e)
    audit("cloud.file.purge" if permanent else "cloud.file.trash", str(user["id"]), request, file_id=str(fid), filename=r["filename"])
    events.event("warning", "storage", f"{'Permanently deleted' if permanent else 'Moved to trash'}: {r['filename']}", file_id=str(fid))
    return {"ok": True, "permanent": permanent}


@router.post("/files/{fid}/restore")
def file_restore(fid: UUID, request: Request, user: dict = Depends(current_user)):
    r = _own(fid, user)
    files.restore(r)
    audit("cloud.file.restore", str(user["id"]), request, file_id=str(fid))
    return {"ok": True}


@router.get("/export")
def export_my_data(request: Request, user: dict = Depends(current_user)):
    """A ZIP of your active files plus an index.csv. Capped so one request cannot exhaust the server."""
    rows = q_all("SELECT * FROM cloud_files WHERE user_id=%s AND status='active' ORDER BY created_at", (user["id"],))
    if sum(r["size_bytes"] for r in rows) > 300 * 1024 * 1024:
        raise HTTPException(413, "Your files are larger than 300 MB; export them in smaller groups by farm.")
    buf = io.BytesIO()
    idx = io.StringIO(); w = csv.writer(idx); w.writerow(["id", "category", "filename", "farm_id", "content_type", "size_bytes", "sha256", "created_at"])
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for r in rows:
            try:
                z.writestr(f"{r['category']}/{str(r['id'])[:8]}-{files.clean_name(r['filename'])}", files.read(r))
                w.writerow([r["id"], r["category"], r["filename"], r["farm_id"], r["content_type"], r["size_bytes"], r["sha256"], r["created_at"].isoformat()])
            except files.FileError:
                continue
        z.writestr("index.csv", idx.getvalue())
    audit("cloud.export", str(user["id"]), request, files=len(rows))
    return Response(buf.getvalue(), media_type="application/zip", headers={"Content-Disposition": 'attachment; filename="agriagent-my-files.zip"'})


# ------------------------------------------------------------------ jobs
@router.get("/jobs")
def jobs_list(status: str = "", q: str = Query("", max_length=80), farm_id: str = "", kind: str = "", page: int = 1, size: int = 20, user: dict = Depends(current_user)):
    return jobcenter.listing(user, is_admin(user), status.upper(), q, farm_id, kind, page, size)


@router.get("/jobs/stats")
def jobs_stats(user: dict = Depends(current_user)):
    return jobcenter.stats(user, is_admin(user))


@router.get("/jobs/{jid}")
def job_detail(jid: UUID, user: dict = Depends(current_user)):
    d = jobcenter.detail(str(jid), user, is_admin(user))
    if not d:
        raise HTTPException(404, "Job not found")
    return d


def _jobact(res: str, ok_msg: str):
    if res == "notfound": raise HTTPException(404, "Job not found")
    if res == "state": raise HTTPException(409, "This job is not in a state where that is possible.")
    if res == "busy": raise HTTPException(409, "Another job for this farm is already waiting or running.")
    return {"ok": True, "message": ok_msg}


@router.post("/jobs/{jid}/retry")
def job_retry(jid: UUID, request: Request, user: dict = Depends(current_user)):
    r = _jobact(jobcenter.retry(str(jid), user, is_admin(user)), "Job queued again")
    audit("cloud.job.retry", str(user["id"]), request, job_id=str(jid))
    return r


@router.post("/jobs/{jid}/cancel")
def job_cancel(jid: UUID, request: Request, user: dict = Depends(current_user)):
    r = _jobact(jobcenter.cancel(str(jid), user, is_admin(user)), "Job cancelled")
    audit("cloud.job.cancel", str(user["id"]), request, job_id=str(jid))
    return r


# ------------------------------------------------------------------ overview / monitoring (admin)
def _count(sql: str, *a) -> int:
    return int(q_one(sql, a or None)["n"])


@router.get("/overview")
def overview(user: dict = Depends(admin)):
    t0 = time.perf_counter()
    try:
        metrics.sample()
    except Exception:
        pass
    sysm = metrics.system(); dbm = metrics.database(); hb = events.heartbeats()
    st = files.backend(); st_state, st_detail = "ok", "reachable"
    try:
        st.ping()
    except Exception as e:
        st_state, st_detail = "unavailable", str(e)[:150]
    usage = files.usage(user, True, True)
    def svc(name, state, detail, **x): return {"name": name, "state": state, "detail": detail, **x}
    def beat(key, label):
        b = hb.get(key)
        if b is None: return svc(label, "not_seen", "No heartbeat recorded yet. It is not running, or has not started.")
        return svc(label, "running" if b["age_s"] < 90 else "stale", f"Last heartbeat {int(b['age_s'])} s ago", age_s=int(b["age_s"]))
    jobs = {r["status"]: r["n"] for r in q_all("SELECT status, count(*) AS n FROM monitor_jobs GROUP BY status")}
    lb = q_one("SELECT created_at, finished_at, filename, kind, location, verified_ok FROM cloud_backups WHERE status='completed' ORDER BY finished_at DESC LIMIT 1")
    lag = q_one("SELECT max(created_at) AS t FROM agent_runs")["t"]
    live = satellite.live_available()
    out = {
        "environment": "LOCAL DEVELOPMENT / LOCAL INFRASTRUCTURE" if not settings.is_production else settings.environment,
        "note": "This is local infrastructure on your own computer. Nothing here runs on AWS.",
        "services": [svc("API server", "running", f"Up {sysm['api_uptime_s']} s"),
                     svc("PostgreSQL", "running", f"{dbm['version']} · {dbm['connections']} connection(s)"),
                     svc("File storage", st_state, f"Backend: {st.name}. {st_detail}"),
                     beat("worker", "Background worker"), beat("maintenance", "Scheduler / maintenance"),
                     svc("Redis", "not_used", "This setup does not use Redis; jobs are queued in PostgreSQL and survive restarts."),
                     svc("Satellite provider", "configured" if live else "not_configured", "Live Sentinel-2 provider available." if live else "No live provider configured: only SYNTHETIC DEMO data.")],
        "cards": {"database_size_bytes": dbm["size_bytes"], "db_connections": dbm["connections"], "disk_free_bytes": sysm["disk_free"], "disk_used_pct": sysm["disk_pct"],
                  "managed_files": sum(c["files"] for c in usage["categories"]), "managed_bytes": sum(c["bytes"] for c in usage["categories"]),
                  "linked_images": usage["linked_records"]["satellite_ndvi_images"]["files"] + usage["linked_records"]["soil_photos"]["files"],
                  "linked_bytes": usage["linked_records"]["satellite_ndvi_images"]["bytes"] + usage["linked_records"]["soil_photos"]["bytes"],
                  "users": _count("SELECT count(*) AS n FROM users"), "farms": _count("SELECT count(*) AS n FROM farms"),
                  "satellite_observations": _count("SELECT count(*) AS n FROM satellite_observations"),
                  "farm_photos": usage["linked_records"]["soil_photos"]["files"] + _count("SELECT count(*) AS n FROM cloud_files WHERE category IN ('farm_photos','crop_photos') AND status='active'"),
                  "ai_analyses": _count("SELECT (SELECT count(*) FROM soil_analyses) + (SELECT count(*) FROM crop_photo_checks) + (SELECT count(*) FROM chat_messages WHERE role='assistant') AS n"),
                  "database_rows_approx": dbm["approx_rows"], "tables": dbm["tables"]},
        "jobs": {"queued": jobs.get("queued", 0), "running": jobs.get("running", 0), "completed": jobs.get("succeeded", 0), "failed": jobs.get("failed", 0) + jobs.get("dead", 0), "cancelled": jobs.get("cancelled", 0)},
        "last_backup": {**lb, "created_at": lb["created_at"], "age_h": round((time.time() - lb["finished_at"].timestamp()) / 3600, 1)} if lb else None,
        "last_agent_run": lag, "system": sysm, "database": dbm, "storage": {"backend": st.name, "usage": usage},
        "alerts": metrics.alerts(),
        "events": [{**e, "ts": e["ts"]} for e in q_all("SELECT ts, level, source, message FROM cloud_events ORDER BY ts DESC LIMIT 12")],
        "generated_in_ms": round((time.perf_counter() - t0) * 1000)}
    return out


@router.get("/monitoring/history")
def monitoring_history(hours: int = 6, user: dict = Depends(admin)):
    return metrics.history(hours)


@router.get("/events")
def events_list(level: str = "", source: str = "", page: int = 1, size: int = 30, user: dict = Depends(admin)):
    w, a = [], []
    if level in ("info", "warning", "error"): w.append("level=%s"); a.append(level)
    if source: w.append("source=%s"); a.append(source[:30])
    ws = ("WHERE " + " AND ".join(w)) if w else ""
    size = max(1, min(size, 100))
    return {"items": q_all(f"SELECT ts, level, source, message FROM cloud_events {ws} ORDER BY ts DESC LIMIT %s OFFSET %s", [*a, size, (max(page, 1) - 1) * size]),
            "total": _count(f"SELECT count(*) AS n FROM cloud_events {ws}", *a)}


# ------------------------------------------------------------------ backups (admin)
class BackupIn(BaseModel):
    kind: Literal["database", "files", "full"] = "full"


class RestoreIn(BaseModel):
    confirm: str = Field(max_length=20)


class ExportIn(BaseModel):
    target_dir: str = Field(min_length=1, max_length=300)


def _bpublic(r: dict) -> dict:
    return {k: r[k] for k in ("id", "kind", "trigger", "status", "filename", "size_bytes", "sha256", "location", "verified_at", "verified_ok", "error", "created_at", "finished_at")}


@router.get("/backups")
def backups_list(user: dict = Depends(admin)):
    bdir = backup.backup_dir()
    return {"items": [_bpublic(r) for r in q_all("SELECT * FROM cloud_backups ORDER BY created_at DESC LIMIT 100")], "tools": backup.tools_status(),
            "schedule": events.get("backup_schedule"), "keep": events.get("backup_keep"), "folder": {"path": str(bdir.resolve()), **backup.classify(bdir)},
            "restores": q_all("SELECT id, backup_id, status, target, error, started_at, finished_at FROM cloud_restores ORDER BY started_at DESC LIMIT 10"),
            "storage_note": None if backup.storage_root() else "Object storage (S3/MinIO) is in use: file backups are not included; keep the bucket's own copy."}


@router.post("/backups", status_code=202)
def backup_create(body: BackupIn, request: Request, user: dict = Depends(admin)):
    try:
        row = backup.start(body.kind, "manual", str(user["id"]))
    except backup.BackupError as e:
        raise HTTPException(409, str(e))
    audit("cloud.backup.create", str(user["id"]), request, backup_id=str(row["id"]), kind=body.kind)
    return _bpublic(row)


@router.get("/backups/{bid}")
def backup_detail(bid: UUID, user: dict = Depends(admin)):
    r = q_one("SELECT * FROM cloud_backups WHERE id=%s", (str(bid),))
    if not r:
        raise HTTPException(404, "Backup not found")
    return {**_bpublic(r), "log": r["log"]}


@router.post("/backups/{bid}/verify")
def backup_verify(bid: UUID, request: Request, user: dict = Depends(admin)):
    if not q_one("SELECT 1 AS x FROM cloud_backups WHERE id=%s AND status='completed'", (str(bid),)):
        raise HTTPException(404, "Backup not found")
    audit("cloud.backup.verify", str(user["id"]), request, backup_id=str(bid))
    return backup.verify(str(bid))


@router.get("/backups/{bid}/download")
def backup_download(bid: UUID, request: Request, user: dict = Depends(admin)):
    r = q_one("SELECT * FROM cloud_backups WHERE id=%s AND status='completed'", (str(bid),))
    if not r:
        raise HTTPException(404, "Backup not found")
    try:
        p = backup.path_of(r)
    except backup.BackupError as e:
        raise HTTPException(410, str(e))
    audit("cloud.backup.download", str(user["id"]), request, backup_id=str(bid))
    return FileResponse(p, media_type="application/gzip", filename=r["filename"], headers={"Cache-Control": "private, no-store"})


@router.post("/backups/{bid}/export")
def backup_export(bid: UUID, body: ExportIn, request: Request, user: dict = Depends(admin)):
    r = q_one("SELECT * FROM cloud_backups WHERE id=%s AND status='completed'", (str(bid),))
    if not r:
        raise HTTPException(404, "Backup not found")
    try:
        res = backup.export_copy(r, body.target_dir)
    except backup.BackupError as e:
        raise HTTPException(400, str(e))
    audit("cloud.backup.export", str(user["id"]), request, backup_id=str(bid), independent=res["independent"])
    return res


@router.delete("/backups/{bid}")
def backup_delete(bid: UUID, request: Request, user: dict = Depends(admin)):
    r = q_one("SELECT * FROM cloud_backups WHERE id=%s", (str(bid),))
    if not r or r["status"] == "running":
        raise HTTPException(404 if not r else 409, "Backup not found" if not r else "Wait for the backup to finish.")
    backup.remove(r)
    audit("cloud.backup.delete", str(user["id"]), request, backup_id=str(bid))
    return {"ok": True}


@router.post("/backups/{bid}/restore", status_code=202)
def backup_restore(bid: UUID, body: RestoreIn, request: Request, user: dict = Depends(admin)):
    try:
        r = backup.start_restore(str(bid), body.confirm, str(user["id"]))
    except backup.BackupError as e:
        raise HTTPException(409 if "RESTORE" not in str(e) else 422, str(e))
    audit("cloud.backup.restore", str(user["id"]), request, backup_id=str(bid), restore_id=str(r["id"]))
    return {"restore_id": str(r["id"]), "status": r["status"],
            "warning": "The current data is being replaced. A safety backup is taken first. You may be signed out afterwards because sessions come from the backup."}


@router.get("/restores/{rid}")
def restore_detail(rid: UUID, user: dict = Depends(admin)):
    r = q_one("SELECT * FROM cloud_restores WHERE id=%s", (str(rid),))
    if not r:
        raise HTTPException(404, "Restore not found")
    return r


# ------------------------------------------------------------------ settings (admin)
class SettingIn(BaseModel):
    key: Literal["backup_schedule", "backup_keep", "backup_dir", "storage_quota_mb", "max_upload_mb"]
    value: object


@router.get("/settings")
def settings_get(user: dict = Depends(admin)):
    return events.get_all() | {"environment_only": {"note": "Passwords, API keys and database credentials are never shown or changed here; set them in the .env file."}}


@router.put("/settings")
def settings_put(body: SettingIn, request: Request, user: dict = Depends(admin)):
    try:
        v = events.put(body.key, body.value, str(user["id"]))
    except ValueError as e:
        raise HTTPException(422, str(e))
    audit("cloud.settings.change", str(user["id"]), request, key=body.key, value=v if body.key != "backup_dir" else "(path)")
    events.event("info", "settings", f"{body.key} changed", key=body.key)
    return {"key": body.key, "value": v}
