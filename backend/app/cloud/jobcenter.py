"""Unified view of background work. monitor_jobs (satellite -> NDVI -> crop health -> decision runs) and backups share one list with
one status vocabulary. State lives in PostgreSQL so it survives restarts. Retry and cancel only change rows the worker honours."""
from __future__ import annotations

from typing import Optional

from ..db import q_all, q_one
from ..cloud import queue as sqs
from ..db import q_exec

MAP = {"queued": "QUEUED", "running": "RUNNING", "succeeded": "COMPLETED", "failed": "FAILED", "dead": "FAILED", "cancelled": "CANCELLED"}
REV = {"QUEUED": ("queued",), "RUNNING": ("running",), "COMPLETED": ("succeeded",), "FAILED": ("failed", "dead"), "CANCELLED": ("cancelled",), "RETRYING": ("queued",)}
BMAP = {"running": "RUNNING", "completed": "COMPLETED", "failed": "FAILED"}


def _mj(r: dict) -> dict:
    st = MAP[r["status"]]
    if r["status"] == "queued" and r["attempts"] > 0:
        st = "RETRYING"
    dur = None
    if r["started_at"] and r["finished_at"]:
        dur = round((r["finished_at"] - r["started_at"]).total_seconds(), 1)
    return {"id": str(r["id"]), "kind": "monitoring", "name": f"Farm monitoring ({r['mode']}, {r['trigger']})", "farm_id": str(r["farm_id"]), "farm": r.get("farm_name"),
            "status": st, "attempts": r["attempts"], "max_attempts": r["max_attempts"], "created_at": r["created_at"], "started_at": r["started_at"], "finished_at": r["finished_at"],
            "duration_s": dur, "error": r["error"], "progress": 100 if st == "COMPLETED" else None}


def _bk(r: dict) -> dict:
    dur = round((r["finished_at"] - r["created_at"]).total_seconds(), 1) if r["finished_at"] else None
    return {"id": str(r["id"]), "kind": "backup", "name": f"Backup ({r['kind']}, {r['trigger']})", "farm_id": None, "farm": None, "status": BMAP[r["status"]], "attempts": 1, "max_attempts": 1,
            "created_at": r["created_at"], "started_at": r["created_at"], "finished_at": r["finished_at"], "duration_s": dur, "error": r["error"], "progress": 100 if r["status"] == "completed" else None}


def listing(user: dict, admin: bool, status: str = "", q: str = "", farm_id: str = "", kind: str = "", page: int = 1, size: int = 20) -> dict:
    size = max(1, min(size, 100)); page = max(1, page); need = page * size
    items, total = [], 0
    if kind in ("", "monitoring"):
        where, args = [], []
        if not admin:
            where.append("j.user_id=%s"); args.append(str(user["id"]))
        if status in REV:
            where.append("j.status = ANY(%s)"); args.append(list(REV[status]))
            if status == "RETRYING": where.append("j.attempts > 0")
            if status == "QUEUED": where.append("j.attempts = 0")
        if farm_id:
            where.append("j.farm_id=%s"); args.append(farm_id)
        if q.strip():
            like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(j.id::text ILIKE %s OR f.name ILIKE %s OR j.error ILIKE %s)"); args += [like, like, like]
        w = ("WHERE " + " AND ".join(where)) if where else ""
        total += q_one(f"SELECT count(*) AS n FROM monitor_jobs j JOIN farms f ON f.id=j.farm_id {w}", args)["n"]
        items += [_mj(r) for r in q_all(f"SELECT j.*, f.name AS farm_name FROM monitor_jobs j JOIN farms f ON f.id=j.farm_id {w} ORDER BY j.created_at DESC LIMIT %s", [*args, need])]
    if admin and kind in ("", "backup") and not farm_id:
        bs = [k for k, v in BMAP.items() if v == status] if status else list(BMAP)
        like = ("%" + q.strip() + "%") if q.strip() else "%"
        if bs:
            total += q_one("SELECT count(*) AS n FROM cloud_backups WHERE status = ANY(%s) AND (id::text ILIKE %s OR kind ILIKE %s OR coalesce(error,'') ILIKE %s)", (bs, like, like, like))["n"]
            items += [_bk(r) for r in q_all("SELECT * FROM cloud_backups WHERE status = ANY(%s) AND (id::text ILIKE %s OR kind ILIKE %s OR coalesce(error,'') ILIKE %s) ORDER BY created_at DESC LIMIT %s", (bs, like, like, like, need))]
    items.sort(key=lambda x: x["created_at"], reverse=True)
    return {"items": items[(page - 1) * size: page * size], "total": total, "page": page, "size": size}


