"""Agent-layer tests. Pure tests need no database; the integration tests skip when PostgreSQL is not reachable."""
import datetime as dt
import os

import pytest

from app.services import agents, assistant

NOW = dt.datetime.now(dt.timezone.utc)
FARM = {"id": "x", "crop_type": "ragi", "irrigation_type": "rainfed", "soil_moisture_pct": None}
WX = {"status": "ok", "rain14": 5, "rain30": 12, "tmax7": 35, "heat_days14": 4, "longest_dry": 15, "synthetic": False}
SOIL_NONE = {"sufficiency": "insufficient", "values": {}, "missing": [{"field": "soil_ph", "label": agents.SOIL_LABEL["soil_ph"]}]}
RES = {"evidence_confidence": .8, "stress_probability": .6, "explanation": {"confidence_parts": {"quality": .9}},
       "factors": {"water": 50, "heat": 20, "nutrient": 10, "pest": 10, "other": 10}, "severity": 2, "meaningful": True, "anomaly_state": "NEW"}
OBS = {"quality_score": .9, "cloud_cover_farm": .02, "acquired_at": NOW, "ndvi_std": .05, "ndvi_mean": .4, "pct_stress": 30}


def test_soilgrids_parsing_scales_units():
    p = {"properties": {"layers": [{"name": "phh2o", "depths": [{"values": {"mean": 62}}]}, {"name": "sand", "depths": [{"values": {"mean": 450}}]},
                                   {"name": "soc", "depths": [{"values": {"mean": 150}}]}, {"name": "unknown", "depths": []}]}}
    assert agents.parse_soilgrids(p) == {"soil_ph": 6.2, "sand_pct": 45.0, "organic_carbon_pct": 1.5}
    assert agents.parse_soilgrids({}) == {}


def test_likelihood_and_confidence_are_separate():
    u = agents.uncertainty_agent(RES, OBS, 5, WX, SOIL_NONE, None)
    assert u["stress_likelihood"] == .6 and u["evidence_confidence"] == .8 and u["status"] == "ASSESSED"
    assert u["limiting_factors"]                                  # missing soil + no field report are listed


def test_insufficient_evidence_when_confidence_low():
    u = agents.uncertainty_agent({**RES, "evidence_confidence": .3}, OBS, 5, WX, SOIL_NONE, None)
    assert u["status"] == "INSUFFICIENT_EVIDENCE"
    recs = agents.recommendations_for(FARM, [], u, RES, SOIL_NONE, None)
    assert recs[0]["kind"] == "provide_info" and all(r["kind"] != "irrigation_review" for r in recs)


def test_low_image_quality_is_insufficient():
    assert agents.uncertainty_agent(RES, {**OBS, "quality_score": .4}, 5, WX, SOIL_NONE, None)["status"] == "INSUFFICIENT_EVIDENCE"


def test_hypotheses_have_evidence_for_against_and_missing():
    u = agents.uncertainty_agent(RES, OBS, 5, WX, SOIL_NONE, None)
    h = agents.investigation_agent(FARM, OBS, RES, WX, SOIL_NONE, None, u)
    assert h[0]["key"] == "water" and h[0]["supporting"] and h[0]["missing"] and h[0]["verify"]["kn"]
    wet = agents.investigation_agent({**FARM, "irrigation_type": "borewell"}, OBS, RES, {**WX, "rain14": 60}, SOIL_NONE, {"answers": {"watered": True}}, u)
    assert wet[0]["contradicting"]                                 # rain, irrigation and watering argue against water shortage
    assert all(x["uncertainty"] in ("moderate", "high") for x in h)  # never "low": causes are never confirmed from imagery


def test_every_hypothesis_text_is_bilingual():
    u = agents.uncertainty_agent(RES, OBS, 5, WX, SOIL_NONE, {"answers": {"leaf": "yellow", "pests": True, "wilting": True}})
    for h in agents.investigation_agent(FARM, OBS, RES, WX, SOIL_NONE, {"answers": {"leaf": "yellow", "pests": True, "wilting": True}}, u):
        for item in h["supporting"] + h["contradicting"] + h["missing"]:
            assert item["en"] and item["kn"]


def test_healthy_result_is_not_investigated():
    assert not agents.needs_investigation({"meaningful": False, "severity": 0, "anomaly_state": "NONE"})
    assert agents.needs_investigation(RES)


def test_assistant_intents_english_and_kannada():
    assert assistant._intent("why is it dry") == "why" and assistant._intent("ಮಳೆ ಎಷ್ಟು") == "weather" and assistant._intent("hello") == "status"


