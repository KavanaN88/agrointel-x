"""Backup, verification and restore for the local-first cloud.

An archive (.tar.gz) holds: database.dump (pg_dump custom format), files/ (the managed + artifact files when the storage backend is a
local volume) and manifest.json (sha256 of every member). Backups are verified by re-reading the archive and asking pg_restore to list the dump.
Restore always: needs the typed confirmation word, verifies first, takes a safety backup of the current state, restores in ONE transaction
(so a failure leaves the database as it was), then puts the files back. Backup/restore history is kept outside the dump so a restore never erases it."""
from __future__ import annotations

import glob
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from psycopg.conninfo import conninfo_to_dict

from ..config import settings
from ..db import jsonb, q_all, q_exec, q_one
from . import events, files, storage

log = logging.getLogger("agriagent.cloud.backup")
NAME_RE = re.compile(r"^agriagent-(database|files|full)-\d{8}-\d{6}-[0-9a-f]{8}\.tar\.gz$")
EXCLUDE = ("cloud_backups", "cloud_restores", "cloud_events", "cloud_metrics", "cloud_heartbeats")   # history survives a restore
CONFIRM_WORD = "RESTORE"


class BackupError(Exception):
    pass


# ---------------------------------------------------------------- tools and connection
def tool(name: str) -> str:
    cands = []
    if settings.pg_bin_dir:
        cands += [str(Path(settings.pg_bin_dir) / name), str(Path(settings.pg_bin_dir) / (name + ".exe"))]
    found = shutil.which(name)
    if found:
        cands.append(found)
    cands += sorted(glob.glob(rf"C:\Program Files\PostgreSQL\*\bin\{name}.exe"), reverse=True)
    for c in cands:
        if c and os.path.exists(c):
            return c
    raise BackupError(f"{name} was not found. Install the PostgreSQL client tools or set PG_BIN_DIR to the folder that contains {name}.")


def tools_status() -> dict:
    out = {}
    for n in ("pg_dump", "pg_restore"):
        try:
            p = tool(n)
            v = subprocess.run([p, "--version"], capture_output=True, text=True, timeout=10).stdout.strip()
            out[n] = {"available": True, "version": v}
        except Exception as e:
            out[n] = {"available": False, "version": None, "hint": str(e)}
    return out


def _conn(url: Optional[str] = None) -> tuple[list[str], dict]:
    d = conninfo_to_dict(url or settings.database_url)
    args = ["-h", d.get("host", "localhost"), "-p", str(d.get("port", 5432)), "-U", d.get("user", "postgres")]
    env = {**os.environ, "PGPASSWORD": d.get("password", "") or ""}        # never on the command line
    return args, {"env": env, "dbname": d.get("dbname", "postgres")}


def _extract(tar: tarfile.TarFile, name: str, dest_dir: str) -> str:
    """Extract ONE named member to a fixed file name (no path from the archive is ever used), portable across Python versions."""
    m = tar.getmember(name)
    if not m.isfile():
        raise BackupError(f"{name} is not a regular file")
    dest = str(Path(dest_dir) / Path(name).name)
    with tar.extractfile(m) as src, open(dest, "wb") as out:
        shutil.copyfileobj(src, out)
    return dest


def _run(cmd: list[str], env: dict, timeout: int = 3600) -> subprocess.CompletedProcess:
    r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        msg = (r.stderr or r.stdout or "").strip().splitlines()
        raise BackupError(" ".join(msg[-3:])[:400] or f"{Path(cmd[0]).name} failed")
    return r


def backup_dir() -> Path:
    d = Path(events.get("backup_dir")).expanduser(); d.mkdir(parents=True, exist_ok=True)
    return d


def storage_root() -> Optional[Path]:
    st = files.backend()
    return st.root if isinstance(st, storage.LocalStorage) else None


