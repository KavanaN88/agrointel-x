"""Monitoring jobs, health timeline, anomalies, agent traces, recommendations, scenarios, feedback, assistant, insights."""
from __future__ import annotations

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from ..audit import audit
from ..config import settings
from ..db import jsonb, q_all, q_exec, q_one
from ..deps import current_user, own_farm, rate_limit
from ..domain import early_risk
from ..schemas import AskIn, FeedbackIn, ScenarioIn
from ..services import agents, assistant, jobs, satellite, scheduler, weather
from ..services.orchestrator import Trace

router = APIRouter(prefix="/api", tags=["agents"])
AGENTS = ["monitoring", "satellite", "stress_detection", "weather", "soil_context", "uncertainty", "investigation",
          "farmer_interaction", "decision_support", "alert"]


class RunIn(BaseModel):
    mode: str = "live"
    scenario: Optional[str] = None


# ---------------------------------------------------------------- monitoring (queued, never blocks the request)
@router.post("/monitoring/farms/{farm_id}/run", status_code=202)
def run(body: RunIn, request: Request, farm: dict = Depends(own_farm), user: dict = Depends(rate_limit("run", 10))):
    if body.mode not in ("live", "synthetic"):
        raise HTTPException(422, "mode must be live or synthetic")
    if body.mode == "synthetic" and not settings.allow_synthetic:
        raise HTTPException(403, "Synthetic demo mode is disabled")
    if body.mode == "live" and not satellite.live_available():
        raise HTTPException(409, "Live satellite data is not configured. Set SATELLITE_PROVIDER (Earth Search needs no account) or use synthetic demo mode.")
    j = jobs.enqueue(str(farm["id"]), str(user["id"]), body.mode, body.scenario, "manual")
    audit("monitor_queued", user["id"], request, farm_id=str(farm["id"]), mode=body.mode)
    return {"job_id": j["id"], "status": j["status"], "deduplicated": j["deduplicated"]}


def _job(row: dict) -> dict:
    return {k: row[k] for k in ("id", "farm_id", "mode", "scenario", "trigger", "status", "attempts", "max_attempts", "run_after",
                                "error", "result", "run_id", "created_at", "started_at", "finished_at")}


@router.get("/monitoring/jobs/{job_id}")
def job(job_id: UUID, user: dict = Depends(current_user)):
    row = q_one("SELECT j.* FROM monitor_jobs j JOIN farms f ON f.id=j.farm_id WHERE j.id=%s AND f.user_id=%s", (str(job_id), user["id"]))
    if not row:
        raise HTTPException(404, "Job not found")
    return _job(row)


