"""Observation planning agent.

A rule-based agent (no LLM) that decides which satellite observation to use. It can only call a fixed
set of tools and records every step, so the decision can be audited. Tools:
  search_satellite_observations, evaluate_image_quality, select_best_observation,
  search_alternative_observation, search_sentinel1, request_ground_information.
"""
from __future__ import annotations

import secrets
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from ..config import settings
from ..db import q_one, transaction, jsonb
from . import cdse, processing, satellite, synthetic

OBS_COLS = ["usable", "unusable_reason", "cloud_cover_farm", "observable_frac", "quality_score", "ndvi_mean", "ndvi_min",
            "ndvi_max", "ndvi_std", "ndre_mean", "ndmi_mean", "evi_mean", "pct_healthy", "pct_moderate", "pct_stress",
            "area_healthy_ha", "area_moderate_ha", "area_stress_ha", "expected_ndvi", "ndvi_png", "stress_mask"]


PROCESSING_VERSION = "ndvi-v1"   # bump when the NDVI/cloud-mask method changes, so results stay traceable


class Steps(list):
    def add(self, tool: str, inp: dict, result: dict, note: str = "") -> None:
        self.append({"tool": tool, "input": inp, "result": result, "note": note,
                     "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})


def geometry_of(farm_id: str) -> tuple[dict, tuple]:
    import json
    r = q_one("""SELECT ST_AsGeoJSON(boundary) AS g, ST_XMin(boundary) AS x0, ST_YMin(boundary) AS y0,
                        ST_XMax(boundary) AS x1, ST_YMax(boundary) AS y1 FROM farms WHERE id=%s""", (farm_id,))
    return json.loads(r["g"]), (r["x0"], r["y0"], r["x1"], r["y1"])


def store(farm: dict, source: str, scene_id: str, acquired: datetime, scene_cloud: Optional[float],
          a: dict, tif: bytes, extra_meta: Optional[dict] = None) -> dict:
    """Writes one observation. With STORAGE_BACKEND=s3|local the NDVI image and GeoTIFF go to object storage first and
    only their keys are saved in PostgreSQL; the row is committed last, so a stored row always has its artifacts.
    If the row already exists (duplicate scene) the freshly uploaded objects are removed again."""
    from uuid import uuid4
    from ..cloud import storage as store_mod
    obs_id = str(uuid4())
    backend = store_mod.get_storage()
    png, keys, written = a.get("ndvi_png"), {"ndvi_png_key": None, "geotiff_key": None}, []
    cols_extra = {}
    if backend is not None:
        try:
            for kind, data, ctype in (("ndvi_png", png, "image/png"), ("geotiff", tif, "image/tiff")):
                if data:
                    k = store_mod.observation_key(str(farm["id"]), obs_id, kind)
                    backend.put(k, bytes(data), ctype)
                    written.append(k)
                    keys[kind + "_key"] = k
        except Exception:
            for k in written:
                try:
                    backend.delete(k)
                except Exception:
                    pass
            raise
        png, tif_db = None, None
        cols_extra = {"ndvi_png_key": keys["ndvi_png_key"], "geotiff_key": keys["geotiff_key"],
                      "storage_backend": backend.name, "artifact_bytes": len(tif or b"") + len(a.get("ndvi_png") or b"")}
    else:
        tif_db = tif
        cols_extra = {"ndvi_png_key": None, "geotiff_key": None, "storage_backend": "database",
                      "artifact_bytes": len(tif or b"") + len(png or b"")}
    params = {c: a.get(c) for c in OBS_COLS}
    params.update(id=obs_id, farm_id=farm["id"], source=source, scene_id=scene_id, acquired_at=acquired,
                  cloud_cover_scene=scene_cloud, geotiff=tif_db, ndvi_bounds=jsonb(a.get("ndvi_bounds")),
                  meta=jsonb({"grid": a.get("grid"), "processing_version": PROCESSING_VERSION, **(extra_meta or {})}), ndvi_png=png, **cols_extra)
    cols = ["id", "farm_id", "source", "scene_id", "acquired_at", "cloud_cover_scene", "geotiff", "ndvi_bounds", "meta",
            *cols_extra] + OBS_COLS
    cols = list(dict.fromkeys(cols))
    sql = (f"INSERT INTO satellite_observations ({', '.join(cols)}) VALUES ({', '.join('%(' + c + ')s' for c in cols)}) "
           "ON CONFLICT (farm_id, scene_id) DO NOTHING RETURNING id")
    try:
        with transaction() as c:
            row = c.execute(sql, params).fetchone()
    except Exception:
        for k in written:                                   # DB write failed: do not leave orphaned objects
            try:
                backend.delete(k)
            except Exception:
                pass
        raise
    if row is None:
        for k in written:
            try:
                backend.delete(k)
            except Exception:
                pass
        row = q_one("SELECT id FROM satellite_observations WHERE farm_id=%s AND scene_id=%s", (farm["id"], scene_id))
    return {"id": str(row["id"]), **{k: a.get(k) for k in ("usable", "unusable_reason", "quality_score", "cloud_cover_farm")}}


def _candidates_live(farm: dict, geometry: dict, steps: Steps) -> list[dict]:
    end = date.today()
    start = end - timedelta(days=settings.search_days)
    scenes = satellite.search(geometry, start, end, max_cloud=settings.max_scene_cloud)
    steps.add("search_satellite_observations", {"collection": "sentinel-2-l2a", "from": str(start), "to": str(end),
                                                "max_scene_cloud": settings.max_scene_cloud}, {"found": len(scenes)})
    if not scenes:
        scenes = satellite.search(geometry, start, end, max_cloud=None)
        steps.add("search_alternative_observation", {"relaxed_cloud_filter": True}, {"found": len(scenes)},
                  "no scene under the cloud limit, widened the filter; farm-level cloud is checked from SCL anyway")
    return scenes[:6]


def _candidates_synthetic(scenario: str, steps: Steps) -> list[dict]:
    now = datetime.now(timezone.utc)
    tag = secrets.token_hex(3)
    cands = [{"id": f"SYN-{now:%Y%m%d}-{scenario}-{tag}", "datetime": now.isoformat(), "scenario": scenario,
              "cloud_cover": 60 if scenario == "cloudy" else 5}]
    if scenario == "cloudy":                     # an older, clearer pass the planner can fall back to
        old = now - timedelta(days=5)
        cands.append({"id": f"SYN-{old:%Y%m%d}-healthy-{tag}", "datetime": old.isoformat(), "scenario": "healthy", "cloud_cover": 8})
    steps.add("search_satellite_observations", {"source": "synthetic demo", "scenario": scenario}, {"found": len(cands)},
              "synthetic demo data, not a real satellite image")
    return cands


def acquire(farm: dict, mode: str, scenario: Optional[str], steps: Steps) -> tuple[Optional[dict], str]:
    """Returns (selected observation or None, decision)."""
    fid = str(farm["id"])
    geometry, bbox = geometry_of(fid)
    if mode == "live":
        satellite.require()
        cands = _candidates_live(farm, geometry, steps)
    else:
        cands = _candidates_synthetic(scenario or "healthy", steps)

    seen = 0
    for sc in cands:
        if q_one("SELECT 1 AS x FROM satellite_observations WHERE farm_id=%s AND scene_id=%s", (fid, sc["id"])):
            seen += 1
            continue
        acquired = datetime.fromisoformat(sc["datetime"].replace("Z", "+00:00"))
        try:
            if mode == "live":
                tif = satellite.fetch(geometry, bbox, sc, acquired)
                source = "sentinel-2"
            else:
                tif = synthetic.make_geotiff(farm, geometry, bbox, acquired.date(), sc["scenario"], seed=abs(hash(sc["id"])) % 10_000)
                source = "synthetic"
            a = processing.analyse(tif, farm, acquired.date(), sc.get("cloud_cover"))
        except satellite.LiveError as e:
            steps.add("evaluate_image_quality", {"scene": sc["id"]}, {"error": str(e)[:200]}, "could not retrieve pixels")
            continue
        obs = store(farm, source, sc["id"], acquired, sc.get("cloud_cover"), a, tif,
                    extra_meta={"platform": sc.get("platform"), "provider": satellite.provider() if mode == "live" else "synthetic"})
        steps.add("evaluate_image_quality", {"scene": sc["id"]},
                  {"usable": bool(a.get("usable")), "reason": a.get("unusable_reason"),
                   "cloud_over_farm": a.get("cloud_cover_farm"), "quality": a.get("quality_score")})
        if a.get("usable"):
            steps.add("select_best_observation", {"scene": sc["id"]}, {"selected": True})
            return obs, "new_observation"
        steps.add("search_alternative_observation", {"after": sc["id"]}, {}, "image unusable, trying the next scene")

    if seen and not any(s["tool"] == "evaluate_image_quality" for s in steps):
        steps.add("select_best_observation", {}, {"selected": False}, "all scenes were already processed")
        return None, "no_new_scene"
    if mode == "live":
        try:
            s1 = satellite.search(geometry, date.today() - timedelta(days=settings.search_days), date.today(),
                                  collection="sentinel-1-grd", limit=10)
            steps.add("search_sentinel1", {"collection": "sentinel-1-grd"}, {"found": len(s1)},
                      "radar passes noted as complementary evidence only; they are not used for NDVI")
        except satellite.LiveError as e:
            steps.add("search_sentinel1", {}, {"error": str(e)[:160]})
    steps.add("request_ground_information", {}, {"requested": True}, "no usable optical image, asking the farmer to check the field")
    return None, "ground_information_requested"
