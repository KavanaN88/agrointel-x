import json
import logging
from datetime import date
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from shapely.geometry import shape

from ..audit import audit
from ..cloud import storage
from ..config import settings
from ..db import q_all, q_one, q_exec, transaction, jsonb
from ..deps import current_user, own_farm
from ..domain import early_risk, mode_for, stage_of, CROPS
from ..schemas import EarlyRiskIn, FarmIn, GroundReportIn, WhatIfIn
from ..services import cdse, composites, monitor, processing, satellite, weather
from ..services.synthetic import SCENARIOS

log = logging.getLogger("agriagent.farms")
router = APIRouter(prefix="/api", tags=["farms"])

FARM_FIELDS = ["name", "crop_type", "planting_date", "expected_harvest_date", "irrigation_type", "soil_ph", "organic_carbon_pct",
               "nitrogen_kg_ha", "phosphorus_kg_ha", "potassium_kg_ha", "sand_pct", "silt_pct", "clay_pct", "soil_moisture_pct",
               "healthy_threshold", "moderate_threshold"]
LIST_SQL = """
SELECT f.id, f.name, f.crop_type, f.planting_date, f.area_ha, f.irrigation_type, f.monitoring_status, f.last_monitored_at, f.soil_moisture_pct,
       ST_AsGeoJSON(f.boundary)::jsonb AS boundary,
       r.health_status, r.anomaly_state, r.severity, r.current_ndvi, r.stress_probability, r.evidence_confidence, o.acquired_at AS last_observation_at,
       (SELECT count(*) FROM satellite_observations x WHERE x.farm_id=f.id AND x.usable) AS observation_count
FROM farms f
LEFT JOIN LATERAL (SELECT r.* FROM crop_health_results r JOIN satellite_observations o ON o.id=r.observation_id
                   WHERE r.farm_id=f.id ORDER BY o.acquired_at DESC LIMIT 1) r ON true
LEFT JOIN satellite_observations o ON o.id=r.observation_id
WHERE f.user_id=%s ORDER BY f.created_at DESC"""


def _geometry(boundary: dict) -> dict:
    g = boundary.get("geometry") if boundary.get("type") == "Feature" else boundary
    if not g or g.get("type") != "Polygon":
        raise HTTPException(422, "boundary must be a GeoJSON Polygon")
    try:
        poly = shape(g)
    except Exception:
        raise HTTPException(422, "boundary is not valid GeoJSON")
    x0, y0, x1, y1 = poly.bounds
    if not (-180 <= x0 and x1 <= 180 and -90 <= y0 and y1 <= 90):
        raise HTTPException(422, "boundary coordinates must be longitude/latitude (EPSG:4326)")
    if not poly.is_valid or poly.is_empty:
        raise HTTPException(422, "boundary polygon is invalid (for example, it crosses itself)")
    return {"type": "Polygon", "coordinates": g["coordinates"]}


def _check(body: FarmIn) -> dict:
    if body.moderate_threshold >= body.healthy_threshold:
        raise HTTPException(422, "moderate_threshold must be lower than healthy_threshold")
    g = _geometry(body.boundary)
    area = q_one("SELECT ST_Area(ST_SetSRID(ST_GeomFromGeoJSON(%s),4326)::geography)/10000 AS ha", (json.dumps(g),))["ha"]
    if area < 0.01 or area > 5000:
        raise HTTPException(422, f"farm area must be between 0.01 and 5000 ha (got {area:.2f})")
    return {"geom": json.dumps(g), "area": area}