def classify(path: Path) -> dict:
    """Same disk as the application data, or a different volume. A different volume is NOT proof of an external drive."""
    root = storage_root() or Path(settings.local_storage_dir)
    try:
        root.mkdir(parents=True, exist_ok=True)
        same = os.stat(path).st_dev == os.stat(root).st_dev
    except OSError:
        return {"independent": False, "label": "unknown"}
    free = shutil.disk_usage(path).free
    return {"independent": not same, "free_bytes": free,
            "label": "Same volume as the application data (not a safe copy on its own)" if same else "Different volume from the application data (for example an external drive or mounted disk)"}


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _log(rid: str, table: str, msg: str) -> None:
    q_exec(f"UPDATE {table} SET log = log || %s::jsonb WHERE id=%s", (jsonb([{"t": datetime.now(timezone.utc).isoformat(timespec="seconds"), "msg": msg}]), rid))


# ---------------------------------------------------------------- create
def start(kind: str, trigger: str, user_id: Optional[str], wait: bool = False) -> dict:
    if kind not in ("database", "files", "full"):
        raise BackupError("kind must be database, files or full")
    if q_one("SELECT 1 AS x FROM cloud_backups WHERE status='running' AND created_at > now() - interval '2 hours'"):
        raise BackupError("Another backup is already running.")
    row = q_one("INSERT INTO cloud_backups (kind, trigger, created_by) VALUES (%s,%s,%s) RETURNING *", (kind, trigger, user_id))
    t = threading.Thread(target=_create, args=(str(row["id"]), kind, trigger), daemon=True, name=f"backup-{row['id']}")
    t.start()
    if wait:
        t.join()
        return q_one("SELECT * FROM cloud_backups WHERE id=%s", (row["id"],))
    return row


def _create(bid: str, kind: str, trigger: str) -> None:
    t0 = time.monotonic()
    events.event("info", "backup", f"Backup started ({kind}, {trigger})", backup_id=bid)
    try:
        out = backup_dir()
        name = f"agriagent-{kind}-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{bid[:8]}.tar.gz"
        final, part = out / name, out / (name + ".part")
        members: dict = {}
        with tempfile.TemporaryDirectory() as tmp:
            tmpd = Path(tmp)
            if kind in ("database", "full"):
                args, c = _conn()
                dump = tmpd / "database.dump"
                _run([tool("pg_dump"), *args, "-Fc", "--no-owner", "--no-privileges", *[f"--exclude-table={t}" for t in EXCLUDE], "-f", str(dump), c["dbname"]], c["env"])
                members["database.dump"] = {"size": dump.stat().st_size, "sha256": _sha(dump)}
                _log(bid, "cloud_backups", f"Database dumped ({dump.stat().st_size} bytes)")
            root = storage_root() if kind in ("files", "full") else None
            if kind == "files" and root is None:
                raise BackupError("File backup needs the local storage backend; object storage (S3/MinIO) keeps its own copy of the files.")
            filelist = []
            if root is not None and root.exists():
                bdir = backup_dir().resolve()
                for p in sorted(root.rglob("*")):
                    if p.is_file() and not p.name.endswith(".part") and bdir not in p.resolve().parents:
                        rel = p.relative_to(root).as_posix()
                        filelist.append((p, "files/" + rel)); members["files/" + rel] = {"size": p.stat().st_size, "sha256": _sha(p)}
                _log(bid, "cloud_backups", f"{len(filelist)} stored file(s) included")
            manifest = {"format": 1, "app": "AgriAgent Cloud", "kind": kind, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                        "database": (conninfo_to_dict(settings.database_url).get("dbname") if kind != "files" else None), "members": members}
            mf = tmpd / "manifest.json"; mf.write_text(json.dumps(manifest, indent=1))
            with tarfile.open(part, "w:gz") as tar:
                tar.add(mf, arcname="manifest.json")
                if kind in ("database", "full"):
                    tar.add(tmpd / "database.dump", arcname="database.dump")
                for p, arc in filelist:
                    tar.add(p, arcname=arc)
        os.replace(part, final)
        q_exec("""UPDATE cloud_backups SET status='completed', filename=%s, size_bytes=%s, sha256=%s, location=%s, finished_at=now() WHERE id=%s""",
               (name, final.stat().st_size, _sha(final), classify(out)["label"], bid))
        ok = verify(bid)["ok"]
        events.event("info" if ok else "error", "backup", f"Backup {'completed' if ok else 'completed but FAILED verification'}: {name}", backup_id=bid,
                     seconds=round(time.monotonic() - t0, 1))
        if trigger == "scheduled":
            prune()
    except Exception as e:
        msg = str(e)[:400]
        log.warning("backup %s failed: %s", bid, msg)
        q_exec("UPDATE cloud_backups SET status='failed', error=%s, finished_at=now() WHERE id=%s", (msg, bid))
        events.event("error", "backup", f"Backup failed: {msg}", backup_id=bid)
        for pth in backup_dir().glob("*.part"):
            pth.unlink(missing_ok=True)


