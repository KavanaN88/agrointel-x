"""AI soil analysis API (/api/soil/*): photo analysis, laboratory report scanning, validation, farmer-confirmed save, crop recommendation.

Heavy image / OCR work runs in a worker thread (never on the event loop) and under a time limit. Uploads are validated by their real
content, never executed, never given a user-controlled path, and not kept unless the farmer asks (keep_file)."""
from __future__ import annotations

import asyncio
import logging
from datetime import date
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from ..audit import audit
from ..cloud import storage
from ..config import settings
from ..db import q_all, q_one, transaction
from ..deps import current_user, rate_limit
from ..soil_schemas import ApplyIn, RecommendIn, ValidateIn
from ..services import soil_analysis_service as svc, soil_color as sc, soil_image_service as img_svc, soil_report_ocr_service as ocr
from ..services import soil_validation_service as val
from . import soil_color as soil_color_router

log = logging.getLogger("agriagent.soilapi")
router = APIRouter(prefix="/api/soil", tags=["soil-analysis"])
ANALYSIS_TIMEOUT_S = 120
IMG_TYPES = {"image/jpeg", "image/jpg", "image/png", "image/webp"}
REPORT_TYPES = IMG_TYPES | {"application/pdf"}
DISCLAIMERS = [
    "Soil colour and surface appearance are visual cues only. They do not establish soil type, fertility, pH, salinity, nutrients or moisture.",
    "Values from a laboratory report are only as good as the scan and the report. Check every value against the original before saving.",
    "No machine-learning soil model is installed, so nothing is predicted by a model.",
]


def _own_farm(farm_id: Optional[UUID], user: dict) -> Optional[dict]:
    if farm_id is None:
        return None
    f = q_one("SELECT *, ST_Y(ST_Centroid(boundary)) AS lat, ST_X(ST_Centroid(boundary)) AS lng FROM farms WHERE id=%s AND user_id=%s", (str(farm_id), user["id"]))
    if not f:
        raise HTTPException(404, "Farm not found")
    return f


def _own_analysis(aid: UUID, user: dict) -> dict:
    r = q_one("SELECT * FROM soil_analyses WHERE id=%s AND user_id=%s", (str(aid), user["id"]))
    if not r:
        raise HTTPException(404, "Analysis not found")
    return r


def _public(r: dict) -> dict:
    return {"analysis_id": str(r["id"]), "kind": r["kind"], "status": r["status"], "farm_id": str(r["farm_id"]) if r["farm_id"] else None, "created_at": r["created_at"].isoformat(),
            "confirmed_at": r["confirmed_at"].isoformat() if r["confirmed_at"] else None, "file_kept": bool(r["storage_backend"]), "soil_sample_id": str(r["soil_sample_id"]) if r["soil_sample_id"] else None,
            "model_version": r["model_version"], **{k: v for k, v in r["analysis"].items()}}


async def _run(fn, *a):
    try:
        return await asyncio.wait_for(run_in_threadpool(fn, *a), ANALYSIS_TIMEOUT_S)
    except asyncio.TimeoutError:
        raise HTTPException(504, "The analysis took too long. Try a smaller or clearer file.")


def _parameter_units() -> list[dict]:
    from app.services.crop_reco import UNITS
    return [{"parameter": a, "label": svc.LABELS[a], "unit": (UNITS.get(k) or {}).get("unit"), "allowed_units": list((UNITS.get(k) or {}).get("units") or {})} for a, k in val.API_TO_KEY.items()]


@router.get("/config")
def config(user: dict = Depends(current_user)):
    return {"limits": {"image_max_mb": settings.soil_image_max_mb, "report_max_mb": settings.soil_report_max_mb, "report_max_pages": settings.soil_report_max_pages},
            "image_types": ["image/jpeg", "image/png", "image/webp"], "report_types": ["application/pdf", "image/jpeg", "image/png", "image/webp"],
            "ocr": ocr.ocr_status(), "soil_type_model": img_svc.ModelRegistry.status(), "retention_days": settings.soil_analysis_retention_days,
            "sources": [{"key": k, "label": v} for k, v in val.SOURCE_LABEL.items()], "parameters": _parameter_units(),
            "disclaimers": DISCLAIMERS}


