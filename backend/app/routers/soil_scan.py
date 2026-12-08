"""Soil Intelligence 2.0 API (/api/soil/*): overview, photo scanner, farmer field questions, observation history and comparison.

Reuses the existing photo analysis (soil_image_service) and adds visible-surface screening (soil_surface). Every query is scoped to the
signed-in user. Poor photos are NOT saved: the farmer is asked to retake. Nothing here measures pH, nutrients, salinity or moisture."""
from __future__ import annotations

import asyncio
import base64
import logging
import math
from datetime import date
from typing import Optional
from uuid import UUID

import cv2
import numpy as np
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from psycopg.types.json import Jsonb
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from ..audit import audit
from ..db import q_all, q_one, q_exec
from ..deps import current_user, rate_limit
from ..services import soil_color as sc, soil_image_service as img_svc, soil_scan, soil_surface

log = logging.getLogger("agriagent.soilscan")
router = APIRouter(prefix="/api/soil", tags=["soil-scan"])
IMG_TYPES = {"image/jpeg", "image/jpg", "image/png", "image/webp"}
ORD = {"none_seen": 0, "few": 1, "some": 2, "many": 3}


def _farm(farm_id: UUID, user: dict) -> dict:
    f = q_one("SELECT id, name, crop_type, area_ha, irrigation_type, ST_Y(ST_Centroid(boundary)) AS lat, ST_X(ST_Centroid(boundary)) AS lng FROM farms WHERE id=%s AND user_id=%s", (str(farm_id), user["id"]))
    if not f:
        raise HTTPException(404, "Farm not found")
    return f


def _analyse(data: bytes, region) -> dict:
    """Photo analysis + surface screening, run in a worker thread."""
    photo = img_svc.analyse_photo(data, region)
    img, _ = sc.decode(data)
    work = img.copy(); work.thumbnail((640, 640))
    bgr = cv2.cvtColor(np.asarray(work), cv2.COLOR_RGB2BGR)
    mask, _ = img_svc._soil_mask(bgr)
    if photo["quality"]["suitable_for_analysis"]:
        surface = soil_surface.screen(bgr, mask)
    else:
        surface = soil_surface.screen(bgr, np.zeros(mask.shape, bool))     # nothing is screened on a photo that failed the quality check
    return {"photo": photo, "surface": surface, "report": soil_scan.build(photo, surface), "bgr_shape": bgr.shape[:2]}


def _row_public(r: dict, thumb: bool = False) -> dict:
    out = {"id": str(r["id"]), "farm_id": str(r["farm_id"]), "kind": r["kind"], "observed_on": r["observed_on"].isoformat(), "sampling_spot": r["sampling_spot"], "notes": r["notes"],
           "quality_level": r["quality_level"], "model_version": r["model_version"], "created_at": r["created_at"].isoformat(), "analysis": r["analysis"]}
    if thumb and r.get("thumbnail"):
        out["thumbnail"] = "data:image/jpeg;base64," + base64.b64encode(bytes(r["thumbnail"])).decode()
    return out


