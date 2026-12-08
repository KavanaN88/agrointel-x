"""Soil scanner (photo), farmer questions, observation history and comparison. Needs PostgreSQL; skips otherwise."""
import datetime as dt
import io

import numpy as np
import pytest
from PIL import Image

from tests.test_advisor import client  # noqa: F401
from tests.test_platform import POLY, _user

RNG = np.random.default_rng(7)


def _png(arr) -> bytes:
    b = io.BytesIO(); Image.fromarray(arr.astype(np.uint8)).save(b, "PNG"); return b.getvalue()


def soil(rgb=(150, 90, 60), cracks=0, stones=0, size=(480, 640)):
    a = np.zeros((*size, 3)); a[:] = rgb
    a += RNG.normal(0, 8, (*size, 1))
    import cv2
    a = cv2.GaussianBlur(np.clip(a, 0, 255).astype(np.uint8), (3, 3), 0)
    for _ in range(stones):
        cv2.circle(a, (int(RNG.integers(40, 600)), int(RNG.integers(40, 440))), int(RNG.integers(8, 13)), (200, 190, 175), -1)
    return a


def _farm(client, h):
    r = client.post("/api/farms", headers=h, json={"name": "S", "boundary": POLY, "crop_type": "ragi", "irrigation_type": "rainfed", "planting_date": str(dt.date.today() - dt.timedelta(days=30))})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _scan(client, h, fid, img, **form):
    return client.post("/api/soil/scan", headers=h, files={"file": ("s.png", img, "image/png")}, data={"farm_id": fid, **form})


def test_clear_red_soil_is_saved_with_observed_possible_and_limits(client):
    h = _user(client); fid = _farm(client, h)
    r = _scan(client, h, fid, _png(soil((150, 80, 55))), sampling_spot="north")
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["saved"] and j["observation_id"]
    rep = j["report"]
    assert rep["suitable"] and rep["observed"] and rep["possible"]
    assert {x["key"] for x in rep["not_determined"]} >= {"ph", "npk", "salinity", "moisture"}
    assert "prototype" in rep["disclosure"]["en"].lower() or "validated" in rep["disclosure"]["en"].lower()
    assert j["surface"]["status"] == "prototype_unvalidated" and "compaction" in j["surface"]["not_screened"]
    assert j["soil_type_model"]["available"] is False
    assert not any(k in str(j).lower() for k in ('"ph":', "nitrogen_kg"))             # no invented values
    assert rep["summary"]["kn"] and rep["summary"]["en"]


def test_stones_are_reported_as_observed_and_possible_separately(client):
    h = _user(client); fid = _farm(client, h)
    j = _scan(client, h, fid, _png(soil((150, 80, 55), stones=8))).json()
    codes = [x["code"] for x in j["report"]["observed"]]
    assert "coarse_fragments" in codes and "coarse_fragments_meaning" in [x["code"] for x in j["report"]["possible"]]


def test_blurry_or_unrelated_photos_are_not_saved(client):
    h = _user(client); fid = _farm(client, h)
    sky = np.zeros((480, 640, 3)); sky[:] = (90, 150, 230); sky[300:] = (40, 150, 50)
    for img in (_png(sky), _png(np.full((480, 640, 3), 8))):
        j = _scan(client, h, fid, img).json()
        assert j["saved"] is False and j["report"]["retake"] is True and j["report"]["observed"] == []
    assert client.get(f"/api/soil/observations?farm_id={fid}", headers=h).json() == []


@pytest.mark.parametrize("payload", [b"", b"not an image"])
def test_bad_files_rejected(client, payload):
    h = _user(client); fid = _farm(client, h)
    r = client.post("/api/soil/scan", headers=h, files={"file": ("s.png", payload, "image/png")}, data={"farm_id": fid})
    assert r.status_code == 422


def test_future_date_and_unknown_farm(client):
    h = _user(client); fid = _farm(client, h)
    assert _scan(client, h, fid, _png(soil()), sample_date=str(dt.date.today() + dt.timedelta(days=2))).status_code == 422
    assert _scan(client, h, "00000000-0000-0000-0000-000000000000", _png(soil())).status_code == 404


def test_other_farmer_cannot_scan_list_or_compare(client):
    h1 = _user(client); h2 = _user(client); f1 = _farm(client, h1)
    j = _scan(client, h1, f1, _png(soil())).json()
    assert _scan(client, h2, f1, _png(soil())).status_code == 404
    assert client.get(f"/api/soil/observations?farm_id={f1}", headers=h2).status_code == 404
    assert client.get(f"/api/soil/overview?farm_id={f1}", headers=h2).status_code == 404
    assert client.get(f"/api/soil/observations/compare?a={j['observation_id']}&b={j['observation_id']}", headers=h2).status_code == 404
    assert client.delete(f"/api/soil/observations/{j['observation_id']}", headers=h2).status_code == 404