# ---------------------------------------------------------------- verify
def path_of(row: dict) -> Path:
    if not row.get("filename") or not NAME_RE.match(row["filename"]):
        raise BackupError("This backup has no archive file.")
    p = (backup_dir() / row["filename"]).resolve()
    if backup_dir().resolve() not in p.parents:
        raise BackupError("invalid backup path")
    if not p.is_file():
        raise BackupError("The archive file is missing from the backup folder.")
    return p


def verify(bid: str) -> dict:
    row = q_one("SELECT * FROM cloud_backups WHERE id=%s", (bid,))
    problems: list[str] = []
    try:
        p = path_of(row)
        if row["sha256"] and _sha(p) != row["sha256"]:
            problems.append("archive checksum differs from the one recorded at creation")
        with tarfile.open(p, "r:gz") as tar:
            mf = json.loads(tar.extractfile("manifest.json").read())
            for name, m in mf["members"].items():
                h = hashlib.sha256(); f = tar.extractfile(name)
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
                if h.hexdigest() != m["sha256"]:
                    problems.append(f"{name}: checksum mismatch")
            if "database.dump" in mf["members"]:
                with tempfile.TemporaryDirectory() as tmp:
                    dumpf = _extract(tar, "database.dump", tmp)
                    try:
                        _run([tool("pg_restore"), "--list", dumpf], os.environ.copy())
                    except BackupError as e:
                        problems.append(f"database dump is not readable: {e}")
    except Exception as e:
        problems.append(str(e)[:200])
    ok = not problems
    q_exec("UPDATE cloud_backups SET verified_at=now(), verified_ok=%s WHERE id=%s", (ok, bid))
    _log(bid, "cloud_backups", "Verification passed" if ok else "Verification FAILED: " + "; ".join(problems))
    return {"ok": ok, "problems": problems}


# ---------------------------------------------------------------- restore
def start_restore(bid: str, confirm: str, user_id: Optional[str], target_url: Optional[str] = None, wait: bool = False) -> dict:
    if confirm != CONFIRM_WORD:
        raise BackupError(f"Type {CONFIRM_WORD} to confirm. Restoring replaces the current data.")
    row = q_one("SELECT * FROM cloud_backups WHERE id=%s AND status='completed'", (bid,))
    if not row:
        raise BackupError("Backup not found or not completed.")
    if q_one("SELECT 1 AS x FROM cloud_restores WHERE status='running' AND started_at > now() - interval '2 hours'"):
        raise BackupError("A restore is already running.")
    r = q_one("INSERT INTO cloud_restores (backup_id, target, started_by) VALUES (%s,%s,%s) RETURNING *",
              (bid, "custom target database" if target_url else "live database", user_id))
    t = threading.Thread(target=_restore, args=(str(r["id"]), row, target_url, user_id), daemon=True, name=f"restore-{r['id']}")
    t.start()
    if wait:
        t.join()
        return q_one("SELECT * FROM cloud_restores WHERE id=%s", (r["id"],))
    return r


