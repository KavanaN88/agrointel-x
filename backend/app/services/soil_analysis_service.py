"""Common soil analysis service: turns photo results, report extractions, sensor readings and (future) validated model outputs into one
list of the 12 soil-form parameters, each with value, unit, source, confidence, status, explanation, validation status and
whether the farmer must confirm it. It also persists analyses and applies farmer-confirmed results.

Measurement sources are pluggable (see SOURCES / register_source): a new sensor, laboratory API or validated model only has to return
`Measurement` dicts. The router never needs to change."""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Callable, Optional

from ..config import settings
from ..db import jsonb, q_all, q_one, transaction
from . import crop_reco as cr, soil_color as sc, soil_context
from . import soil_validation_service as val
from .soil_validation_service import API_TO_KEY, FORM_ORDER, KEY_TO_API, SOURCE_LABEL

log = logging.getLogger("agriagent.soilanalysis")

LABELS = {a: cr.LABEL[k] for a, k in API_TO_KEY.items()}
PHOTO_WHY = {
    "soil_ph": "pH cannot be read from a photograph. Use a pH meter or a laboratory soil test.",
    "salinity_ec": "Salinity (EC) cannot be read from a photograph. Use an EC meter or a laboratory test.",
    "organic_carbon": "Organic carbon cannot be calculated from how dark the soil looks. Use a laboratory test.",
    "available_nitrogen": "Available nitrogen needs a laboratory test; a photograph cannot show it.",
    "available_phosphorus": "Available phosphorus needs a laboratory test; a photograph cannot show it.",
    "available_potassium": "Available potassium needs a laboratory test; a photograph cannot show it.",
    "soil_moisture": "A photograph can only suggest visible wetness; it cannot give a moisture percentage. Use a soil moisture sensor or an oven-dry test.",
    "sand_percentage": "Sand percentage needs a particle-size analysis in a laboratory; it cannot be measured from an ordinary photograph.",
    "silt_percentage": "Silt percentage needs a particle-size analysis in a laboratory; it cannot be measured from an ordinary photograph.",
    "clay_percentage": "Clay percentage needs a particle-size analysis in a laboratory; it cannot be measured from an ordinary photograph.",
    "texture_class": "Texture class needs sand, silt and clay measurements (or a validated model). No validated model is installed, so it stays Unknown.",
    "drainage": "Drainage cannot be judged from a photograph. Use field observation (how long water stands after rain) or a soil survey.",
}

# ------------------------------------------------------------------------------------------- pluggable measurement sources
Measurement = dict            # {"parameter","value","text","unit","source","confidence","method","origin","measured_at","calibration"}
SOURCES: dict[str, Callable[..., list[Measurement]]] = {}


def register_source(name: str, provider: Callable[..., list[Measurement]]) -> None:
    """Add a new measurement source (sensor, laboratory API, validated model). `provider(farm=..., **kw)` returns Measurement dicts."""
    SOURCES[name] = provider


def _existing_provider(farm: Optional[dict] = None, **_) -> list[Measurement]:
    """Values the platform already holds for this farm (recorded soil tests incl. sensors, the farm profile, SoilGrids model)."""
    if not farm:
        return []
    out = []
    for p in soil_context.prefill(farm):
        api = KEY_TO_API.get(p["property"])
        if not api:
            continue
        out.append({"parameter": api, "value": p.get("value"), "text": p.get("text"), "unit": cr.UNITS.get(p["property"], {}).get("unit"),
                    "source": val.FROM_ENGINE_SOURCE.get(p["source"], "unknown"), "confidence": None, "method": None, "origin": p["origin"], "measured_at": p.get("date")})
    return out


register_source("existing_records", _existing_provider)


def existing_values(farm: Optional[dict]) -> list[Measurement]:
    out: list[Measurement] = []
    for name, prov in SOURCES.items():
        try:
            out.extend(prov(farm=farm))
        except Exception:
            log.exception("measurement source %s failed", name)
    return out


