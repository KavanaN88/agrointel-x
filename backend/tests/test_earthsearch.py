"""Earth Search live provider: provider choice, STAC parsing, band reading/reflectance, full pipeline on local fake scenes.
No network is used: the COG hrefs point at small GeoTIFFs written to a temp dir (rasterio reads them exactly like remote COGs)."""
from __future__ import annotations

from datetime import date

import httpx
import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from app.config import settings
from app.services import cdse, earthsearch as es, processing, satellite

GEOM = {"type": "Polygon", "coordinates": [[[76.600, 12.300], [76.604, 12.300], [76.604, 12.303], [76.600, 12.303], [76.600, 12.300]]]}
BBOX = (76.600, 12.300, 76.604, 12.303)


def _write(path, arr, nodata=0):
    # a UTM-like source grid (EPSG:32643) around the farm, 10 m pixels: forces a real reprojection
    from pyproj import Transformer
    x, y = Transformer.from_crs(4326, 32643, always_xy=True).transform(76.597, 12.306)
    with rasterio.open(path, "w", driver="GTiff", height=arr.shape[0], width=arr.shape[1], count=1, dtype="uint16", crs="EPSG:32643",
                       transform=from_origin(x, y, 10, 10), nodata=nodata) as d:
        d.write(arr.astype("uint16"), 1)


@pytest.fixture()
def assets(tmp_path):
    n = 120
    dn = lambda refl: np.full((n, n), int((refl + 0.1) / 0.0001))        # DN for a given surface reflectance
    spec = {"blue": 0.04, "red": 0.05, "rededge1": 0.20, "nir": 0.45, "swir16": 0.20}   # healthy vegetation
    out = {}
    for k, v in spec.items():
        _write(tmp_path / f"{k}.tif", dn(v)); out[k] = {"href": str(tmp_path / f"{k}.tif"), "raster:bands": [{"scale": 0.0001, "offset": -0.1}]}
    _write(tmp_path / "scl.tif", np.full((n, n), 4)); out["scl"] = {"href": str(tmp_path / "scl.tif")}
    return out


def test_reflectance_conversion_and_nodata():
    r = es.to_reflectance(np.array([0, 1000, 4000, 11000]), 0.0001, -0.1)
    assert np.isnan(r[0]) and r[1] == pytest.approx(0.0) and r[2] == pytest.approx(0.3) and r[3] == pytest.approx(1.0)
    assert es.scale_offset({}) == (0.0001, -0.1) and es.scale_offset({"raster:bands": [{"scale": 0.0002, "offset": 0.0}]}) == (0.0002, 0.0)


def test_pipeline_reads_clips_and_produces_correct_ndvi(assets):
    tif = es.process_scene(GEOM, BBOX, assets)
    arr, bounds = processing.read_bands(tif)
    assert arr.shape[0] == 7 and bounds
    red, nir, scl, mask = arr[1], arr[3], arr[5], arr[6]
    inside = mask > 0.5
    assert inside.sum() > 0 and np.nanmean(red[inside]) == pytest.approx(0.05, abs=0.01) and np.nanmean(nir[inside]) == pytest.approx(0.45, abs=0.01)
    assert np.all(np.rint(scl[inside]) == 4)
    farm = {"id": "x", "planting_date": date(2026, 8, 1), "crop_type": "rice", "area_ha": 3.0, "healthy_threshold": 0.85, "moderate_threshold": 0.6}
    a = processing.analyse(tif, farm, date(2026, 10, 1), 5)
    assert a["usable"] and a["cloud_cover_farm"] == 0 and 0.75 < a["ndvi_mean"] < 0.95      # (0.45-0.05)/(0.45+0.05)=0.8


def test_missing_asset_and_unreadable_file_give_clear_errors(assets, tmp_path):
    bad = dict(assets); bad.pop("nir")
    with pytest.raises(es.EarthSearchError, match="nir"):
        es.process_scene(GEOM, BBOX, bad)
    bad = dict(assets); bad["red"] = {"href": str(tmp_path / "nope.tif")}
    with pytest.raises(es.EarthSearchError, match="Could not read"):
        es.process_scene(GEOM, BBOX, bad)


