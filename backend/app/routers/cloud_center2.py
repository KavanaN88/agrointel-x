"""Cloud Control Center, part 2 (admin only, read-only except the explicitly named connection tests):
AI data pipeline, farm data explorer, integrations, database overview, security & audit."""
from __future__ import annotations

import csv
import io
import time
from datetime import date, datetime
from typing import Optional
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response

from ..ai import llm_service, speech_to_text
from ..audit import audit
from ..cloud import events, files, metrics
from ..config import settings
from ..db import q_all, q_one
from ..deps import rate_limit
from ..services import satellite
from .cloud_center import admin

router = APIRouter(prefix="/api/cloud-center", tags=["cloud-center"])


def _n(sql: str, *a) -> int:
    return int(q_one(sql, a or None)["n"])


# ---------------------------------------------------------------- AI data pipeline
@router.get("/pipeline")
def pipeline(user: dict = Depends(admin)):
    """Where the data flows, with real counts and last-activity times for every stage. Nothing is invented: a stage with no rows says so."""
    def stage(key, label, sql, **x):
        r = q_one(sql)
        return {"key": key, "label": label, "count": int(r["n"]), "last": r["last"], **x}
    obs = q_one("SELECT count(*) FILTER (WHERE source='synthetic') AS syn, count(*) FILTER (WHERE source='sentinel-2') AS real, count(*) FILTER (WHERE NOT usable) AS unusable, max(created_at) AS last FROM satellite_observations")
    stages = [
        {"key": "satellite", "label": "Satellite observations", "count": int(obs["syn"] + obs["real"]), "last": obs["last"],
         "breakdown": {"real (satellite)": int(obs["real"]), "SYNTHETIC DEMO": int(obs["syn"]), "unusable (clouds etc.)": int(obs["unusable"])}},
        stage("weather", "Weather days stored", "SELECT count(*) AS n, max(obs_date) AS last FROM weather_daily"),
        stage("health", "Crop health results (NDVI)", "SELECT count(*) AS n, max(created_at) AS last FROM crop_health_results"),
        stage("agents", "Agent runs", "SELECT count(*) AS n, max(created_at) AS last FROM agent_runs"),
        stage("risk", "Early-risk assessments", "SELECT count(*) AS n, max(created_at) AS last FROM early_risk_assessments"),
        stage("soil", "Soil analyses (photo/lab)", "SELECT count(*) AS n, max(created_at) AS last FROM soil_analyses"),
        stage("sensor", "Sensor readings (entered/device)", "SELECT count(*) AS n, max(recorded_at) AS last FROM sensor_readings"),
        stage("chat", "Assistant answers", "SELECT count(*) AS n, max(created_at) AS last FROM chat_messages WHERE role='assistant'"),
    ]
    ev = q_all("SELECT status, count(*) AS n FROM agent_events WHERE created_at > now() - interval '7 days' GROUP BY status")
    last_fail = q_all("SELECT created_at, agent, event, detail FROM agent_events WHERE status='error' ORDER BY created_at DESC LIMIT 8")
    dec = q_all("SELECT coalesce(decision,'(none)') AS decision, count(*) AS n FROM agent_runs WHERE created_at > now() - interval '7 days' GROUP BY 1 ORDER BY n DESC LIMIT 8")
    jobs = q_all("SELECT status, count(*) AS n FROM monitor_jobs WHERE created_at > now() - interval '7 days' GROUP BY status")
    llm = llm_service.status()
    return {"stages": stages, "agent_events_7d": {r["status"]: r["n"] for r in ev}, "decisions_7d": dec, "jobs_7d": {r["status"]: r["n"] for r in jobs},
            "recent_errors": [{"at": r["created_at"], "agent": r["agent"], "event": r["event"], "detail": (r["detail"] or {}).get("error") or (r["detail"] or {}).get("message")} for r in last_fail],
            "ai": {"language_model": llm, "answers_without_llm": "Rule-based answers are used when no language model is configured; they are not an LLM." if not llm["configured"] else None},
            "note": "Counts are read from the database now. NDVI alone cannot confirm disease."}