# ------------------------------------------------------------------------------------------- building results
def _blank(api: str, why: str) -> dict:
    return {"parameter": api, "label": LABELS[api], "value": None, "text": None, "unit": None, "source": "unknown", "confidence": None, "status": "unknown", "explanation": why,
            "validation_status": "not_validated", "requires_confirmation": False, "original_value": None, "original_unit": None, "method": None, "flags": [], "needs_review": False}


def from_photo(photo: dict) -> dict:
    """A photograph contributes visual information only. Every chemical / physical parameter stays Unknown."""
    params = [_blank(a, PHOTO_WHY[a]) for a in FORM_ORDER]
    for p in params:
        if p["parameter"] == "soil_moisture":
            cue = photo["visible_wetness"]["cue"]
            p["explanation"] += " Visual cue: " + ("the surface looks glossy/dark, which may mean wet soil." if cue == "possible_wet_looking" else "no clear wetness cue.")
    return {"parameters": params, "visual": {k: photo[k] for k in ("detected_color", "visual_category", "color_features", "segmentation", "surface_texture", "plant_material", "visible_wetness", "quality", "soil_type_model")}}


def from_report(parsed: dict) -> dict:
    by_key = parsed["fields"]
    params = []
    for api in FORM_ORDER:
        key = API_TO_KEY[api]
        f = by_key.get(key)
        if not f or (f["value"] is None and f["text"] is None and not f["needs_review"] and f["original_value"] is None):
            params.append(_blank(api, "Not found in the report. It stays Unknown (it is never set to zero)."))
            continue
        status = "needs_review" if f["needs_review"] else "measured"
        params.append({"parameter": api, "label": LABELS[api], "value": f["value"], "text": f["text"], "unit": f["unit"], "source": "laboratory_report", "confidence": f["confidence"],
                       "status": status, "explanation": f["explanation"] + (f" Reported rating: {f['rating']}." if f.get("rating") else ""),
                       "validation_status": "not_validated", "requires_confirmation": True, "original_value": f["original_value"], "original_unit": f["original_unit"],
                       "method": f["method"], "flags": f["flags"], "needs_review": f["needs_review"]})
    # texture class derived from reported fractions only when the report did not state a class
    byp = {p["parameter"]: p for p in params}
    sand, silt, clay = (byp[k] for k in ("sand_percentage", "silt_percentage", "clay_percentage"))
    if byp["texture_class"]["status"] == "unknown" and all(p["value"] is not None for p in (sand, silt, clay)):
        tx = cr.texture_from_fractions(sand["value"], silt["value"], clay["value"])
        if tx:
            byp["texture_class"].update({"text": tx, "source": "laboratory_report", "status": "derived", "requires_confirmation": True,
                                         "explanation": "Derived from the reported sand, silt and clay with the USDA-style texture rules (six classes). The report itself did not state a class."})
    return {"parameters": params, "metadata": parsed["metadata"], "not_equivalent": parsed["not_equivalent"], "warnings": parsed["warnings"], "extraction": parsed.get("extraction")}


def validate_params(params: list[dict]) -> tuple[list[dict], dict]:
    """Runs the validation service over the produced parameters and writes validation_status back."""
    items = [{"parameter": p["parameter"], "value": p["value"], "text": p["text"], "unit": p["unit"], "source": p["source"], "method": p["method"]}
             for p in params if p["status"] != "unknown" and (p["value"] is not None or p["text"])]
    res = val.validate(items)
    st = {r["parameter"]: r["status"] for r in res["parameters"]}
    bad = {i["parameter"] for i in res["issues"] if i["severity"] == "error"}
    for p in params:
        if p["status"] == "unknown":
            continue
        if p["value"] is None and not p["text"]:
            p["validation_status"] = "needs_input"
        else:
            p["validation_status"] = "invalid" if p["parameter"] in bad else st.get(p["parameter"], "valid")
    return params, res