@router.get("/dashboard")
def dashboard(user: dict = Depends(current_user)):
    farms = q_all(LIST_SQL, (user["id"],))
    alerts = q_all("""SELECT id, farm_id, alert_type, severity, title, message, is_read, created_at FROM alerts
                      WHERE user_id=%s ORDER BY created_at DESC LIMIT 5""", (user["id"],))
    unread = q_one("SELECT count(*) AS n FROM alerts WHERE user_id=%s AND NOT is_read", (user["id"],))["n"]
    trend = q_all("""SELECT f.id AS farm_id, f.name, o.acquired_at, o.ndvi_mean, o.expected_ndvi, o.source
                     FROM satellite_observations o JOIN farms f ON f.id=o.farm_id
                     WHERE f.user_id=%s AND o.usable AND o.acquired_at > now() - interval '120 days'
                     ORDER BY o.acquired_at""", (user["id"],))
    series: dict = {}
    for r in trend:
        s_ = series.setdefault(str(r["farm_id"]), {"farm_id": r["farm_id"], "name": r["name"], "points": []})
        s_["points"].append({"t": r["acquired_at"], "ndvi": r["ndvi_mean"], "expected": r["expected_ndvi"], "source": r["source"]})
    latest_obs = q_one("""SELECT o.id, o.farm_id, f.name AS farm_name, o.source, o.acquired_at, o.cloud_cover_farm, o.quality_score,
                                 o.usable, o.unusable_reason, o.ndvi_mean
                          FROM satellite_observations o JOIN farms f ON f.id=o.farm_id WHERE f.user_id=%s
                          ORDER BY o.acquired_at DESC LIMIT 1""", (user["id"],))
    return {"farms": farms, "recent_alerts": alerts, "unread_alerts": unread, "trend": list(series.values()),
            "latest_observation": latest_obs,
            "totals": {"farms": len(farms), "area_ha": sum(f["area_ha"] for f in farms),
                       "stressed": sum(1 for f in farms if f["health_status"] == "stress" or (f["severity"] or 0) >= 2),
                       "healthy": sum(1 for f in farms if f["health_status"] == "healthy" and (f["severity"] or 0) < 2),
                       "active": sum(1 for f in farms if f["monitoring_status"] == "active")},
            "capabilities": {"live_satellite": satellite.live_available(), "synthetic_demo": settings.allow_synthetic,
                             "scenarios": list(SCENARIOS), "email": bool(settings.smtp_host), "sms": False, "push": False}}


@router.get("/farms")
def list_farms(user: dict = Depends(current_user)):
    return q_all(LIST_SQL, (user["id"],))


@router.post("/farms", status_code=201)
def create_farm(body: FarmIn, request: Request, user: dict = Depends(current_user)):
    c = _check(body)
    d = body.model_dump()
    cols = ", ".join(FARM_FIELDS)
    row = q_one(f"""INSERT INTO farms (user_id, boundary, area_ha, {cols})
                    VALUES (%s, ST_SetSRID(ST_GeomFromGeoJSON(%s),4326), %s, {", ".join(["%s"] * len(FARM_FIELDS))})
                    RETURNING id""", (user["id"], c["geom"], c["area"], *[d[k] for k in FARM_FIELDS]))
    audit("farm_created", str(user["id"]), request, farm_id=str(row["id"]), area_ha=round(c["area"], 3))
    return {"id": row["id"], "area_ha": c["area"]}


def _detail(farm: dict) -> dict:
    out = {k: v for k, v in farm.items() if k not in ("boundary", "boundary_geojson")}
    out["boundary"] = json.loads(farm["boundary_geojson"])
    day = (date.today() - farm["planting_date"]).days
    out["days_after_planting"], out["growth_stage"] = day, stage_of(farm["crop_type"], day)
    latest = q_one("""SELECT r.*, o.acquired_at, o.source, o.scene_id, o.expected_ndvi, o.pct_healthy, o.pct_moderate, o.pct_stress,
                             o.area_healthy_ha, o.area_moderate_ha, o.area_stress_ha, o.ndre_mean, o.ndmi_mean, o.evi_mean,
                             o.cloud_cover_farm, o.quality_score, o.ndvi_bounds, o.id AS observation_id
                      FROM crop_health_results r JOIN satellite_observations o ON o.id=r.observation_id
                      WHERE r.farm_id=%s ORDER BY o.acquired_at DESC LIMIT 1""", (farm["id"],))
    # An image captured before the recorded planting date is a land reference only, never current crop health.
    if latest:
        latest["pre_planting"] = latest["acquired_at"].date() < farm["planting_date"]
    valid = q_one("""SELECT r.*, o.acquired_at, o.source, o.scene_id, o.expected_ndvi, o.pct_healthy, o.pct_moderate, o.pct_stress,
                            o.area_healthy_ha, o.area_moderate_ha, o.area_stress_ha, o.cloud_cover_farm, o.quality_score, o.ndvi_bounds, o.id AS observation_id
                     FROM crop_health_results r JOIN satellite_observations o ON o.id=r.observation_id
                     WHERE r.farm_id=%s AND o.acquired_at::date >= %s ORDER BY o.acquired_at DESC LIMIT 1""", (farm["id"], farm["planting_date"]))
    out["latest"] = latest
    out["latest_valid"] = valid
    out["mode"] = mode_for(farm, latest_ndvi=valid["current_ndvi"] if valid else None)
    out["anomaly"] = q_one("SELECT state, severity, streak, since, alert_sent FROM anomaly_states WHERE farm_id=%s", (farm["id"],))
    return out


