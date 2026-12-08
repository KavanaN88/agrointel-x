"""Real measurements of this machine and the database. Nothing is simulated; history exists only for the periods the sampler actually ran."""
from __future__ import annotations

import logging
import os
import shutil
import time
from collections import deque
from pathlib import Path

from ..config import settings
from ..db import q_all, q_one
from . import events, files

log = logging.getLogger("agriagent.cloud.metrics")
STARTED = time.time()
_api_ms: deque = deque(maxlen=500)                      # request durations since this API process started
_last_sample = 0.0


def record_request(ms: float) -> None:
    _api_ms.append(ms)


def api_latency() -> dict:
    v = sorted(_api_ms)
    if not v:
        return {"samples": 0, "p50_ms": None, "p95_ms": None}
    return {"samples": len(v), "p50_ms": round(v[len(v) // 2], 1), "p95_ms": round(v[min(len(v) - 1, int(len(v) * 0.95))], 1)}


def _data_dir() -> Path:
    r = files.backend()
    p = getattr(r, "root", None) or Path(settings.local_storage_dir)
    Path(p).mkdir(parents=True, exist_ok=True)
    return Path(p)


def system() -> dict:
    import psutil
    d = shutil.disk_usage(_data_dir())
    vm = psutil.virtual_memory()
    proc = psutil.Process(os.getpid())
    load = os.getloadavg() if hasattr(os, "getloadavg") else None
    return {"cpu_pct": psutil.cpu_percent(interval=0.2), "cpu_count": psutil.cpu_count(), "load_avg": list(load) if load else None,
            "mem_pct": vm.percent, "mem_total": vm.total, "mem_used": vm.total - vm.available,
            "disk_total": d.total, "disk_used": d.used, "disk_free": d.free, "disk_pct": round(d.used / d.total * 100, 1),
            "api_uptime_s": int(time.time() - STARTED), "host_uptime_s": int(time.time() - psutil.boot_time()), "api_rss": proc.memory_info().rss,
            "api": api_latency()}


def database() -> dict:
    v = q_one("SELECT version() AS v, current_database() AS db, pg_database_size(current_database()) AS size")
    conns = q_one("SELECT count(*) AS n, count(*) FILTER (WHERE state='active') AS active FROM pg_stat_activity WHERE datname=current_database()")
    tables = q_all("""SELECT relname AS name, n_live_tup AS rows, pg_total_relation_size(relid) AS bytes FROM pg_stat_user_tables ORDER BY pg_total_relation_size(relid) DESC""")
    return {"version": v["v"].split(",")[0], "name": v["db"], "size_bytes": int(v["size"]), "connections": conns["n"], "active_connections": conns["active"],
            "tables": len(tables), "approx_rows": int(sum(t["rows"] for t in tables)), "top_tables": [{"name": t["name"], "rows": int(t["rows"]), "bytes": int(t["bytes"])} for t in tables[:8]]}


def sample(force: bool = False) -> bool:
    """Store one real sample (at most every 30 s unless forced)."""
    global _last_sample
    if not force and time.monotonic() - _last_sample < 30:
        return False
    s = system()
    q = q_one("SELECT count(*) AS n FROM monitor_jobs WHERE status='queued'")["n"]
    c = q_one("SELECT count(*) AS n FROM pg_stat_activity WHERE datname=current_database()")["n"]
    from ..db import q_exec
    q_exec("INSERT INTO cloud_metrics (cpu_pct, mem_pct, disk_pct, db_connections, queue_depth) VALUES (%s,%s,%s,%s,%s) ON CONFLICT (ts) DO NOTHING",
           (s["cpu_pct"], s["mem_pct"], s["disk_pct"], c, q))
    q_exec("DELETE FROM cloud_metrics WHERE ts < now() - interval '30 days'")
    _last_sample = time.monotonic()
    return True


def history(hours: int) -> dict:
    hours = max(1, min(hours, 24 * 30))
    rows = q_all("""SELECT ts, cpu_pct, mem_pct, disk_pct, db_connections, queue_depth FROM cloud_metrics WHERE ts > now() - make_interval(hours => %s) ORDER BY ts""", (hours,))
    step = max(1, len(rows) // 240)                                        # thin out for the browser, keep real points only
    pts = [{**r, "ts": r["ts"].isoformat()} for r in rows[::step]]
    return {"hours": hours, "points": pts, "enough": len(pts) >= 2,
            "note": None if len(pts) >= 2 else "Not enough measurements yet. Samples are recorded while the API or worker is running."}


def alerts() -> list[dict]:
    """Computed from live state, so an alert disappears when the condition does."""
    out = []
    def add(sev, key, msg): out.append({"severity": sev, "key": key, "message": msg})
    try:
        s = system()
        if s["disk_pct"] >= 90: add("error", "disk_full", f"Storage disk is {s['disk_pct']}% full.")
        elif s["disk_pct"] >= 80: add("warning", "disk_high", f"Storage disk is {s['disk_pct']}% full.")
        if s["mem_pct"] >= 92: add("warning", "memory_high", f"Memory use is {s['mem_pct']}%.")
    except Exception:
        add("error", "metrics_unavailable", "System measurements are unavailable.")
    hb = events.heartbeats()
    queued = q_one("SELECT count(*) AS n FROM monitor_jobs WHERE status='queued' AND run_after <= now() - interval '3 minutes'")["n"]
    w = hb.get("worker")
    if queued and (w is None or w["age_s"] > 180):
        add("error", "worker_stopped", f"{queued} job(s) have waited more than 3 minutes and no worker heartbeat was seen recently.")
    failed = q_one("SELECT count(*) AS n FROM monitor_jobs WHERE status IN ('failed','dead') AND finished_at > now() - interval '1 hour'")["n"]
    if failed >= 3: add("warning", "jobs_failing", f"{failed} jobs failed in the last hour.")
    lb = q_one("SELECT status, finished_at FROM cloud_backups ORDER BY created_at DESC LIMIT 1")
    if lb and lb["status"] == "failed": add("error", "backup_failed", "The most recent backup failed.")
    sch = events.get("backup_schedule")
    if sch != "manual":
        ok = q_one("SELECT max(finished_at) AS t FROM cloud_backups WHERE status='completed'")["t"]
        limit = {"daily": 2, "weekly": 9, "monthly": 35}[sch] * 86400
        if ok is None or (time.time() - ok.timestamp()) > limit:
            add("warning", "backup_overdue", f"No successful backup within the expected {sch} window.")
    errs = q_one("SELECT count(*) AS n FROM cloud_events WHERE level='error' AND source='application' AND ts > now() - interval '1 hour'")["n"]
    if errs: add("warning", "app_errors", f"{errs} application error(s) logged in the last hour.")
    return out