# ------------------------------------------------------------------------------------------- persistence
def purge_stale() -> int:
    """Retention: unconfirmed analyses (and any kept upload) older than SOIL_ANALYSIS_RETENTION_DAYS are deleted."""
    days = int(settings.soil_analysis_retention_days)
    rows = q_all("SELECT id, file_key, storage_backend FROM soil_analyses WHERE status <> 'confirmed' AND created_at < now() - make_interval(days => %s)", (days,))
    if not rows:
        return 0
    from ..cloud import storage
    st = storage.get_storage()
    for r in rows:
        if r["file_key"] and st:
            try:
                st.delete(r["file_key"])
            except Exception:
                log.warning("could not delete stored upload %s", r["file_key"])
    with transaction() as c:
        c.execute("DELETE FROM soil_analyses WHERE id = ANY(%s::uuid[])", ([str(r["id"]) for r in rows],))
    return len(rows)


def save_analysis(user_id: str, farm_id: Optional[str], kind: str, mime: str, size: int, digest: str, pages: Optional[int], analysis: dict, ocr_meta: Optional[dict],
                  keep_file: Optional[bytes]) -> str:
    from ..cloud import storage
    st = storage.get_storage()
    with transaction() as c:
        r = c.execute("""INSERT INTO soil_analyses (user_id, farm_id, kind, file_mime, file_bytes, file_sha256, file_pages, analysis, ocr_meta, model_version)
                         VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,NULL) RETURNING id""", (user_id, farm_id, kind, mime, size, digest, pages, jsonb(analysis), jsonb(ocr_meta))).fetchone()
        aid = str(r["id"])
        if keep_file is not None:
            if st is None:
                c.execute("UPDATE soil_analyses SET storage_backend='database', file_data=%s WHERE id=%s", (keep_file, aid))
            else:
                key = f"soil-analyses/{aid}/upload." + ("pdf" if mime == "application/pdf" else "bin")
                st.put(key, keep_file, mime)
                c.execute("UPDATE soil_analyses SET storage_backend=%s, file_key=%s WHERE id=%s", (st.name, key, aid))
    return aid


TEST_COL = {"ph": "ph", "organic_carbon": "organic_carbon_pct", "nitrogen": "nitrogen_kg_ha", "phosphorus": "phosphorus_kg_ha", "potassium": "potassium_kg_ha",
            "moisture": "moisture_pct", "sand": "sand_pct", "silt": "silt_pct", "clay": "clay_pct", "ec": "ec_ds_m", "texture": "texture_class", "drainage": "drainage_class"}
SRC_TO_TYPE = {"laboratory_report": "laboratory", "calibrated_sensor": "sensor", "sensor_measurement": "sensor", "manual_entry": "field_observation"}