@router.post("/scan", status_code=201)
async def scan(request: Request, file: UploadFile = File(...), farm_id: UUID = Form(...), sample_date: Optional[date] = Form(None), sampling_spot: Optional[str] = Form(None),
               notes: Optional[str] = Form(None), crop_x: Optional[float] = Form(None), crop_y: Optional[float] = Form(None), crop_w: Optional[float] = Form(None), crop_h: Optional[float] = Form(None),
               user: dict = Depends(rate_limit("soilscan", 12))):
    farm = _farm(farm_id, user)
    if file.content_type and file.content_type.lower() not in IMG_TYPES:
        raise HTTPException(415, "Unsupported file type. Use JPG, PNG or WebP.")
    data = await file.read(sc.MAX_BYTES + 1)
    if not data:
        raise HTTPException(422, "The file is empty.")
    d = sample_date or date.today()
    if d > date.today():
        raise HTTPException(422, "The photo date cannot be in the future.")
    if sampling_spot and len(sampling_spot) > 120 or notes and len(notes) > 500:
        raise HTTPException(422, "Sampling spot is limited to 120 characters and notes to 500.")
    region = (crop_x, crop_y, crop_w, crop_h) if None not in (crop_x, crop_y, crop_w, crop_h) else None
    try:
        res = await asyncio.wait_for(run_in_threadpool(_analyse, data, region), 90)
    except sc.ImageRejected as e:
        raise HTTPException(422, str(e))
    except asyncio.TimeoutError:
        raise HTTPException(504, "The analysis took too long. Try a smaller or clearer photo.")
    photo, surface, report = res["photo"], res["surface"], res["report"]
    out = {"farm": {"id": str(farm["id"]), "name": farm["name"]}, "saved": False, "observation_id": None, "report": report, "quality": photo["quality"], "surface": surface,
           "colour": {"category": photo["visual_category"], "hex": photo["detected_color"]["hex"], "lab": photo["detected_color"]["lab"], "reliable": photo["detected_color"]["reliable"]},
           "wetness": photo["visible_wetness"], "soil_type_model": photo["soil_type_model"]}
    if report["retake"]:
        return out                                                      # not saved: a poor photo must not enter the history
    kept, thumb, _ = sc.reencode(sc.decode(data)[0])
    analysis = {"report": report, "quality": photo["quality"], "surface": surface, "colour": out["colour"], "wetness": photo["visible_wetness"], "segmentation": photo["segmentation"], "plant_material": photo["plant_material"],
                "versions": {"photo": photo["service_version"], "colour": photo["color_version"], "surface": surface["version"]}}
    row = q_one("INSERT INTO soil_observations (user_id, farm_id, kind, observed_on, sampling_spot, notes, analysis, quality_level, model_version, image_sha256, thumbnail) "
                "VALUES (%s,%s,'photo',%s,%s,%s,%s,%s,NULL,%s,%s) RETURNING id",
                (user["id"], str(farm["id"]), d, (sampling_spot or "").strip() or None, (notes or "").strip() or None, Jsonb(analysis), photo["quality"]["level"], sc.sha256(data), thumb))
    audit("soil_scan_saved", str(user["id"]), request, observation_id=str(row["id"]), quality=photo["quality"]["level"])
    out["saved"] = True; out["observation_id"] = str(row["id"])
    return out


class FieldIn(BaseModel):
    farm_id: UUID
    answers: dict
    observed_on: Optional[date] = None


@router.post("/field-assessment", status_code=201)
def field_assessment(body: FieldIn, request: Request, user: dict = Depends(rate_limit("soilscan", 20))):
    _farm(body.farm_id, user)
    d = body.observed_on or date.today()
    if d > date.today():
        raise HTTPException(422, "The date cannot be in the future.")
    try:
        rep = soil_scan.field_report(body.answers)
    except soil_scan.BadAnswers as e:
        raise HTTPException(422, str(e))
    row = q_one("INSERT INTO soil_observations (user_id, farm_id, kind, observed_on, analysis) VALUES (%s,%s,'field_questions',%s,%s) RETURNING id", (user["id"], str(body.farm_id), d, Jsonb(rep)))
    audit("soil_field_assessment_saved", str(user["id"]), request, observation_id=str(row["id"]))
    return {"saved": True, "observation_id": str(row["id"]), "report": rep}


@router.get("/questions")
def questions(user: dict = Depends(current_user)):
    return {"questions": [{"key": k, "en": v["en"], "kn": v["kn"]} for k, v in soil_scan.QUESTIONS.items()], "answers": ["yes", "no", "unsure"],
            "texture_feel": ["sandy", "sticky", "neither", "unsure"]}


@router.get("/observations")
def observations(farm_id: UUID = Query(...), limit: int = Query(30, ge=1, le=100), user: dict = Depends(current_user)):
    _farm(farm_id, user)
    rows = q_all("SELECT * FROM soil_observations WHERE farm_id=%s AND user_id=%s ORDER BY observed_on DESC, created_at DESC LIMIT %s", (str(farm_id), user["id"], limit))
    return [_row_public(r, thumb=True) for r in rows]


