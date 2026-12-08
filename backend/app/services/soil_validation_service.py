"""Validation of soil measurements (units, ranges, consistency, conflicts). Pure functions: no database access.

Input item:  {"parameter": "soil_ph" | ..., "value": number|None, "text": str|None, "unit": str|None, "source": <source>, "method": str|None}
Several items for the same parameter are allowed; they are treated as competing candidates and reported as a conflict when they differ.
Unknown stays unknown (value None). Nothing is ever turned into zero."""
from __future__ import annotations

from typing import Any, Optional

from . import crop_reco as cr

# ---- parameter names used by the API <-> the engine's internal keys
API_TO_KEY = {"soil_ph": "ph", "salinity_ec": "ec", "organic_carbon": "organic_carbon", "available_nitrogen": "nitrogen", "available_phosphorus": "phosphorus",
              "available_potassium": "potassium", "soil_moisture": "moisture", "sand_percentage": "sand", "silt_percentage": "silt", "clay_percentage": "clay",
              "texture_class": "texture", "drainage": "drainage"}
KEY_TO_API = {v: k for k, v in API_TO_KEY.items()}
FORM_ORDER = list(API_TO_KEY)

SOURCES = ("laboratory_report", "calibrated_sensor", "sensor_measurement", "validated_ml_prediction", "preliminary_image_analysis", "external_database", "manual_entry", "unknown")
SOURCE_LABEL = {"laboratory_report": "Laboratory report", "calibrated_sensor": "Calibrated sensor", "sensor_measurement": "Sensor (calibration not recorded)",
                "validated_ml_prediction": "Validated ML prediction", "preliminary_image_analysis": "Preliminary image analysis", "external_database": "External soil database",
                "manual_entry": "Manually entered", "unknown": "Unknown"}
# how each source maps to the database/engine source vocabulary used by crop recommendations
TO_ENGINE_SOURCE = {"laboratory_report": "lab_tested", "calibrated_sensor": "sensor_measured", "sensor_measurement": "sensor_measured", "validated_ml_prediction": "model_estimated",
                    "external_database": "model_estimated", "manual_entry": "user_entered", "unknown": "unknown"}
FROM_ENGINE_SOURCE = {"lab_tested": "laboratory_report", "sensor_measured": "sensor_measurement", "verified_dataset": "external_database", "user_entered": "manual_entry",
                      "model_estimated": "external_database", "unknown": "unknown"}
NUMERIC_API = [a for a, k in API_TO_KEY.items() if k in cr.UNITS]
# a photograph can never be the source of these
PHOTO_FORBIDDEN = set(FORM_ORDER)

SUM_OK = 2.0          # documented rounding tolerance for sand + silt + clay (percentage points)
SUM_WARN = 5.0        # beyond this the fractions are rejected as inconsistent
ABS_TOL = {"ph": 0.3, "ec": 0.2}   # absolute differences that count as a conflict (pH units, dS/m)
CONFLICT_REL = 0.10   # relative difference above which two sources for one parameter are reported as a conflict


def _issue(sev: str, code: str, text: str, parameter: Optional[str] = None) -> dict:
    return {"severity": sev, "code": code, "text": text, "parameter": parameter}