@router.get("/monitoring/farms/{farm_id}/status")
def status(farm: dict = Depends(own_farm)):
    fid = str(farm["id"])
    last_ok = q_one("SELECT finished_at, trigger FROM monitor_jobs WHERE farm_id=%s AND status='succeeded' ORDER BY finished_at DESC LIMIT 1", (fid,))
    cur = q_one("SELECT * FROM monitor_jobs WHERE farm_id=%s ORDER BY created_at DESC LIMIT 1", (fid,))
    live = satellite.live_available()
    nxt = None
    if live and farm["monitoring_status"] == "active" and settings.scheduler_enabled:
        import datetime as dt, time
        iv = scheduler.interval_s()
        nxt = dt.datetime.fromtimestamp((int(time.time() // iv) + 1) * iv, dt.timezone.utc)
    return {"monitoring_status": farm["monitoring_status"], "current_job": _job(cur) if cur else None,
            "last_successful_run": last_ok, "next_scheduled_run": nxt,
            "scheduler": {"enabled": settings.scheduler_enabled, "interval_minutes": settings.monitor_interval_minutes,
                          "live_configured": live,
                          "note": None if live else "Scheduled runs need Copernicus credentials; they are skipped until configured."},
            "worker_enabled": settings.worker_enabled}


@router.get("/monitoring/farms/{farm_id}/history")
def history(farm: dict = Depends(own_farm), limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    rows = q_all("SELECT * FROM monitor_jobs WHERE farm_id=%s ORDER BY created_at DESC LIMIT %s OFFSET %s", (farm["id"], limit, offset))
    return [_job(r) for r in rows]


# ---------------------------------------------------------------- health
@router.get("/health/farms/{farm_id}/latest")
def health_latest(farm: dict = Depends(own_farm)):
    r = q_one("""SELECT r.*, o.acquired_at, o.source, o.quality_score, o.cloud_cover_farm, o.ndre_mean, o.ndmi_mean, o.evi_mean, o.expected_ndvi,
                        o.pct_healthy, o.pct_moderate, o.pct_stress, o.area_stress_ha
                 FROM crop_health_results r JOIN satellite_observations o ON o.id=r.observation_id
                 WHERE r.farm_id=%s ORDER BY o.acquired_at DESC LIMIT 1""", (farm["id"],))
    if not r:
        return None
    r["assessment_status"] = (q_one("SELECT assessment_status FROM investigations WHERE observation_id=%s", (r["observation_id"],)) or {}).get("assessment_status")
    return r


@router.get("/health/farms/{farm_id}/timeline")
def timeline(farm: dict = Depends(own_farm), limit: int = Query(60, ge=1, le=500), offset: int = Query(0, ge=0)):
    return q_all("""SELECT o.id AS observation_id, o.acquired_at, o.source, o.usable, o.unusable_reason, o.ndvi_mean, o.expected_ndvi,
                           r.health_status, r.anomaly_state, r.severity, r.stress_probability, r.evidence_confidence
                    FROM satellite_observations o LEFT JOIN crop_health_results r ON r.observation_id=o.id
                    WHERE o.farm_id=%s ORDER BY o.acquired_at DESC LIMIT %s OFFSET %s""", (farm["id"], limit, offset))


# ---------------------------------------------------------------- anomalies / investigations
@router.get("/anomalies")
def anomalies(user: dict = Depends(current_user), farm_id: Optional[UUID] = None, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    sql = """SELECT i.id, i.farm_id, f.name AS farm_name, i.assessment_status, i.anomaly_state, i.severity, i.stress_likelihood,
                    i.evidence_confidence, i.created_at, o.source, o.acquired_at
             FROM investigations i JOIN farms f ON f.id=i.farm_id JOIN satellite_observations o ON o.id=i.observation_id WHERE f.user_id=%s"""
    p: list = [user["id"]]
    if farm_id:
        sql += " AND i.farm_id=%s"
        p.append(str(farm_id))
    return q_all(sql + " ORDER BY o.acquired_at DESC LIMIT %s OFFSET %s", (*p, limit, offset))


@router.get("/anomalies/{anomaly_id}")
def anomaly(anomaly_id: UUID, user: dict = Depends(current_user)):
    i = q_one("""SELECT i.*, f.name AS farm_name, o.source, o.acquired_at FROM investigations i JOIN farms f ON f.id=i.farm_id
                 JOIN satellite_observations o ON o.id=i.observation_id WHERE i.id=%s AND f.user_id=%s""", (str(anomaly_id), user["id"]))
    if not i:
        raise HTTPException(404, "Not found")
    i["recommendations"] = q_all("SELECT id, priority, kind, action, rationale, needs_confirmation FROM recommendations WHERE investigation_id=%s ORDER BY priority", (i["id"],))
    return i


# ---------------------------------------------------------------- agent traces
@router.get("/agents/runs")
def runs(user: dict = Depends(current_user), farm_id: Optional[UUID] = None, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    sql = """SELECT r.id, r.farm_id, f.name AS farm_name, r.agent, r.trigger, r.status, r.decision, r.error, r.created_at, r.finished_at
             FROM agent_runs r JOIN farms f ON f.id=r.farm_id WHERE f.user_id=%s AND r.agent='orchestrator'"""
    p: list = [user["id"]]
    if farm_id:
        sql += " AND r.farm_id=%s"
        p.append(str(farm_id))
    return q_all(sql + " ORDER BY r.created_at DESC LIMIT %s OFFSET %s", (*p, limit, offset))


@router.get("/agents/runs/{run_id}")
def run_detail(run_id: UUID, user: dict = Depends(current_user)):
    r = q_one("SELECT r.*, f.name AS farm_name FROM agent_runs r JOIN farms f ON f.id=r.farm_id WHERE r.id=%s AND f.user_id=%s", (str(run_id), user["id"]))
    if not r:
        raise HTTPException(404, "Run not found")
    r["events"] = q_all("SELECT agent, event, status, detail, duration_ms, created_at FROM agent_events WHERE run_id=%s ORDER BY created_at", (r["id"],))
    return r


@router.get("/recommendations/farms/{farm_id}")
def recommendations(farm: dict = Depends(own_farm), limit: int = Query(10, ge=1, le=50)):
    return q_all("""SELECT r.id, r.priority, r.kind, r.action, r.rationale, r.needs_confirmation, r.created_at, r.investigation_id
                    FROM recommendations r WHERE r.farm_id=%s AND r.investigation_id = (SELECT id FROM investigations WHERE farm_id=%s ORDER BY created_at DESC LIMIT 1)
                    ORDER BY r.priority LIMIT %s""", (farm["id"], farm["id"], limit))


# ---------------------------------------------------------------- decision support
QUALITATIVE = {
    "delay_irrigation": {"en": "Delaying irrigation can increase water stress if the crop is already dry, especially in hot weather. The model cannot say by how much; check soil moisture before deciding.",
                         "kn": "ಬೆಳೆ ಈಗಾಗಲೇ ಒಣಗಿದ್ದರೆ, ವಿಶೇಷವಾಗಿ ಬಿಸಿ ವಾತಾವರಣದಲ್ಲಿ, ನೀರಾವರಿ ವಿಳಂಬ ನೀರಿನ ಒತ್ತಡ ಹೆಚ್ಚಿಸಬಹುದು. ಎಷ್ಟು ಎಂದು ಮಾದರಿ ಹೇಳಲಾರದು; ನಿರ್ಧರಿಸುವ ಮೊದಲು ಮಣ್ಣಿನ ತೇವಾಂಶ ನೋಡಿ."},
    "inspect": {"en": "A field inspection gives the most reliable new evidence: it can confirm or rule out the possible causes. It costs time but does not change the crop.",
                "kn": "ಜಮೀನು ಪರಿಶೀಲನೆ ಅತ್ಯಂತ ವಿಶ್ವಾಸಾರ್ಹ ಹೊಸ ಸಾಕ್ಷ್ಯ ನೀಡುತ್ತದೆ: ಸಂಭವನೀಯ ಕಾರಣಗಳನ್ನು ದೃಢಪಡಿಸಲು ಅಥವಾ ತಳ್ಳಿಹಾಕಲು ಸಹಾಯ. ಇದಕ್ಕೆ ಸಮಯ ಬೇಕು, ಬೆಳೆಗೆ ಬದಲಾವಣೆ ಇಲ್ಲ."},
}
PRESETS = {"rain": (30.0, False), "water": (0.0, True), "both": (30.0, True)}


@router.post("/scenarios/analyze")
def analyze(body: ScenarioIn, user: dict = Depends(current_user)):
    farm = q_one("SELECT * FROM farms WHERE id=%s AND user_id=%s", (str(body.farm_id), user["id"]))
    if not farm:
        raise HTTPException(404, "Farm not found")
    fid = str(farm["id"])
    label = body.preset or "custom"
    base_out = {"preset": label, "calibrated": False, "disclaimer": "model_based_scenario",
                "missing": [{"en": "No soil-moisture measurement.", "kn": "ಮಣ್ಣಿನ ತೇವಾಂಶ ಅಳತೆ ಇಲ್ಲ."}] if farm.get("soil_moisture_pct") is None else []}
    if label in QUALITATIVE:
        out = {**base_out, "quantitative": False, "qualitative": QUALITATIVE[label], "assumptions": {}, "baseline": None, "scenario": None}
    else:
        rain, full = PRESETS.get(label, (body.rain_add or 0.0, bool(body.water_full)))
        weather.ensure_weather(farm, "live")
        wx = weather.summary(fid, farm["crop_type"])
        adj = {"rain_add": rain, "water_full": full}
        pick = lambda r: {k: r[k] for k in ("establishment_probability", "overall_risk", "overall_level", "water_risk", "heat_risk", "model_confidence")}
        out = {**base_out, "quantitative": True, "assumptions": adj, "baseline": pick(early_risk(farm, wx, {})), "scenario": pick(early_risk(farm, wx, adj)),
               "qualitative": {"en": "This compares the early-stage risk model under different water assumptions. The model is not calibrated on yield data, so it shows direction, not guaranteed results.",
                               "kn": "ಇದು ಬೇರೆ ಬೇರೆ ನೀರಿನ ಊಹೆಗಳ ಅಡಿಯಲ್ಲಿ ಆರಂಭಿಕ ಹಂತದ ಅಪಾಯ ಮಾದರಿಯನ್ನು ಹೋಲಿಸುತ್ತದೆ. ಮಾದರಿ ಇಳುವರಿ ಮಾಹಿತಿಯಿಂದ ಮಾಪನಗೊಂಡಿಲ್ಲ, ಆದ್ದರಿಂದ ಇದು ದಿಕ್ಕನ್ನು ತೋರಿಸುತ್ತದೆ, ಖಾತರಿಯ ಫಲಿತಾಂಶವನ್ನಲ್ಲ."}}
    q_exec("INSERT INTO what_if_scenarios (farm_id, label, assumptions, baseline, scenario) VALUES (%s,%s,%s,%s,%s)",
           (fid, label, jsonb(out["assumptions"]), jsonb(out["baseline"]), jsonb(out["scenario"] or out["qualitative"])))
    Trace(None, fid).event("decision_support", label, "ok", {"quantitative": out["quantitative"], "user_id": str(user["id"])})
    return out


# ---------------------------------------------------------------- feedback and assistant
@router.post("/farmer-feedback", status_code=201)
def feedback(body: FeedbackIn, user: dict = Depends(current_user)):
    if not q_one("SELECT 1 AS x FROM farms WHERE id=%s AND user_id=%s", (str(body.farm_id), user["id"])):
        raise HTTPException(404, "Farm not found")
    if body.investigation_id and not q_one("SELECT 1 AS x FROM investigations WHERE id=%s AND farm_id=%s", (str(body.investigation_id), str(body.farm_id))):
        raise HTTPException(404, "Investigation not found")
    row = q_one("""INSERT INTO farmer_feedback (farm_id, user_id, investigation_id, hypothesis, verdict, note) VALUES (%s,%s,%s,%s,%s,%s) RETURNING id""",
                (str(body.farm_id), user["id"], str(body.investigation_id) if body.investigation_id else None, body.hypothesis, body.verdict, body.note))
    return {"id": row["id"]}


@router.post("/assistant/ask")
def ask(body: AskIn, user: dict = Depends(rate_limit("ask", 20))):
    out = assistant.answer(user, body.question, str(body.farm_id) if body.farm_id else None, body.lang)
    Trace(None, out.get("farm_id")).event("farmer_interaction", out["intent"], "ok", {"lang": body.lang, "llm": bool(settings.llm_api_key), "user_id": str(user["id"])})
    return out


# ---------------------------------------------------------------- one call for the dashboard panels
@router.get("/insights/farms/{farm_id}")
def insights(farm: dict = Depends(own_farm)):
    fid = str(farm["id"])
    inv = q_one("SELECT i.*, o.acquired_at, o.source FROM investigations i JOIN satellite_observations o ON o.id=i.observation_id WHERE i.farm_id=%s ORDER BY o.acquired_at DESC LIMIT 1", (fid,))
    latest_obs_id = (q_one("SELECT observation_id FROM crop_health_results r JOIN satellite_observations o ON o.id=r.observation_id WHERE r.farm_id=%s ORDER BY o.acquired_at DESC LIMIT 1", (fid,)) or {}).get("observation_id")
    recs = q_all("SELECT id, priority, kind, action, needs_confirmation FROM recommendations WHERE investigation_id=%s ORDER BY priority", (inv["id"],)) if inv else []
    last = {r["agent"]: r for r in q_all("""SELECT DISTINCT ON (agent) agent, event, status, detail, created_at FROM agent_events
                                            WHERE farm_id=%s ORDER BY agent, created_at DESC""", (fid,))}
    wx = agents.weather_agent(fid)
    rain = q_all("SELECT obs_date, rain_mm, tmax_c, source FROM weather_daily WHERE farm_id=%s ORDER BY obs_date DESC LIMIT 30", (fid,))
    soil = agents.soil_agent(farm, fetch=False)
    jobq = q_one("SELECT status, error, created_at, attempts FROM monitor_jobs WHERE farm_id=%s ORDER BY created_at DESC LIMIT 1", (fid,))
    return {"investigation": inv, "recommendations": recs, "latest_observation_id": latest_obs_id,
            "agents": [{"agent": a, "last": last.get(a)} for a in AGENTS], "job": jobq,
            "weather": {**wx, "series": list(reversed(rain))}, "soil": soil}