@router.get("/farms/{farm_id}")
def get_farm(farm: dict = Depends(own_farm)):
    return _detail(farm)


@router.put("/farms/{farm_id}")
def update_farm(body: FarmIn, farm: dict = Depends(own_farm)):
    c = _check(body)
    d = body.model_dump()
    sets = ", ".join(f"{k}=%s" for k in FARM_FIELDS)
    q_exec(f"""UPDATE farms SET boundary=ST_SetSRID(ST_GeomFromGeoJSON(%s),4326), area_ha=%s, {sets}, updated_at=now() WHERE id=%s""",
           (c["geom"], c["area"], *[d[k] for k in FARM_FIELDS], farm["id"]))
    return {"id": farm["id"], "area_ha": c["area"]}


@router.delete("/farms/{farm_id}", status_code=204)
def delete_farm(request: Request, farm: dict = Depends(own_farm), user: dict = Depends(current_user)):
    audit("farm_deleted", str(user["id"]), request, farm_id=str(farm["id"]), name=farm["name"])
    q_exec("DELETE FROM farms WHERE id=%s", (farm["id"],))


@router.post("/farms/{farm_id}/activate")
def activate(farm: dict = Depends(own_farm)):
    q_exec("UPDATE farms SET monitoring_status='active' WHERE id=%s", (farm["id"],))
    return {"monitoring_status": "active"}


@router.post("/farms/{farm_id}/pause")
def pause(farm: dict = Depends(own_farm)):
    q_exec("UPDATE farms SET monitoring_status='paused' WHERE id=%s", (farm["id"],))
    return {"monitoring_status": "paused"}


@router.get("/farms/{farm_id}/observations")
def observations(farm: dict = Depends(own_farm), limit: int = Query(60, ge=1, le=500)):
    return q_all("""SELECT o.id, o.source, o.scene_id, o.acquired_at, o.cloud_cover_scene, o.cloud_cover_farm, o.observable_frac,
                           o.quality_score, o.usable, o.unusable_reason, o.ndvi_mean, o.ndvi_min, o.ndvi_max, o.ndre_mean, o.ndmi_mean,
                           o.evi_mean, o.pct_healthy, o.pct_moderate, o.pct_stress, o.area_stress_ha, o.expected_ndvi, o.ndvi_bounds,
                           (o.ndvi_png IS NOT NULL OR o.ndvi_png_key IS NOT NULL) AS has_image, o.storage_backend,
                           r.health_status, r.anomaly_state, r.severity, r.stress_probability, r.evidence_confidence, r.change_pct,
                           r.deviation_from_expected, r.factors
                    FROM satellite_observations o LEFT JOIN crop_health_results r ON r.observation_id=o.id
                    WHERE o.farm_id=%s ORDER BY o.acquired_at DESC LIMIT %s""", (farm["id"], limit))