# ---------------------------------------------------------------- farm data explorer
DATASETS = {   # table -> (farm column, order column); blobs/geometry are never returned
    "satellite_observations": ("farm_id", "acquired_at"), "crop_health_results": ("farm_id", "created_at"), "weather_daily": ("farm_id", "obs_date"),
    "agent_runs": ("farm_id", "created_at"), "early_risk_assessments": ("farm_id", "created_at"), "sensor_readings": ("farm_id", "recorded_at"),
    "soil_analyses": ("farm_id", "created_at"),
}


def _clean(row: dict) -> dict:
    out = {}
    for k, v in row.items():
        if isinstance(v, (bytes, bytearray, memoryview)):
            out[k] = f"({len(v)} bytes, not shown)"
        elif isinstance(v, (datetime, date)):
            out[k] = v.isoformat()
        elif isinstance(v, (dict, list)):
            out[k] = v if len(str(v)) < 600 else str(v)[:600] + "…"
        elif v is not None and not isinstance(v, (str, int, float, bool)):
            out[k] = str(v)
        else:
            out[k] = v
    return out


@router.get("/explorer/farms")
def explorer_farms(q: str = Query("", max_length=60), user: dict = Depends(admin)):
    like = f"%{q.strip()}%"
    return q_all("""SELECT f.id, f.name, f.crop_type, u.email AS owner FROM farms f JOIN users u ON u.id=f.user_id
                    WHERE f.name ILIKE %s OR u.email ILIKE %s ORDER BY f.created_at DESC LIMIT 50""", (like, like))


@router.get("/explorer/{farm_id}")
def explorer_summary(farm_id: UUID, user: dict = Depends(admin)):
    f = q_one("SELECT f.id, f.name, f.crop_type, f.area_ha, f.created_at, u.email AS owner FROM farms f JOIN users u ON u.id=f.user_id WHERE f.id=%s", (str(farm_id),))
    if not f:
        raise HTTPException(404, "Farm not found")
    out = []
    for t, (fc, oc) in DATASETS.items():
        r = q_one(f"SELECT count(*) AS n, max({oc}) AS last FROM {t} WHERE {fc}=%s", (str(farm_id),))
        out.append({"dataset": t, "rows": int(r["n"]), "last": r["last"]})
    fl = _n("SELECT count(*) AS n FROM cloud_files WHERE farm_id=%s AND status='active'", str(farm_id))
    return {"farm": f, "datasets": out, "managed_files": fl}


@router.get("/explorer/{farm_id}/{dataset}")
def explorer_rows(farm_id: UUID, dataset: str, page: int = 1, size: int = 20, user: dict = Depends(admin)):
    if dataset not in DATASETS:
        raise HTTPException(404, "Unknown dataset")
    fc, oc = DATASETS[dataset]; size = max(1, min(size, 100)); page = max(1, page)
    total = _n(f"SELECT count(*) AS n FROM {dataset} WHERE {fc}=%s", str(farm_id))
    rows = q_all(f"SELECT * FROM {dataset} WHERE {fc}=%s ORDER BY {oc} DESC LIMIT %s OFFSET %s", (str(farm_id), size, (page - 1) * size))
    return {"dataset": dataset, "total": total, "page": page, "size": size, "rows": [_clean(r) for r in rows]}


@router.get("/explorer/{farm_id}/{dataset}/csv")
def explorer_csv(farm_id: UUID, dataset: str, request: Request, user: dict = Depends(admin)):
    if dataset not in DATASETS:
        raise HTTPException(404, "Unknown dataset")
    fc, oc = DATASETS[dataset]
    rows = [_clean(r) for r in q_all(f"SELECT * FROM {dataset} WHERE {fc}=%s ORDER BY {oc} DESC LIMIT 20000", (str(farm_id),))]
    buf = io.StringIO()
    if rows:
        w = csv.DictWriter(buf, fieldnames=list(rows[0].keys())); w.writeheader()
        for r in rows:
            w.writerow({k: ("" if v is None else v if not isinstance(v, (dict, list)) else str(v)) for k, v in r.items()})
    audit("cloud.explorer.csv", str(user["id"]), request, farm_id=str(farm_id), dataset=dataset, rows=len(rows))
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{dataset}-{str(farm_id)[:8]}.csv"', "X-Content-Type-Options": "nosniff"})


