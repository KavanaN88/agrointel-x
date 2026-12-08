"""Managed file store: uploads and generated reports. Bytes go to the configured storage backend (local volume, or S3/MinIO);
PostgreSQL keeps metadata, ownership, checksums and the trash state. Keys are generated from UUIDs, never from user input, and
no filesystem path is ever returned to a browser."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Optional
from uuid import uuid4

from ..config import settings
from ..db import jsonb, q_all, q_exec, q_one
from . import events, storage

CATEGORIES = ("farm_documents", "farm_photos", "crop_photos", "satellite_imagery", "soil_reports", "weather_data", "sensor_data",
              "ai_reports", "pdf_reports", "agent_records", "backups")
EXT = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/tiff": ".tif", "application/pdf": ".pdf",
       "text/csv": ".csv", "text/plain": ".txt", "application/json": ".json"}
INLINE = {"image/jpeg", "image/png", "image/webp", "application/pdf", "text/plain", "text/csv", "application/json"}


class FileError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message); self.status, self.message = status, message


_local: Optional[storage.LocalStorage] = None


def backend():
    """The configured backend; in 'database' mode managed files still need real storage, so a local volume is used."""
    global _local
    st = storage.get_storage()
    if st is not None:
        return st
    if _local is None:
        _local = storage.LocalStorage(settings.local_storage_dir)
    return _local


def sniff(data: bytes, filename: str) -> str:
    """Real type from the bytes. The browser-declared type is ignored."""
    if data.startswith(b"\xff\xd8\xff"): return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"): return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP": return "image/webp"
    if data[:4] in (b"II*\x00", b"MM\x00*"): return "image/tiff"
    if data.startswith(b"%PDF-"): return "application/pdf"
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext in ("csv", "txt", "json"):
        if b"\x00" in data[:4096]:
            raise FileError(415, "That file is not text.")
        try:
            txt = data.decode("utf-8")
        except UnicodeDecodeError:
            raise FileError(415, "Text files must be UTF-8.")
        if ext == "json":
            try:
                json.loads(txt)
            except ValueError:
                raise FileError(415, "That is not valid JSON.")
            return "application/json"
        return "text/csv" if ext == "csv" else "text/plain"
    raise FileError(415, "Allowed files: JPEG, PNG, WebP, TIFF, PDF, CSV, TXT, JSON.")


def clean_name(n: str) -> str:
    n = re.sub(r"[^\w.\- ]", "_", (n or "file").replace("\\", "/").split("/")[-1], flags=re.UNICODE).strip(" .")[:100]
    return n or "file"


def guess_category(ct: str, filename: str) -> str:
    if ct.startswith("image/"): return "farm_photos"
    if ct == "application/pdf": return "farm_documents"
    if ct == "text/csv": return "sensor_data"
    return "farm_documents"


def _quota_used(user_id: str) -> int:
    return int(q_one("SELECT COALESCE(sum(size_bytes),0) AS n FROM cloud_files WHERE user_id=%s", (user_id,))["n"])


def save(user: dict, filename: str, data: bytes, category: Optional[str] = None, farm_id: Optional[str] = None, source: str = "upload",
         meta: Optional[dict] = None, dedupe: bool = True) -> dict:
    from . import events as ev
    limit = int(ev.get("max_upload_mb")) * 1024 * 1024
    if not data:
        raise FileError(400, "The file is empty.")
    if len(data) > limit:
        raise FileError(413, f"File is larger than {limit // (1024 * 1024)} MB.")
    name = clean_name(filename)
    ct = sniff(data, name)
    category = category or guess_category(ct, name)
    if category not in CATEGORIES:
        raise FileError(422, f"category must be one of {', '.join(CATEGORIES)}")
    sha = hashlib.sha256(data).hexdigest()
    uid = str(user["id"])
    if dedupe:
        dup = q_one("SELECT * FROM cloud_files WHERE user_id=%s AND sha256=%s AND status='active' AND farm_id IS NOT DISTINCT FROM %s LIMIT 1", (uid, sha, farm_id))
        if dup:
            return {**dup, "duplicate": True}
    if _quota_used(uid) + len(data) > int(ev.get("storage_quota_mb")) * 1024 * 1024:
        raise FileError(413, "Your storage quota is full. Delete files or ask an administrator to raise the limit.")
    fid = str(uuid4())
    key = f"files/{uid}/{farm_id or 'general'}/{category}/{fid}{EXT[ct]}"
    try:
        backend().put(key, data, ct)
    except storage.StorageError as e:
        raise FileError(400, str(e))
    try:
        row = q_one("""INSERT INTO cloud_files (id, user_id, farm_id, category, filename, storage_key, content_type, size_bytes, sha256, source, meta)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""", (fid, uid, farm_id, category, name, key, ct, len(data), sha, source, jsonb(meta or {})))
    except Exception:
        backend().delete(key)                                  # no orphan bytes if the metadata insert fails
        raise
    ev.event("info", "storage", f"{'Generated' if source == 'generated' else 'Uploaded'} {name}", file_id=fid, category=category, size=len(data))
    return {**row, "duplicate": False}


def save_generated(user: dict, filename: str, data: bytes, category: str, farm_id: Optional[str], meta: Optional[dict] = None) -> Optional[dict]:
    """Keep a copy of a generated report. Never lets a storage problem break the report download."""
    try:
        return save(user, filename, data, category, farm_id, "generated", meta)
    except Exception as e:
        events.event("warning", "storage", f"Could not keep a copy of {filename}: {e}")
        return None


def public(r: dict) -> dict:
    """Only fields that are safe for a browser: no storage key, no filesystem path."""
    return {k: r[k] for k in ("id", "farm_id", "category", "filename", "content_type", "size_bytes", "sha256", "source", "status", "trashed_at",
                              "integrity_ok", "verified_at", "created_at") if k in r} | {k: r[k] for k in ("farm_name", "owner") if k in r} | {"duplicate": r.get("duplicate", False)}


def fetch(fid: str, user: dict, admin: bool) -> dict:
    r = q_one("SELECT f.*, fa.name AS farm_name FROM cloud_files f LEFT JOIN farms fa ON fa.id=f.farm_id WHERE f.id=%s", (fid,))
    if not r or (not admin and str(r["user_id"]) != str(user["id"])):
        raise FileError(404, "File not found")
    return r


def listing(user: dict, admin: bool, scope_all: bool, q: str = "", category: str = "", farm_id: str = "", status: str = "active", kind: str = "",
            date_from: str = "", date_to: str = "", sort: str = "new", page: int = 1, size: int = 25) -> dict:
    where, args = [], []
    if not (admin and scope_all):
        where.append("f.user_id=%s"); args.append(str(user["id"]))
    where.append("f.status=%s"); args.append("trashed" if status == "trashed" else "active")
    if q.strip():
        like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("f.filename ILIKE %s"); args.append(like)
    if category in CATEGORIES:
        where.append("f.category=%s"); args.append(category)
    if farm_id:
        where.append("f.farm_id=%s"); args.append(farm_id)
    if kind in ("image", "pdf", "data"):
        where.append({"image": "f.content_type LIKE 'image/%%'", "pdf": "f.content_type='application/pdf'", "data": "f.content_type IN ('text/csv','text/plain','application/json')"}[kind])
    if date_from:
        where.append("f.created_at >= %s"); args.append(date_from)
    if date_to:
        where.append("f.created_at < (%s::date + 1)"); args.append(date_to)
    order = {"new": "f.created_at DESC", "old": "f.created_at ASC", "big": "f.size_bytes DESC", "name": "lower(f.filename) ASC"}.get(sort, "f.created_at DESC")
    w = " AND ".join(where); size = max(1, min(size, 100)); page = max(1, page)
    total = q_one(f"SELECT count(*) AS n, COALESCE(sum(size_bytes),0) AS b FROM cloud_files f WHERE {w}", args)
    rows = q_all(f"""SELECT f.*, fa.name AS farm_name, u.full_name AS owner FROM cloud_files f LEFT JOIN farms fa ON fa.id=f.farm_id
                     LEFT JOIN users u ON u.id=f.user_id WHERE {w} ORDER BY {order} LIMIT %s OFFSET %s""", [*args, size, (page - 1) * size])
    return {"items": [public(r) for r in rows], "total": total["n"], "bytes": int(total["b"]), "page": page, "size": size}


def read(r: dict) -> bytes:
    try:
        return backend().get(r["storage_key"])
    except storage.StorageError:
        raise FileError(410, "The stored file is missing. Run an integrity check or restore from a backup.")


def verify(r: dict) -> dict:
    try:
        ok = hashlib.sha256(backend().get(r["storage_key"])).hexdigest() == r["sha256"]
        note = None if ok else "checksum mismatch"
    except storage.StorageError:
        ok, note = False, "file missing"
    q_exec("UPDATE cloud_files SET integrity_ok=%s, verified_at=now() WHERE id=%s", (ok, r["id"]))
    if not ok:
        events.event("error", "storage", f"Integrity check failed for {r['filename']}: {note}", file_id=str(r["id"]))
    return {"id": str(r["id"]), "ok": ok, "note": note}


def trash(r: dict) -> None:
    q_exec("UPDATE cloud_files SET status='trashed', trashed_at=now() WHERE id=%s", (r["id"],))


def restore(r: dict) -> None:
    q_exec("UPDATE cloud_files SET status='active', trashed_at=NULL WHERE id=%s", (r["id"],))


def purge(r: dict) -> None:
    if r["status"] != "trashed":
        raise FileError(409, "Move the file to the trash first; only trashed files can be permanently deleted.")
    try:
        backend().delete(r["storage_key"])
    finally:
        q_exec("DELETE FROM cloud_files WHERE id=%s", (r["id"],))


def usage(user: dict, admin: bool, scope_all: bool) -> dict:
    own = "" if (admin and scope_all) else "AND f.user_id=%(u)s"
    p = {"u": str(user["id"])}
    cats = {r["category"]: r for r in q_all(f"SELECT category, count(*) AS files, COALESCE(sum(size_bytes),0)::bigint AS bytes FROM cloud_files f WHERE status='active' {own} GROUP BY category", p)}
    farms = q_all(f"""SELECT COALESCE(fa.name,'(no farm)') AS farm, f.farm_id, count(*) AS files, sum(f.size_bytes)::bigint AS bytes FROM cloud_files f
                      LEFT JOIN farms fa ON fa.id=f.farm_id WHERE f.status='active' {own} GROUP BY fa.name, f.farm_id ORDER BY bytes DESC LIMIT 50""", p)
    tr = q_one(f"SELECT count(*) AS files, COALESCE(sum(size_bytes),0)::bigint AS bytes FROM cloud_files f WHERE status='trashed' {own}", p)
    dup = q_one(f"""SELECT count(*) AS groups, COALESCE(sum((n-1)*sz),0)::bigint AS wasted FROM (SELECT count(*) AS n, max(size_bytes) AS sz FROM cloud_files f
                    WHERE status='active' {own} GROUP BY user_id, sha256 HAVING count(*)>1) d""", p)
    used = _quota_used(str(user["id"]))
    own_filter = "" if (admin and scope_all) else "WHERE s.farm_id IN (SELECT id FROM farms WHERE user_id=%(u)s)"
    sat = q_one(f"SELECT count(*) FILTER (WHERE ndvi_png IS NOT NULL OR artifact_bytes IS NOT NULL) AS files, COALESCE(sum(COALESCE(artifact_bytes, octet_length(ndvi_png))),0)::bigint AS bytes FROM satellite_observations s {own_filter}", p)
    soil_f = "" if (admin and scope_all) else "WHERE s.user_id=%(u)s"
    soil = q_one(f"""SELECT count(i.image) AS files, COALESCE(sum(octet_length(i.image)),0)::bigint AS bytes FROM soil_samples s JOIN soil_sample_images i ON i.sample_id=s.id {soil_f}""", p)
    return {"categories": [{"category": c, "files": int(cats[c]["files"]) if c in cats else 0, "bytes": int(cats[c]["bytes"]) if c in cats else 0} for c in CATEGORIES],
            "farms": [{"farm": r["farm"], "farm_id": str(r["farm_id"]) if r["farm_id"] else None, "files": r["files"], "bytes": int(r["bytes"])} for r in farms],
            "trash": {"files": tr["files"], "bytes": int(tr["bytes"])}, "duplicates": {"groups": dup["groups"], "wasted_bytes": int(dup["wasted"])},
            "quota": {"used_bytes": used, "limit_bytes": int(events.get("storage_quota_mb")) * 1024 * 1024},
            "linked_records": {"satellite_ndvi_images": {"files": sat["files"], "bytes": int(sat["bytes"])}, "soil_photos": {"files": soil["files"], "bytes": int(soil["bytes"])}},
            "backend": backend().name}

