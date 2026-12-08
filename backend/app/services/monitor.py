"""Monitoring pipeline: weather -> planning agent -> analysis -> anomaly model -> alert policy."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from ..db import q_all, q_one, transaction, jsonb
from . import alerts_service, anomaly, planner, processing, synthetic, weather
from .. import domain

log = logging.getLogger("agriagent.monitor")
FARM_SQL = "SELECT *, ST_AsGeoJSON(boundary) AS boundary_geojson FROM farms WHERE id=%s"


def _state(farm_id: str) -> dict:
    with transaction() as c:
        c.execute("INSERT INTO anomaly_states (farm_id) VALUES (%s) ON CONFLICT DO NOTHING", (farm_id,))
        return c.execute("SELECT * FROM anomaly_states WHERE farm_id=%s", (farm_id,)).fetchone()


def evaluate_observation(farm: dict, obs_id: str, notify: bool = True) -> Optional[dict]:
    fid = str(farm["id"])
    obs = q_one("SELECT * FROM satellite_observations WHERE id=%s", (obs_id,))
    if not obs or not obs["usable"]:
        return None
    newer = q_one("""SELECT 1 AS x FROM crop_health_results r JOIN satellite_observations o ON o.id=r.observation_id
                     WHERE r.farm_id=%s AND o.acquired_at > %s LIMIT 1""", (fid, obs["acquired_at"]))
    prev = q_one("""SELECT id, ndvi_mean, acquired_at, stress_mask, meta FROM satellite_observations
                    WHERE farm_id=%s AND usable AND id<>%s AND acquired_at < %s ORDER BY acquired_at DESC LIMIT 1""",
                 (fid, obs_id, obs["acquired_at"]))
    if newer:                                               # historical scene: stored, but state is only moved forward
        return None
    state = _state(fid)
    wx = weather.summary(fid, farm["crop_type"], obs["acquired_at"].date())
    ground = q_one("SELECT answers FROM ground_reports WHERE farm_id=%s AND created_at > now() - interval '7 days' ORDER BY created_at DESC LIMIT 1", (fid,))
    overlap = 0.0
    if prev:
        overlap = processing.mask_overlap(obs["stress_mask"], prev["stress_mask"], obs["meta"].get("grid"), (prev["meta"] or {}).get("grid"))
    prev_days = (obs["acquired_at"] - prev["acquired_at"]).days if prev else None
    res = anomaly.evaluate(farm, obs, prev["ndvi_mean"] if prev else None, prev_days, state, wx, overlap, ground)

    since_ep = state["since"] if res["anomaly_state"] != "NEW" else datetime.now(timezone.utc)
    flags = {k: bool(q_one("SELECT 1 AS x FROM alerts WHERE farm_id=%s AND alert_type=%s AND created_at >= %s", (fid, t, since_ep)))
             for k, t in (("improving_sent", "improving"), ("resolved_sent", "resolved"), ("ground_asked", "ground_info"))}
    kind = anomaly.alert_decision(res, state, flags)

    with transaction() as c:
        c.execute("""INSERT INTO crop_health_results (observation_id, farm_id, previous_ndvi, current_ndvi, change_pct,
                       deviation_from_expected, health_status, meaningful, anomaly_state, severity, stress_probability,
                       evidence_confidence, factors, explanation)
                     VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                     ON CONFLICT (observation_id) DO UPDATE SET previous_ndvi=EXCLUDED.previous_ndvi,
                       current_ndvi=EXCLUDED.current_ndvi, change_pct=EXCLUDED.change_pct,
                       deviation_from_expected=EXCLUDED.deviation_from_expected, health_status=EXCLUDED.health_status,
                       meaningful=EXCLUDED.meaningful, anomaly_state=EXCLUDED.anomaly_state, severity=EXCLUDED.severity,
                       stress_probability=EXCLUDED.stress_probability, evidence_confidence=EXCLUDED.evidence_confidence,
                       factors=EXCLUDED.factors, explanation=EXCLUDED.explanation""",
                  (obs_id, fid, res["previous_ndvi"], res["current_ndvi"], res["change_pct"], res["deviation_from_expected"],
                   res["health_status"], res["meaningful"], res["anomaly_state"], res["severity"], res["stress_probability"],
                   res["evidence_confidence"], jsonb(res["factors"]), jsonb(res["explanation"])))

    alert_id = None
    if kind and notify:
        alert_id = alerts_service.create_and_deliver(kind, farm, obs, res)
    with transaction() as c:
        new_ep = res["anomaly_state"] == "NEW"
        sent = state["alert_sent"] and not new_ep
        last_sev, last_at = (None if new_ep else state["last_alert_severity"]), (None if new_ep else state["last_alert_at"])
        if kind in ("anomaly", "escalation"):
            sent, last_sev, last_at = True, res["severity"], datetime.now(timezone.utc)
        if res["anomaly_state"] in ("RESOLVED", "NONE") and kind == "resolved":
            sent = False
        c.execute("""UPDATE anomaly_states SET state=%s, severity=%s, last_score=%s, streak=%s, calm_count=%s, alert_sent=%s,
                       last_alert_severity=%s, last_alert_at=%s, since=CASE WHEN %s THEN now() ELSE since END, updated_at=now()
                     WHERE farm_id=%s""",
                  (res["anomaly_state"], res["severity"], res["score"], res["streak"], res["calm_count"], sent,
                   last_sev, last_at, new_ep, fid))
    if res["anomaly_state"] != state["state"] or kind:
        with transaction() as c:
            c.execute("""INSERT INTO anomaly_events (farm_id, observation_id, from_state, to_state, severity, stress_probability,
                           evidence_confidence, alert_kind, alert_id, detail)
                         VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                      (fid, obs_id, state["state"], res["anomaly_state"], res["severity"], res["stress_probability"],
                       res["evidence_confidence"], kind, alert_id,
                       jsonb({"ndvi": res["current_ndvi"], "change_pct": res["change_pct"], "streak": res["streak"],
                              "meaningful": res["meaningful"], "top_factor": res["top_factor"]})))
    return {**res, "alert_kind": kind, "alert_id": alert_id}