@router.post("/analyze-image", status_code=201)
async def analyze_image(request: Request, file: UploadFile = File(...), farm_id: Optional[UUID] = Form(None), keep_file: bool = Form(False),
                        crop_x: Optional[float] = Form(None), crop_y: Optional[float] = Form(None), crop_w: Optional[float] = Form(None), crop_h: Optional[float] = Form(None),
                        user: dict = Depends(rate_limit("soilai", 12))):
    farm = _own_farm(farm_id, user)
    if file.content_type and file.content_type.lower() not in IMG_TYPES:
        raise HTTPException(415, "Unsupported file type. Use JPG, PNG or WebP.")
    data = await file.read(sc.MAX_BYTES + 1)
    if not data:
        raise HTTPException(422, "The file is empty.")
    region = (crop_x, crop_y, crop_w, crop_h) if None not in (crop_x, crop_y, crop_w, crop_h) else None
    try:
        photo = await _run(img_svc.analyse_photo, data, region)
    except sc.ImageRejected as e:
        raise HTTPException(422, str(e))
    built = svc.from_photo(photo)
    params, res = svc.validate_params(built["parameters"])
    analysis = {"parameters": params, "visual": built["visual"], "issues": res["issues"]}
    kept = sc.reencode(sc.decode(data)[0])[0] if keep_file else None          # re-encoded copy: metadata (EXIF / GPS) removed
    try:
        svc.purge_stale()
    except Exception:
        log.exception("purge failed")
    aid = svc.save_analysis(str(user["id"]), str(farm["id"]) if farm else None, "image", photo["mime"], len(data), sc.sha256(data), None, analysis,
                            {"service_version": photo["service_version"], "color_method": photo["color_method"]}, kept)
    audit("soil_image_analysed", str(user["id"]), request, analysis_id=aid, quality=photo["quality"]["level"])
    return {"analysis_id": aid, "kind": "image", "status": "analysed", **analysis, "existing": svc.existing_values(farm), "disclaimers": DISCLAIMERS,
            "unsupported_from_photo": "pH, EC, organic carbon, N, P, K, moisture %, sand/silt/clay, texture class and drainage cannot be measured from a photograph and are returned as Unknown."}


@router.post("/analyze-report", status_code=201)
async def analyze_report(request: Request, file: UploadFile = File(...), farm_id: Optional[UUID] = Form(None), keep_file: bool = Form(False),
                         user: dict = Depends(rate_limit("soilai", 12))):
    farm = _own_farm(farm_id, user)
    if file.content_type and file.content_type.lower() not in REPORT_TYPES:
        raise HTTPException(415, "Unsupported file type. Use PDF, JPG, PNG or WebP.")
    limit = settings.soil_report_max_mb * 1024 * 1024
    data = await file.read(limit + 1)
    try:
        parsed = await _run(ocr.scan, data)
    except ocr.ReportRejected as e:
        raise HTTPException(422, str(e))
    except ocr.OcrUnavailable as e:
        raise HTTPException(503, str(e))
    except ocr.OcrFailed as e:
        raise HTTPException(502, str(e))
    built = svc.from_report(parsed)
    params, res = svc.validate_params(built["parameters"])
    analysis = {"parameters": params, "metadata": built["metadata"], "not_equivalent": built["not_equivalent"], "warnings": built["warnings"], "extraction": built["extraction"], "issues": res["issues"]}
    mime = "application/pdf" if parsed["extraction"]["kind"] == "pdf" else "image"
    try:
        svc.purge_stale()
    except Exception:
        log.exception("purge failed")
    aid = svc.save_analysis(str(user["id"]), str(farm["id"]) if farm else None, "report", mime, len(data), sc.sha256(data), parsed["extraction"]["page_count"], analysis,
                            {"parser_version": parsed["parser_version"], **parsed["extraction"]}, data if keep_file else None)
    audit("soil_report_analysed", str(user["id"]), request, analysis_id=aid, fields=sum(1 for p in params if p["status"] != "unknown"))
    return {"analysis_id": aid, "kind": "report", "status": "analysed", **analysis, "existing": svc.existing_values(farm), "disclaimers": DISCLAIMERS}


@router.post("/validate-measurements")
def validate_measurements(body: ValidateIn, user: dict = Depends(current_user)):
    return val.validate([m.model_dump() for m in body.measurements])