def _obs_owned(obs_id: UUID, user: dict, col: str) -> dict:
    """Ownership is checked in SQL (observation -> farm -> user). Returns {"data": bytes, "key": str|None}."""
    row = q_one(f"""SELECT o.{col} AS data, o.{col}_key AS key FROM satellite_observations o JOIN farms f ON f.id=o.farm_id
                    WHERE o.id=%s AND f.user_id=%s""", (str(obs_id), user["id"]))
    if not row or (row["data"] is None and not row["key"]):
        raise HTTPException(404, "Not found")
    return row


def _bytes_of(row: dict) -> bytes:
    if row["data"] is not None:
        return bytes(row["data"])
    st = storage.get_storage()
    if st is None:
        raise HTTPException(404, "Not found")
    try:
        return st.get(row["key"])
    except Exception:
        log.exception("artifact read failed")
        raise HTTPException(502, "Stored image could not be read right now")


@router.get("/observations/{obs_id}/ndvi.png")
def ndvi_png(obs_id: UUID, user: dict = Depends(current_user)):
    return Response(_bytes_of(_obs_owned(obs_id, user, "ndvi_png")), media_type="image/png",
                    headers={"Cache-Control": "private, max-age=3600"})


@router.get("/observations/{obs_id}/stress.png")
def stress_png(obs_id: UUID, user: dict = Depends(current_user)):
    row = q_one("""SELECT o.stress_mask, o.meta FROM satellite_observations o JOIN farms f ON f.id=o.farm_id
                   WHERE o.id=%s AND f.user_id=%s""", (str(obs_id), user["id"]))
    grid = (row or {}).get("meta", {}) and row["meta"].get("grid")
    if not row or row["stress_mask"] is None or not grid:
        raise HTTPException(404, "Not found")
    return Response(processing.render_stress_png(bytes(row["stress_mask"]), grid), media_type="image/png",
                    headers={"Cache-Control": "private, max-age=3600"})


@router.get("/observations/{obs_id}/geotiff")
def geotiff(obs_id: UUID, user: dict = Depends(current_user)):
    return Response(_bytes_of(_obs_owned(obs_id, user, "geotiff")), media_type="image/tiff",
                    headers={"Content-Disposition": f'attachment; filename="observation-{obs_id}.tif"'})


@router.get("/observations/{obs_id}/geotiff-url")
def geotiff_url(obs_id: UUID, user: dict = Depends(current_user)):
    """Short-lived download link. Only issued after the ownership check; with S3 it is a presigned URL that expires in
    minutes, otherwise it points back to the authenticated API route."""
    row = _obs_owned(obs_id, user, "geotiff")
    st = storage.get_storage()
    if st is not None and row["key"]:
        url = st.presign(row["key"], f"observation-{obs_id}.tif", "image/tiff", settings.s3_presign_seconds)
        if url:
            return {"url": url, "expires_in": min(settings.s3_presign_seconds, 900), "direct": True}
    return {"url": f"/api/observations/{obs_id}/geotiff", "expires_in": None, "direct": False}


@router.post("/farms/{farm_id}/monitor")
def run(request: Request, farm: dict = Depends(own_farm), mode: str = Query("live", pattern="^(live|synthetic)$"),
        scenario: Optional[str] = Query(None)):
    if mode == "synthetic":
        if not settings.allow_synthetic:
            raise HTTPException(403, "Synthetic demo mode is disabled on this server")
        if scenario and scenario not in SCENARIOS:
            raise HTTPException(422, f"scenario must be one of {list(SCENARIOS)}")
    audit("monitor_run", str(farm["user_id"]), request, farm_id=str(farm["id"]), mode=mode, scenario=scenario)
    try:
        return monitor.run_monitor(str(farm["id"]), "manual", mode, scenario)
    except cdse.CredentialsMissing as e:
        raise HTTPException(409, str(e))
    except satellite.LiveError as e:
        raise HTTPException(502, f"Satellite data error: {e}")


@router.post("/farms/{farm_id}/demo-history")
def demo_history(farm: dict = Depends(own_farm)):
    if not settings.allow_synthetic:
        raise HTTPException(403, "Synthetic demo mode is disabled on this server")
    return {"created": monitor.backfill_history(str(farm["id"]))}


