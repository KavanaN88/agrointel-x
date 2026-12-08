"""Read-only cloud status for the signed-in user: which storage / queue / database backends are really in use, and
how many of THIS user's artifacts and jobs went through each. It reports states and counts only (never credentials,
URLs or bucket names). Nothing here claims AWS is used unless the configuration says so and a live check passes."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..cloud import queue as sqs, storage
from ..config import settings
from ..db import q_all, q_one
from ..deps import current_user
from ..services import satellite

router = APIRouter(prefix="/api/cloud", tags=["cloud"])


def _svc(name: str, aws: str, active: bool, state: str, detail: str) -> dict:
    return {"name": name, "aws_equivalent": aws, "active": active, "state": state, "detail": detail}


@router.get("/status")
def status(user: dict = Depends(current_user)):
    uid = str(user["id"])
    # ---- database
    try:
        v = q_one("SELECT version() AS v, PostGIS_Version() AS g")
        db_state, db_detail = "ok", f"{v['v'].split(',')[0]} · PostGIS {v['g'].split(' ')[0]}"
    except Exception:
        db_state, db_detail = "unavailable", "database check failed"
    host = (settings.database_url.split("@")[-1].split("/")[0] if "@" in settings.database_url else "").lower()
    on_rds = "rds.amazonaws.com" in host
    # ---- storage
    st_state, st_detail = "ok", "Images are kept inside PostgreSQL (bytea)."
    st = None
    try:
        st = storage.get_storage()
        if st is not None:
            st.ping()
            st_detail = "Object storage reachable." if st.name == "s3" else "Files are written to a local folder on the server."
    except Exception:
        st_state, st_detail = "unavailable", f"{settings.storage_backend} storage check failed"
    # ---- queue
    if sqs.enabled():
        try:
            d = sqs.depth() or {}
            q_state, q_detail = "ok", "Amazon SQS reachable. " + ", ".join(f"{k}: {v}" for k, v in d.items())
        except Exception:
            q_state, q_detail = "unavailable", "SQS check failed"
    else:
        q_state, q_detail = "ok", "Jobs are queued in PostgreSQL (monitor_jobs table) and processed by the built-in worker."
    s3 = settings.storage_backend == "s3"; sq = settings.queue_backend == "sqs"
    services = [
        _svc("Database", "Amazon RDS for PostgreSQL", on_rds, db_state, db_detail + (" (hosted on RDS)" if on_rds else " (not RDS)")),
        _svc("File storage", "Amazon S3", s3, st_state, f"Backend: {settings.storage_backend}. {st_detail}"),
        _svc("Job queue", "Amazon SQS", sq, q_state, f"Backend: {settings.queue_backend}. {q_detail}"),
        _svc("Satellite data (Copernicus)", "AWS Secrets Manager (credentials)", bool(settings.cdse_client_id), "configured" if settings.cdse_client_id else "not configured",
             "Live Sentinel-2 access is set up." if settings.cdse_client_id else "Not configured, so only clearly labelled SYNTHETIC DEMO data is produced."),
        _svc("Satellite data (live)", "Earth Search or Copernicus", False, "configured" if satellite.live_available() else "not configured",
             (f"Live Sentinel-2 via {satellite.LABEL[satellite.provider()]}." if satellite.live_available() else "No live provider is enabled, so only clearly labelled SYNTHETIC DEMO data is produced.")),
        _svc("Background worker", "Amazon ECS (Fargate)", False, "running" if settings.worker_enabled else "off", "In-process worker thread on this server." if settings.worker_enabled else "Worker disabled in settings."),
    ]
    # ---- weather and sensors: reported from what is stored (no network call is made here)
    wx = q_one("""SELECT max(w.fetched_at) AS t FROM weather_daily w JOIN farms f ON f.id=w.farm_id
                  WHERE f.user_id=%s AND w.source='open-meteo'""", (uid,))
    sn = q_one("""SELECT count(*) AS n, max(last_seen_at) AS t FROM sensor_devices WHERE user_id=%s""", (uid,))
    services.append(_svc("Weather (Open-Meteo)", "Not an AWS service", False, "configured" if settings.weather_enabled else "off",
                         ("Last stored live weather sync: " + wx["t"].strftime("%Y-%m-%d %H:%M UTC")) if wx and wx["t"] else
                         "Enabled, but no live weather has been stored yet." if settings.weather_enabled else "Weather is disabled on this server."))
    services.append(_svc("Field sensors (ESP32)", "Could map to AWS IoT Core (not used)", False, "ok" if sn["n"] else "not configured",
                         (f"{sn['n']} device(s) registered; last data " + (sn["t"].strftime("%Y-%m-%d %H:%M UTC") if sn["t"] else "never received") + ".") if sn["n"] else "No sensor registered."))
    aws_parts = [s["name"] for s in services if s["active"]]
    mode = "aws" if (s3 or sq or on_rds) else "local"
    # ---- this user's own data, by where it is stored
    obs = q_all("""SELECT coalesce(o.storage_backend,'database') AS b, count(*) AS n FROM satellite_observations o JOIN farms f ON f.id=o.farm_id
                   WHERE f.user_id=%s GROUP BY 1""", (uid,))
    soil = q_all("SELECT coalesce(storage_backend,'database') AS b, count(*) AS n FROM soil_samples WHERE user_id=%s AND has_image GROUP BY 1", (uid,))
    jobs = q_all("SELECT status, count(*) AS n FROM monitor_jobs WHERE user_id=%s GROUP BY 1", (uid,))
    recent = q_all("""SELECT j.id, j.status, j.mode, j.trigger, j.attempts, j.created_at, j.finished_at, f.name AS farm FROM monitor_jobs j
                      JOIN farms f ON f.id=j.farm_id WHERE j.user_id=%s ORDER BY j.created_at DESC LIMIT 8""", (uid,))
    return {"mode": mode, "environment": settings.app_env, "region": settings.aws_region or None, "using_aws": aws_parts,
            "services": services,
            "your_data": {"satellite_artifacts": {r["b"]: r["n"] for r in obs}, "soil_photos": {r["b"]: r["n"] for r in soil}, "jobs": {r["status"]: r["n"] for r in jobs}},
            "recent_jobs": [{"id": str(r["id"]), "farm": r["farm"], "status": r["status"], "mode": r["mode"], "trigger": r["trigger"], "attempts": r["attempts"],
                             "created_at": r["created_at"].isoformat(), "finished_at": r["finished_at"].isoformat() if r["finished_at"] else None} for r in recent],
            "note": "This page reports the configuration this server is actually running with. It does not prove an AWS deployment exists unless the services above show AWS backends as active and ok."}


# ---------------------------------------------------------------------------------------------- live satellite connection test
from datetime import date, timedelta  # noqa: E402
import json as _json  # noqa: E402
import time as _time  # noqa: E402

import httpx  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from pydantic import BaseModel  # noqa: E402
from typing import Optional  # noqa: E402
from uuid import UUID  # noqa: E402

from ..deps import rate_limit  # noqa: E402


class SatTestIn(BaseModel):
    farm_id: Optional[UUID] = None


def _real_obs_summary(uid: str) -> dict:
    r = q_one("""SELECT count(*) FILTER (WHERE o.source='sentinel-2') AS real, count(*) FILTER (WHERE o.source='synthetic') AS demo,
                        max(o.acquired_at) FILTER (WHERE o.source='sentinel-2') AS latest_real
                 FROM satellite_observations o JOIN farms f ON f.id=o.farm_id WHERE f.user_id=%s""", (uid,))
    return {"real_observations": r["real"], "synthetic_observations": r["demo"], "latest_real": r["latest_real"].isoformat() if r["latest_real"] else None}


@router.get("/satellite")
def satellite_status(user: dict = Depends(current_user)):
    p = satellite.provider()
    return {"provider": p, "provider_label": satellite.LABEL.get(p) if p else None, "live_available": p is not None, "setting": settings.satellite_provider,
            "needs_account": p == "cdse", **_real_obs_summary(str(user["id"]))}


@router.post("/satellite-test", dependencies=[Depends(rate_limit("sat-test", 6))])
def satellite_test(body: SatTestIn, user: dict = Depends(current_user)):
    """Makes one real request to the active provider (scene search + a small read of one image file) and reports what happened.
    It never writes anything and returns no credentials or URLs with tokens."""
    p = satellite.provider()
    if p is None:
        return {"ok": False, "provider": None, "stage": "configuration", "message": "No live provider is enabled. Set SATELLITE_PROVIDER=earth_search (or auto) in backend/.env and restart the backend."}
    geometry = None
    if body.farm_id:
        row = q_one("SELECT ST_AsGeoJSON(boundary) AS g FROM farms WHERE id=%s AND user_id=%s", (str(body.farm_id), str(user["id"])))
        if not row:
            raise HTTPException(404, "Farm not found")
        geometry = _json.loads(row["g"])
    if geometry is None:        # a small plot near Mysuru, only used to prove the connection works
        geometry = {"type": "Polygon", "coordinates": [[[76.60, 12.30], [76.605, 12.30], [76.605, 12.304], [76.60, 12.304], [76.60, 12.30]]]}
    out: dict = {"ok": False, "provider": p, "provider_label": satellite.LABEL[p], "farm_used": bool(body.farm_id)}
    t0 = _time.time()
    try:
        scenes = satellite.search(geometry, date.today() - timedelta(days=settings.search_days), date.today(), max_cloud=None, limit=20)
    except satellite.LiveError as e:
        return {**out, "stage": "scene_search", "message": f"Could not reach the satellite catalogue: {str(e)[:240]}",
                "hint": "Check your internet connection, VPN or firewall. The service is also sometimes briefly down."}
    out.update(search_ms=int((_time.time() - t0) * 1000), scenes_found=len(scenes), days=settings.search_days)
    if not scenes:
        return {**out, "ok": True, "stage": "scene_search", "message": "Connected to the satellite catalogue, but no scene covers this area in the last "
                f"{settings.search_days} days. The connection works; try again later."}
    best = min(scenes, key=lambda s: s.get("cloud_cover") if s.get("cloud_cover") is not None else 100)
    out["newest_scene"] = {"date": scenes[0]["datetime"], "cloud_cover": scenes[0].get("cloud_cover")}
    out["clearest_scene"] = {"date": best["datetime"], "cloud_cover": best.get("cloud_cover")}
    if p == "earth_search":                                   # prove the imagery itself is readable (first 1 KB of the red band)
        try:
            href = (best.get("_assets", {}).get("red") or best.get("_assets", {}).get("B04") or {}).get("href")
            if not href:
                raise ValueError("scene has no red band asset")
            t1 = _time.time()
            r = httpx.get(href, headers={"Range": "bytes=0-1023"}, timeout=30, follow_redirects=True)
            if r.status_code not in (200, 206):
                raise ValueError(f"HTTP {r.status_code}")
            out["image_read_ms"] = int((_time.time() - t1) * 1000)
        except Exception as e:
            return {**out, "stage": "image_read", "message": f"The catalogue works but the image files could not be read: {str(e)[:200]}",
                    "hint": "Allow access to sentinel-cogs.s3.us-west-2.amazonaws.com in your firewall or VPN."}
    return {**out, "ok": True, "stage": "complete", "message": f"Live connection works: found {len(scenes)} Sentinel-2 scene(s) in the last {settings.search_days} days"
            + (" and could read the imagery." if p == "earth_search" else ".")}