def validate(items: list[dict]) -> dict:
    """Returns {'ok', 'parameters', 'issues', 'missing', 'conflicts', 'normalised', 'texture_check'}.
    ok is False when any item is invalid (error). Warnings do not block saving but must be confirmed by the farmer."""
    issues: list[dict] = []
    per: dict[str, dict] = {}
    cands: dict[str, list[dict]] = {}
    for it in items:
        api = it.get("parameter")
        key = API_TO_KEY.get(api)
        if key is None:
            issues.append(_issue("error", "unknown_parameter", f"'{api}' is not a supported soil parameter.", api)); continue
        src = it.get("source") or "unknown"
        if src not in SOURCES:
            issues.append(_issue("error", "unknown_source", f"'{src}' is not a recognised measurement source.", api)); continue
        text = (it.get("text") or "").strip() if it.get("text") is not None else None
        blank = it.get("value") is None and not text
        if blank or src == "unknown":
            per.setdefault(api, {"parameter": api, "status": "unknown", "issues": [], "value": None, "text": None, "unit": None, "source": "unknown"})
            continue
        if src == "preliminary_image_analysis":
            issues.append(_issue("error", "photo_cannot_measure", f"{cr.LABEL[key]} cannot be measured from a photograph. Use a laboratory report, a sensor or enter a measured value.", api)); continue
        try:
            c = cr.canonical(key, text if key in cr.TEXT_PROPS else it.get("value"), it.get("unit"))
        except ValueError as e:
            issues.append(_issue("error", "invalid_value", str(e), api)); continue
        rec = {"parameter": api, "status": "valid", "issues": [], "value": c["value"], "text": c["text"], "unit": c["unit"], "original_value": c["original_value"], "original_unit": c["original_unit"],
               "source": src, "method": it.get("method"), "key": key}
        if key in ("ec", "organic_carbon", "nitrogen", "phosphorus", "potassium") and it.get("unit") is None:
            rec["issues"].append(_issue("warning", "unit_assumed", f"No unit was given for {cr.LABEL[key]}; {c['unit']} was assumed. Please confirm.", api))
        if key == "ec" and c["value"] is not None and c["value"] > 16:
            rec["issues"].append(_issue("warning", "implausible_high", "EC above 16 dS/m is extreme; check the unit (µS/cm vs dS/m).", api))
        if key == "ph" and c["value"] is not None and (c["value"] < 3.5 or c["value"] > 9.5):
            rec["issues"].append(_issue("warning", "unusual_ph", "This pH is outside the range normally found in agricultural soils. Please double-check.", api))
        if key in ("nitrogen", "phosphorus", "potassium") and (it.get("original_unit") or it.get("unit")) in ("mg/kg", "ppm"):
            rec["issues"].append(_issue("warning", "approximate_conversion", "mg/kg converted to kg/ha with the ×2.24 convention; this is approximate.", api))
        if key == "organic_carbon" and it.get("unit") == "% organic matter":
            rec["issues"].append(_issue("warning", "approximate_conversion", "Organic matter converted to organic carbon with a fixed factor; this is approximate.", api))
        if key == "phosphorus" and (it.get("method") or "").lower() not in ("", "olsen"):
            rec["issues"].append(_issue("warning", "method_differs", f"Phosphorus method '{it.get('method')}' is not Olsen; extraction methods are not interchangeable and crop ratings assume Olsen.", api))
        if src == "validated_ml_prediction":
            rec["issues"].append(_issue("warning", "estimate", "This is a model prediction, not a measurement.", api))
        cands.setdefault(api, []).append(rec)

    # ---- competing candidates for one parameter
    conflicts: list[dict] = []
    chosen: dict[str, dict] = {}
    for api, lst in cands.items():
        if len(lst) == 1:
            chosen[api] = lst[0]; continue
        vals = [(r["value"] if r["value"] is not None else r["text"]) for r in lst]
        diff = len({str(v) for v in vals}) > 1
        if diff and all(isinstance(v, (int, float)) for v in vals):
            lo, hi = min(vals), max(vals)
            tol = ABS_TOL.get(API_TO_KEY[api])
            diff = (hi - lo) > tol if tol is not None else ((hi - lo) > CONFLICT_REL * max(abs(hi), 1e-9) if hi else False)
        if diff:
            conflicts.append({"parameter": api, "candidates": [{"value": r["value"], "text": r["text"], "unit": r["unit"], "source": r["source"]} for r in lst],
                              "text": f"{cr.LABEL[API_TO_KEY[api]]} has different values from different sources. Choose which one to use."})
        rank = {"laboratory_report": 0, "calibrated_sensor": 1, "sensor_measurement": 2, "manual_entry": 3, "external_database": 4, "validated_ml_prediction": 5}
        chosen[api] = sorted(lst, key=lambda r: rank.get(r["source"], 9))[0]
    for api, r in chosen.items():
        per[api] = r

    # ---- sand / silt / clay consistency
    sc3 = {k: per[KEY_TO_API[k]] for k in ("sand", "silt", "clay") if KEY_TO_API[k] in per and per[KEY_TO_API[k]].get("value") is not None}
    tex_check: Optional[dict] = None
    if len(sc3) >= 2:
        total = sum(v["value"] for v in sc3.values())
        if len(sc3) == 3:
            diff = abs(total - 100.0)
            if diff <= SUM_OK:
                tex_check = {"total": round(total, 2), "status": "ok", "tolerance": SUM_OK}
            elif diff <= SUM_WARN:
                tex_check = {"total": round(total, 2), "status": "warning", "tolerance": SUM_OK}
                issues.append(_issue("warning", "fractions_total", f"Sand + silt + clay = {total:g} %, not 100 %. Check for a typing or reading error (rounding allowance ±{SUM_OK:g}).", "sand_percentage"))
            else:
                tex_check = {"total": round(total, 2), "status": "error", "tolerance": SUM_OK}
                issues.append(_issue("error", "fractions_total", f"Sand + silt + clay = {total:g} %. They must add up to about 100 %. Correct the values.", "sand_percentage"))
        elif total > 100 + SUM_OK:
            tex_check = {"total": round(total, 2), "status": "error", "tolerance": SUM_OK}
            issues.append(_issue("error", "fractions_total", f"Sand/silt/clay already add up to {total:g} %, which is more than 100 %.", "sand_percentage"))
        if len(sc3) == 3 and tex_check and tex_check["status"] != "error":
            derived = cr.texture_from_fractions(sc3["sand"]["value"], sc3["silt"]["value"], sc3["clay"]["value"])
            tex_check["derived_class"] = derived
            given = per.get("texture_class", {}).get("text")
            if derived and given and given != derived:
                issues.append(_issue("warning", "texture_mismatch", f"The texture class '{given}' does not match the class derived from the fractions ('{derived}'). Check both.", "texture_class"))
    if any(i["severity"] == "error" and i["code"] == "fractions_total" for i in issues):
        for k in ("sand_percentage", "silt_percentage", "clay_percentage"):
            if k in per:
                per[k]["status"] = "invalid"

    for api, r in per.items():
        if r["status"] == "valid" and any(i["severity"] == "warning" for i in r["issues"]):
            r["status"] = "warning"
    for i in issues:
        if i["parameter"] in per and i["severity"] == "warning" and per[i["parameter"]]["status"] == "valid":
            per[i["parameter"]]["status"] = "warning"
    for r in per.values():
        issues.extend(r.get("issues", []))
    missing = [a for a in FORM_ORDER if a not in per or per[a]["status"] == "unknown"]
    normalised = [{k: r.get(k) for k in ("parameter", "value", "text", "unit", "original_value", "original_unit", "source", "method")} for r in per.values() if r["status"] != "unknown"]
    seen = set(); dedup = []
    for i in issues:
        key = (i["code"], i["parameter"], i["text"])
        if key not in seen:
            seen.add(key); dedup.append(i)
    return {"ok": not any(i["severity"] == "error" for i in dedup), "parameters": [{k: v for k, v in r.items() if k != "issues" and k != "key"} for r in per.values()],
            "issues": dedup, "missing": missing, "conflicts": conflicts, "normalised": normalised, "texture_check": tex_check}