def stats(user: dict, admin: bool) -> dict:
    own, a = ("", []) if admin else ("AND user_id=%s", [str(user["id"])])
    rows = q_all(f"SELECT status, attempts, count(*) AS n FROM monitor_jobs WHERE created_at > now() - interval '7 days' {own} GROUP BY status, attempts", a)
    by = {}
    for r in rows:
        k = "RETRYING" if (r["status"] == "queued" and r["attempts"] > 0) else MAP[r["status"]]
        by[k] = by.get(k, 0) + r["n"]
    avg = q_one(f"SELECT avg(EXTRACT(EPOCH FROM finished_at-started_at)) AS s FROM monitor_jobs WHERE status='succeeded' AND finished_at > now() - interval '7 days' {own}", a)["s"]
    done = by.get("COMPLETED", 0) + by.get("FAILED", 0)
    return {"window": "last 7 days", "by_status": by, "avg_duration_s": round(float(avg), 1) if avg else None, "failure_rate_pct": round(by.get("FAILED", 0) / done * 100, 1) if done else None}


def detail(jid: str, user: dict, admin: bool) -> Optional[dict]:
    r = q_one("SELECT j.*, f.name AS farm_name FROM monitor_jobs j JOIN farms f ON f.id=j.farm_id WHERE j.id=%s" + ("" if admin else " AND j.user_id=%s"),
              (jid,) if admin else (jid, str(user["id"])))
    if r:
        logs = []
        if r["run_id"]:
            logs = [{"at": e["created_at"], "agent": e["agent"], "event": e["event"], "status": e["status"], "duration_ms": e["duration_ms"], "detail": e["detail"]}
                    for e in q_all("SELECT * FROM agent_events WHERE run_id=%s ORDER BY created_at", (r["run_id"],))]
        res = r["result"] if isinstance(r["result"], dict) else None
        return {**_mj(r), "mode": r["mode"], "trigger": r["trigger"], "run_id": str(r["run_id"]) if r["run_id"] else None, "result": res, "logs": logs,
                "note": None if logs else "No execution log was recorded for this job (it may not have started or failed before any step ran)."}
    if admin:
        b = q_one("SELECT * FROM cloud_backups WHERE id=%s", (jid,))
        if b:
            return {**_bk(b), "logs": [{"at": x["t"], "agent": "backup", "event": x["msg"], "status": "ok", "duration_ms": None, "detail": {}} for x in b["log"]], "result": None, "mode": None, "trigger": b["trigger"], "run_id": None, "note": None}
    return None


def retry(jid: str, user: dict, admin: bool) -> str:
    r = q_one("SELECT * FROM monitor_jobs WHERE id=%s" + ("" if admin else " AND user_id=%s"), (jid,) if admin else (jid, str(user["id"])))
    if not r:
        return "notfound"
    if r["status"] not in ("failed", "dead", "cancelled"):
        return "state"
    if q_one("SELECT 1 AS x FROM monitor_jobs WHERE farm_id=%s AND status IN ('queued','running')", (r["farm_id"],)):
        return "busy"
    q_exec("UPDATE monitor_jobs SET status='queued', attempts=0, error=NULL, run_after=now(), locked_at=NULL, started_at=NULL, finished_at=NULL, result=NULL WHERE id=%s", (jid,))
    sqs.publish(jid)
    return "ok"


def cancel(jid: str, user: dict, admin: bool) -> str:
    r = q_one("SELECT status FROM monitor_jobs WHERE id=%s" + ("" if admin else " AND user_id=%s"), (jid,) if admin else (jid, str(user["id"])))
    if not r:
        return "notfound"
    if r["status"] != "queued":
        return "state"                       # a running job cannot be stopped safely; only waiting jobs are cancelled
    q_exec("UPDATE monitor_jobs SET status='cancelled', finished_at=now(), error='cancelled by user' WHERE id=%s AND status='queued'", (jid,))
    return "ok"