def run_monitor(farm_id: str, trigger: str = "manual", mode: str = "live", scenario: Optional[str] = None) -> dict:
    farm = q_one(FARM_SQL, (farm_id,))
    if not farm:
        raise LookupError("farm not found")
    steps = planner.Steps()
    src = weather.ensure_weather(farm, mode, scenario)
    steps.add("get_weather", {"mode": mode}, {"source": src})
    obs, decision = planner.acquire(farm, mode, scenario, steps)
    result, alert_id = None, None
    if obs and obs["usable"]:
        result = evaluate_observation(farm, obs["id"])
        alert_id = result["alert_id"] if result else None
        steps.add("evaluate_uncertainty", {}, {"confidence": result and round(result["evidence_confidence"], 2)})
    elif decision == "ground_information_requested":
        if not q_one("SELECT 1 AS x FROM alerts WHERE farm_id=%s AND alert_type='ground_info' AND created_at > now() - interval '3 days'", (farm_id,)):
            alert_id = alerts_service.create_and_deliver("ask_farmer", farm, None, None)
    with transaction() as c:
        c.execute("""INSERT INTO agent_runs (farm_id, agent, trigger, steps, decision, observation_id)
                     VALUES (%s,'observation_planning',%s,%s,%s,%s)""",
                  (farm_id, trigger, jsonb(steps), decision, obs["id"] if obs else None))
        c.execute("UPDATE farms SET last_monitored_at=now() WHERE id=%s", (farm_id,))
    return {"decision": decision, "mode": mode, "observation_id": obs["id"] if obs else None, "alert_id": alert_id,
            "result": None if not result else {k: result[k] for k in (
                "health_status", "anomaly_state", "severity", "stress_probability", "evidence_confidence",
                "confidence_level", "meaningful", "alert_kind", "factors")},
            "steps": steps}


def backfill_history(farm_id: str, count: int = 5, spacing_days: int = 5) -> int:
    """Demo helper: stores `count` earlier synthetic healthy observations so the first monitor run has a history.
    No alerts are sent for these."""
    farm = q_one(FARM_SQL, (farm_id,))
    geometry, bbox = planner.geometry_of(farm_id)
    weather.generate_synthetic(farm_id, farm["crop_type"], "healthy")
    made = 0
    for i in range(count, 0, -1):
        acquired = datetime.now(timezone.utc) - timedelta(days=i * spacing_days + 3)
        if acquired.date() <= farm["planting_date"]:
            continue
        sid = f"SYN-HIST-{acquired:%Y%m%d}"
        if q_one("SELECT 1 AS x FROM satellite_observations WHERE farm_id=%s AND scene_id=%s", (farm_id, sid)):
            continue
        tif = synthetic.make_geotiff(farm, geometry, bbox, acquired.date(), "healthy", seed=i * 31)
        a = processing.analyse(tif, farm, acquired.date(), 5)
        obs = planner.store(farm, "synthetic", sid, acquired, 5, a, tif)
        if a.get("usable"):
            evaluate_observation(farm, obs["id"], notify=False)
            made += 1
    return made


def run_due_farms() -> int:
    """Kept for compatibility: the scheduler now queues jobs instead of running inline."""
    from . import scheduler
    return scheduler.tick()