def apply(user: dict, farm: dict, body, analysis_row: Optional[dict]) -> dict:
    """Saves farmer-confirmed measurements. One soil_tests row per measurement type (laboratory / sensor / field observation); model estimates
    and database values are kept in the analysis record but are NOT stored as soil tests. Everything runs in one transaction."""
    items = [m.model_dump() for m in body.measurements]
    res = val.validate(items)
    if not res["ok"]:
        return {"ok": False, "validation": res}
    if res["conflicts"]:
        return {"ok": False, "validation": res, "conflict": True}
    norm = {n["parameter"]: n for n in res["normalised"]}
    by_input = {m["parameter"]: m for m in items}
    groups: dict[str, dict[str, dict]] = {}
    not_saved = []
    for api, n in norm.items():
        t = SRC_TO_TYPE.get(n["source"])
        if t is None:
            not_saved.append({"parameter": api, "source": n["source"], "reason": "Estimates and database values are not stored as soil tests."}); continue
        groups.setdefault(t, {})[api] = n
    tested_on = body.tested_on or date.today()
    if tested_on > date.today():
        raise ValueError("The test date cannot be in the future.")
    sample_id = None; test_ids = []
    with transaction() as c:
        for stype, pars in groups.items():
            cols = {"farm_id": str(farm["id"]), "user_id": str(user["id"]), "tested_on": tested_on, "source_type": stype, "lab_name": body.lab_name if stype == "laboratory" else None,
                    "notes": body.notes, "sample_identifier": body.sample_identifier, "analysis_id": str(analysis_row["id"]) if analysis_row else None}
            prov = {}
            for api, n in pars.items():
                k = API_TO_KEY[api]
                cols[TEST_COL[k]] = n["text"] if k in cr.TEXT_PROPS else n["value"]
                m = by_input[api]
                prov[api] = {"source": n["source"], "method": n.get("method"), "original_value": n.get("original_value"), "original_unit": n.get("original_unit"),
                             "calibration": m.get("calibration"), "measured_at": str(m["measured_at"]) if m.get("measured_at") else None}
            cols["provenance"] = jsonb(prov)
            r = c.execute(f"INSERT INTO soil_tests ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))}) RETURNING id", list(cols.values())).fetchone()
            test_ids.append(str(r["id"]))
        photo = (analysis_row or {}).get("analysis", {}).get("visual") if analysis_row and analysis_row["kind"] == "image" else None
        if photo:
            dc = dict(photo["detected_color"])
            if body.color_category:
                if body.color_category not in sc.CATEGORIES:
                    raise ValueError("Unknown colour category.")
                dc.update({"category": body.color_category, "label": sc.CATEGORIES[body.color_category], "interpretation": sc.INTERPRETATION[body.color_category], "farmer_corrected": True, "reliable": True})
            r = c.execute("""INSERT INTO soil_samples (user_id, farm_id, sample_date, has_image, detected_color, color_features, image_quality, analysis_method, analysis_version, analysis_region, notes)
                             VALUES (%s,%s,%s,false,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                          (str(user["id"]), str(farm["id"]), tested_on, jsonb(dc), jsonb(photo["color_features"]), jsonb({"level": photo["quality"]["level"], "warnings": photo["quality"]["warnings"]}),
                           "soil-image-1.0", "soilcolor-1.0", jsonb(photo["segmentation"].get("analysed_region")), body.notes)).fetchone()
            sample_id = str(r["id"])
        if analysis_row:
            ext = {p["parameter"]: p for p in analysis_row["analysis"].get("parameters", [])}
            c.execute("DELETE FROM soil_analysis_values WHERE analysis_id=%s", (str(analysis_row["id"]),))
            for api in FORM_ORDER:
                e = ext.get(api); n = norm.get(api)
                if e is None and n is None:
                    continue
                final_v = n["value"] if n else None; final_t = n["text"] if n else None
                corrected = bool(n) and (e is None or (final_v != e.get("value") or final_t != e.get("text") or n["source"] != e.get("source")))
                c.execute("""INSERT INTO soil_analysis_values (analysis_id, parameter, extracted_value, extracted_text, extracted_unit, source, method, confidence, status, needs_review,
                             final_value, final_text, final_unit, farmer_corrected, confirmed) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                          (str(analysis_row["id"]), api, e.get("value") if e else None, e.get("text") if e else None, e.get("unit") if e else None, (e or n)["source"], (e or n).get("method"),
                           e.get("confidence") if e else None, e["status"] if e else "manual", bool(e and e.get("needs_review")), final_v, final_t, n["unit"] if n else None, corrected, bool(n)))
            c.execute("UPDATE soil_analyses SET status='confirmed', confirmed_at=now(), soil_sample_id=%s, soil_test_id=%s WHERE id=%s",
                      (sample_id, test_ids[0] if test_ids else None, str(analysis_row["id"])))
    return {"ok": True, "validation": res, "soil_test_ids": test_ids, "soil_sample_id": sample_id, "not_saved_as_tests": not_saved, "saved_parameters": sorted(norm)}
