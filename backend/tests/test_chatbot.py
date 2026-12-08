"""Chatbot persistence, ownership and validation."""
import time
import pytest
POLY = {"type": "Polygon", "coordinates": [[[76.60, 12.30], [76.605, 12.30], [76.605, 12.304], [76.60, 12.304], [76.60, 12.30]]]}


@pytest.fixture(scope="module")
def c():
    from fastapi.testclient import TestClient
    from app.config import settings
    from app.main import app
    settings.scheduler_enabled = False
    settings.worker_enabled = False
    try:
        with TestClient(app) as cl:
            cl.get("/api/health").raise_for_status()
            yield cl
    except Exception as e:
        pytest.skip(f"API/PostgreSQL not available: {e}")


def user(c):
    r = c.post("/api/auth/register", json={"full_name": "C C", "email": f"c{time.time_ns()}@example.com", "mobile": "9876543210", "password": "Farm@1234"}).json()
    t = r.get("tokens", r)
    return {"Authorization": "Bearer " + t["access_token"]}


def test_requires_auth(c):
    assert c.post("/api/chatbot/chat", json={"message": "hello there"}).status_code == 401
    assert c.get("/api/chatbot/conversations").status_code == 401


def test_chat_persists_and_is_isolated(c):
    a, b = user(c), user(c)
    r = c.post("/api/chatbot/chat", headers=a, json={"message": "How is my crop health?"})
    assert r.status_code == 200 and r.json()["answer"] and r.json()["meta"]["mode"] in ("rule_based", "llm_rephrased")
    cid = r.json()["conversation_id"]
    conv = c.get(f"/api/chatbot/conversations/{cid}", headers=a).json()
    assert [m["role"] for m in conv["messages"]] == ["user", "assistant"]
    assert c.get(f"/api/chatbot/conversations/{cid}", headers=b).status_code == 404
    assert c.delete(f"/api/chatbot/conversations/{cid}", headers=b).status_code == 404
    assert c.post("/api/chatbot/chat", headers=b, json={"message": "hello again", "conversation_id": cid}).status_code == 404
    assert c.patch(f"/api/chatbot/conversations/{cid}", headers=a, json={"title": "Mine"}).json()["title"] == "Mine"
    mid = conv["messages"][1]["id"]
    assert c.post("/api/chatbot/feedback", headers=a, json={"message_id": mid, "value": 1}).status_code == 204
    assert c.post("/api/chatbot/feedback", headers=b, json={"message_id": mid, "value": 1}).status_code == 404
    assert c.delete(f"/api/chatbot/conversations/{cid}", headers=a).status_code == 204
    assert c.get(f"/api/chatbot/conversations/{cid}", headers=a).status_code == 404


def test_validation_and_foreign_farm(c):
    a, b = user(c), user(c)
    assert c.post("/api/chatbot/chat", headers=a, json={"message": "x"}).status_code == 422
    assert c.post("/api/chatbot/chat", headers=a, json={"message": "y" * 501}).status_code == 422
    f = c.post("/api/farms", headers=b, json={"name": "B", "boundary": POLY, "crop_type": "ragi", "irrigation_type": "rainfed", "planting_date": "2026-08-01"}).json()
    assert c.post("/api/chatbot/chat", headers=a, json={"message": "hello there", "farm_id": f["id"]}).status_code == 404


def test_status_is_honest(c):
    s = c.get("/api/chatbot/status", headers=user(c)).json()
    assert s["provider"] == "rule_based" and "not produced by a language model" in s["note"]
