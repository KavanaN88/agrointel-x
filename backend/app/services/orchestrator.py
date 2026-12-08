"""Controlled workflow: monitoring -> satellite -> stress detection -> weather -> soil -> uncertainty -> investigation
-> recommendations -> alerts. Every agent action is written to agent_events, so each decision can be traced.
Deterministic services do the maths, validation and database writes; there is no free-form LLM in this loop."""
from __future__ import annotations

import logging
import time
from contextlib import contextmanager
from typing import Optional

from ..db import jsonb, q_all, q_one, transaction
from . import agents, cdse, farm_brain, monitor, satellite

log = logging.getLogger("agriagent.orchestrator")


class Trace:
    def __init__(self, run_id: Optional[str], farm_id: Optional[str]):
        self.run_id, self.farm_id = run_id, farm_id

    def event(self, agent: str, event: str, status: str = "ok", detail: Optional[dict] = None, ms: Optional[int] = None) -> None:
        with transaction() as c:
            c.execute("INSERT INTO agent_events (run_id, farm_id, agent, event, status, detail, duration_ms) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                      (self.run_id, self.farm_id, agent, event, status, jsonb(detail or {}), ms))

    @contextmanager
    def step(self, agent: str, event: str):
        t0, box = time.monotonic(), {"status": "ok", "detail": {}}
        try:
            yield box
        except Exception as e:
            self.event(agent, event, "error", {"error": str(e)[:300]}, int((time.monotonic() - t0) * 1000))
            raise
        self.event(agent, event, box["status"], box["detail"], int((time.monotonic() - t0) * 1000))


def run_workflow(farm_id: str, mode: str, scenario: Optional[str], trigger: str) -> dict:
    farm = q_one(monitor.FARM_SQL, (farm_id,))
    if not farm:
        raise LookupError("farm not found")
    run_id = str(q_one("INSERT INTO agent_runs (farm_id, agent, trigger, status) VALUES (%s,'orchestrator',%s,'running') RETURNING id", (farm_id, trigger))["id"])
    tr = Trace(run_id, farm_id)
    try:
        out = _workflow(farm, mode, scenario, tr)
        _decide(farm, trigger, run_id, tr)
        with transaction() as c:
            c.execute("UPDATE agent_runs SET status='succeeded', decision=%s, observation_id=%s, finished_at=now() WHERE id=%s",
                      (out["decision"], out.get("observation_id"), run_id))
        return {**out, "run_id": run_id}
    except Exception as e:
        with transaction() as c:
            c.execute("UPDATE agent_runs SET status='failed', error=%s, finished_at=now() WHERE id=%s", (str(e)[:500], run_id))
        e.run_id = run_id  # type: ignore[attr-defined]
        raise


def _decide(farm: dict, trigger: str, run_id: str, tr: "Trace") -> None:
    """Final step of EVERY run (also scheduled ones): the decision-support agent re-evaluates the farm from the newest evidence, and weather
    advisories are synced into in-app alerts (de-duplicated). A failure here is recorded but never fails the monitoring run itself."""
    try:
        farm_brain.refresh(farm, trigger, run_id)
    except Exception as e:
        log.exception("decision step failed")
        tr.event("decision_support", "decide", "error", {"error": str(e)[:300]})


def _workflow(farm: dict, mode: str, scenario: Optional[str], tr: Trace) -> dict:
    fid = str(farm["id"])
    with tr.step("monitoring", "run_monitor") as s:
        res = monitor.run_monitor(fid, trigger="orchestrator", mode=mode, scenario=scenario)
        s["detail"] = {"decision": res["decision"], "mode": mode, "tools": [x["tool"] for x in res["steps"]]}
        if res["decision"] == "ground_information_requested":
            s["status"] = "warning"
    obs_id = res["observation_id"]
    out = {"decision": res["decision"], "observation_id": obs_id, "alert_id": res["alert_id"], "investigation_id": None}

    if res["decision"] == "no_new_scene":
        tr.event("satellite", "search", "skipped", {"reason": "all available scenes were already processed"})
        return out
    if not obs_id:
        tr.event("satellite", "search", "warning", {"reason": "no usable optical image found"})
        return out
    obs = q_one("SELECT * FROM satellite_observations WHERE id=%s", (obs_id,))
    tr.event("satellite", "ndvi", "ok" if obs["usable"] else "warning",
             {"source": obs["source"], "ndvi_mean": obs["ndvi_mean"], "quality": obs["quality_score"], "cloud_farm": obs["cloud_cover_farm"],
              "usable": obs["usable"], "reason": obs["unusable_reason"], "indices": ["NDVI", "NDRE", "NDMI", "EVI"]})
    result = q_one("SELECT * FROM crop_health_results WHERE observation_id=%s", (obs_id,))
    if not result:
        return out
    tr.event("stress_detection", "evaluate", "ok", {"state": result["anomaly_state"], "severity": result["severity"],
                                                    "meaningful": result["meaningful"], "change_pct": result["change_pct"]})
    if res.get("alert_kind"):
        tr.event("alert", res["alert_kind"], "ok", {"alert_id": str(res["alert_id"]) if res["alert_id"] else None})
    else:
        tr.event("alert", "decision", "skipped", {"reason": "no meaningful new change, duplicate alert prevented"})

    with tr.step("weather", "summarise") as s:
        wx = agents.weather_agent(fid)
        s["detail"] = {k: wx.get(k) for k in ("status", "kind", "sources", "coverage", "retrieved_at", "forecast_available")}
        s["status"] = "ok" if wx["status"] == "ok" else "warning"
    with tr.step("soil_context", "assess") as s:
        soil = agents.soil_agent(farm)
        s["detail"] = {"sufficiency": soil["sufficiency"], "missing": [m["field"] for m in soil["missing"]], "soilgrids": soil["soilgrids_status"]}
        s["status"] = "ok" if soil["sufficiency"] == "sufficient" else "warning"

    res_d = {**result, "explanation": result["explanation"], "factors": result["factors"], "evidence_confidence": result["evidence_confidence"],
             "stress_probability": result["stress_probability"], "severity": result["severity"] or 0}
    history_n = q_one("SELECT count(*) AS n FROM satellite_observations WHERE farm_id=%s AND usable AND acquired_at < %s", (fid, obs["acquired_at"]))["n"]
    ground = q_one("SELECT answers FROM ground_reports WHERE farm_id=%s AND created_at > now() - interval '7 days' ORDER BY created_at DESC LIMIT 1", (fid,))
    with tr.step("uncertainty", "assess") as s:
        unc = agents.uncertainty_agent(res_d, obs, history_n, wx, soil, ground)
        s["detail"] = {"status": unc["status"], "stress_likelihood": round(unc["stress_likelihood"], 3),
                       "evidence_confidence": round(unc["evidence_confidence"], 3), "limits": len(unc["limiting_factors"])}
        s["status"] = "ok" if unc["status"] == "ASSESSED" else "warning"

    if not agents.needs_investigation(res_d):
        tr.event("investigation", "skipped", "skipped", {"reason": "no anomaly to investigate"})
        return out
    with tr.step("investigation", "hypotheses") as s:
        hyps = [] if unc["status"] == "INSUFFICIENT_EVIDENCE" else agents.investigation_agent(farm, obs, res_d, wx, soil, ground, unc)
        recs = agents.recommendations_for(farm, hyps, unc, res_d, soil, ground)
        ctx = {"weather": {k: wx.get(k) for k in ("status", "sources", "coverage", "rain14", "tmax7", "heat_days14", "synthetic")},
               "soil": {"sufficiency": soil["sufficiency"], "origin": soil["origin"], "missing": [m["field"] for m in soil["missing"]]},
               "source": obs["source"], "note": unc["note"], "caution": {
                   "en": "These are possible explanations to check, not confirmed causes.",
                   "kn": "ಇವು ಪರಿಶೀಲಿಸಬೇಕಾದ ಸಂಭವನೀಯ ವಿವರಣೆಗಳು, ದೃಢಪಟ್ಟ ಕಾರಣಗಳಲ್ಲ."}}
        with transaction() as c:                              # idempotent: one investigation per observation
            inv = c.execute("""INSERT INTO investigations (farm_id, observation_id, run_id, assessment_status, anomaly_state, severity,
                                  stress_likelihood, evidence_confidence, limiting_factors, hypotheses, context)
                               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                               ON CONFLICT (observation_id) DO UPDATE SET run_id=EXCLUDED.run_id, assessment_status=EXCLUDED.assessment_status,
                                  anomaly_state=EXCLUDED.anomaly_state, severity=EXCLUDED.severity, stress_likelihood=EXCLUDED.stress_likelihood,
                                  evidence_confidence=EXCLUDED.evidence_confidence, limiting_factors=EXCLUDED.limiting_factors,
                                  hypotheses=EXCLUDED.hypotheses, context=EXCLUDED.context, created_at=now() RETURNING id""",
                            (fid, obs_id, tr.run_id, unc["status"], result["anomaly_state"], res_d["severity"], unc["stress_likelihood"],
                             unc["evidence_confidence"], jsonb(unc["limiting_factors"]), jsonb(hyps), jsonb(ctx))).fetchone()
            c.execute("DELETE FROM recommendations WHERE investigation_id=%s", (inv["id"],))
            for r in recs:
                c.execute("INSERT INTO recommendations (farm_id, investigation_id, priority, kind, action, rationale) VALUES (%s,%s,%s,%s,%s,%s)",
                          (fid, inv["id"], r["priority"], r["kind"], jsonb(r["action"]), jsonb(r.get("rationale"))))
        out["investigation_id"] = str(inv["id"])
        s["detail"] = {"status": unc["status"], "hypotheses": [h["key"] for h in hyps], "recommendations": len(recs)}
        s["status"] = "ok" if unc["status"] == "ASSESSED" else "warning"
    return out


def non_retryable(e: Exception) -> bool:
    return isinstance(e, (cdse.CredentialsMissing, LookupError))
