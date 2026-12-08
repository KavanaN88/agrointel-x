"""Weather forecast parsing, soil tests, yield records and CSV reports."""
import datetime as dt
import time

import pytest

from app.routers.platform import _safe, baseline
from app.services import forecast

PAYLOAD = {
    "timezone": "Asia/Kolkata",
    "current": {"time": "2026-10-16T10:00", "temperature_2m": 29.4, "apparent_temperature": 32.1, "relative_humidity_2m": 62, "precipitation": 0.0, "weather_code": 2, "wind_speed_10m": 12.5},
    "hourly": {"time": [f"2026-10-16T{h:02d}:00" for h in range(24)] + [f"2026-10-17T{h:02d}:00" for h in range(24)],
               "temperature_2m": [25 + (i % 10) for i in range(48)], "precipitation_probability": [10] * 48, "precipitation": [0.0] * 48,
               "relative_humidity_2m": [60] * 48, "wind_speed_10m": [11] * 48, "weather_code": [1] * 48},
    "daily": {"time": [f"2026-10-{16 + i}" for i in range(7)], "weather_code": [1] * 7, "temperature_2m_max": [31, 33, 39, 32, 31, 30, 30],
              "temperature_2m_min": [21] * 7, "precipitation_sum": [0, 0, 0, 55, 2, 0, 0], "precipitation_probability_max": [5, 5, 5, 90, 30, 5, 5],
              "wind_speed_10m_max": [15, 18, 20, 45, 20, 15, 12], "et0_fao_evapotranspiration": [4.5, 4.7, 5.5, 3.0, 4.0, 4.4, 4.5]},
}


def test_normalize_starts_at_current_hour_and_limits_hours():
    n = forecast.normalize(PAYLOAD)
    assert n["hourly"][0]["time"] == "2026-10-16T10:00" and len(n["hourly"]) == 24
    assert n["current"]["temp_c"] == 29.4 and len(n["daily"]) == 7
    assert n["water_balance"]["rain_mm"] == 57.0 and n["water_balance"]["et0_mm"] == 30.6


def test_insights_are_rule_based_on_the_numbers():
    codes = {i["code"]: i for i in forecast.normalize(PAYLOAD)["insights"]}
    assert codes["heat"]["value"] == 39 and codes["heavy_rain"]["value"] == 55 and codes["wind"]["value"] == 45
    assert forecast.insights([]) == []


def test_baseline_never_claims_more_than_the_history_supports():
    assert baseline([])["status"] == "no_history"
    assert baseline([3.1])["status"] == "insufficient_history"
    b = baseline([3.0, 4.0, 5.0])
    assert b["status"] == "ok" and b["mean_t_ha"] == 4.0 and (b["min_t_ha"], b["max_t_ha"]) == (3.0, 5.0)


def test_csv_formula_injection_is_neutralised():
    assert _safe("=HYPERLINK(1)") == "'=HYPERLINK(1)" and _safe("+1") == "'+1" and _safe("ok") == "ok" and _safe(5) == 5


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient
    from app.config import settings
    from app.main import app
    settings.scheduler_enabled = False
    settings.worker_enabled = False
    try:
        with TestClient(app) as c:
            c.get("/api/health").raise_for_status()
            yield c
    except Exception as e:
        pytest.skip(f"API/PostgreSQL not available: {e}")


def _user(client):
    j = client.post("/api/auth/register", json={"full_name": "P U", "email": f"p{time.time_ns()}@example.com", "mobile": "9876543210", "password": "Farm@1234"}).json()
    return {"Authorization": f"Bearer {j.get('access_token') or j['tokens']['access_token']}"}


POLY = {"type": "Polygon", "coordinates": [[[76.60, 12.30], [76.605, 12.30], [76.605, 12.304], [76.60, 12.304], [76.60, 12.30]]]}