# ---------------------------------------------------------------- integrations
def _integrations() -> list[dict]:
    llm = llm_service.status(); stt = speech_to_text.status(); sat = satellite.provider()
    def row(key, name, configured, detail, testable, **x): return {"key": key, "name": name, "configured": bool(configured), "detail": detail, "testable": testable, **x}
    return [
        row("satellite", "Satellite imagery (Sentinel-2)", sat is not None, f"Provider: {satellite.LABEL.get(sat, sat)}" if sat else "Not configured: only SYNTHETIC DEMO data. Earth Search needs no account.", sat is not None),
        row("weather", "Weather (Open-Meteo)", True, "Public service, no key needed. Used for forecasts and weather alerts.", True),
        row("llm", "Language model (assistant)", llm["configured"], f"{llm['provider']} · {llm['model']}" if llm["configured"] else "Not configured: the assistant uses rule-based answers, which are not an LLM.", llm["configured"]),
        row("stt", "Speech to text", stt["configured"], f"Model {stt['model']}" if stt["configured"] else "Not configured: the browser's own recogniser is used.", False),
        row("storage", "File storage", True, f"Backend: {files.backend().name}", True),
        row("redis", "Redis", False, "Not used. Jobs are queued in PostgreSQL.", False),
        row("aws", "AWS", False, "Not used. This installation runs locally.", False),
    ]


@router.get("/integrations")
def integrations(user: dict = Depends(admin)):
    return {"items": _integrations(), "note": "Keys and passwords are never shown here. Set them in the .env file and restart."}


@router.post("/integrations/{key}/test", dependencies=[Depends(rate_limit("integration-test", 10))])
def integration_test(key: str, request: Request, user: dict = Depends(admin)):
    """One real, harmless request per click. Reports what happened; stores nothing."""
    items = {i["key"]: i for i in _integrations()}
    if key not in items or not items[key]["testable"]:
        raise HTTPException(404, "This integration cannot be tested (not configured or not testable).")
    t0 = time.perf_counter(); ok, msg = False, ""
    try:
        if key == "weather":
            r = httpx.get("https://api.open-meteo.com/v1/forecast", params={"latitude": 12.3, "longitude": 76.6, "daily": "precipitation_sum", "forecast_days": 1}, timeout=10)
            ok, msg = r.status_code == 200, f"HTTP {r.status_code}"
        elif key == "llm":
            ans = llm_service.complete("Reply with the single word OK.", [{"role": "user", "content": "ping"}])
            ok, msg = bool(ans), "The model answered."
        elif key == "storage":
            files.backend().ping(); ok, msg = True, "Storage is reachable."
        elif key == "satellite":
            p = satellite.provider(); ok = p is not None
            msg = f"Provider {p} is enabled. Run the full scene-search test on the Services tab."
    except llm_service.LLMError as e:
        msg = f"{e.code}: {e}"
    except Exception as e:
        msg = f"Failed: {type(e).__name__}"
    ms = round((time.perf_counter() - t0) * 1000)
    audit("cloud.integration.test", str(user["id"]), request, key=key, ok=ok)
    events.event("info" if ok else "warning", "integration", f"Test {key}: {'ok' if ok else 'failed'} ({msg})")
    return {"key": key, "ok": ok, "message": msg, "ms": ms}


# ---------------------------------------------------------------- database overview (read-only; no SQL console)
EXPECTED = ["users", "farms", "satellite_observations", "monitor_jobs", "audit_logs", "cloud_files", "cloud_backups", "cloud_restores", "cloud_events", "cloud_metrics", "cloud_heartbeats", "cloud_settings"]