def _restore(rid: str, row: dict, target_url: Optional[str], user_id: Optional[str]) -> None:
    events.event("warning", "restore", f"Restore started from {row['filename']}", restore_id=rid)
    try:
        _log(rid, "cloud_restores", "Verifying the archive")
        v = verify(str(row["id"]))
        if not v["ok"]:
            raise BackupError("The backup failed verification, so nothing was changed: " + "; ".join(v["problems"]))
        if not target_url:
            _log(rid, "cloud_restores", "Taking a safety backup of the current data first")
            safe = start("full", "pre_restore", user_id, wait=True)
            if safe["status"] != "completed":
                raise BackupError("The safety backup failed, so nothing was changed: " + (safe.get("error") or ""))
            q_exec("UPDATE cloud_restores SET safety_backup=%s WHERE id=%s", (str(safe["id"]), rid))
        with tempfile.TemporaryDirectory() as tmp, tarfile.open(path_of(row), "r:gz") as tar:
            names = tar.getnames()
            if "database.dump" in names:
                dump = _extract(tar, "database.dump", tmp)
                listing = _run([tool("pg_restore"), "--list", dump], os.environ.copy()).stdout.splitlines()
                keep = Path(tmp) / "restore.list"
                keep.write_text("\n".join(l for l in listing if " EXTENSION " not in l and "EXTENSION -" not in l) + "\n")   # extensions already exist; never drop PostGIS
                args, c = _conn(target_url)
                _log(rid, "cloud_restores", "Restoring the database in a single transaction")
                _run([tool("pg_restore"), *args, "--clean", "--if-exists", "--no-owner", "--no-privileges", "--single-transaction", "--exit-on-error",
                      "-L", str(keep), "-d", c["dbname"], dump], c["env"])
            root = storage_root()
            file_members = [m for m in tar.getmembers() if m.name.startswith("files/") and m.isfile()]
            if file_members and root is not None and not target_url:
                _log(rid, "cloud_restores", f"Restoring {len(file_members)} stored file(s)")
                for m in file_members:
                    dest = (root / m.name[len("files/"):]).resolve()
                    if root.resolve() not in dest.parents:
                        raise BackupError("unsafe path in archive")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with tar.extractfile(m) as src, open(dest, "wb") as out:
                        shutil.copyfileobj(src, out)
        q_exec("UPDATE cloud_restores SET status='completed', finished_at=now() WHERE id=%s", (rid,))
        _log(rid, "cloud_restores", "Restore completed")
        events.event("warning", "restore", f"Restore completed from {row['filename']}", restore_id=rid)
    except Exception as e:
        msg = str(e)[:500]
        q_exec("UPDATE cloud_restores SET status='failed', error=%s, finished_at=now() WHERE id=%s", (msg, rid))
        events.event("error", "restore", f"Restore failed: {msg}", restore_id=rid)


# ---------------------------------------------------------------- housekeeping
def prune() -> int:
    """Remove scheduled backups beyond backup_keep. Manual and pre-restore backups are never removed automatically."""
    keep = int(events.get("backup_keep"))
    old = q_all("SELECT * FROM cloud_backups WHERE trigger='scheduled' AND status='completed' ORDER BY created_at DESC OFFSET %s", (keep,))
    for r in old:
        remove(r)
    return len(old)


def remove(row: dict) -> None:
    try:
        path_of(row).unlink(missing_ok=True)
    except BackupError:
        pass
    q_exec("DELETE FROM cloud_backups WHERE id=%s", (row["id"],))


def export_copy(row: dict, target_dir: str) -> dict:
    src = path_of(row)
    d = Path(target_dir).expanduser()
    if not d.is_absolute():
        raise BackupError("Give the full path of the destination folder.")
    try:
        d.mkdir(parents=True, exist_ok=True)
        dest = d / src.name
        if dest.resolve() == src.resolve():
            raise BackupError("That is the backup folder itself; choose a different destination.")
        shutil.copy2(src, dest)
    except OSError as e:
        raise BackupError(f"Could not write there: {e.strerror or e}")
    ok = _sha(dest) == row["sha256"]
    if not ok:
        dest.unlink(missing_ok=True)
        raise BackupError("The copy did not match the original and was removed.")
    info = classify(d)
    _log(str(row["id"]), "cloud_backups", f"Copied to {d} ({info['label']})")
    return {"ok": True, "destination": str(dest), **info}


INTERVAL = {"daily": 86400, "weekly": 7 * 86400, "monthly": 30 * 86400}


def due() -> bool:
    sch = events.get("backup_schedule")
    if sch not in INTERVAL:
        return False
    last = q_one("SELECT EXTRACT(EPOCH FROM now()-max(created_at)) AS age FROM cloud_backups WHERE trigger='scheduled'")
    return last["age"] is None or float(last["age"]) >= INTERVAL[sch]


def maybe_scheduled() -> Optional[dict]:
    if not due():
        return None
    try:
        return start("full", "scheduled", None)
    except BackupError:
        return None
