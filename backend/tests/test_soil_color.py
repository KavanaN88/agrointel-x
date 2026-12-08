"""Soil colour + crop recommendation: uploads, colour extraction, validation, ranking, authorization, storage, grounded AI."""
from __future__ import annotations

import io
import json
import time
from datetime import date

import pytest
from PIL import Image

from app.config import settings
from app.services import crop_reco as cr, soil_color as sc

POLY = {"type": "Polygon", "coordinates": [[[76.60, 12.30], [76.605, 12.30], [76.605, 12.304], [76.60, 12.304], [76.60, 12.30]]]}


def img_bytes(rgb=(120, 80, 50), size=(400, 300), fmt="JPEG"):
    b = io.BytesIO(); Image.new("RGB", size, rgb).save(b, fmt); return b.getvalue()


# ---- colour service ------------------------------------------------------------------------------------------
def test_colour_categories_and_never_claims_munsell():
    red = sc.analyse(sc.decode(img_bytes((150, 70, 45)))[0])
    assert red["detected_color"]["category"] in ("red", "reddish_brown")
    assert red["detected_color"]["munsell"]["status"] == "not_performed"
    assert sc.analyse(sc.decode(img_bytes((25, 22, 20)))[0])["detected_color"]["category"] in ("black_very_dark", "dark_brown")


def test_non_soil_and_dark_photos_are_flagged_unreliable():
    green = sc.analyse(sc.decode(img_bytes((40, 200, 60)))[0])
    assert green["detected_color"]["category"] == "outside_soil_range" and not green["detected_color"]["reliable"]
    dark = sc.analyse(sc.decode(img_bytes((8, 8, 8)))[0])
    assert dark["image_quality"]["level"] in ("poor", "bad") or not dark["detected_color"]["reliable"]


@pytest.mark.parametrize("data", [b"", b"not an image", b"\x89PNG\r\n" + b"0" * 50, img_bytes(size=(40, 40)), b"GIF89a" + b"0" * 100])
def test_decode_rejects_bad_files(data):
    with pytest.raises(sc.ImageRejected):
        sc.decode(data)


def test_decode_rejects_oversize():
    with pytest.raises(sc.ImageRejected):
        sc.decode(b"\xff\xd8" + b"0" * (sc.MAX_BYTES + 5))


def test_reencode_strips_metadata():
    im = Image.new("RGB", (300, 300), (110, 80, 50)); ex = im.getexif(); ex[0x010E] = "secret gps note"
    b = io.BytesIO(); im.save(b, "JPEG", exif=ex.tobytes())
    out, _, _ = sc.reencode(sc.decode(b.getvalue())[0])
    assert b"secret gps note" not in out


# ---- measurements: units, ranges, unknown ---------------------------------------------------------------------
def test_unit_conversion_and_ranges():
    assert cr.canonical("nitrogen", 100, "mg/kg")["value"] == pytest.approx(224)
    assert cr.canonical("organic_carbon", 1.724, "% organic matter")["value"] == pytest.approx(1.0, abs=.01)
    for prop, v, u in (("ph", 15, None), ("ph", -1, None), ("organic_carbon", 120, None), ("ec", -2, None), ("nitrogen", 5, "furlongs")):
        with pytest.raises(ValueError):
            cr.canonical(prop, v, u)


# ---- engine ---------------------------------------------------------------------------------------------------
def S(v, src="lab_tested", unit=None):
    return {"value": v, "text": None, "unit": unit, "source": src}


def T(t, src="lab_tested"):
    return {"value": None, "text": t, "unit": None, "source": src}


CTX = {"season": "kharif", "season_source": "user_selected", "irrigation": "borewell", "irrigation_source": "user_selected", "rainfall_mm": None, "rainfall_source": None, "mean_temp_c": None, "mean_temp_source": None}


def by(out, crop):
    return next(r for r in out["results"] if r["crop"] == crop)


def test_no_data_means_requires_testing_not_a_recommendation():
    out = cr.evaluate({}, CTX, None)
    assert {r["category"] for r in out["results"]} <= {"requires_testing", "not_recommended"}
    assert not [r for r in out["results"] if r["category"] in ("potentially_suitable", "suitable_with_management")]
    assert out["missing"]


def test_good_soil_ranks_and_has_no_probability():
    soil = {"ph": S(6.5), "texture": T("clay_loam"), "drainage": T("moderate"), "organic_carbon": S(.8, unit="%")}
    out = cr.evaluate(soil, CTX, None)
    assert any(r["category"] in ("potentially_suitable", "suitable_with_management") for r in out["results"])
    assert "not a probability" in out["score_note"].lower()
    assert "probab" not in json.dumps([r["relative_score"] for r in out["results"]]).lower()
    assert out["rule_review_status"] == "unreviewed_starter_dataset"


