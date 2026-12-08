"""AI Farm Intelligence: pure decision rules (no database) and the API (needs PostgreSQL; skips otherwise)."""
import datetime as dt

import pytest

from app.services import farm_brain as fb
from tests.test_advisor import client, FC  # noqa: F401
from tests.test_platform import POLY, _user

NOW = dt.datetime(2026, 12, 5, 6, 0, tzinfo=dt.timezone.utc)


def farm(**kw):
    base = dict(id="f1", name="F", crop_type="rice", planting_date=dt.date(2026, 11, 5), expected_harvest_date=None, irrigation_type="borewell",
                area_ha=0.614, soil_moisture_pct=None, soil_ph=None, user_id="u")
    return {**base, **kw}


def days(n=7, rain=0.0, et0=4.0, tmax=30, wind=10):
    return [{"date": (NOW.date() + dt.timedelta(days=i)).isoformat(), "rain_mm": rain, "rain_prob": 10 if not rain else 80, "et0_mm": et0, "tmax_c": tmax, "tmin_c": 20,
             "wind_kmh": wind, "code": 1} for i in range(n)]


def hours(rain=0.0, prob=10):
    return [{"time": f"2026-12-05T{h:02d}:00", "temp_c": 25, "rain_prob": prob, "rain_mm": rain, "humidity": 60, "wind_kmh": 8, "code": 1} for h in range(24)]


def fc_ok(daily=None, hourly=None):
    return {"status": "ok", "source": "open-meteo", "fetched_at": "2026-12-05T05:30:00Z", "current": {}, "hourly": hourly or hours(), "daily": daily or days(), "insights": [], "water_balance": None}


def obs(state="NONE", sev=0, age=2, source="sentinel-2", usable=True):
    return {"acquired_at": NOW - dt.timedelta(days=age), "source": source, "usable": usable, "quality_score": 0.95, "anomaly_state": state, "severity": sev,
            "pct_stress": 20 if state != "NONE" else 0, "area_stress_ha": 0.12, "ndvi_mean": 0.8}


def ctx(**kw):
    base = dict(farm=farm(), now=NOW, latest=obs(), loc=None, history=[], fc=fc_ok(), moisture=(None, None), soil={"has_any": True}, yields=[], states={})
    return {**base, **kw}


def test_irrigation_numbers_are_consistent_and_never_an_immediate_order():
    v = fb.irrigation_view(farm(), fc_ok(), (None, None), NOW.date())
    assert v["status"] == "ok" and v["consistent"] and v["needed"] == "check_first"          # unknown soil moisture -> check first, not "irrigate now"
    assert abs(v["litres"] - v["gross_mm"] * round(v["area_ha"], 3) * 10000) / v["litres"] < 0.012
    assert abs(v["gross_mm"] - v["deficit_mm"] / v["efficiency"]) < 0.06
    assert "soil_moisture" in v["missing"] and "not for one irrigation" in v["volume_text"]["en"]


def test_measured_dry_soil_allows_irrigate_soon_and_wet_soil_does_not():
    assert fb.irrigation_view(farm(), fc_ok(), (15.0, "sensor"), NOW.date())["needed"] == "soon"
    assert fb.irrigation_view(farm(), fc_ok(), (70.0, "sensor"), NOW.date())["needed"] == "no"


def test_rainfed_gets_no_litres():
    v = fb.irrigation_view(farm(irrigation_type="rainfed"), fc_ok(), (None, None), NOW.date())
    assert v["needed"] == "rainfed" and v["litres"] is None


def test_missing_evidence_is_never_healthy():
    d = fb.decide(ctx(latest=None, fc={"status": "unavailable", "detail": "x"}))
    assert d["situation"]["overall"]["status"] == "insufficient" and d["situation"]["weather"]["status"] == "insufficient"
    assert d["situation"]["crop"]["status"] == "insufficient"
    assert any(a["code"] == "crop_no_view" for a in d["actions"]) and not any(a["category"] == "weather" for a in d["actions"])     # no invented weather risk


def test_healthy_only_when_crop_and_forecast_exist():
    d = fb.decide(ctx(soil={"has_any": True}, moisture=(60.0, "entered")))
    assert d["situation"]["crop"]["status"] == "healthy" and d["situation"]["overall"]["status"] in ("healthy", "attention")


def test_rain_forecast_holds_irrigation_and_conflict_is_recorded():
    f = fc_ok(hourly=hours(rain=1.0, prob=80))
    d = fb.decide(ctx(fc=f, moisture=(15.0, "sensor")))
    codes = [a["code"] for a in d["actions"]]
    assert "irrigation_wait" in codes and "irrigation_soon" not in codes and "irrigation_check" not in codes      # one irrigation message, not two competing ones
    assert d["conflicts"] and d["conflicts"][0]["resolved_to"] == "wait" and d["irrigation"]["needed"] == "wait"