def test_stac_search_parses_filters_and_reports_errors(monkeypatch):
    feats = [{"id": "S2A_1", "properties": {"datetime": "2026-10-01T05:00:00Z", "eo:cloud_cover": 12.0, "platform": "sentinel-2a"}, "assets": {"red": {"href": "https://x/B04.tif"}}},
             {"id": "S2A_2", "properties": {"datetime": "2026-09-26T05:00:00Z", "eo:cloud_cover": 90.0}, "assets": {}}]
    seen = {}
    def fake_post(url, json=None, timeout=None):
        seen["url"], seen["body"] = url, json
        return httpx.Response(200, json={"features": feats}, request=httpx.Request("POST", url))
    monkeypatch.setattr(httpx, "post", fake_post)
    all_ = es.stac_search(GEOM, date(2026, 9, 1), date(2026, 10, 2))
    assert [s["id"] for s in all_] == ["S2A_1", "S2A_2"] and seen["url"].endswith("/v1/search") and seen["body"]["collections"] == ["sentinel-2-l2a"]
    assert [s["id"] for s in es.stac_search(GEOM, date(2026, 9, 1), date(2026, 10, 2), max_cloud=70)] == ["S2A_1"]
    assert all_[0]["_assets"]["red"]["href"].endswith("B04.tif")
    monkeypatch.setattr(httpx, "post", lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("down")))
    with pytest.raises(es.EarthSearchError, match="search failed"):
        es.stac_search(GEOM, date(2026, 9, 1), date(2026, 10, 2))


def test_provider_selection(monkeypatch):
    monkeypatch.setattr(settings, "cdse_client_id", ""); monkeypatch.setattr(settings, "cdse_client_secret", "")
    monkeypatch.setattr(settings, "satellite_provider", "auto"); assert satellite.provider() == "earth_search" and satellite.live_available()
    monkeypatch.setattr(settings, "cdse_client_id", "id"); monkeypatch.setattr(settings, "cdse_client_secret", "sec"); assert satellite.provider() == "cdse"
    monkeypatch.setattr(settings, "satellite_provider", "earth_search"); assert satellite.provider() == "earth_search"
    monkeypatch.setattr(settings, "satellite_provider", "none"); assert satellite.provider() is None and not satellite.live_available()
    with pytest.raises(cdse.CredentialsMissing):
        satellite.require()
    monkeypatch.setattr(settings, "satellite_provider", "cdse"); monkeypatch.setattr(settings, "cdse_client_id", ""); assert satellite.provider() is None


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


def test_cloud_satellite_endpoints(api, monkeypatch):
    import time
    c = api
    if True:
        r = c.post("/api/auth/register", json={"full_name": "Sat Tester", "email": f"s{time.time_ns()}@example.com", "mobile": "9876543210", "password": "Farm@1234"}).json()
    h = {"Authorization": "Bearer " + r.get("tokens", r)["access_token"]}
    monkeypatch.setattr(settings, "satellite_provider", "earth_search")
    st = c.get("/api/cloud/satellite", headers=h).json()
    assert st["provider"] == "earth_search" and st["live_available"] and st["real_observations"] == 0
    feats = [{"id": "S2_1", "properties": {"datetime": "2026-10-01T05:00:00Z", "eo:cloud_cover": 8.0}, "assets": {"red": {"href": "https://img.example/B04.tif"}}}]
    def fake_post(url, json=None, timeout=None):
        return httpx.Response(200, json={"features": feats}, request=httpx.Request("POST", url))
    def fake_get(url, headers=None, timeout=None, follow_redirects=None):
        return httpx.Response(206, content=b"x" * 10, request=httpx.Request("GET", url))
    monkeypatch.setattr(httpx, "post", fake_post); monkeypatch.setattr(httpx, "get", fake_get)
    ok = c.post("/api/cloud/satellite-test", headers=h, json={}).json()
    assert ok["ok"] and ok["stage"] == "complete" and ok["scenes_found"] == 1 and "imagery" in ok["message"] and "image_read_ms" in ok
    monkeypatch.setattr(httpx, "get", lambda *a, **k: httpx.Response(403, request=httpx.Request("GET", "https://x")))
    bad = c.post("/api/cloud/satellite-test", headers=h, json={}).json()
    assert not bad["ok"] and bad["stage"] == "image_read" and "403" in bad["message"]
    monkeypatch.setattr(httpx, "post", lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("down")))
    down = c.post("/api/cloud/satellite-test", headers=h, json={}).json()
    assert not down["ok"] and down["stage"] == "scene_search" and down["hint"]
    monkeypatch.setattr(settings, "satellite_provider", "none")
    assert c.post("/api/cloud/satellite-test", headers=h, json={}).json()["stage"] == "configuration"
    assert c.post("/api/cloud/satellite-test", json={}).status_code in (401, 403)