def test_critical_constraint_from_reliable_ph_excludes_but_model_estimate_does_not():
    firm = cr.evaluate({"ph": S(4.0)}, CTX, None)
    assert all(r["category"] == "not_recommended" for r in firm["results"])
    soft = cr.evaluate({"ph": S(4.0, "model_estimated")}, CTX, None)
    assert not any(r["category"] == "not_recommended" and any(f["key"] == "ph" and f["status"] == "excluded" for f in r["factors"]) for r in soft["results"])


def test_season_is_a_critical_constraint_and_colour_cannot_exclude():
    out = cr.evaluate({"ph": S(6.5)}, {**CTX, "season": "kharif"}, None)
    assert by(out, "wheat")["category"] == "not_recommended"
    for cat in sc.CATEGORIES:
        o = cr.evaluate({"ph": S(6.5), "texture": T("loam"), "drainage": T("well")}, CTX, {"category": cat, "reliable": True})
        assert not any(f["key"] == "color" and f["status"] == "excluded" for r in o["results"] for f in r["factors"])


def test_colour_is_a_weak_factor():
    soil = {"ph": S(6.5), "texture": T("loam"), "drainage": T("well")}
    a = cr.evaluate(soil, CTX, {"category": "red", "reliable": True}); b = cr.evaluate(soil, CTX, {"category": "black_very_dark", "reliable": True})
    assert max(abs(by(a, r["crop"])["relative_score"] - r["relative_score"]) for r in b["results"]) <= 5


def test_missing_environment_is_reported_not_zeroed():
    out = cr.evaluate({"ph": S(6.5)}, {**CTX, "irrigation": None, "irrigation_source": None}, None)
    assert out["missing"] and all(0 <= r["relative_score"] <= 100 for r in out["results"])


# ---- API ------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def c():
    from fastapi.testclient import TestClient
    from app.main import app
    settings.scheduler_enabled = False; settings.worker_enabled = False
    try:
        with TestClient(app) as cl:
            cl.get("/api/health").raise_for_status()
            yield cl
    except Exception as e:
        pytest.skip(f"API/PostgreSQL not available: {e}")


def _user(c):
    r = c.post("/api/auth/register", json={"full_name": "S S", "email": f"s{time.time_ns()}@example.com", "mobile": "9876543210", "password": "Farm@1234"}).json()
    t = r.get("tokens", r)
    h = {"Authorization": "Bearer " + t["access_token"]}
    return h, c.get("/api/auth/me", headers=h).json()["id"]


def _farm(uid):
    from app.db import q_one
    return q_one("""INSERT INTO farms (user_id,name,boundary,area_ha,crop_type,planting_date,monitoring_status)
                    VALUES (%s,'F',ST_SetSRID(ST_GeomFromGeoJSON(%s),4326),2,'rice',%s,'active') RETURNING *""", (uid, json.dumps(POLY), date(2026, 6, 1)))


def up(c, h, data=None, name="s.jpg", ctype="image/jpeg", **form):
    return c.post("/api/soil-color/analyze", headers=h, files={"file": (name, data if data is not None else img_bytes(), ctype)}, data={"sample_date": date.today().isoformat(), **form})


def test_requires_auth(c):
    assert c.get("/api/soil-color/samples").status_code in (401, 403)
    assert c.post("/api/crop-recommendations", json={}).status_code in (401, 403)


def test_upload_valid_stores_in_postgres_and_image_is_private(c):
    h, uid = _user(c); f = _farm(uid)
    r = up(c, h, farm_id=str(f["id"]), notes="north plot")
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["has_image"] and s["storage_backend"] == "database" and s["detected_color"]["category"] and s["image_quality"]["level"]
    from app.db import q_one
    row = q_one("SELECT length(image) AS n FROM soil_sample_images WHERE sample_id=%s", (s["id"],))
    assert row["n"] > 100
    assert c.get(f"/api/soil-color/samples/{s['id']}/image", headers=h).headers["content-type"] == "image/jpeg"
    assert c.get(f"/api/soil-color/samples/{s['id']}/image?thumb=1", headers=h).status_code == 200
    assert c.get(f"/api/soil-color/samples/{s['id']}/image").status_code in (401, 403)