def test_every_action_has_the_required_fields_in_both_languages():
    d = fb.decide(ctx(latest=obs("NEW", 2), fc=fc_ok(daily=days(rain=60, tmax=39, wind=45)), soil={"has_any": False}))
    assert len(d["actions"]) >= 4
    for a in d["actions"]:
        for k in ("title", "what", "why", "do", "when", "ignore", "benefit"):
            assert a[k]["en"] and a[k]["kn"], (a["code"], k)
        assert a["evidence"] and all(e["type"] in fb.EVIDENCE_TYPES for e in a["evidence"])
        assert a["priority"] in ("urgent", "high", "medium", "low") and a["confidence"] in ("high", "moderate", "low", "insufficient") and a["method"] or a["code"] in ("hail",)
    assert [a["score"] for a in d["actions"]] == sorted([a["score"] for a in d["actions"]], reverse=True)


def test_satellite_stress_is_possible_not_disease_and_synthetic_is_low_confidence():
    d = fb.decide(ctx(latest=obs("WORSENING", 2, source="synthetic")))
    a = next(x for x in d["actions"] if x["code"] == "crop_stress")
    assert a["confidence"] == "low" and a["evidence"][0]["synthetic"] is True and "not a disease diagnosis" in a["why"]["en"]
    assert d["situation"]["crop"]["status"] == "attention"


def test_stale_or_unusable_satellite_is_not_used_as_evidence():
    assert fb.decide(ctx(latest=obs("NEW", 3, age=30)))["situation"]["crop"]["status"] == "insufficient"
    assert fb.decide(ctx(latest=obs("NEW", 3, usable=False)))["situation"]["crop"]["status"] == "insufficient"


def test_farmer_responses_hide_actions_but_completed_is_not_verified():
    base = fb.decide(ctx(latest=obs("NEW", 2)))
    key = next(a["key"] for a in base["actions"] if a["code"] == "crop_stress")
    done = fb.decide(ctx(latest=obs("NEW", 2), states={key: {"status": "completed", "snoozed_until": None, "updated_at": NOW}}))
    assert key not in [a["key"] for a in done["actions"]] and key in [a["key"] for a in done["completed"]]
    assert done["situation"]["crop"]["status"] == "attention"                       # marking done does not change what the satellite saw
    sn = fb.decide(ctx(latest=obs("NEW", 2), states={key: {"status": "snoozed", "snoozed_until": NOW + dt.timedelta(hours=5), "updated_at": NOW}}))
    assert key in [a["key"] for a in sn["snoozed"]]
    back = fb.decide(ctx(latest=obs("NEW", 2), states={key: {"status": "snoozed", "snoozed_until": NOW - dt.timedelta(hours=1), "updated_at": NOW}}))
    assert key in [a["key"] for a in back["actions"]]                               # an expired snooze comes back
    dis = fb.decide(ctx(latest=obs("NEW", 2), states={key: {"status": "dismissed", "snoozed_until": None, "updated_at": NOW}}))
    assert key not in [a["key"] for a in dis["actions"]] and dis["dismissed"][0]["key"] == key


def test_new_observation_makes_a_new_action_key():
    a = fb.decide(ctx(latest=obs("NEW", 2, age=2)))["actions"]
    b = fb.decide(ctx(latest=obs("NEW", 2, age=1)))["actions"]
    assert next(x["key"] for x in a if x["code"] == "crop_stress") != next(x["key"] for x in b if x["code"] == "crop_stress")


def test_timeline_items_have_sources_and_14_day_range_is_planned_only():
    c = ctx(farm=farm(expected_harvest_date=NOW.date() + dt.timedelta(days=12)), fc=fc_ok(daily=days(rain=30)))
    d = fb.decide(c); tl = fb.timeline(c, d)
    assert set(tl["ranges"]) == {"hours", "24h", "3d", "7d", "14d"}
    for items in tl["ranges"].values():
        for i in items:
            assert i["source"] in ("forecast", "planned", "farm_record")
    assert all(i["source"] != "forecast" for i in tl["ranges"]["14d"]) and tl["notes"]["14d"]["en"]


def test_no_nowcast_is_claimed():
    w = fb.weather_view(fc_ok())
    assert w["nowcast"]["status"] == "not_available" and w["resolution"]["daily_days"] == 7


def test_hail_is_a_model_code_not_a_warning():
    dd = days(); dd[1]["code"] = 96
    a = next(x for x in fb.decide(ctx(fc=fc_ok(daily=dd)))["actions"] if x["code"] == "hail")
    assert "not an official warning" in a["why"]["en"] and a["confidence"] == "low"


