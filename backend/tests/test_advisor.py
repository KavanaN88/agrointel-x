"""Farm Advisor API with the weather provider mocked (tests never touch the network)."""
import datetime as dt
import io
import time

import cv2
import numpy as np
import pytest

from app.services import forecast as fcs, weather_alerts
from tests.test_platform import PAYLOAD, POLY, _user

FC = {"status": "ok", **fcs.normalize(PAYLOAD)}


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


@pytest.fixture(autouse=True)
def mock_weather(monkeypatch):
    monkeypatch.setattr(fcs, "forecast", lambda lat, lng: FC)


def _farm(client, h, irrigation="drip"):
    r = client.post("/api/farms", headers=h, json={"name": "A", "boundary": POLY, "crop_type": "maize", "irrigation_type": irrigation,
                                                   "planting_date": str(dt.date.today() - dt.timedelta(days=40))})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_detect_rules_and_failed_forecast_is_silent():
    codes = {a["code"] for a in weather_alerts.detect(FC)}
    assert {"heavy_rain", "heat"} <= codes
    assert weather_alerts.detect({"status": "unavailable"}) == []


def test_advisor_is_bilingual_labelled_and_honest_without_satellite(client):
    h = _user(client); fid = _farm(client, h)
    a = client.get(f"/api/farms/{fid}/advisor", headers=h).json()
    assert a["status"] in ("watch", "action") and a["headline"]["kn"]
    keys = {c["key"]: c for c in a["cards"]}
    assert keys["crop"]["status"] == "insufficient" and keys["crop"]["evidence"]["type"] == "none"      # no satellite -> says so
    assert keys["irrigation"]["evidence"]["type"] == "estimated" and a["irrigation"]["assumptions"]["validated"] is False
    assert keys["sensor"]["evidence"]["confidence"] == "insufficient"
    assert all(c["text"]["en"] and c["text"]["kn"] for c in a["cards"])


def test_weather_alerts_are_deduplicated_and_resolve(client, monkeypatch):
    h = _user(client); fid = _farm(client, h)
    client.get(f"/api/farms/{fid}/advisor", headers=h)
    r2 = client.get(f"/api/farms/{fid}/advisor", headers=h).json()
    assert r2["alert_sync"]["created"] == 0                                   # same advisories are not repeated
    n = len(client.get(f"/api/alerts?farm_id={fid}&state=active", headers=h).json())
    assert n >= 2
    monkeypatch.setattr(fcs, "forecast", lambda lat, lng: {"status": "unavailable"})
    assert client.get(f"/api/farms/{fid}/advisor", headers=h).json()["alert_sync"]["skipped"] == "no_forecast"
    assert len(client.get(f"/api/alerts?farm_id={fid}&state=active", headers=h).json()) == n   # no false all-clear
    calm = {"status": "ok", **fcs.normalize({**PAYLOAD, "daily": {**PAYLOAD["daily"], "temperature_2m_max": [30] * 7, "precipitation_sum": [0] * 7,
                                                            "wind_speed_10m_max": [10] * 7}})}
    monkeypatch.setattr(fcs, "forecast", lambda lat, lng: calm)
    assert client.get(f"/api/farms/{fid}/advisor", headers=h).json()["alert_sync"]["resolved"] >= 2
    assert client.get(f"/api/alerts?farm_id={fid}&state=active", headers=h).json() == []
    one = client.get(f"/api/alerts?farm_id={fid}&state=resolved", headers=h).json()[0]["id"]
    assert client.patch(f"/api/alerts/{one}/resolve", headers=h).status_code == 200


def test_sensor_token_ingest_and_it_feeds_irrigation(client):
    h = _user(client); fid = _farm(client, h)
    d = client.post(f"/api/farms/{fid}/sensors", headers=h, json={"name": "Plot 1"}).json()
    tok = d["token"]
    assert "token" not in client.get(f"/api/farms/{fid}/sensors", headers=h).json()[0]       # token is never listed again
    assert client.post("/api/sensors/ingest", json={"soil_moisture_pct": 20}, headers={"X-Device-Token": "nope"}).status_code == 401
    assert client.post("/api/sensors/ingest", json={}, headers={"X-Device-Token": tok}).status_code == 422
    assert client.post("/api/sensors/ingest", json={"soil_moisture_pct": 140}, headers={"X-Device-Token": tok}).status_code == 422
    assert client.post("/api/sensors/ingest", json={"soil_moisture_pct": 18.5, "air_temp_c": 31}, headers={"X-Device-Token": tok}).status_code == 201
    a = client.get(f"/api/farms/{fid}/advisor", headers=h).json()
    assert a["irrigation"]["moisture_source"] == "sensor" and a["irrigation"]["confidence"] == "moderate"
    assert {c["key"]: c for c in a["cards"]}["sensor"]["evidence"]["type"] == "measured"
    other = _user(client)
    assert client.get(f"/api/farms/{fid}/sensors", headers=other).status_code == 404


def test_crop_photo_endpoint_and_validation(client):
    h = _user(client); fid = _farm(client, h)
    png = cv2.imencode(".png", np.full((80, 80, 3), (30, 200, 220), np.uint8))[1].tobytes()
    r = client.post(f"/api/farms/{fid}/crop-photo", headers=h, files={"file": ("leaf.png", io.BytesIO(png), "image/png")})
    assert r.status_code == 201 and r.json()["disease_model_installed"] is False
    assert client.post(f"/api/farms/{fid}/crop-photo", headers=h, files={"file": ("x.png", io.BytesIO(b"junk"), "image/png")}).status_code == 422
    assert len(client.get(f"/api/farms/{fid}/crop-photo", headers=h).json()) == 1
    assert {c["key"]: c for c in client.get(f"/api/farms/{fid}/advisor", headers=h).json()["cards"]}["photo"]["status"] == "watch"


def test_pdf_report(client):
    h = _user(client); fid = _farm(client, h)
    r = client.get(f"/api/farms/{fid}/report.pdf", headers=h)
    assert r.status_code == 200 and r.content[:5] == b"%PDF-" and len(r.content) > 1500
    assert client.get(f"/api/farms/{fid}/report.pdf", headers=_user(client)).status_code == 404


def test_assistant_answers_today_in_both_languages_from_the_advisor(client):
    h = _user(client); fid = _farm(client, h)
    en = client.post("/api/chatbot/chat", headers=h, json={"message": "What about my farm today?", "farm_id": fid, "lang": "en"}).json()
    kn = client.post("/api/chatbot/chat", headers=h, json={"message": "ಇಂದು ಏನು?", "farm_id": fid, "lang": "kn"}).json()
    assert en["intent"] == "advisor" and kn["intent"] == "advisor"
    assert any("ಀ" <= ch <= "೿" for ch in kn["answer"]) and not any("ಀ" <= ch <= "೿" for ch in en["answer"])


def test_never_all_normal_when_weather_missing(client, monkeypatch):
    monkeypatch.setattr(fcs, "forecast", lambda lat, lng: {"status": "unavailable"})
    h = _user(client); fid = _farm(client, h)
    a = client.get(f"/api/farms/{fid}/advisor", headers=h).json()
    assert a["status"] == "insufficient" and "normal" not in a["headline"]["en"].lower()
