"""Soil colour analysis and crop recommendation API. Everything is stored in PostgreSQL and scoped to the signed-in user.

Photo: validated, decoded, re-encoded (metadata removed) and kept in PostgreSQL (bytea, separate table) unless an object
store is configured (STORAGE_BACKEND=local|s3), in which case only the object key is kept in the database."""
from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field

from ..audit import audit
from ..cloud import storage
from ..db import jsonb, q_all, q_one, transaction
from ..deps import current_user, rate_limit
from ..services import agents, crop_reco as cr, soil_color as sc

log = logging.getLogger("agriagent.soilcolor")
router = APIRouter(prefix="/api", tags=["soil-color"])
MAX_SAMPLES_PER_USER = 200
SourceT = Literal["lab_tested", "sensor_measured", "verified_dataset", "user_entered", "model_estimated", "unknown"]


# ---------------------------------------------------------------------------------------------- helpers
def _own_farm(farm_id: Optional[UUID], user: dict) -> Optional[dict]:
    if farm_id is None:
        return None
    f = q_one("SELECT *, ST_Y(ST_Centroid(boundary)) AS lat, ST_X(ST_Centroid(boundary)) AS lng FROM farms WHERE id=%s AND user_id=%s", (str(farm_id), user["id"]))
    if not f:
        raise HTTPException(404, "Farm not found")
    return f


def _own_sample(sample_id: UUID, user: dict) -> dict:
    s = q_one("SELECT * FROM soil_samples WHERE id=%s AND user_id=%s", (str(sample_id), user["id"]))
    if not s:
        raise HTTPException(404, "Soil sample not found")
    return s


def _sample_public(s: dict) -> dict:
    return {"id": str(s["id"]), "farm_id": str(s["farm_id"]) if s["farm_id"] else None, "sample_date": s["sample_date"].isoformat(), "location": s["location"], "notes": s["notes"],
            "has_image": s["has_image"], "image_width": s["image_width"], "image_height": s["image_height"], "image_bytes": s["image_bytes"], "storage_backend": s["storage_backend"],
            "detected_color": s["detected_color"], "color_features": s["color_features"], "image_quality": s["image_quality"],
            "analysis_method": s["analysis_method"], "analysis_version": s["analysis_version"], "analysis_region": s["analysis_region"], "created_at": s["created_at"].isoformat()}


def _measurements(sample_id) -> list[dict]:
    rows = q_all("SELECT * FROM soil_measurements WHERE soil_sample_id=%s ORDER BY property_name", (str(sample_id),))
    return [{"property": r["property_name"], "value": r["property_value"], "text": r["text_value"], "unit": r["unit"], "original_value": r["original_value"],
             "original_unit": r["original_unit"], "source": r["measurement_source"], "date": r["measurement_date"].isoformat() if r["measurement_date"] else None, "note": r["note"]} for r in rows]


# ---------------------------------------------------------------------------------------------- context / prefill
from ..services import soil_context
_prefill = soil_context.prefill
_weather = soil_context.weather


@router.get("/soil-color/context")
def context(farm_id: Optional[UUID] = None, user: dict = Depends(current_user)):
    rules = cr.load_rules()
    farm = _own_farm(farm_id, user)
    return {"season_suggested": cr.season_for(date.today(), rules), "seasons": list(cr.SEASONS),
            "farm": {"id": str(farm["id"]), "name": farm["name"], "irrigation": farm["irrigation_type"], "lat": farm["lat"], "lng": farm["lng"]} if farm else None,
            "prefill": _prefill(farm) if farm else [], "weather": _weather(str(farm["id"])) if farm else None,
            "units": {k: {"canonical": v["unit"], "allowed": list(v["units"])} for k, v in cr.UNITS.items()},
            "textures": list(cr.TEXTURES), "drainage": list(cr.DRAINAGE), "sources": list(cr.SOURCES),
            "rule_version": rules["version"], "rule_review_status": rules["review_status"]}