def test_score_orders_by_severity_time_and_evidence():
    assert fb.score(3, "high", 12, "high") > fb.score(3, "high", 200, "high") > fb.score(1, "high", 200, "low")
    assert fb.bucket(2.0) == "urgent" and fb.bucket(0.1) == "low"


# ------------------------------------------------------------------------------------------ API
def _farm_api(client, h, name="A"):
    r = client.post("/api/farms", headers=h, json={"name": name, "boundary": POLY, "crop_type": "rice", "irrigation_type": "borewell",
                                                   "planting_date": str(dt.date.today() - dt.timedelta(days=30))})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_dashboard_requires_login_and_owner(client):
    h1, h2 = _user(client), _user(client)
    fid = _farm_api(client, h1)
    assert client.get(f"/api/farm-intel/farms/{fid}").status_code == 401
    assert client.get(f"/api/farm-intel/farms/{fid}", headers=h2).status_code == 404
    assert client.post(f"/api/farm-intel/farms/{fid}/actions", headers=h2, json={"key": "soil_test:x", "status": "completed"}).status_code == 404


def test_dashboard_content_and_agent_trace(client):
    h = _user(client); fid = _farm_api(client, h)
    d = client.get(f"/api/farm-intel/farms/{fid}", headers=h).json()
    for k in ("situation", "actions", "timeline", "irrigation", "weather", "crop_health", "soil", "yield", "activity", "risks"):
        assert k in d
    assert d["situation"]["overall"]["status"] == "insufficient"            # no satellite yet -> never "healthy"
    assert d["yield"]["model"]["status"] == "not_configured" and d["irrigation"]["consistent"]
    ev = client.get("/api/intelligence/agents", headers=h).json()
    assert next(a for a in ev if a["agent"] == "decision_support")["state"] == "COMPLETED"       # a real execution record, not a placeholder


def test_action_lifecycle_and_validation(client):
    h = _user(client); fid = _farm_api(client, h)
    d = client.get(f"/api/farm-intel/farms/{fid}", headers=h).json()
    key = d["actions"][0]["key"]
    for bad in ("../x", "A B", "x"):
        assert client.post(f"/api/farm-intel/farms/{fid}/actions", headers=h, json={"key": bad, "status": "completed"}).status_code == 422
    assert client.post(f"/api/farm-intel/farms/{fid}/actions", headers=h, json={"key": "nothing:here", "status": "completed"}).status_code == 404
    r = client.post(f"/api/farm-intel/farms/{fid}/actions", headers=h, json={"key": key, "status": "completed"}).json()
    assert r["verified"] is False
    d2 = client.get(f"/api/farm-intel/farms/{fid}", headers=h).json()
    assert key not in [a["key"] for a in d2["actions"]] and key in [a["key"] for a in d2["completed"]] and d2["tracking"]["completed"] == 1
    assert any(i["kind"] == "action" for i in d2["activity"])
    client.post(f"/api/farm-intel/farms/{fid}/actions", headers=h, json={"key": key, "status": "pending"})
    assert key in [a["key"] for a in client.get(f"/api/farm-intel/farms/{fid}", headers=h).json()["actions"]]
    client.post(f"/api/farm-intel/farms/{fid}/actions", headers=h, json={"key": key, "status": "snoozed"})
    d3 = client.get(f"/api/farm-intel/farms/{fid}", headers=h).json()
    assert key in [a["key"] for a in d3["snoozed"]]


def test_technical_monitoring_access_is_enforced_on_the_server(client, monkeypatch):
    from app.config import settings
    h = _user(client)
    assert client.get("/api/farm-intel/access", headers=h).json()["technical_monitoring"] is True
    monkeypatch.setattr(settings, "tech_monitor_roles", "admin")
    assert client.get("/api/farm-intel/access", headers=h).json()["technical_monitoring"] is False
    assert client.get("/api/intelligence/overview", headers=h).status_code == 403
    assert client.get("/api/intelligence/runs", headers=h).status_code == 403


def test_assistant_uses_the_same_irrigation_decision(client):
    h = _user(client); fid = _farm_api(client, h)
    a = client.post("/api/assistant/ask", headers=h, json={"question": "Should I water my rice crop today?", "farm_id": fid}).json()["answer"].lower()
    assert "soil" in a and "satellite images cannot measure soil moisture" in a
    k = client.post("/api/assistant/ask", headers=h, json={"question": "Is rain expected tomorrow?", "farm_id": fid, "lang": "kn"}).json()
    assert k["intent"] == "tomorrow" and "ನಾಳೆ" in k["answer"]