@pytest.mark.parametrize("data,name,ctype,code", [(b"hello", "a.jpg", "image/jpeg", 422), (b"x", "a.gif", "image/gif", 415), (img_bytes(size=(30, 30)), "tiny.jpg", "image/jpeg", 422),
                                                  (b"\xff\xd8" + b"0" * (sc.MAX_BYTES + 10), "big.jpg", "image/jpeg", 422)])
def test_upload_rejects_invalid(c, data, name, ctype, code):
    h, _ = _user(c)
    assert up(c, h, data, name, ctype).status_code == code


def test_future_date_and_foreign_farm_rejected(c):
    h, _ = _user(c); h2, uid2 = _user(c); f2 = _farm(uid2)
    assert up(c, h, farm_id=str(f2["id"])).status_code == 404
    assert c.post("/api/soil-color/analyze", headers=h, files={"file": ("s.jpg", img_bytes(), "image/jpeg")}, data={"sample_date": "2999-01-01"}).status_code == 422


def test_full_flow_provenance_unknown_history_and_cascade(c):
    h, uid = _user(c); f = _farm(uid)
    s = up(c, h, farm_id=str(f["id"])).json()
    body = {"sample_id": s["id"], "season": "kharif", "irrigation": "borewell", "measurements": [
        {"property": "ph", "value": 6.4, "source": "lab_tested"}, {"property": "nitrogen", "value": 100, "unit": "mg/kg", "source": "user_entered"},
        {"property": "sand", "value": 30, "source": "lab_tested"}, {"property": "silt", "value": 30, "source": "lab_tested"}, {"property": "clay", "value": 40, "source": "lab_tested"},
        {"property": "ec", "source": "unknown"}, {"property": "drainage", "text": "moderate", "source": "user_entered"}]}
    r = c.post("/api/crop-recommendations", headers=h, json=body)
    assert r.status_code == 201, r.text
    d = r.json(); rec = d["recommendation"]
    ms = {m["property"]: m for m in d["measurements"]}
    assert ms["ph"]["source"] == "lab_tested" and ms["nitrogen"]["value"] == pytest.approx(224) and ms["nitrogen"]["original_unit"] == "mg/kg"
    assert ms["ec"]["source"] == "unknown" and ms["ec"]["value"] is None            # unknown is never stored as zero
    assert ms["texture"]["text"] == "clay" and ms["texture"]["note"] == "Derived from sand / silt / clay"
    assert d["rule_version"]["version"] == rec["rule_version"] and d["rule_version"]["review_status"] == "unreviewed_starter_dataset"
    assert rec["results"][0]["rank"] == 1 and any(m["label"] for m in rec["missing"])
    assert c.get(f"/api/crop-recommendations/{d['id']}", headers=h).json()["id"] == d["id"]
    hist = c.get("/api/crop-recommendations/history", headers=h).json()
    assert [x["id"] for x in hist] == [d["id"]] and hist[0]["color_category"]
    # another user can see / change none of it
    h2, _ = _user(c)
    assert c.get(f"/api/crop-recommendations/{d['id']}", headers=h2).status_code == 404
    assert c.get(f"/api/soil-color/samples/{s['id']}", headers=h2).status_code == 404
    assert c.get(f"/api/soil-color/samples/{s['id']}/image", headers=h2).status_code == 404
    assert c.delete(f"/api/soil-color/samples/{s['id']}", headers=h2).status_code == 404
    assert c.post("/api/crop-recommendations", headers=h2, json={"sample_id": s["id"], "measurements": []}).status_code == 404
    assert c.get("/api/crop-recommendations/history", headers=h2).json() == []
    # delete cascades
    assert c.delete(f"/api/soil-color/samples/{s['id']}", headers=h).status_code == 204
    from app.db import q_one
    assert q_one("SELECT count(*) AS n FROM crop_recommendations WHERE soil_sample_id=%s", (s["id"],))["n"] == 0
    assert q_one("SELECT count(*) AS n FROM soil_measurements WHERE soil_sample_id=%s", (s["id"],))["n"] == 0
    assert q_one("SELECT count(*) AS n FROM soil_sample_images WHERE sample_id=%s", (s["id"],))["n"] == 0


@pytest.mark.parametrize("m", [{"property": "ph", "value": 14.5}, {"property": "ph", "value": -2}, {"property": "organic_carbon", "value": 150}, {"property": "nitrogen", "value": 5, "unit": "stones"},
                               {"property": "texture", "text": "pudding"}, {"property": "ph", "value": 6, "source": "guessed"}])