def _farm(client, h):
    r = client.post("/api/farms", headers=h, json={"name": "P", "boundary": POLY, "crop_type": "ragi", "irrigation_type": "rainfed", "planting_date": str(dt.date.today() - dt.timedelta(days=50))})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_soil_tests_validate_and_keep_provenance(client):
    h = _user(client); fid = _farm(client, h)
    base = {"tested_on": str(dt.date.today()), "source_type": "laboratory", "lab_name": "KSDA lab", "ph": 6.4, "nitrogen_kg_ha": 210}
    assert client.post(f"/api/farms/{fid}/soil-tests", headers=h, json=base).status_code == 201
    for bad in ({**base, "ph": 12}, {**base, "tested_on": str(dt.date.today() + dt.timedelta(days=3))}, {**base, "source_type": "satellite"},
                {"tested_on": str(dt.date.today()), "source_type": "sensor"}, {**base, "sand_pct": 70, "silt_pct": 40}):
        assert client.post(f"/api/farms/{fid}/soil-tests", headers=h, json=bad).status_code == 422, bad
    s = client.get(f"/api/farms/{fid}/soil", headers=h).json()
    assert s["tests"][0]["source_type"] == "laboratory" and s["sensor_measurements"]["status"] == "none_connected"
    assert "NOT soil moisture" in s["satellite"]["note"]
    other = _user(client)
    assert client.get(f"/api/farms/{fid}/soil-tests", headers=other).status_code == 404


def test_yield_records_crud_baseline_and_isolation(client):
    h = _user(client); fid = _farm(client, h)
    rec = {"farm_id": fid, "crop_type": "ragi", "season": "Kharif 2025", "harvest_date": "2025-11-20", "area_ha": 2.0, "production_kg": 6000}
    assert client.post("/api/yield-records", headers=h, json=rec).status_code == 201
    assert client.post("/api/yield-records", headers=h, json={**rec, "harvest_date": str(dt.date.today() + dt.timedelta(days=9))}).status_code == 422
    assert client.post("/api/yield-records", headers=h, json={**rec, "production_kg": 9e6}).status_code == 422       # 4500 t/ha
    rows = client.get("/api/yield-records", headers=h).json()
    assert len(rows) == 1 and rows[0]["yield_t_ha"] == 3.0
    b = client.get("/api/analytics/yield-baseline", headers=h).json()
    assert b["by_crop"]["ragi"]["status"] == "insufficient_history" and b["model"]["status"] == "not_configured"
    client.post("/api/yield-records", headers=h, json={**rec, "season": "Kharif 2024", "harvest_date": "2024-11-20", "production_kg": 8000})
    assert client.get("/api/analytics/yield-baseline", headers=h).json()["by_crop"]["ragi"]["status"] == "ok"
    other = _user(client)
    assert client.get("/api/yield-records", headers=other).json() == []
    assert client.post("/api/yield-records", headers=other, json=rec).status_code == 404
    assert client.delete(f"/api/yield-records/{rows[0]['id']}", headers=other).status_code == 404


def test_reports_csv(client):
    h = _user(client); fid = _farm(client, h)
    client.post("/api/yield-records", headers=h, json={"farm_id": fid, "crop_type": "ragi", "season": "=cmd", "harvest_date": "2025-11-20", "area_ha": 1, "production_kg": 2000})
    r = client.get("/api/reports/yield.csv", headers=h)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv") and "'=cmd" in r.text
    assert client.get("/api/reports/farms.csv", headers=h).text.count("\n") >= 2
    assert client.get("/api/reports/nope.csv", headers=h).status_code == 404
    assert client.get("/api/reports/farms.csv").status_code == 401


def test_forecast_endpoint_never_fakes_data(client):
    h = _user(client); fid = _farm(client, h)
    j = client.get(f"/api/farms/{fid}/weather/forecast", headers=h).json()
    assert j["status"] in ("ok", "unavailable", "not_configured")
    if j["status"] != "ok":
        assert "daily" not in j and j["detail"]


def test_assistant_new_intents_are_honest(client):
    from app.services.assistant import _intent
    assert _intent("Should I irrigate my field?") == "irrigation" and _intent("How can I improve water efficiency?") == "irrigation"
    assert _intent("Estimate my crop yield") == "yield" and _intent("What is the weather risk?") == "weather"
    assert _intent("Analyze my crop health") == "status"
    h = _user(client); fid = _farm(client, h)
    y = client.post("/api/assistant/ask", headers=h, json={"question": "Estimate my crop yield", "farm_id": fid}).json()
    assert "no trained yield-prediction model" in y["answer"].lower() and "not recorded any past harvests" in y["answer"].lower()
    i = client.post("/api/assistant/ask", headers=h, json={"question": "Should I irrigate my field?", "farm_id": fid}).json()
    assert "satellite images cannot measure soil moisture" in i["answer"].lower()
    assert client.get("/api/assistant/status", headers=h).json()["mode"] == "rule_based"
    assert client.get("/api/assistant/status").status_code == 401
