"""AI Intelligence page API. Everything is read from stored records (agent_runs, agent_events, monitor_jobs,
investigations, recommendations, observations). Nothing here is invented: an agent with no record is IDLE."""
from __future__ import annotations

import datetime as dt
import time
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from ..audit import audit
from ..config import settings
from ..db import q_all, q_one
from ..deps import current_user, own_farm, rate_limit
from ..domain import stage_of
from ..services import jobs, satellite, scheduler
from . import agents as agents_router



def tech_access(user: dict = Depends(current_user)) -> dict:
    """Technical monitoring exposes run ids, internal results and error text. Roles allowed come from TECH_MONITOR_ROLES (default: every signed-in
    role, each seeing only their own farms). Set it to "admin" to restrict the whole area on the server."""
    if user["role"] not in {r.strip() for r in settings.tech_monitor_roles.split(",") if r.strip()}:
        raise HTTPException(403, "Technical monitoring is limited to authorised accounts")
    return user


router = APIRouter(prefix="/api/intelligence", tags=["intelligence"], dependencies=[Depends(tech_access)])
AGENTS = agents_router.AGENTS
PIPELINE = ["monitoring", "satellite", "stress_detection", "alert", "weather", "soil_context", "uncertainty", "investigation"]
SECRET_WORDS = ("password", "token", "secret", "authorization", "api_key", "apikey", "credential", "client_id", "cookie")


def redact(v: Any) -> Any:
    """Removes anything that looks like a credential from stored detail before it leaves the server."""
    if isinstance(v, dict):
        return {k: ("[hidden]" if any(w in k.lower() for w in SECRET_WORDS) else redact(x)) for k, x in v.items()}
    if isinstance(v, list):
        return [redact(x) for x in v]
    return v


def _agent_state(agent: str, last: Optional[dict], active_run: bool, queued: bool, running_events: set) -> str:
    if agent == "monitoring" and not settings.worker_enabled:
        return "DISABLED"
    if agent in PIPELINE:
        if active_run and agent not in running_events:
            return "RUNNING"          # a real orchestrator run is in progress and this agent has not reported yet
        if queued and not active_run and last is None:
            return "QUEUED"
    if not last:
        return "IDLE"
    return "FAILED" if last["status"] == "error" else "COMPLETED"


