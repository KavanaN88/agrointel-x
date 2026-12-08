"""Weather page API: alerts returned per farm, honest coverage flags, and the dry-week number matches its label."""
import datetime as dt

from app.services import forecast as fcs
from tests.test_advisor import FC, client, mock_weather  # noqa: F401  (shared fixtures)
from tests.test_platform import POLY, _user


def _farm(client, h):
    r = client.post("/api/farms", headers=h, json={"name": "W", "boundary": POLY, "crop_type": "maize", "irrigation_type": "drip",
                                                   "planting_date": str(dt.date.today() - dt.timedelta(days=30))})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_dry_week_value_is_total_rain_not_deficit():
    daily = [{"date": f"2026-12-0{i}", "tmax_c": 30, "tmin_c": 18, "rain_mm": 0.2, "rain_prob": 5, "wind_kmh": 10, "et0_mm": 4.0, "code": 1} for i in range(1, 8)]
    ins = {i["code"]: i for i in fcs.insights(daily)}
    assert ins["dry_week"]["value"] == 1.4 and ins["dry_week"]["et0_mm"] == 28.0       # 7 x 0.2 mm rain, 7 x 4 mm ET0


def test_forecast_returns_active_alerts_and_honest_coverage(client):
    h = _user(client); fid = _farm(client, h)
    d = client.get(f"/api/farms/{fid}/weather/forecast", headers=h).json()
    assert d["coverage"] == {"official_warnings": False, "nowcast": False, "forecast_step": "hourly"}
    codes = {a["details"]["code"] for a in d["alerts"]}
    assert {"heavy_rain", "heat"} <= codes
    assert all(a["details"]["source"] == "open-meteo forecast" for a in d["alerts"])
    again = client.get(f"/api/farms/{fid}/weather/forecast", headers=h).json()          # no duplicates on refresh
    assert len(again["alerts"]) == len(d["alerts"])


def test_alerts_are_per_farm_owner(client):
    a, b = _user(client), _user(client); fid = _farm(client, a)
    client.get(f"/api/farms/{fid}/weather/forecast", headers=a)
    assert client.get(f"/api/farms/{fid}/weather/forecast", headers=b).status_code in (403, 404)
