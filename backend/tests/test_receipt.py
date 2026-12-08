"""'Satellite image received': composite pictures and the receipt message, rendered only from stored bands."""
from __future__ import annotations

import io
import json
import time
from datetime import date

import pytest
from PIL import Image

from app.config import settings
from app.services import composites, earthsearch as es

from tests.test_earthsearch import BBOX, GEOM, assets  # noqa: F401  (fixture re-used)

POLY = {"type": "Polygon", "coordinates": [[[76.60, 12.30], [76.605, 12.30], [76.605, 12.304], [76.60, 12.304], [76.60, 12.30]]]}


def test_composites_render_real_pixels_and_transparent_outside(assets):
    tif = es.process_scene(GEOM, BBOX, assets)
    for kind in composites.KINDS:
        im = Image.open(io.BytesIO(composites.render(tif, kind))).convert("RGBA")
        assert im.width >= 100 and im.getextrema()[3][1] == 255            # farm pixels are opaque
    cloud = Image.open(io.BytesIO(composites.render(tif, "cloud"))).convert("RGBA")
    assert cloud.getpixel((cloud.width // 2, cloud.height // 2))[:3] == (60, 170, 60)    # SCL 4 = vegetation
    with pytest.raises(ValueError):
        composites.render(tif, "natural_colour")                           # there is no green band, so no true-colour view


def test_receipt_text_is_honest_for_real_and_synthetic():
    from datetime import datetime, timezone
    base = {"id": "a", "scene_id": "S2B_X", "acquired_at": datetime(2026, 10, 30, 5, 12, tzinfo=timezone.utc), "created_at": datetime(2026, 10, 30, 9, 0, tzinfo=timezone.utc),
            "cloud_cover_scene": 12.0, "cloud_cover_farm": 0.03, "observable_frac": 0.97, "usable": True, "unusable_reason": None}
    real = composites.receipt({**base, "source": "sentinel-2", "meta": {"platform": "sentinel-2b", "provider": "earth_search", "grid": [14, 15]}}, 4096)
    assert "sentinel-2b" in real["message"] and "received and analysed" in real["message"] and not real["synthetic"] and real["pixel_size_m"] == 10
    syn = composites.receipt({**base, "source": "synthetic", "meta": {}}, 100)
    assert "SYNTHETIC DEMO" in syn["message"] and "not a real satellite image" in syn["message"] and syn["synthetic"] and syn["product"] is None
    bad = composites.receipt({**base, "source": "sentinel-2", "usable": False, "unusable_reason": "cloud", "meta": {}}, 1)
    assert "not used (cloud)" in bad["message"]
    assert "green band" in real["not_available"]


@pytest.fixture()
def api(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    monkeypatch.setattr(settings, "scheduler_enabled", False); monkeypatch.setattr(settings, "worker_enabled", False)
    try:
        with TestClient(app) as cl:
            cl.get("/api/health").raise_for_status()
            yield cl
    except Exception as e:
        pytest.skip(f"API/PostgreSQL not available: {e}")


def _user(c):
    r = c.post("/api/auth/register", json={"full_name": "Rec Tester", "email": f"r{time.time_ns()}@example.com", "mobile": "9876543210", "password": "Farm@1234"}).json()
    t = r.get("tokens", r); h = {"Authorization": "Bearer " + t["access_token"]}
    return h, c.get("/api/auth/me", headers=h).json()["id"]


def test_receipt_and_composite_endpoints_with_ownership(api):
    from app.db import q_one
    from app.services import monitor
    c = api
    h, uid = _user(c); h2, _ = _user(c)
    f = q_one("""INSERT INTO farms (user_id,name,boundary,area_ha,crop_type,planting_date,monitoring_status)
                 VALUES (%s,'F',ST_SetSRID(ST_GeomFromGeoJSON(%s),4326),2,'rice',%s,'active') RETURNING id""", (uid, json.dumps(POLY), date(2026, 8, 1)))
    out = monitor.run_monitor(str(f["id"]), "manual", "synthetic", "healthy")
    oid = out["observation_id"] if isinstance(out, dict) and "observation_id" in out else q_one("SELECT id FROM satellite_observations WHERE farm_id=%s", (str(f["id"]),))["id"]
    r = c.get(f"/api/observations/{oid}/receipt", headers=h).json()
    assert r["synthetic"] and "SYNTHETIC DEMO" in r["message"] and r["scene_id"].startswith("SYN-") and len(r["views"]) == 4 and r["geotiff_bytes"]
    for kind in ("false_color", "agriculture", "cloud"):
        p = c.get(f"/api/observations/{oid}/composite.png?kind={kind}", headers=h)
        assert p.status_code == 200 and p.headers["content-type"] == "image/png" and p.content[:4] == b"\x89PNG"
    assert c.get(f"/api/observations/{oid}/composite.png?kind=bogus", headers=h).status_code == 422
    assert c.get(f"/api/observations/{oid}/receipt", headers=h2).status_code == 404
    assert c.get(f"/api/observations/{oid}/composite.png", headers=h2).status_code == 404
    assert c.get(f"/api/observations/{oid}/receipt").status_code in (401, 403)