@router.delete("/observations/{oid}", status_code=204)
def delete_observation(oid: UUID, request: Request, user: dict = Depends(current_user)):
    if not q_exec("DELETE FROM soil_observations WHERE id=%s AND user_id=%s", (str(oid), user["id"])):
        raise HTTPException(404, "Observation not found")
    audit("soil_observation_deleted", str(user["id"]), request, observation_id=str(oid))


def _delta_e(a: list, b: list) -> float:
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


@router.get("/observations/compare")
def compare(a: UUID = Query(...), b: UUID = Query(...), user: dict = Depends(current_user)):
    rows = [q_one("SELECT * FROM soil_observations WHERE id=%s AND user_id=%s", (str(i), user["id"])) for i in (a, b)]
    if not all(rows):
        raise HTTPException(404, "Observation not found")
    if rows[0]["farm_id"] != rows[1]["farm_id"]:
        raise HTTPException(422, "Both observations must be from the same farm.")
    if any(r["kind"] != "photo" for r in rows):
        raise HTTPException(422, "Only photo observations can be compared.")
    old, new = sorted(rows, key=lambda r: (r["observed_on"], r["created_at"]))
    A, B = old["analysis"], new["analysis"]
    reasons: list[dict] = []
    def why(code, en, kn): reasons.append({"code": code, "en": en, "kn": kn})
    if "good" not in (old["quality_level"], ) or new["quality_level"] != "good":
        why("quality", "At least one photo is not of good quality, so small differences may only come from the photo.", "ಕನಿಷ್ಠ ಒಂದು ಫೋಟೋ ಉತ್ತಮ ಗುಣಮಟ್ಟದ್ದಲ್ಲ; ಸಣ್ಣ ವ್ಯತ್ಯಾಸಗಳು ಫೋಟೋದಿಂದಲೇ ಬಂದಿರಬಹುದು.")
    if (A["wetness"]["cue"] != B["wetness"]["cue"]):
        why("wetness", "One photo looks wetter than the other. Wet soil looks darker and smoother, so colour and surface are not directly comparable.", "ಒಂದು ಫೋಟೋ ಇನ್ನೊಂದಕ್ಕಿಂತ ಹೆಚ್ಚು ಒದ್ದೆಯಾಗಿ ಕಾಣುತ್ತದೆ. ಒದ್ದೆ ಮಣ್ಣು ಗಾಢವಾಗಿ ಕಾಣುತ್ತದೆ, ಆದ್ದರಿಂದ ಬಣ್ಣ ಮತ್ತು ಮೇಲ್ಮೈಯನ್ನು ನೇರವಾಗಿ ಹೋಲಿಸಲಾಗದು.")
    if (old["sampling_spot"] or "").strip().lower() != (new["sampling_spot"] or "").strip().lower() or not old["sampling_spot"]:
        why("spot", "The sampling spot is missing or different. Photos from different spots can differ for natural reasons.", "ಮಾದರಿ ಸ್ಥಳ ಇಲ್ಲ ಅಥವಾ ಬೇರೆ. ಬೇರೆ ಸ್ಥಳಗಳ ಫೋಟೋಗಳು ಸಹಜವಾಗಿಯೇ ಭಿನ್ನವಾಗಿರಬಹುದು.")
    de = _delta_e(A["colour"]["lab"], B["colour"]["lab"])
    changes: list[dict] = []
    if de >= 8:
        changes.append({"feature": "colour", "change": "different", "en": "The dominant soil colour looks different between the two photos.", "kn": "ಎರಡು ಫೋಟೋಗಳ ನಡುವೆ ಮುಖ್ಯ ಮಣ್ಣಿನ ಬಣ್ಣ ಭಿನ್ನವಾಗಿ ಕಾಣುತ್ತದೆ."})
    names = {"cracks": ("visible cracks", "ಕಾಣುವ ಬಿರುಕುಗಳು"), "coarse_fragments": ("stone-like pieces", "ಕಲ್ಲಿನಂತಹ ತುಂಡುಗಳು"), "pale_patches": ("pale patches", "ತಿಳಿ ಚುಕ್ಕೆಗಳು")}
    for k, (en, kn) in names.items():
        la, lb = A["surface"]["features"][k]["level"], B["surface"]["features"][k]["level"]
        if la not in ORD or lb not in ORD or la == lb:
            continue
        up = ORD[lb] > ORD[la]
        changes.append({"feature": k, "change": "more_visible" if up else "less_visible", "from": la, "to": lb,
                        "en": f"{en.capitalize()}: {la.replace('_', ' ')} -> {lb.replace('_', ' ')}.", "kn": f"{kn}: {soil_scan.LEVEL_TXT[la]['kn']} -> {soil_scan.LEVEL_TXT[lb]['kn']}."})
    comparable = not reasons
    note = {"en": "A difference between photos does not mean the soil has got worse. Check the field and, if needed, test the soil.", "kn": "ಫೋಟೋಗಳ ನಡುವಿನ ವ್ಯತ್ಯಾಸ ಎಂದರೆ ಮಣ್ಣು ಹಾಳಾಗಿದೆ ಎಂದಲ್ಲ. ಜಮೀನನ್ನು ಪರಿಶೀಲಿಸಿ, ಅಗತ್ಯವಿದ್ದರೆ ಮಣ್ಣನ್ನು ಪರೀಕ್ಷಿಸಿ."}
    return {"earlier": _row_public(old, True), "later": _row_public(new, True), "colour_delta_e": round(de, 1), "comparable": comparable, "caveats": reasons, "changes": changes,
            "suggest_field_check": comparable and any(c["change"] == "more_visible" for c in changes), "note": note,
            "status": "prototype_unvalidated"}