@router.get("/farms/{farm_id}/agent-runs")
def agent_runs(farm: dict = Depends(own_farm), limit: int = Query(10, ge=1, le=50)):
    return q_all("SELECT id, agent, trigger, steps, decision, observation_id, created_at FROM agent_runs WHERE farm_id=%s ORDER BY created_at DESC LIMIT %s",
                 (farm["id"], limit))


@router.get("/farms/{farm_id}/weather")
def farm_weather(farm: dict = Depends(own_farm)):
    return {"summary": weather.summary(str(farm["id"]), farm["crop_type"]),
            "daily": q_all("SELECT obs_date, rain_mm, tmax_c, tmin_c, source FROM weather_daily WHERE farm_id=%s ORDER BY obs_date DESC LIMIT 30", (farm["id"],))}


@router.post("/farms/{farm_id}/early-risk")
def run_early_risk(body: EarlyRiskIn, farm: dict = Depends(own_farm)):
    fid = str(farm["id"])
    src = weather.ensure_weather(farm, "live")
    wx = weather.summary(fid, farm["crop_type"])
    res = early_risk(farm, wx, body.model_dump())
    res["weather_source"], res["weather_days"] = src, wx["days"]
    q_exec("INSERT INTO early_risk_assessments (farm_id, inputs, results) VALUES (%s,%s,%s)",
           (fid, jsonb({**body.model_dump(), "weather": wx}), jsonb(res)))
    return res


@router.get("/farms/{farm_id}/early-risk")
def latest_early_risk(farm: dict = Depends(own_farm)):
    return q_one("SELECT results, created_at FROM early_risk_assessments WHERE farm_id=%s ORDER BY created_at DESC LIMIT 1", (farm["id"],))


_LEAF = {"green", "yellow", "brown"}
_AREA = {"entire", "section", "water", "unsure"}
_WATER = {"enough", "low", "too_much", "unsure"}
_GROWTH = {"normal", "slow", "yellow", "unsure"}
_RAIN = {"yes", "no", "unsure"}


def clean_report(a: dict) -> dict:
    """Validates farmer observations. Only known keys are kept; at least one real observation is required."""
    out: dict = {}
    def pick(key, allowed):
        if key in a and a[key] not in (None, ""):
            if a[key] not in allowed:
                raise HTTPException(422, f"{key}: must be one of {sorted(allowed)}")
            out[key] = a[key]
    for k, al in (("leaf", _LEAF), ("area", _AREA), ("water", _WATER), ("growth", _GROWTH), ("rain", _RAIN)):
        pick(k, al)
    for k in ("wilting", "pests", "disease", "watered"):
        if k in a:
            if not isinstance(a[k], bool):
                raise HTTPException(422, f"{k}: must be true or false")
            out[k] = a[k]
    note = a.get("note")
    if note not in (None, ""):
        if not isinstance(note, str) or len(note) > 500:
            raise HTTPException(422, "note: text of at most 500 characters")
        out["note"] = note.strip()
    kind = a.get("kind", "problem")
    if kind not in ("problem", "early_care"):
        raise HTTPException(422, "kind: unknown report type")
    out["kind"] = kind
    if kind == "problem" and not any(out.get(k) not in (None, False, "unsure", "") for k in ("wilting", "pests", "disease", "note")) and out.get("leaf", "green") == "green":
        raise HTTPException(422, "Please tell us what you noticed (leaf colour, wilting, pests, disease or a short note).")
    if kind == "early_care" and not any(k in out for k in ("water", "growth", "rain")):
        raise HTTPException(422, "Please answer at least one question.")
    return out


@router.post("/farms/{farm_id}/ground-reports", status_code=201)
def add_ground(body: GroundReportIn, farm: dict = Depends(own_farm), user: dict = Depends(current_user)):
    answers = clean_report(body.answers)
    row = q_one("INSERT INTO ground_reports (farm_id, user_id, answers) VALUES (%s,%s,%s) RETURNING id, status, created_at",
                (farm["id"], user["id"], jsonb(answers)))
    return {"id": str(row["id"]), "status": row["status"], "created_at": row["created_at"], "answers": answers}