# ------------------------------------------------------------------ integration (needs PostgreSQL with the schema applied)
def _db():
    from app import db
    try:
        db.init_pool()
    except Exception:
        pytest.skip("PostgreSQL not reachable")
    return db


@pytest.fixture
def farm_id():
    db = _db()
    u = db.q_one("INSERT INTO users (full_name,email,mobile,password_hash,preferred_language,role) VALUES ('T',%s,'9876543210','x','en','farmer') RETURNING id",
                 (f"t{os.getpid()}{NOW.timestamp()}@example.com",))
    f = db.q_one("""INSERT INTO farms (user_id,name,boundary,area_ha,crop_type,planting_date,monitoring_status) VALUES
        (%s,'T',ST_GeomFromText('POLYGON((76.60 12.30,76.605 12.30,76.605 12.304,76.60 12.304,76.60 12.30))',4326),2,'ragi',%s,'active') RETURNING id""",
                 (u["id"], dt.date.today() - dt.timedelta(days=60)))
    yield str(f["id"]), str(u["id"])
    db.q_exec("DELETE FROM users WHERE id=%s", (u["id"],))


def test_queue_is_idempotent_and_runs_once(farm_id):
    from app.services import jobs, monitor
    fid, uid = farm_id
    a = jobs.enqueue(fid, uid, "synthetic", "healthy", "manual")
    b = jobs.enqueue(fid, uid, "synthetic", "healthy", "manual")
    assert b["deduplicated"] and a["id"] == b["id"]               # repeated clicks do not pile up work
    monitor.backfill_history(fid)
    jobs.run_pending()                      # a worker running on the same database may claim it first; wait for either
    import time
    from app.db import q_one
    for _ in range(40):
        if q_one("SELECT status FROM monitor_jobs WHERE id=%s", (a["id"],))["status"] not in ("queued", "running"):
            break
        time.sleep(0.5)
    j = q_one("SELECT * FROM monitor_jobs WHERE id=%s", (a["id"],))
    assert j["status"] == "succeeded" and j["run_id"]
    assert jobs.run_pending() == 0                                 # nothing left to claim


def test_failed_job_retries_with_backoff_then_dies(farm_id, monkeypatch):
    from app.db import q_one
    from app.services import jobs, orchestrator
    fid, uid = farm_id
    monkeypatch.setattr(orchestrator, "run_workflow", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("temporary")))
    j = jobs.enqueue(fid, uid, "synthetic", "healthy", "manual")
    jobs.process(jobs.claim())
    row = q_one("SELECT status, attempts, run_after > now() AS delayed FROM monitor_jobs WHERE id=%s", (j["id"],))
    assert row["status"] == "queued" and row["delayed"] and row["attempts"] == 1
    from app.db import q_exec
    for _ in range(2):                                             # skip the wait, exhaust attempts
        q_exec("UPDATE monitor_jobs SET run_after=now() WHERE id=%s", (j["id"],))
        jobs.process(jobs.claim())
    assert q_one("SELECT status FROM monitor_jobs WHERE id=%s", (j["id"],))["status"] == "dead"


def test_missing_credentials_is_not_retried(farm_id, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "satellite_provider", "none")
    from app.db import q_one
    from app.services import jobs
    fid, uid = farm_id
    j = jobs.enqueue(fid, uid, "live", None, "scheduler", idempotency_key=f"t:{fid}")
    jobs.process(jobs.claim())
    row = q_one("SELECT status, error FROM monitor_jobs WHERE id=%s", (j["id"],))
    assert row["status"] == "failed" and "CDSE" in row["error"]
    assert jobs.enqueue(fid, uid, "live", None, "scheduler", idempotency_key=f"t:{fid}")["deduplicated"]


def test_investigation_is_idempotent_per_observation(farm_id):
    from app.db import q_all
    from app.services import jobs, monitor, orchestrator
    fid, uid = farm_id
    monitor.backfill_history(fid)
    orchestrator.run_workflow(fid, "synthetic", "stress", "manual")
    assert len(q_all("SELECT 1 FROM investigations WHERE farm_id=%s", (fid,))) == 1
    assert len(q_all("SELECT 1 FROM alerts WHERE farm_id=%s", (fid,))) >= 1
    r = orchestrator.run_workflow(fid, "synthetic", "stress", "manual")  # a fresh synthetic scene, still a single episode alert
    assert len(q_all("SELECT 1 FROM alerts WHERE farm_id=%s AND alert_type='anomaly'", (fid,))) == 1
    assert q_all("SELECT 1 FROM agent_events WHERE run_id=%s", (r["run_id"],))