TEST_COLS = {"ph": "ph", "moisture": "moisture_pct", "organic_carbon": "organic_carbon_pct", "nitrogen": "nitrogen_kg_ha", "phosphorus": "phosphorus_kg_ha", "potassium": "potassium_kg_ha"}


def _latest_test(farm_id: str, col: str) -> Optional[dict]:
    r = q_one(f"SELECT {col} AS v, tested_on, source_type, lab_name FROM soil_tests WHERE farm_id=%s AND {col} IS NOT NULL ORDER BY tested_on DESC, created_at DESC LIMIT 1", (farm_id,))
    return {"value": r["v"], "date": r["tested_on"].isoformat(), "source": r["source_type"], "lab": r["lab_name"]} if r else None


@router.get("/overview")
def overview(farm_id: UUID = Query(...), user: dict = Depends(current_user)):
    farm = _farm(farm_id, user); fid = str(farm["id"])
    photo = q_one("SELECT * FROM soil_observations WHERE farm_id=%s AND user_id=%s AND kind='photo' ORDER BY observed_on DESC, created_at DESC LIMIT 1", (fid, user["id"]))
    field = q_one("SELECT * FROM soil_observations WHERE farm_id=%s AND user_id=%s AND kind='field_questions' ORDER BY observed_on DESC, created_at DESC LIMIT 1", (fid, user["id"]))
    tests = {k: _latest_test(fid, c) for k, c in TEST_COLS.items()}
    n_tests = q_one("SELECT count(*) AS n, max(tested_on) AS last FROM soil_tests WHERE farm_id=%s", (fid,))
    st: dict[str, dict] = {}
    NM = {"state": "not_measured"}
    seen: list[str] = []
    if photo:
        feats = photo["analysis"]["surface"]["features"]
        seen = [k for k, f in feats.items() if f["level"] in ORD and ORD[f["level"]] >= 1]
        strong = [k for k, f in feats.items() if f["level"] in ORD and ORD[f["level"]] >= 2]
        st["soil_colour"] = {"state": "observed", "label": photo["analysis"]["colour"]["category"]["label"], "label_kn": photo["analysis"]["colour"]["category"].get("label_kn"), "hex": photo["analysis"]["colour"]["hex"], "date": photo["observed_on"].isoformat(), "source": "photo"}
        st["surface"] = {"state": "potential_concern" if strong else "observed", "visible": seen, "date": photo["observed_on"].isoformat(), "source": "photo"}
        st["visual_condition"] = {"state": "potential_concern" if strong else "observed", "date": photo["observed_on"].isoformat(), "source": "photo", "note": "Visible features only; this is not a health score."}
    else:
        st["soil_colour"] = {**NM, "note": "Not assessed. Scan your soil to begin."}; st["surface"] = dict(st["soil_colour"]); st["visual_condition"] = dict(st["soil_colour"])
    st["moisture"] = {"state": "measured", **tests["moisture"]} if tests["moisture"] else {**NM, "note": "No moisture measurement or sensor reading saved."}
    st["ph"] = {"state": "measured", **tests["ph"]} if tests["ph"] else {**NM, "note": "pH needs a test. It cannot be read from a photo."}
    nut = {k: tests[k] for k in ("nitrogen", "phosphorus", "potassium", "organic_carbon") if tests[k]}
    st["nutrients"] = {"state": "measured", "values": nut} if nut else {**NM, "note": "Nutrients need a laboratory test."}
    reported_salt = bool(field and field["analysis"]["answers"].get("salt_patches") == "yes")
    st["salinity"] = {"state": "potential_concern", "source": "farmer_reported", "note": "You reported salt-like patches. Not measured; test EC.", "date": field["observed_on"].isoformat()} if reported_salt else {**NM, "note": "Salinity needs an EC test."}
    st["soil_tests"] = {"state": "measured" if n_tests["n"] else "not_measured", "count": int(n_tests["n"]), "last_test": n_tests["last"].isoformat() if n_tests["last"] else None}
    nxt: list[dict] = []
    if not photo:
        nxt.append({"code": "scan", "en": "Scan your soil with a photo.", "kn": "ಫೋಟೋ ಮೂಲಕ ನಿಮ್ಮ ಮಣ್ಣನ್ನು ಸ್ಕ್ಯಾನ್ ಮಾಡಿ."})
    if not field:
        nxt.append({"code": "questions", "en": "Answer a few simple questions about your field.", "kn": "ನಿಮ್ಮ ಜಮೀನಿನ ಬಗ್ಗೆ ಕೆಲವು ಸರಳ ಪ್ರಶ್ನೆಗಳಿಗೆ ಉತ್ತರಿಸಿ."})
    if not n_tests["n"]:
        nxt.append({"code": "test", "en": "Get a soil test to learn pH and nutrients.", "kn": "pH ಮತ್ತು ಪೋಷಕಾಂಶ ತಿಳಿಯಲು ಮಣ್ಣು ಪರೀಕ್ಷೆ ಮಾಡಿಸಿ."})
    if photo and seen:
        nxt.append({"code": "inspect", "en": "Inspect the visible features from your last scan in the field.", "kn": "ನಿಮ್ಮ ಕೊನೆಯ ಸ್ಕ್ಯಾನ್‌ನಲ್ಲಿ ಕಂಡ ಅಂಶಗಳನ್ನು ಜಮೀನಿನಲ್ಲಿ ಪರಿಶೀಲಿಸಿ."})
    recent = q_all("SELECT id, kind, observed_on, quality_level, created_at, sampling_spot, notes, analysis, farm_id, model_version FROM soil_observations WHERE farm_id=%s AND user_id=%s ORDER BY observed_on DESC, created_at DESC LIMIT 5", (fid, user["id"]))
    return {"farm": {"id": fid, "name": farm["name"], "crop": farm["crop_type"], "area_ha": farm["area_ha"], "irrigation": farm["irrigation_type"], "lat": farm["lat"], "lng": farm["lng"]}, "status": st, "next_actions": nxt,
            "recent": [{**_row_public(r), "analysis": {"report": {"summary": (r["analysis"].get("report") or {}).get("summary")}} if r["kind"] == "photo" else {"note": r["analysis"].get("note")}} for r in recent],
            "legend": {"observed": "Seen in a photo (not a verdict)", "potential_concern": "Worth checking in the field", "measured": "From a test, sensor or your entry, with date and source", "not_measured": "No data. Never treated as zero or as healthy"}}