# ------------------------------------------------------------------ A. overview
@router.get("/overview")
def overview(user: dict = Depends(current_user)):
    uid = user["id"]
    farms = q_one("SELECT count(*) AS n, count(*) FILTER (WHERE monitoring_status='active') AS active FROM farms WHERE user_id=%s", (uid,))
    jobs_ = q_one("""SELECT count(*) FILTER (WHERE j.status='queued') AS queued, count(*) FILTER (WHERE j.status='running') AS running,
                            count(*) FILTER (WHERE j.status IN ('failed','dead') AND j.created_at > now() - interval '7 days') AS failed_recent
                     FROM monitor_jobs j JOIN farms f ON f.id=j.farm_id WHERE f.user_id=%s""", (uid,))
    latest = q_one("""SELECT f.id AS farm_id, f.name AS farm_name, o.acquired_at, o.source, r.anomaly_state, r.severity
                      FROM crop_health_results r JOIN satellite_observations o ON o.id=r.observation_id JOIN farms f ON f.id=r.farm_id
                      WHERE f.user_id=%s ORDER BY o.acquired_at DESC LIMIT 1""", (uid,))
    anomalies = q_one("""SELECT count(*) AS n FROM anomaly_states s JOIN farms f ON f.id=s.farm_id
                         WHERE f.user_id=%s AND s.state IN ('NEW','ONGOING','WORSENING')""", (uid,))["n"]
    awaiting = q_one("""SELECT count(*) AS n FROM (SELECT DISTINCT ON (i.farm_id) i.assessment_status FROM investigations i JOIN farms f ON f.id=i.farm_id
                        JOIN satellite_observations o ON o.id=i.observation_id WHERE f.user_id=%s ORDER BY i.farm_id, o.acquired_at DESC) x
                        WHERE assessment_status='INSUFFICIENT_EVIDENCE'""", (uid,))["n"]
    last_ok = q_one("""SELECT r.id, r.finished_at, f.name AS farm_name FROM agent_runs r JOIN farms f ON f.id=r.farm_id
                       WHERE f.user_id=%s AND r.agent='orchestrator' AND r.status='succeeded' ORDER BY r.finished_at DESC LIMIT 1""", (uid,))
    live = satellite.live_available()
    state = ("running" if jobs_["running"] else "queued" if jobs_["queued"] else "active" if farms["active"] else "no_active_farms")
    nxt = None
    if live and settings.scheduler_enabled and farms["active"]:
        iv = scheduler.interval_s()
        nxt = dt.datetime.fromtimestamp((int(time.time() // iv) + 1) * iv, dt.timezone.utc)
    return {"monitoring": {"state": state, "scheduler_enabled": settings.scheduler_enabled, "worker_enabled": settings.worker_enabled,
                           "live_configured": live, "next_scheduled_run": nxt,
                           "note": None if live else "scheduled_needs_credentials"},
            "farms_total": farms["n"], "farms_monitored": farms["active"], "jobs": jobs_, "latest_analysis": latest,
            "active_anomalies": anomalies, "awaiting_evidence": awaiting, "latest_successful_run": last_ok}


# ------------------------------------------------------------------ B. agents
@router.get("/agents")
def agent_cards(user: dict = Depends(current_user)):
    uid = str(user["id"])
    last = {r["agent"]: r for r in q_all("""SELECT DISTINCT ON (e.agent) e.agent, e.event, e.status, e.detail, e.created_at, e.run_id, e.farm_id
                                            FROM agent_events e LEFT JOIN farms f ON f.id=e.farm_id
                                            WHERE f.user_id=%s OR e.detail->>'user_id'=%s ORDER BY e.agent, e.created_at DESC""", (user["id"], uid))}
    active = q_one("""SELECT r.id FROM agent_runs r JOIN farms f ON f.id=r.farm_id WHERE f.user_id=%s AND r.agent='orchestrator' AND r.status='running'
                      ORDER BY r.created_at DESC LIMIT 1""", (user["id"],))
    queued = bool(q_one("SELECT 1 AS x FROM monitor_jobs j JOIN farms f ON f.id=j.farm_id WHERE f.user_id=%s AND j.status='queued' LIMIT 1", (user["id"],)))
    reported = {r["agent"] for r in q_all("SELECT DISTINCT agent FROM agent_events WHERE run_id=%s", (active["id"],))} if active else set()
    failed_job = q_one("""SELECT j.error, j.created_at FROM monitor_jobs j JOIN farms f ON f.id=j.farm_id WHERE f.user_id=%s AND j.status IN ('failed','dead')
                          ORDER BY j.created_at DESC LIMIT 1""", (user["id"],))
    out = []
    for a in AGENTS:
        l = last.get(a)
        state = _agent_state(a, l, bool(active), queued, reported)
        err = None
        if l and l["status"] == "error":
            err = (l["detail"] or {}).get("error")
        if a == "monitoring" and failed_job and (not l or failed_job["created_at"] > l["created_at"]):
            err, state = failed_job["error"], "FAILED"
        out.append({"agent": a, "state": state, "last_run_at": l["created_at"] if l else None,
                    "last_event": l["event"] if l else None, "last_status": l["status"] if l else None,
                    "last_result": redact(l["detail"]) if l else None, "run_id": l["run_id"] if l else None, "error": err})
    return out


# ------------------------------------------------------------------ C. farms
@router.get("/farms")
def farms(user: dict = Depends(current_user)):
    rows = q_all("""SELECT f.id, f.name, f.crop_type, f.planting_date, f.monitoring_status, r.anomaly_state, r.severity, o.acquired_at AS last_observation_at,
                           o.source AS last_source, inv.assessment_status
                    FROM farms f
                    LEFT JOIN LATERAL (SELECT r.* FROM crop_health_results r JOIN satellite_observations o ON o.id=r.observation_id WHERE r.farm_id=f.id ORDER BY o.acquired_at DESC LIMIT 1) r ON true
                    LEFT JOIN satellite_observations o ON o.id=r.observation_id
                    LEFT JOIN investigations inv ON inv.observation_id=r.observation_id
                    WHERE f.user_id=%s ORDER BY f.created_at DESC""", (user["id"],))
    today = dt.date.today()
    for r in rows:
        r["days_after_planting"] = (today - r["planting_date"]).days
        r["growth_stage"] = stage_of(r["crop_type"], r["days_after_planting"])
    return rows


@router.get("/farms/{farm_id}/assessment")
def assessment(farm: dict = Depends(own_farm)):
    fid = str(farm["id"])
    day = (dt.date.today() - farm["planting_date"]).days
    latest = q_one("""SELECT r.*, o.id AS observation_id, o.acquired_at, o.source, o.quality_score, o.cloud_cover_farm, o.usable, o.ndre_mean, o.ndmi_mean, o.evi_mean,
                             o.expected_ndvi, o.pct_healthy, o.pct_moderate, o.pct_stress, o.area_stress_ha
                      FROM crop_health_results r JOIN satellite_observations o ON o.id=r.observation_id WHERE r.farm_id=%s ORDER BY o.acquired_at DESC LIMIT 1""", (fid,))
    timeline = q_all("""SELECT o.acquired_at, o.ndvi_mean, o.expected_ndvi, o.source, r.anomaly_state, r.severity FROM satellite_observations o
                        LEFT JOIN crop_health_results r ON r.observation_id=o.id WHERE o.farm_id=%s AND o.usable ORDER BY o.acquired_at DESC LIMIT 24""", (fid,))
    inv = q_one("""SELECT i.*, o.acquired_at, o.source FROM investigations i JOIN satellite_observations o ON o.id=i.observation_id
                   WHERE i.farm_id=%s ORDER BY o.acquired_at DESC LIMIT 1""", (fid,))
    recs = q_all("SELECT id, priority, kind, action, rationale, needs_confirmation, created_at FROM recommendations WHERE investigation_id=%s ORDER BY priority", (inv["id"],)) if inv else []
    events = q_all("""SELECT e.id, e.from_state, e.to_state, e.severity, e.alert_kind, e.created_at, e.detail FROM anomaly_events e WHERE e.farm_id=%s ORDER BY e.created_at DESC LIMIT 10""", (fid,))
    base = agents_router.insights(farm)
    history_n = len([t for t in timeline])
    return {"farm": {"id": fid, "name": farm["name"], "crop_type": farm["crop_type"], "days_after_planting": day, "growth_stage": stage_of(farm["crop_type"], day),
                     "irrigation_type": farm["irrigation_type"], "monitoring_status": farm["monitoring_status"]},
            "latest": latest, "timeline": list(reversed(timeline)), "anomaly_events": events, "investigation": inv, "recommendations": recs,
            "weather": base["weather"], "soil": base["soil"], "agents": base["agents"], "job": base["job"],
            "evidence": {"observations_used": history_n, "quality": latest and latest["quality_score"], "cloud": latest and latest["cloud_cover_farm"],
                         "limiting_factors": inv["limiting_factors"] if inv else []}}


class InvestigateIn(BaseModel):
    mode: Literal["live", "synthetic"] = "live"
    scenario: Optional[str] = None


@router.post("/farms/{farm_id}/investigate", status_code=202)
def investigate(body: InvestigateIn, request: Request, farm: dict = Depends(own_farm), user: dict = Depends(rate_limit("investigate", 10))):
    if body.mode == "synthetic" and not settings.allow_synthetic:
        raise HTTPException(403, "Synthetic demo mode is disabled")
    if body.mode == "live" and not satellite.live_available():
        raise HTTPException(409, "Live satellite data is not configured. Set SATELLITE_PROVIDER (Earth Search needs no account) or use synthetic demo mode.")
    j = jobs.enqueue(str(farm["id"]), str(user["id"]), body.mode, body.scenario, "manual")
    audit("investigate_queued", user["id"], request, farm_id=str(farm["id"]), mode=body.mode)
    return {"job_id": j["id"], "status": j["status"], "deduplicated": j["deduplicated"]}


# ------------------------------------------------------------------ F. runs
@router.get("/runs")
def runs(user: dict = Depends(current_user), farm_id: Optional[UUID] = None, status: Optional[Literal["running", "succeeded", "failed"]] = None,
         q: Optional[str] = Query(None, max_length=80), limit: int = Query(15, ge=1, le=100), offset: int = Query(0, ge=0)):
    where, p = ["f.user_id=%s", "r.agent='orchestrator'"], [user["id"]]
    if farm_id:
        where.append("r.farm_id=%s"); p.append(str(farm_id))
    if status:
        where.append("r.status=%s"); p.append(status)
    if q:
        where.append("(f.name ILIKE %s OR r.id::text ILIKE %s OR r.decision ILIKE %s)"); p += [f"%{q}%"] * 3
    sql = " FROM agent_runs r JOIN farms f ON f.id=r.farm_id WHERE " + " AND ".join(where)
    total = q_one("SELECT count(*) AS n" + sql, p)["n"]
    items = q_all("""SELECT r.id, r.farm_id, f.name AS farm_name, r.trigger, r.status, r.decision, r.error, r.created_at AS started_at, r.finished_at, r.observation_id,
                            (SELECT count(*) FROM agent_events e WHERE e.run_id=r.id) AS event_count,
                            (SELECT count(*) FROM agent_events e WHERE e.run_id=r.id AND e.status='error') AS error_count,
                            (SELECT i.id FROM investigations i WHERE i.run_id=r.id LIMIT 1) AS investigation_id""" + sql +
                  " ORDER BY r.created_at DESC LIMIT %s OFFSET %s", (*p, limit, offset))
    return {"total": total, "items": items}


@router.get("/runs/{run_id}")
def run_detail(run_id: UUID, user: dict = Depends(current_user)):
    r = q_one("""SELECT r.id, r.farm_id, f.name AS farm_name, r.trigger, r.status, r.decision, r.error, r.created_at AS started_at, r.finished_at, r.observation_id
                 FROM agent_runs r JOIN farms f ON f.id=r.farm_id WHERE r.id=%s AND f.user_id=%s""", (str(run_id), user["id"]))
    if not r:
        raise HTTPException(404, "Run not found")
    ev = q_all("SELECT agent, event, status, detail, duration_ms, created_at FROM agent_events WHERE run_id=%s ORDER BY created_at", (r["id"],))
    for e in ev:
        e["detail"] = redact(e["detail"])
    job = q_one("SELECT id, mode, scenario, trigger, status, attempts, max_attempts, error, created_at FROM monitor_jobs WHERE run_id=%s", (r["id"],))
    inv = q_one("SELECT id, assessment_status, anomaly_state FROM investigations WHERE run_id=%s LIMIT 1", (r["id"],))
    tools = next((e["detail"].get("tools") for e in ev if e["agent"] == "monitoring" and e["detail"].get("tools")), [])
    return {**r, "inputs": {"job": job, "mode": job and job["mode"], "scenario": job and job["scenario"], "observation_id": r["observation_id"]},
            "tools_invoked": tools, "events": ev, "failures": [e for e in ev if e["status"] == "error"], "investigation": inv}