def test_field_questions(client):
    h = _user(client); fid = _farm(client, h)
    assert client.post("/api/soil/field-assessment", headers=h, json={"farm_id": fid, "answers": {}}).status_code == 422
    assert client.post("/api/soil/field-assessment", headers=h, json={"farm_id": fid, "answers": {"water_stays": "maybe"}}).status_code == 422
    r = client.post("/api/soil/field-assessment", headers=h, json={"farm_id": fid, "answers": {"water_stays": "yes", "salt_patches": "unsure", "texture_feel": "sticky"}})
    assert r.status_code == 201
    rep = r.json()["report"]
    assert any(x["code"] == "water_stays" for x in rep["possible"]) and "salt_patches" in rep["unanswered"]
    assert "not measurements" in rep["note"]["en"]
    ov = client.get(f"/api/soil/overview?farm_id={fid}", headers=h).json()
    assert ov["status"]["salinity"]["state"] == "not_measured"                          # 'unsure' is not 'yes'
    client.post("/api/soil/field-assessment", headers=h, json={"farm_id": fid, "answers": {"salt_patches": "yes"}})
    assert client.get(f"/api/soil/overview?farm_id={fid}", headers=h).json()["status"]["salinity"]["source"] == "farmer_reported"


def test_overview_never_fills_missing_values(client):
    h = _user(client); fid = _farm(client, h)
    ov = client.get(f"/api/soil/overview?farm_id={fid}", headers=h).json()
    for k in ("soil_colour", "surface", "visual_condition", "moisture", "ph", "nutrients", "salinity"):
        assert ov["status"][k]["state"] == "not_measured", k
        assert "value" not in ov["status"][k] and "values" not in ov["status"][k]
    assert {a["code"] for a in ov["next_actions"]} >= {"scan", "test"}
    client.post(f"/api/farms/{fid}/soil-tests", headers=h, json={"tested_on": str(dt.date.today()), "source_type": "laboratory", "ph": 6.4})
    st = client.get(f"/api/soil/overview?farm_id={fid}", headers=h).json()["status"]
    assert st["ph"]["state"] == "measured" and st["ph"]["value"] == 6.4 and st["ph"]["source"] == "laboratory"
    assert st["nutrients"]["state"] == "not_measured"


def test_compare_is_cautious(client):
    h = _user(client); fid = _farm(client, h)
    a = _scan(client, h, fid, _png(soil((150, 80, 55))), sample_date=str(dt.date.today() - dt.timedelta(days=60))).json()["observation_id"]
    b = _scan(client, h, fid, _png(soil((150, 80, 55), stones=9))).json()["observation_id"]
    c = client.get(f"/api/soil/observations/compare?a={a}&b={b}", headers=h).json()
    assert c["earlier"]["id"] == a and c["later"]["id"] == b
    assert c["comparable"] is False and any(x["code"] == "spot" for x in c["caveats"])   # no sampling spot given
    assert any(x["feature"] == "coarse_fragments" for x in c["changes"])
    assert c["suggest_field_check"] is False and "worse" in c["note"]["en"]
    assert client.get(f"/api/soil/observations/compare?a={a}&b={a}", headers=h).status_code in (200, 422)
    q = client.post("/api/soil/field-assessment", headers=h, json={"farm_id": fid, "answers": {"water_stays": "no"}}).json()["observation_id"]
    assert client.get(f"/api/soil/observations/compare?a={a}&b={q}", headers=h).status_code == 422


def test_comparable_when_same_spot_and_conditions(client):
    h = _user(client); fid = _farm(client, h)
    a = _scan(client, h, fid, _png(soil((150, 80, 55))), sampling_spot="North", sample_date=str(dt.date.today() - dt.timedelta(days=60))).json()
    b = _scan(client, h, fid, _png(soil((150, 80, 55), stones=9)), sampling_spot="north").json()
    if not (a["saved"] and b["saved"]):
        pytest.skip("synthetic photo not judged good quality")
    c = client.get(f"/api/soil/observations/compare?a={a['observation_id']}&b={b['observation_id']}", headers=h).json()
    assert not any(x["code"] == "spot" for x in c["caveats"])


def test_delete_and_history(client):
    h = _user(client); fid = _farm(client, h)
    oid = _scan(client, h, fid, _png(soil())).json()["observation_id"]
    lst = client.get(f"/api/soil/observations?farm_id={fid}", headers=h).json()
    assert len(lst) == 1 and lst[0]["thumbnail"].startswith("data:image/jpeg") and lst[0]["model_version"] is None
    assert client.delete(f"/api/soil/observations/{oid}", headers=h).status_code == 204
    assert client.get(f"/api/soil/observations?farm_id={fid}", headers=h).json() == []