def test_invalid_measurements_rejected(c, m):
    h, _ = _user(c)
    assert c.post("/api/crop-recommendations", headers=h, json={"measurements": [m]}).status_code == 422


def test_duplicate_and_impossible_texture_rejected(c):
    h, _ = _user(c)
    assert c.post("/api/crop-recommendations", headers=h, json={"measurements": [{"property": "ph", "value": 6}, {"property": "ph", "value": 7}]}).status_code == 422
    fr = [{"property": p, "value": 60} for p in ("sand", "silt", "clay")]
    assert c.post("/api/crop-recommendations", headers=h, json={"measurements": fr}).status_code == 422


def test_photoless_recommendation_with_no_measurements_requires_testing(c):
    h, _ = _user(c)
    d = c.post("/api/crop-recommendations", headers=h, json={"measurements": []}).json()
    assert d["sample"]["has_image"] is False and d["sample"]["detected_color"] is None
    assert not any(r["category"] in ("potentially_suitable", "suitable_with_management") for r in d["recommendation"]["results"])


def test_context_prefill_keeps_real_sources(c):
    from app.db import q_one
    h, uid = _user(c); f = _farm(uid)
    q_one("""INSERT INTO soil_tests (farm_id,user_id,tested_on,source_type,lab_name,ph,clay_pct,sand_pct,silt_pct) VALUES (%s,%s,%s,'laboratory','UAS Lab',6.8,40,30,30) RETURNING id""", (str(f["id"]), uid, date(2026, 5, 1)))
    ctx = c.get(f"/api/soil-color/context?farm_id={f['id']}", headers=h).json()
    ph = next(p for p in ctx["prefill"] if p["property"] == "ph")
    assert ph["source"] == "lab_tested" and "UAS Lab" in ph["origin"]
    assert ctx["rule_review_status"] == "unreviewed_starter_dataset" and ctx["weather"] is None


def test_local_object_storage_mode_keeps_only_key_in_db(c, tmp_path, monkeypatch):
    from app.cloud import storage
    from app.db import q_one
    monkeypatch.setattr(settings, "storage_backend", "local"); monkeypatch.setattr(settings, "local_storage_dir", str(tmp_path)); storage.reset()
    try:
        h, _ = _user(c); s = up(c, h).json()
        row = q_one("SELECT image_key, storage_backend FROM soil_samples WHERE id=%s", (s["id"],))
        assert row["storage_backend"] == "local" and row["image_key"] == f"soil-samples/{s['id']}/image.jpg"
        assert q_one("SELECT image IS NULL AS n FROM soil_sample_images WHERE sample_id=%s", (s["id"],))["n"]
        assert c.get(f"/api/soil-color/samples/{s['id']}/image", headers=h).content[:2] == b"\xff\xd8"
        assert c.delete(f"/api/soil-color/samples/{s['id']}", headers=h).status_code == 204
        assert not storage.get_storage().exists(row["image_key"])
    finally:
        monkeypatch.undo(); storage.reset()


# ---- assistant grounding --------------------------------------------------------------------------------------
def test_assistant_is_grounded_in_saved_result_and_honest_when_none(c):
    h, uid = _user(c); f = _farm(uid)
    r = c.post("/api/chatbot/chat", headers=h, json={"message": "Which crop do you recommend from my soil colour?", "lang": "en"})
    assert r.status_code == 200, r.text
    assert "not saved" in r.json()["answer"].lower() or "have not saved" in r.json()["answer"].lower()
    s = up(c, h, farm_id=str(f["id"])).json()
    d = c.post("/api/crop-recommendations", headers=h, json={"sample_id": s["id"], "season": "kharif", "irrigation": "borewell",
                                                           "measurements": [{"property": "ph", "value": 6.5, "source": "lab_tested"}, {"property": "texture", "text": "loam", "source": "user_entered"}]}).json()
    top = [x for x in d["recommendation"]["results"] if x["category"] in ("potentially_suitable", "suitable_with_management")]
    a = c.post("/api/chatbot/chat", headers=h, json={"message": "Which crops do you recommend from my soil colour?", "lang": "en"}).json()["answer"]
    assert top and top[0]["name"]["en"] in a and "lab tested" in a and "unreviewed" in a.lower()
    col = c.post("/api/chatbot/chat", headers=h, json={"message": "What does my soil colour mean?", "lang": "en"}).json()["answer"]
    assert "Munsell" in col and "RGB" in col
    miss = c.post("/api/chatbot/chat", headers=h, json={"message": "What is missing before planting?", "lang": "en"}).json()["answer"]
    assert "soil test" in miss.lower()