@router.get("/database")
def database(user: dict = Depends(admin)):
    db = metrics.database()
    tabs = q_all("""SELECT relname AS name, n_live_tup AS rows, n_dead_tup AS dead, pg_total_relation_size(relid) AS bytes, pg_indexes_size(relid) AS index_bytes,
                    last_autovacuum, last_autoanalyze FROM pg_stat_user_tables ORDER BY pg_total_relation_size(relid) DESC LIMIT 60""")
    have = {r["name"] for r in q_all("SELECT relname AS name FROM pg_stat_user_tables")}
    ext = q_all("SELECT extname AS name, extversion AS version FROM pg_extension ORDER BY 1")
    slow = q_all("""SELECT pid, state, round(extract(epoch FROM now()-query_start)::numeric,1) AS seconds, left(regexp_replace(query, '\\s+', ' ', 'g'), 120) AS query
                    FROM pg_stat_activity WHERE datname=current_database() AND state='active' AND pid<>pg_backend_pid() AND now()-query_start > interval '5 seconds' LIMIT 10""")
    return {"database": db, "tables": [{**t, "rows": int(t["rows"]), "dead": int(t["dead"]), "bytes": int(t["bytes"]), "index_bytes": int(t["index_bytes"])} for t in tabs],
            "extensions": ext, "missing_tables": [t for t in EXPECTED if t not in have], "long_queries": slow,
            "note": "Read-only overview. Run python backend/scripts/init_db.py to create any missing tables."}


# ---------------------------------------------------------------- security & audit
@router.get("/security")
def security(user: dict = Depends(admin)):
    admins = q_all("SELECT email, full_name, role, created_at FROM users WHERE role='admin' ORDER BY created_at")
    checks = [
        {"key": "jwt", "ok": not (settings.jwt_secret.startswith("change-me") or len(settings.jwt_secret) < 32), "text": "JWT secret is set to a long random value", "fix": "Set JWT_SECRET in .env (32+ random characters)."},
        {"key": "env", "ok": settings.is_production, "text": "Running in production mode", "fix": "Fine for local development; set APP_ENV=production when exposing it."},
        {"key": "cors", "ok": not ("localhost" in settings.cors_origins or "127.0.0.1" in settings.cors_origins), "text": "Allowed web origins are not localhost", "fix": "Only matters when deployed for others."},
        {"key": "admins", "ok": 0 < len(admins) <= 3, "text": f"{len(admins)} administrator account(s)", "fix": "Keep the number of administrators small."},
    ]
    return {"checks": checks, "admins": admins,
            "last_24h": {"failed_logins": _n("SELECT count(*) AS n FROM audit_logs WHERE event='login_failed' AND created_at > now() - interval '24 hours'"),
                         "logins": _n("SELECT count(*) AS n FROM audit_logs WHERE event='login' AND created_at > now() - interval '24 hours'"),
                         "admin_actions": _n("SELECT count(*) AS n FROM audit_logs WHERE event LIKE 'cloud.%%' AND created_at > now() - interval '24 hours'")},
            "note": "Secrets are never displayed. The checks above only say whether a setting looks safe."}


@router.get("/audit")
def audit_list(event: str = Query("", max_length=60), email: str = Query("", max_length=80), page: int = 1, size: int = 30, user: dict = Depends(admin)):
    w, a = [], []
    if event: w.append("l.event ILIKE %s"); a.append(event.replace("%", "") + "%")
    if email: w.append("u.email ILIKE %s"); a.append("%" + email.replace("%", "") + "%")
    ws = ("WHERE " + " AND ".join(w)) if w else ""; size = max(1, min(size, 100)); page = max(1, page)
    total = _n(f"SELECT count(*) AS n FROM audit_logs l LEFT JOIN users u ON u.id=l.user_id {ws}", *a)
    rows = q_all(f"SELECT l.created_at, l.event, u.email, l.ip_address, l.detail FROM audit_logs l LEFT JOIN users u ON u.id=l.user_id {ws} ORDER BY l.created_at DESC LIMIT %s OFFSET %s", [*a, size, (page - 1) * size])
    return {"total": total, "page": page, "size": size, "items": [{**r, "detail": _clean({"d": r["detail"]})["d"]} for r in rows]}