# ---------------------------------------------------------------------------------------------- photo analysis
@router.post("/soil-color/analyze", status_code=201)
async def analyze(request: Request, file: UploadFile = File(...), sample_date: date = Form(...), farm_id: Optional[UUID] = Form(None),
                  lat: Optional[float] = Form(None, ge=-90, le=90), lng: Optional[float] = Form(None, ge=-180, le=180), label: Optional[str] = Form(None, max_length=120),
                  notes: Optional[str] = Form(None, max_length=500), crop_x: Optional[float] = Form(None), crop_y: Optional[float] = Form(None),
                  crop_w: Optional[float] = Form(None), crop_h: Optional[float] = Form(None), user: dict = Depends(rate_limit("soilcolor", 12))):
    if sample_date > date.today() or sample_date < date.today() - timedelta(days=3650):
        raise HTTPException(422, "Sample date must be a real past or current date")
    farm = _own_farm(farm_id, user)
    if q_one("SELECT count(*) AS n FROM soil_samples WHERE user_id=%s", (user["id"],))["n"] >= MAX_SAMPLES_PER_USER:
        raise HTTPException(409, f"You have reached the limit of {MAX_SAMPLES_PER_USER} saved soil samples. Delete older ones first.")
    if file.content_type and file.content_type.lower() not in ("image/jpeg", "image/png", "image/webp", "image/jpg"):
        raise HTTPException(415, "Unsupported file type. Use JPG, PNG or WebP.")
    data = await file.read(sc.MAX_BYTES + 1)
    region = (crop_x, crop_y, crop_w, crop_h) if None not in (crop_x, crop_y, crop_w, crop_h) else None
    try:
        img, mime = sc.decode(data)
        result = sc.analyse(img, region)
        stored, thumb, (w, h) = sc.reencode(img)
    except sc.ImageRejected as e:
        raise HTTPException(422, str(e))
    sid = None
    backend = storage.get_storage()
    loc = {"lat": lat, "lng": lng, "label": label, "source": "entered" if lat is not None else None} if (lat is not None or label) else (
        {"lat": farm["lat"], "lng": farm["lng"], "label": farm["name"], "source": "farm_centroid"} if farm else None)
    key = None
    with transaction() as c:
        row = c.execute("""INSERT INTO soil_samples (user_id, farm_id, sample_date, location, notes, has_image, image_mime, image_bytes, image_width, image_height, image_sha256,
                           storage_backend, detected_color, color_features, image_quality, analysis_method, analysis_version, analysis_region)
                           VALUES (%s,%s,%s,%s,%s,true,'image/jpeg',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                        (user["id"], str(farm["id"]) if farm else None, sample_date, jsonb(loc), notes, len(stored), w, h, sc.sha256(stored), backend.name if backend else "database",
                         jsonb(result["detected_color"]), jsonb(result["color_features"]), jsonb(result["image_quality"]), result["method"], result["version"], jsonb(result["analysis_region"]))).fetchone()
        sid = str(row["id"])
        if backend is None:
            c.execute("INSERT INTO soil_sample_images (sample_id, image, thumbnail) VALUES (%s,%s,%s)", (sid, stored, thumb))
        else:
            key = storage.soil_image_key(sid)
            backend.put(key, stored, "image/jpeg")                  # if this raises, the transaction rolls back
            c.execute("UPDATE soil_samples SET image_key=%s WHERE id=%s", (key, sid))
            c.execute("INSERT INTO soil_sample_images (sample_id, image, thumbnail) VALUES (%s,NULL,%s)", (sid, thumb))
    audit("soil_photo_analysed", str(user["id"]), request, sample_id=sid, quality=result["image_quality"]["level"])
    return _sample_public(q_one("SELECT * FROM soil_samples WHERE id=%s", (sid,)))


@router.get("/soil-color/samples")
def list_samples(limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0), user: dict = Depends(current_user)):
    rows = q_all("""SELECT s.*, f.name AS farm_name, (SELECT r.id FROM crop_recommendations r WHERE r.soil_sample_id=s.id ORDER BY r.created_at DESC LIMIT 1) AS latest_reco
                    FROM soil_samples s LEFT JOIN farms f ON f.id=s.farm_id WHERE s.user_id=%s ORDER BY s.created_at DESC LIMIT %s OFFSET %s""", (user["id"], limit, offset))
    return [{**_sample_public(r), "farm_name": r["farm_name"], "latest_recommendation_id": str(r["latest_reco"]) if r["latest_reco"] else None} for r in rows]


@router.get("/soil-color/samples/{sample_id}")
def get_sample(sample_id: UUID, user: dict = Depends(current_user)):
    s = _own_sample(sample_id, user)
    reco = q_one("SELECT id FROM crop_recommendations WHERE soil_sample_id=%s ORDER BY created_at DESC LIMIT 1", (s["id"],))
    return {**_sample_public(s), "measurements": _measurements(s["id"]), "latest_recommendation_id": str(reco["id"]) if reco else None}


@router.get("/soil-color/samples/{sample_id}/image")
def sample_image(sample_id: UUID, thumb: bool = False, user: dict = Depends(current_user)):
    s = _own_sample(sample_id, user)                                # ownership enforced; images are never public
    if not s["has_image"]:
        raise HTTPException(404, "This sample has no photo")
    row = q_one("SELECT image, thumbnail FROM soil_sample_images WHERE sample_id=%s", (s["id"],))
    data = None
    if thumb and row and row["thumbnail"]:
        data = bytes(row["thumbnail"])
    elif row and row["image"] is not None:
        data = bytes(row["image"])
    elif s["image_key"]:
        st = storage.get_storage()
        try:
            data = st.get(s["image_key"]) if st else None
        except Exception:
            log.exception("soil image read failed")
            raise HTTPException(502, "The stored photo could not be read right now")
    if data is None:
        raise HTTPException(404, "Photo not found")
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=600", "X-Content-Type-Options": "nosniff"})


@router.delete("/soil-color/samples/{sample_id}", status_code=204)
def delete_sample(sample_id: UUID, request: Request, user: dict = Depends(current_user)):
    s = _own_sample(sample_id, user)
    if s["image_key"]:
        try:
            st = storage.get_storage()
            if st:
                st.delete(s["image_key"])
        except Exception:
            log.exception("could not delete stored photo %s", s["image_key"])
    with transaction() as c:                                         # cascades: image, measurements, recommendations
        c.execute("DELETE FROM soil_samples WHERE id=%s AND user_id=%s", (s["id"], user["id"]))
    audit("soil_sample_deleted", str(user["id"]), request, sample_id=str(s["id"]))


# ---------------------------------------------------------------------------------------------- recommendations
class MeasurementIn(BaseModel):
    property: Literal["ph", "ec", "organic_carbon", "nitrogen", "phosphorus", "potassium", "moisture", "texture", "drainage", "depth", "sand", "silt", "clay"]
    value: Optional[float] = None
    text: Optional[str] = Field(None, max_length=30)
    unit: Optional[str] = Field(None, max_length=30)
    source: SourceT = "user_entered"
    date: Optional[date] = None
    note: Optional[str] = Field(None, max_length=200)


class RecoIn(BaseModel):
    sample_id: Optional[UUID] = None
    farm_id: Optional[UUID] = None
    sample_date: Optional[date] = None
    season: Optional[Literal["kharif", "rabi", "summer"]] = None
    irrigation: Optional[Literal["rainfed", "canal", "borewell", "drip", "sprinkler", "tank"]] = None
    rainfall_mm: Optional[float] = Field(None, ge=0, le=6000)
    rainfall_source: Optional[Literal["user_entered", "verified_dataset"]] = None
    mean_temp_c: Optional[float] = Field(None, ge=-10, le=50)
    use_recent_weather: bool = True
    measurements: list[MeasurementIn] = Field(default_factory=list, max_length=20)
    notes: Optional[str] = Field(None, max_length=500)


def _build_soil(items: list[MeasurementIn], default_date: date) -> tuple[dict, list[dict]]:
    """Validates, converts units, keeps provenance. Returns (engine input, rows to store). 'unknown' rows are stored as unknown."""
    soil: dict = {}
    rows: dict[str, dict] = {}
    for m in items:
        if m.property in rows:
            raise HTTPException(422, f"{cr.LABEL[m.property]} was given more than once")
        blank = (m.value is None and not (m.text or "").strip())
        if m.source == "unknown" or blank:
            rows[m.property] = {"property": m.property, "value": None, "text": None, "unit": None, "original_value": None, "original_unit": None, "source": "unknown", "date": None, "note": m.note}
            continue
        try:
            c = cr.canonical(m.property, m.text if m.property in cr.TEXT_PROPS else m.value, m.unit)
        except ValueError as e:
            raise HTTPException(422, str(e))
        rows[m.property] = {"property": m.property, **{k: c[k] for k in ("value", "text", "unit", "original_value", "original_unit")}, "source": m.source, "date": m.date or default_date, "note": m.note}
        soil[m.property] = {"value": c["value"], "text": c["text"], "unit": c["unit"], "source": m.source}
    fr = [soil.get(k) for k in ("sand", "silt", "clay")]
    if all(fr) and sum(f["value"] for f in fr) > 105:
        raise HTTPException(422, "Sand + silt + clay cannot exceed 100 %")
    if "texture" not in soil and all(fr):
        tx = cr.texture_from_fractions(*[f["value"] for f in fr])
        if tx:
            src = fr[0]["source"]
            soil["texture"] = {"value": None, "text": tx, "unit": None, "source": src}
            rows["texture"] = {"property": "texture", "value": None, "text": tx, "unit": None, "original_value": None, "original_unit": None, "source": src, "date": default_date, "note": "Derived from sand / silt / clay"}
    return soil, list(rows.values())


@router.post("/crop-recommendations", status_code=201)
def create_recommendation(body: RecoIn, request: Request, user: dict = Depends(rate_limit("cropreco", 20))):
    rules = cr.load_rules()
    farm = _own_farm(body.farm_id, user)
    sample = _own_sample(body.sample_id, user) if body.sample_id else None
    if sample and farm is None and sample["farm_id"]:
        farm = _own_farm(sample["farm_id"], user)
    sdate = (sample["sample_date"] if sample else body.sample_date) or date.today()
    if sdate > date.today():
        raise HTTPException(422, "Sample date cannot be in the future")
    soil, rows = _build_soil(body.measurements, sdate)
    # ---- context: every value says where it came from
    season = body.season or cr.season_for(sdate, rules)
    irrigation = body.irrigation or (farm["irrigation_type"] if farm else None)
    ctx = {"season": season, "season_source": "user_selected" if body.season else "derived_from_sample_date", "irrigation": irrigation,
           "irrigation_source": "user_selected" if body.irrigation else ("farm_profile" if farm else None),
           "rainfall_mm": body.rainfall_mm, "rainfall_source": (body.rainfall_source or "user_entered") if body.rainfall_mm is not None else None,
           "mean_temp_c": body.mean_temp_c, "mean_temp_source": "user_entered" if body.mean_temp_c is not None else None, "weather_note": None}
    if ctx["mean_temp_c"] is None and body.use_recent_weather and farm:
        wx = _weather(str(farm["id"]))
        if wx:
            ctx.update(mean_temp_c=wx["mean_temp_c"], mean_temp_source=f"observed last {wx['days']} days ({wx['source']})", weather_note=wx["note"])
    color = None
    if sample and sample["detected_color"]:
        dc = sample["detected_color"]; color = {"category": dc["category"], "reliable": bool(dc.get("reliable"))}
    out = cr.evaluate(soil, ctx, color, rules)
    version = cr.ensure_rule_version()
    with transaction() as c:
        if not sample:                                              # a recommendation without a photo is allowed: colour then plays no part
            r = c.execute("""INSERT INTO soil_samples (user_id, farm_id, sample_date, notes, has_image) VALUES (%s,%s,%s,%s,false) RETURNING id""",
                          (user["id"], str(farm["id"]) if farm else None, sdate, body.notes)).fetchone()
            sid = str(r["id"])
        else:
            sid = str(sample["id"])
            if farm and not sample["farm_id"]:
                c.execute("UPDATE soil_samples SET farm_id=%s WHERE id=%s", (str(farm["id"]), sid))
        c.execute("DELETE FROM soil_measurements WHERE soil_sample_id=%s", (sid,))      # the saved set always matches the latest submission
        for m in rows:
            c.execute("""INSERT INTO soil_measurements (soil_sample_id, property_name, property_value, text_value, unit, original_value, original_unit, measurement_source, measurement_date, note)
                         VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", (sid, m["property"], m["value"], m["text"], m["unit"], m["original_value"], m["original_unit"], m["source"], m["date"], m["note"]))
        reco = c.execute("""INSERT INTO crop_recommendations (user_id, soil_sample_id, farm_id, season, context, recommendation_data, agronomic_rule_version, engine_version)
                            VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                         (user["id"], sid, str(farm["id"]) if farm else None, season, jsonb(ctx), jsonb(out), version, out["engine_version"])).fetchone()
    audit("crop_recommendation_created", str(user["id"]), request, recommendation_id=str(reco["id"]), sample_id=sid)
    return _reco_payload(str(reco["id"]), user)


def _reco_payload(rid: str, user: dict) -> dict:
    r = q_one("""SELECT r.*, f.name AS farm_name FROM crop_recommendations r LEFT JOIN farms f ON f.id=r.farm_id WHERE r.id=%s AND r.user_id=%s""", (rid, user["id"]))
    if not r:
        raise HTTPException(404, "Recommendation not found")
    s = q_one("SELECT * FROM soil_samples WHERE id=%s AND user_id=%s", (r["soil_sample_id"], user["id"]))
    rv = q_one("SELECT version, title, review_status FROM agronomic_rule_versions WHERE version=%s", (r["agronomic_rule_version"],))
    return {"id": str(r["id"]), "created_at": r["created_at"].isoformat(), "season": r["season"], "farm_id": str(r["farm_id"]) if r["farm_id"] else None, "farm_name": r["farm_name"],
            "context": r["context"], "sample": _sample_public(s), "measurements": _measurements(s["id"]), "recommendation": r["recommendation_data"],
            "rule_version": rv, "engine_version": r["engine_version"]}


@router.get("/crop-recommendations/history")
def history(limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0), farm_id: Optional[UUID] = None, user: dict = Depends(current_user)):
    sql = """SELECT r.id, r.created_at, r.season, r.farm_id, f.name AS farm_name, r.agronomic_rule_version, r.soil_sample_id, s.sample_date, s.has_image,
                    s.detected_color->>'category' AS color_category, r.recommendation_data->'results' AS results
             FROM crop_recommendations r JOIN soil_samples s ON s.id=r.soil_sample_id LEFT JOIN farms f ON f.id=r.farm_id WHERE r.user_id=%s"""
    p: list = [user["id"]]
    if farm_id:
        sql += " AND r.farm_id=%s"; p.append(str(farm_id))
    rows = q_all(sql + " ORDER BY r.created_at DESC LIMIT %s OFFSET %s", (*p, limit, offset))
    return [{"id": str(r["id"]), "created_at": r["created_at"].isoformat(), "season": r["season"], "farm_id": str(r["farm_id"]) if r["farm_id"] else None, "farm_name": r["farm_name"],
             "sample_id": str(r["soil_sample_id"]), "sample_date": r["sample_date"].isoformat(), "has_image": r["has_image"], "color_category": r["color_category"],
             "rule_version": r["agronomic_rule_version"],
             "top": [{"crop": x["crop"], "name": x["name"], "emoji": x["emoji"], "category": x["category"]} for x in (r["results"] or []) if x["category"] in ("potentially_suitable", "suitable_with_management")][:3]} for r in rows]


@router.get("/crop-recommendations/{rec_id}")
def get_recommendation(rec_id: UUID, user: dict = Depends(current_user)):
    return _reco_payload(str(rec_id), user)


@router.delete("/crop-recommendations/{rec_id}", status_code=204)
def delete_recommendation(rec_id: UUID, request: Request, user: dict = Depends(current_user)):
    with transaction() as c:
        n = c.execute("DELETE FROM crop_recommendations WHERE id=%s AND user_id=%s", (str(rec_id), user["id"])).rowcount
    if not n:
        raise HTTPException(404, "Recommendation not found")
    audit("crop_recommendation_deleted", str(user["id"]), request, recommendation_id=str(rec_id))
