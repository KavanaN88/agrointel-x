"""API tests for the AI Intelligence endpoints (need PostgreSQL with the schema applied; skipped otherwise)."""
import datetime as dt
import time

import pytest

from app.routers.intelligence import redact

POLY = {"type": "Polygon", "coordinates": [[[76.60, 12.30], [76.605, 12.30], [76.605, 12.304], [76.60, 12.304], [76.60, 12.30]]]}


def test_redact_hides_credentials_recursively():
    out = redact({"ok": 1, "api_key": "x", "nested": {"Authorization": "Bearer y", "list": [{"client_secret": "z", "v": 2}]}})
    assert out == {"ok": 1, "api_key": "[hidden]", "nested": {"Authorization": "[hidden]", "list": [{"client_secret": "[hidden]", "v": 2}]}}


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
    r = client.post("/api/auth/register", json={"full_name": "T U", "email": f"i{time.time_ns()}@example.com", "mobile": "9876543210", "password": "Farm@1234"})
    assert r.status_code in (200, 201), r.text
    j = r.json()
    tok = j.get("access_token") or j["tokens"]["access_token"]
    return {"Authorization": f"Bearer {tok}"}


def _farm(client, h, name="F"):
    r = client.post("/api/farms", headers=h, json={"name": name, "boundary": POLY, "crop_type": "ragi", "irrigation_type": "rainfed",
                                                   "planting_date": str(dt.date.today() - dt.timedelta(days=55))})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_requires_login(client):
    for p in ("/overview", "/agents", "/farms", "/runs"):
        assert client.get("/api/intelligence" + p).status_code == 401


def test_new_user_sees_empty_honest_state(client):
    h = _user(client)
    o = client.get("/api/intelligence/overview", headers=h).json()
    assert o["farms_total"] == 0 and o["active_anomalies"] == 0 and o["latest_analysis"] is None and o["latest_successful_run"] is None
    cards = client.get("/api/intelligence/agents", headers=h).json()
    assert len(cards) == 10 and all(c["state"] in ("IDLE", "DISABLED") and c["last_run_at"] is None for c in cards)   # nothing runs -> nothing is shown as running
    assert client.get("/api/intelligence/runs", headers=h).json() == {"total": 0, "items": []}


def test_farm_isolation_between_users(client):
    a, b = _user(client), _user(client)
    fid = _farm(client, a, "Mine")
    assert [f["name"] for f in client.get("/api/intelligence/farms", headers=a).json()] == ["Mine"]
    assert client.get("/api/intelligence/farms", headers=b).json() == []
    assert client.get(f"/api/intelligence/farms/{fid}/assessment", headers=b).status_code == 404
    assert client.post(f"/api/intelligence/farms/{fid}/investigate", headers=b, json={"mode": "synthetic"}).status_code == 404


def test_investigate_is_queued_not_blocking_and_live_requires_a_provider(client, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "satellite_provider", "none")
    h = _user(client)
    fid = _farm(client, h)
    assert client.post(f"/api/intelligence/farms/{fid}/investigate", headers=h, json={"mode": "live"}).status_code == 409
    r = client.post(f"/api/intelligence/farms/{fid}/investigate", headers=h, json={"mode": "synthetic", "scenario": "stress"})
    assert r.status_code == 202 and r.json()["status"] == "queued"
    assert client.get("/api/intelligence/overview", headers=h).json()["jobs"]["queued"] == 1
    cards = {c["agent"]: c["state"] for c in client.get("/api/intelligence/agents", headers=h).json()}
    assert cards["monitoring"] == "DISABLED"      # worker disabled in this test, so the page must not claim it is running
    assert client.post(f"/api/intelligence/farms/{fid}/investigate", headers=h, json={"mode": "bogus"}).status_code == 422


def test_full_run_then_history_detail_and_filters(client):
    from app.services import jobs, monitor
    h = _user(client)
    fid = _farm(client, h)
    monitor.backfill_history(fid)
    assert client.post(f"/api/intelligence/farms/{fid}/investigate", headers=h, json={"mode": "synthetic", "scenario": "stress"}).status_code == 202
    jobs.run_pending()                                   # another worker on the same DB may take the job; wait for it either way
    for _ in range(40):
        items = client.get("/api/intelligence/runs", headers=h).json()["items"]
        if items and items[0]["status"] != "running":
            break
        time.sleep(0.5)
    runs = client.get("/api/intelligence/runs", headers=h).json()
    assert runs["total"] == 1 and runs["items"][0]["status"] == "succeeded" and runs["items"][0]["event_count"] >= 6
    assert client.get("/api/intelligence/runs?status=failed", headers=h).json()["total"] == 0
    assert client.get("/api/intelligence/runs?q=zzzz-none", headers=h).json()["total"] == 0
    assert client.get("/api/intelligence/runs?q=F", headers=h).json()["total"] == 1
    rid = runs["items"][0]["id"]
    d = client.get(f"/api/intelligence/runs/{rid}", headers=h).json()
    assert d["tools_invoked"] and d["events"] and d["failures"] == [] and d["inputs"]["job"]["mode"] == "synthetic"
    other = _user(client)
    assert client.get(f"/api/intelligence/runs/{rid}", headers=other).status_code == 404
    a = client.get(f"/api/intelligence/farms/{fid}/assessment", headers=h).json()
    assert a["latest"] and a["investigation"]["hypotheses"] and a["recommendations"] and a["evidence"]["observations_used"] >= 3
    ov = client.get("/api/intelligence/overview", headers=h).json()
    assert ov["latest_successful_run"] and ov["latest_analysis"]["farm_name"] == "F"
    cards = {c["agent"]: c for c in client.get("/api/intelligence/agents", headers=h).json()}
    assert cards["investigation"]["state"] == "COMPLETED" and cards["satellite"]["last_run_at"]
    assert cards["farmer_interaction"]["state"] == "IDLE"