@router.post("/apply-analysis", status_code=201)
def apply_analysis(body: ApplyIn, request: Request, user: dict = Depends(current_user)):
    if not body.confirm:
        raise HTTPException(422, "Confirmation is required: review the values and confirm before saving.")
    farm = _own_farm(body.farm_id, user)
    row = _own_analysis(body.analysis_id, user) if body.analysis_id else None
    if row and row["status"] == "confirmed":
        raise HTTPException(409, "This analysis was already confirmed and saved.")
    if row and row["farm_id"] and str(row["farm_id"]) != str(farm["id"]):
        raise HTTPException(422, "This analysis belongs to a different farm.")
    try:
        out = svc.apply(user, farm, body, row)
    except ValueError as e:
        raise HTTPException(422, str(e))
    if not out["ok"]:
        raise HTTPException(409 if out.get("conflict") else 422, {"message": "Some values need to be corrected." if not out.get("conflict") else "Conflicting values: choose one value per parameter.", "validation": out["validation"]})
    tests = q_all("SELECT * FROM soil_tests WHERE id = ANY(%s::uuid[]) AND user_id=%s", (out["soil_test_ids"], user["id"])) if out["soil_test_ids"] else []
    audit("soil_analysis_applied", str(user["id"]), request, farm_id=str(farm["id"]), analysis_id=str(body.analysis_id) if body.analysis_id else None, parameters=out["saved_parameters"])
    return {"saved": True, "farm_id": str(farm["id"]), "analysis_id": str(body.analysis_id) if body.analysis_id else None, "soil_sample_id": out["soil_sample_id"],
            "soil_tests": [{k: (v.isoformat() if hasattr(v, "isoformat") else (str(v) if k.endswith("id") else v)) for k, v in t.items()} for t in tests],
            "saved_parameters": out["saved_parameters"], "not_saved_as_tests": out["not_saved_as_tests"], "warnings": [i for i in out["validation"]["issues"] if i["severity"] == "warning"]}


@router.post("/recommend-crops", status_code=201)
def recommend_crops(body: RecommendIn, request: Request, user: dict = Depends(rate_limit("cropreco", 20))):
    items = []
    for m in body.measurements:
        if m.source in ("unknown", "preliminary_image_analysis"):
            continue
        key = val.API_TO_KEY[m.parameter]
        items.append(soil_color_router.MeasurementIn(property=key, value=m.value, text=m.text, unit=m.unit, source=val.TO_ENGINE_SOURCE[m.source], date=m.measured_at))
    reco = soil_color_router.RecoIn(sample_id=body.sample_id, farm_id=body.farm_id, season=body.season, irrigation=body.irrigation, rainfall_mm=body.rainfall_mm,
                                    rainfall_source="user_entered" if body.rainfall_mm is not None else None, mean_temp_c=body.mean_temp_c, measurements=items)
    out = soil_color_router.create_recommendation(reco, request, user)
    rec = out["recommendation"]
    est = [m.parameter for m in body.measurements if m.source in ("validated_ml_prediction", "external_database")]
    out["evidence_note"] = ("Preliminary: " if rec["completeness"]["level"] != "high" else "") + \
        f"{rec['completeness']['count']} of {rec['completeness']['of']} soil inputs were provided." + (f" Estimated (not measured): {', '.join(est)}." if est else "") + \
        " Soil colour was used only as a weak hint. The rule set is an unreviewed starter dataset."
    return out


@router.get("/analyses")
def list_analyses(limit: int = Query(20, ge=1, le=100), farm_id: Optional[UUID] = None, user: dict = Depends(current_user)):
    sql = "SELECT id, kind, status, farm_id, created_at, confirmed_at, storage_backend, soil_sample_id, model_version, analysis FROM soil_analyses WHERE user_id=%s"
    p: list = [user["id"]]
    if farm_id:
        sql += " AND farm_id=%s"; p.append(str(farm_id))
    rows = q_all(sql + " ORDER BY created_at DESC LIMIT %s", (*p, limit))
    return [{"analysis_id": str(r["id"]), "kind": r["kind"], "status": r["status"], "farm_id": str(r["farm_id"]) if r["farm_id"] else None, "created_at": r["created_at"].isoformat(),
             "confirmed_at": r["confirmed_at"].isoformat() if r["confirmed_at"] else None, "file_kept": bool(r["storage_backend"]),
             "values_found": sum(1 for x in r["analysis"].get("parameters", []) if x["status"] != "unknown"),
             "lab_name": (r["analysis"].get("metadata") or {}).get("lab_name")} for r in rows]


@router.get("/analyses/{analysis_id}")
def get_analysis(analysis_id: UUID, user: dict = Depends(current_user)):
    r = _own_analysis(analysis_id, user)
    vals = q_all("SELECT parameter, source, status, final_value, final_text, final_unit, farmer_corrected, confirmed FROM soil_analysis_values WHERE analysis_id=%s", (str(r["id"]),))
    return {**_public(r), "saved_values": vals}


@router.delete("/analyses/{analysis_id}", status_code=204)
def delete_analysis(analysis_id: UUID, request: Request, user: dict = Depends(current_user)):
    r = _own_analysis(analysis_id, user)
    if r["file_key"]:
        try:
            st = storage.get_storage()
            if st:
                st.delete(r["file_key"])
        except Exception:
            log.exception("could not delete stored upload")
    with transaction() as c:
        c.execute("DELETE FROM soil_analyses WHERE id=%s AND user_id=%s", (str(r["id"]), user["id"]))
    audit("soil_analysis_deleted", str(user["id"]), request, analysis_id=str(r["id"]))