@router.get("/farms/{farm_id}/ground-reports")
def list_ground(farm: dict = Depends(own_farm)):
    return q_all("SELECT id, answers, status, created_at FROM ground_reports WHERE farm_id=%s ORDER BY created_at DESC LIMIT 20", (farm["id"],))


@router.get("/crops")
def crops():
    return {k: {"cycle_days": c.cycle_days, "sat_days": c.sat_days, "peak_ndvi": c.peak_ndvi} for k, c in CROPS.items()}


@router.get("/farms/{farm_id}/anomaly-history")
def anomaly_history(farm: dict = Depends(own_farm), limit: int = Query(30, ge=1, le=200)):
    return q_all("""SELECT e.id, e.from_state, e.to_state, e.severity, e.stress_probability, e.evidence_confidence, e.alert_kind,
                           e.alert_id, e.detail, e.created_at, o.acquired_at, o.source
                    FROM anomaly_events e LEFT JOIN satellite_observations o ON o.id=e.observation_id
                    WHERE e.farm_id=%s ORDER BY e.created_at DESC LIMIT %s""", (farm["id"], limit))


WHATIF_PRESETS = {
    "rain": {"rain_add": 30.0, "water_full": False},
    "water": {"rain_add": 0.0, "water_full": True},
    "both": {"rain_add": 30.0, "water_full": True},
}


@router.post("/farms/{farm_id}/what-if")
def what_if(body: WhatIfIn, farm: dict = Depends(own_farm)):
    """Model-based scenario on the early-stage risk model: same inputs, different water assumptions.
    It shows how the model's estimate changes. It is not a forecast of crop performance."""
    fid = str(farm["id"])
    weather.ensure_weather(farm, "live")
    wx = weather.summary(fid, farm["crop_type"])
    adj = WHATIF_PRESETS[body.preset]
    base, scen = early_risk(farm, wx, {}), early_risk(farm, wx, adj)
    pick = lambda r: {k: r[k] for k in ("establishment_probability", "overall_risk", "overall_level", "water_risk",
                                        "heat_risk", "model_confidence")}
    out = {"preset": body.preset, "assumptions": adj, "baseline": pick(base), "scenario": pick(scen),
           "weather_days": wx["days"], "disclaimer": "model_based_scenario"}
    q_exec("INSERT INTO what_if_scenarios (farm_id, label, assumptions, baseline, scenario) VALUES (%s,%s,%s,%s,%s)",
           (fid, body.preset, jsonb(adj), jsonb(out["baseline"]), jsonb(out["scenario"])))
    return out


@router.get("/observations/{obs_id}/composite.png")
def composite_png(obs_id: UUID, kind: str = Query("false_color"), user: dict = Depends(current_user)):
    """A viewable picture of what the satellite delivered, rendered from the stored bands. Not an invented image."""
    if kind not in composites.KINDS:
        raise HTTPException(422, f"kind must be one of {list(composites.KINDS)}")
    try:
        png = composites.render(_bytes_of(_obs_owned(obs_id, user, "geotiff")), kind)
    except HTTPException:
        raise
    except Exception:
        log.exception("composite render failed")
        raise HTTPException(422, "This observation has no readable band data")
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=300"})


@router.get("/observations/{obs_id}/receipt")
def observation_receipt(obs_id: UUID, user: dict = Depends(current_user)):
    o = q_one("""SELECT o.id, o.source, o.scene_id, o.acquired_at, o.created_at, o.cloud_cover_scene, o.cloud_cover_farm, o.observable_frac, o.usable,
                        o.unusable_reason, o.meta, o.artifact_bytes FROM satellite_observations o JOIN farms f ON f.id=o.farm_id
                 WHERE o.id=%s AND f.user_id=%s""", (str(obs_id), user["id"]))
    if not o:
        raise HTTPException(404, "Not found")
    return composites.receipt(o, o.get("artifact_bytes"))
