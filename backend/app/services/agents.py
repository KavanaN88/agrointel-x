"""Specialist agents. Each agent is a deterministic function with typed (dict) input and output.

They read real stored data (observations, weather, soil, ground reports) and never invent values. Missing data is
reported as missing. Cause statements are hypotheses, not diagnoses: satellite NDVI cannot prove pests, disease or
nutrient deficiency. Agent text is bilingual (English and Kannada); Kannada wording should be reviewed by a native speaker.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Optional

import httpx

from ..config import settings
from ..db import jsonb, q_all, q_one, transaction
from ..domain import CROPS, clamp

log = logging.getLogger("agriagent.agents")


def B(en: str, kn: str, **kw) -> dict:
    return {"en": en.format(**kw), "kn": kn.format(**kw)}


# --------------------------------------------------------------------------- weather agent
def weather_agent(farm_id: str) -> dict:
    row = q_one("""SELECT count(*) AS n, min(obs_date) AS d0, max(obs_date) AS d1, max(fetched_at) AS fetched,
                          array_agg(DISTINCT source) AS sources FROM weather_daily WHERE farm_id=%s""", (farm_id,))
    if not row or not row["n"]:
        return {"status": "missing", "note": B("No weather data is stored for this farm.", "ಈ ಜಮೀನಿಗೆ ಹವಾಮಾನ ಮಾಹಿತಿ ಲಭ್ಯವಿಲ್ಲ.")}
    farm = q_one("SELECT crop_type FROM farms WHERE id=%s", (farm_id,))
    from . import weather
    s = weather.summary(farm_id, farm["crop_type"])
    return {"status": "ok", "kind": "observed", "forecast_available": False, "sources": row["sources"],
            "coverage": {"from": str(row["d0"]), "to": str(row["d1"]), "days": row["n"]},
            "retrieved_at": row["fetched"].isoformat(), "units": {"rain": "mm", "temperature": "°C"},
            "synthetic": row["sources"] == ["synthetic"], **{k: s[k] for k in ("rain14", "rain30", "tmax7", "heat_days14", "longest_dry")}}


# --------------------------------------------------------------------------- soil and crop context agent
SOIL_FIELDS = ("soil_ph", "organic_carbon_pct", "nitrogen_kg_ha", "phosphorus_kg_ha", "potassium_kg_ha", "sand_pct", "silt_pct", "clay_pct")
SOIL_LABEL = {"soil_ph": B("soil pH", "ಮಣ್ಣಿನ pH"), "organic_carbon_pct": B("organic carbon", "ಸಾವಯವ ಇಂಗಾಲ"),
              "nitrogen_kg_ha": B("nitrogen", "ಸಾರಜನಕ"), "phosphorus_kg_ha": B("phosphorus", "ರಂಜಕ"),
              "potassium_kg_ha": B("potassium", "ಪೊಟ್ಯಾಸಿಯಂ"), "sand_pct": B("sand share", "ಮರಳಿನ ಪ್ರಮಾಣ"),
              "silt_pct": B("silt share", "ಹೂಳಿನ ಪ್ರಮಾಣ"), "clay_pct": B("clay share", "ಜೇಡಿಮಣ್ಣಿನ ಪ್ರಮಾಣ")}


def parse_soilgrids(payload: dict) -> dict:
    """SoilGrids returns integer-scaled means: phh2o in pH*10, soc in dg/kg, sand/silt/clay in g/kg."""
    scale = {"phh2o": ("soil_ph", 10), "soc": ("organic_carbon_pct", 100), "sand": ("sand_pct", 10),
             "silt": ("silt_pct", 10), "clay": ("clay_pct", 10)}
    out: dict = {}
    for layer in (payload.get("properties") or {}).get("layers", []):
        key = scale.get(layer.get("name"))
        if not key:
            continue
        for depth in layer.get("depths", []):
            mean = (depth.get("values") or {}).get("mean")
            if mean is not None:
                out[key[0]] = round(mean / key[1], 2)
                break
    return out


def fetch_soilgrids(farm_id: str) -> dict:
    """Modelled soil properties for the farm centre (0-5 cm). Cached in soil_profiles for 30 days."""
    cached = q_one("SELECT * FROM soil_profiles WHERE farm_id=%s AND fetched_at > now() - interval '30 days' AND status='ok'", (farm_id,))
    if cached:
        return cached
    if not settings.soilgrids_enabled:
        return {"status": "not_configured", "source": "soilgrids", "properties": {}}
    c = q_one("SELECT ST_Y(ST_Centroid(boundary)) AS lat, ST_X(ST_Centroid(boundary)) AS lng FROM farms WHERE id=%s", (farm_id,))
    try:
        r = httpx.get(settings.soilgrids_url, timeout=25, params=[
            ("lon", round(c["lng"], 5)), ("lat", round(c["lat"], 5)), ("depth", "0-5cm"), ("value", "mean"),
            *[("property", p) for p in ("phh2o", "soc", "sand", "silt", "clay")]])
        r.raise_for_status()
        props = parse_soilgrids(r.json())
        status, detail = ("ok", "modelled 250 m grid, 0-5 cm") if props else ("unavailable", "no values returned for this location")
    except Exception as e:
        props, status, detail = {}, "unavailable", f"request failed: {str(e)[:120]}"
    with transaction() as cx:
        cx.execute("""INSERT INTO soil_profiles (farm_id, source, properties, status, detail) VALUES (%s,'soilgrids',%s,%s,%s)
                      ON CONFLICT (farm_id) DO UPDATE SET properties=EXCLUDED.properties, status=EXCLUDED.status,
                      detail=EXCLUDED.detail, fetched_at=now()""", (farm_id, jsonb(props), status, detail))
    return {"status": status, "source": "soilgrids", "properties": props, "detail": detail}


def soil_agent(farm: dict, fetch: bool = True) -> dict:
    """Combines farmer-entered values (preferred) with modelled SoilGrids values, and says what is missing."""
    modelled = fetch_soilgrids(str(farm["id"])) if fetch else (q_one("SELECT * FROM soil_profiles WHERE farm_id=%s", (farm["id"],)) or {"properties": {}, "status": "none"})
    mprops = modelled.get("properties") or {}
    values, origin = {}, {}
    for f in SOIL_FIELDS:
        if farm.get(f) is not None:
            values[f], origin[f] = farm[f], "farmer"
        elif f in mprops:
            values[f], origin[f] = mprops[f], "soilgrids_modelled"
    missing = [f for f in SOIL_FIELDS if f not in values]
    n = len(SOIL_FIELDS) - len(missing)
    sufficiency = "sufficient" if n >= 6 else "partial" if n >= 3 else "insufficient"
    return {"status": "ok" if values else "missing", "values": values, "origin": origin, "sufficiency": sufficiency,
            "missing": [{"field": f, "label": SOIL_LABEL[f]} for f in missing],
            "soilgrids_status": modelled.get("status"),
            "disclosure": B("Values marked as modelled come from a global 250 m soil model. They can differ from your field.",
                            "ಮಾದರಿ ಆಧಾರಿತ ಎಂದು ಗುರುತಿಸಿದ ಮೌಲ್ಯಗಳು ಜಾಗತಿಕ ಮಣ್ಣಿನ ಮಾದರಿಯಿಂದ ಬಂದಿವೆ; ನಿಮ್ಮ ಜಮೀನಿಗಿಂತ ಭಿನ್ನವಾಗಿರಬಹುದು.")
            if "soilgrids_modelled" in origin.values() else None}


# --------------------------------------------------------------------------- uncertainty and evidence agent
def uncertainty_agent(res: dict, obs: dict, history_n: int, wx: dict, soil: dict, ground: Optional[dict]) -> dict:
    """Stress likelihood (how strongly the evidence points to stress) and evidence confidence (how reliable the
    evidence is) are reported separately. Below the confidence floor the status is INSUFFICIENT_EVIDENCE."""
    limits = []
    q = obs.get("quality_score") or 0
    cloud = obs.get("cloud_cover_farm") or 0
    age = (datetime.now(timezone.utc) - obs["acquired_at"]).days
    if q < .6:
        limits.append(B("Image quality is low ({q}%).", "ಚಿತ್ರದ ಗುಣಮಟ್ಟ ಕಡಿಮೆ ({q}%).", q=round(q * 100)))
    if cloud > .15:
        limits.append(B("{c}% of the farm is cloud-covered.", "ಜಮೀನಿನ {c}% ಮೋಡದಿಂದ ಮುಚ್ಚಿದೆ.", c=round(cloud * 100)))
    if history_n < 3:
        limits.append(B("Only {n} earlier usable observation(s) to compare with.", "ಹೋಲಿಸಲು ಕೇವಲ {n} ಹಿಂದಿನ ಬಳಕೆಯೋಗ್ಯ ಚಿತ್ರ(ಗಳು) ಇವೆ.", n=history_n))
    if wx.get("status") != "ok":
        limits.append(B("No weather data is available.", "ಹವಾಮಾನ ಮಾಹಿತಿ ಲಭ್ಯವಿಲ್ಲ."))
    elif wx.get("synthetic"):
        limits.append(B("Weather is synthetic demo data.", "ಹವಾಮಾನ ಮಾಹಿತಿ ಡೆಮೊ (ಕೃತಕ) ಆಗಿದೆ."))
    if soil["sufficiency"] != "sufficient":
        limits.append(B("Soil information is {s}.", "ಮಣ್ಣಿನ ಮಾಹಿತಿ {s}.", s={"partial": "incomplete", "insufficient": "missing"}[soil["sufficiency"]]))
    if not ground:
        limits.append(B("No recent field report from the farmer.", "ರೈತರಿಂದ ಇತ್ತೀಚಿನ ಜಮೀನು ವರದಿ ಇಲ್ಲ."))
    if age > 12:
        limits.append(B("The image is {d} days old.", "ಚಿತ್ರ {d} ದಿನ ಹಳೆಯದು.", d=age))
    conf = res["evidence_confidence"]
    insufficient = conf < .40 or q < .5
    return {"status": "INSUFFICIENT_EVIDENCE" if insufficient else "ASSESSED",
            "stress_likelihood": res["stress_probability"], "evidence_confidence": conf,
            "components": res["explanation"]["confidence_parts"], "limiting_factors": limits,
            "note": B("Stress likelihood and evidence confidence are different: the first says how strongly the data points to stress, "
                      "the second says how much the data can be trusted.",
                      "ಒತ್ತಡದ ಸಾಧ್ಯತೆ ಮತ್ತು ಸಾಕ್ಷ್ಯ ವಿಶ್ವಾಸಾರ್ಹತೆ ಬೇರೆ ಬೇರೆ: ಮೊದಲನೆಯದು ಮಾಹಿತಿ ಒತ್ತಡವನ್ನು ಎಷ್ಟು ಸೂಚಿಸುತ್ತದೆ ಎಂದು, ಎರಡನೆಯದು ಮಾಹಿತಿಯನ್ನು ಎಷ್ಟು ನಂಬಬಹುದು ಎಂದು ಹೇಳುತ್ತದೆ.")}


# --------------------------------------------------------------------------- agricultural investigation agent
HYP_TITLE = {"water": B("Water shortage", "ನೀರಿನ ಕೊರತೆ"), "heat": B("Heat stress", "ಶಾಖದ ಒತ್ತಡ"),
             "nutrient": B("Nutrient or soil limitation", "ಪೋಷಕಾಂಶ ಅಥವಾ ಮಣ್ಣಿನ ಮಿತಿ"),
             "pest": B("Pest or disease", "ಕೀಟ ಅಥವಾ ರೋಗ"), "other": B("Other cause or data artefact", "ಇತರ ಕಾರಣ ಅಥವಾ ದತ್ತಾಂಶ ದೋಷ")}
VERIFY = {
    "water": B("Dig 10 cm in the affected patch and check whether the soil is dry; compare with a greener patch.",
               "ಪೀಡಿತ ಭಾಗದಲ್ಲಿ 10 ಸೆಂ.ಮೀ ಅಗೆದು ಮಣ್ಣು ಒಣಗಿದೆಯೇ ನೋಡಿ; ಹಸಿರಾದ ಭಾಗದೊಂದಿಗೆ ಹೋಲಿಸಿ."),
    "heat": B("Check for leaf scorch or rolling in the afternoon and note the field temperature.",
              "ಮಧ್ಯಾಹ್ನ ಎಲೆ ಸುಡುವಿಕೆ ಅಥವಾ ಸುರುಳಿಯಾಗುವಿಕೆ ಇದೆಯೇ ನೋಡಿ."),
    "nutrient": B("Look for yellowing from leaf tips or edges and consider a soil test before adding fertiliser.",
                  "ಎಲೆಯ ತುದಿ ಅಥವಾ ಅಂಚಿನಿಂದ ಹಳದಿಯಾಗುವಿಕೆ ನೋಡಿ; ಗೊಬ್ಬರ ಹಾಕುವ ಮೊದಲು ಮಣ್ಣು ಪರೀಕ್ಷೆ ಮಾಡಿಸಿ."),
    "pest": B("Walk the patch, turn leaves over and look for insects, holes, spots or mould.",
              "ಭಾಗದಲ್ಲಿ ನಡೆದು ಎಲೆಗಳನ್ನು ತಿರುಗಿಸಿ ಕೀಟ, ರಂಧ್ರ, ಕಲೆ ಅಥವಾ ಶಿಲೀಂಧ್ರ ನೋಡಿ."),
    "other": B("Check whether the patch is a cloud shadow, harvested, ploughed or a different crop.",
               "ಆ ಭಾಗ ಮೋಡದ ನೆರಳೇ, ಕೊಯ್ಲಾಗಿದೆಯೇ, ಉಳುಮೆಯಾಗಿದೆಯೇ ಅಥವಾ ಬೇರೆ ಬೆಳೆಯೇ ಎಂದು ನೋಡಿ."),
}


def _evidence(key: str, farm: dict, obs: dict, wx: dict, soil: dict, ground: Optional[dict]) -> tuple[list, list, list]:
    crop = CROPS[farm["crop_type"]]
    sup, con, mis = [], [], []
    ga = (ground or {}).get("answers") or {}
    ok = wx.get("status") == "ok"
    sv = soil.get("values", {})
    if key == "water":
        if ok and wx["rain14"] < 20:
            sup.append(B("Only {r} mm of rain in the last 14 days.", "ಕಳೆದ 14 ದಿನಗಳಲ್ಲಿ ಕೇವಲ {r} ಮಿ.ಮೀ ಮಳೆ.", r=round(wx["rain14"])))
        if ok and wx["longest_dry"] >= 7:
            sup.append(B("Longest dry spell: {d} days.", "ಅತಿ ಉದ್ದದ ಒಣ ಅವಧಿ: {d} ದಿನ.", d=wx["longest_dry"]))
        if farm["irrigation_type"] == "rainfed":
            sup.append(B("The farm is rainfed.", "ಇದು ಮಳೆ ಆಶ್ರಿತ ಜಮೀನು."))
        else:
            con.append(B("The farm has {i} irrigation.", "ಜಮೀನಿಗೆ {i} ನೀರಾವರಿ ಇದೆ.", i=farm["irrigation_type"]))
        if ok and wx["rain14"] >= 40:
            con.append(B("{r} mm of rain fell in the last 14 days.", "ಕಳೆದ 14 ದಿನಗಳಲ್ಲಿ {r} ಮಿ.ಮೀ ಮಳೆ ಬಿದ್ದಿದೆ.", r=round(wx["rain14"])))
        if ga.get("watered"):
            con.append(B("The farmer reports watering in the last 7 days.", "ಕಳೆದ 7 ದಿನಗಳಲ್ಲಿ ನೀರು ಹಾಕಿದ್ದಾಗಿ ರೈತ ತಿಳಿಸಿದ್ದಾರೆ."))
        if ga.get("wilting"):
            sup.append(B("The farmer reports wilting.", "ಗಿಡ ಬಾಡುತ್ತಿದೆ ಎಂದು ರೈತ ತಿಳಿಸಿದ್ದಾರೆ."))
        if farm.get("soil_moisture_pct") is None:
            mis.append(B("No soil-moisture measurement.", "ಮಣ್ಣಿನ ತೇವಾಂಶ ಅಳತೆ ಇಲ್ಲ."))
    elif key == "heat":
        if ok and wx["heat_days14"] >= 2:
            sup.append(B("{n} day(s) at or above {t}°C in the last 14 days.", "ಕಳೆದ 14 ದಿನಗಳಲ್ಲಿ {n} ದಿನ {t}°C ಅಥವಾ ಹೆಚ್ಚು.", n=wx["heat_days14"], t=crop.t_heat))
        if ok and wx["tmax7"] >= crop.t_heat - 1:
            sup.append(B("Average daily maximum last week: {t}°C.", "ಕಳೆದ ವಾರದ ಸರಾಸರಿ ಗರಿಷ್ಠ ತಾಪಮಾನ: {t}°C.", t=round(wx["tmax7"], 1)))
        if ok and wx["heat_days14"] == 0 and wx["tmax7"] < crop.t_heat - 3:
            con.append(B("Temperatures stayed well below the heat limit for this crop.", "ತಾಪಮಾನ ಈ ಬೆಳೆಯ ಶಾಖ ಮಿತಿಗಿಂತ ಕಡಿಮೆ ಇತ್ತು."))
        if not ok:
            mis.append(B("No temperature data.", "ತಾಪಮಾನ ಮಾಹಿತಿ ಇಲ್ಲ."))
    elif key == "nutrient":
        low = [n for n, v, lim in (("nitrogen", sv.get("nitrogen_kg_ha"), 200), ("phosphorus", sv.get("phosphorus_kg_ha"), 14), ("potassium", sv.get("potassium_kg_ha"), 100)) if v is not None and v < lim]
        if low:
            sup.append(B("Low {n} in the soil record.", "ಮಣ್ಣಿನ ದಾಖಲೆಯಲ್ಲಿ {n} ಕಡಿಮೆ.", n=", ".join(low)))
        ph = sv.get("soil_ph")
        if ph is not None and not (crop.ph[0] <= ph <= crop.ph[1]):
            sup.append(B("Soil pH {p} is outside the usual range for this crop.", "ಮಣ್ಣಿನ pH {p} ಈ ಬೆಳೆಗೆ ಸಾಮಾನ್ಯ ವ್ಯಾಪ್ತಿಯ ಹೊರಗಿದೆ.", p=ph))
        elif ph is not None:
            con.append(B("Soil pH {p} is within the usual range.", "ಮಣ್ಣಿನ pH {p} ಸಾಮಾನ್ಯ ವ್ಯಾಪ್ತಿಯಲ್ಲಿದೆ.", p=ph))
        if ga.get("leaf") == "yellow":
            sup.append(B("The farmer reports yellow leaves.", "ಎಲೆ ಹಳದಿಯಾಗಿದೆ ಎಂದು ರೈತ ತಿಳಿಸಿದ್ದಾರೆ."))
        if soil["missing"]:
            mis.append(B("Missing soil values: {m}.", "ಕೊರತೆಯಿರುವ ಮಣ್ಣಿನ ಮಾಹಿತಿ: {m}.", m=", ".join(x["label"]["en"] for x in soil["missing"][:4])))
        mis.append(B("No fertiliser application record.", "ಗೊಬ್ಬರ ಹಾಕಿದ ದಾಖಲೆ ಇಲ್ಲ."))
    elif key == "pest":
        patchy = (obs.get("ndvi_std") or 0) / max(.05, obs.get("ndvi_mean") or .05)
        if patchy > .2 and 0 < (obs.get("pct_stress") or 0) < 60:
            sup.append(B("Stress is patchy rather than uniform.", "ಒತ್ತಡ ಏಕರೂಪವಲ್ಲ, ಭಾಗಭಾಗವಾಗಿದೆ."))
        elif patchy <= .2:
            con.append(B("The pattern is fairly uniform across the field.", "ಮಾದರಿ ಜಮೀನಿನಾದ್ಯಂತ ಬಹುತೇಕ ಏಕರೂಪವಾಗಿದೆ."))
        if ga.get("pests"):
            sup.append(B("The farmer reports pests or disease.", "ಕೀಟ ಅಥವಾ ರೋಗ ಕಂಡಿದೆ ಎಂದು ರೈತ ತಿಳಿಸಿದ್ದಾರೆ."))
        elif ga and ga.get("pests") is False:
            con.append(B("The farmer reports no pests or disease.", "ಕೀಟ ಅಥವಾ ರೋಗ ಕಂಡಿಲ್ಲ ಎಂದು ರೈತ ತಿಳಿಸಿದ್ದಾರೆ."))
        mis.append(B("Satellite images cannot see pests; a field inspection is needed.", "ಉಪಗ್ರಹ ಚಿತ್ರಗಳಿಂದ ಕೀಟ ಕಾಣುವುದಿಲ್ಲ; ಜಮೀನು ಪರಿಶೀಲನೆ ಅಗತ್ಯ."))
    else:
        if (obs.get("quality_score") or 1) < .75:
            sup.append(B("Image quality is only {q}%.", "ಚಿತ್ರದ ಗುಣಮಟ್ಟ ಕೇವಲ {q}%.", q=round((obs.get("quality_score") or 0) * 100)))
        if (obs.get("cloud_cover_farm") or 0) > .08:
            sup.append(B("Some cloud or shadow over the farm.", "ಜಮೀನಿನ ಮೇಲೆ ಸ್ವಲ್ಪ ಮೋಡ ಅಥವಾ ನೆರಳು ಇದೆ."))
        mis.append(B("No record of harvest, ploughing or planting changes.", "ಕೊಯ್ಲು, ಉಳುಮೆ ಅಥವಾ ಬಿತ್ತನೆ ಬದಲಾವಣೆಯ ದಾಖಲೆ ಇಲ್ಲ."))
    return sup, con, mis


def investigation_agent(farm: dict, obs: dict, res: dict, wx: dict, soil: dict, ground: Optional[dict], unc: dict) -> list[dict]:
    """One hypothesis per candidate cause, ranked by the factor shares. Evidence for and against is stored with each."""
    out = []
    for key, share in sorted(res["factors"].items(), key=lambda kv: -kv[1]):
        sup, con, mis = _evidence(key, farm, obs, wx, soil, ground)
        balance = len(sup) - len(con)
        level = "moderate" if balance >= 2 and unc["evidence_confidence"] >= .5 else "high"
        out.append({"key": key, "title": HYP_TITLE[key], "share_pct": share, "supporting": sup, "contradicting": con,
                    "missing": mis, "uncertainty": level, "verify": VERIFY[key]})
    return out


def recommendations_for(farm: dict, hyps: list[dict], unc: dict, res: dict, soil: dict, ground: Optional[dict]) -> list[dict]:
    """Prioritised, cautious next steps. Nothing is executed automatically: every item needs the farmer to act."""
    recs = []
    if unc["status"] == "INSUFFICIENT_EVIDENCE":
        recs.append({"priority": 1, "kind": "provide_info",
                     "action": B("The evidence is not strong enough to judge. Visit the field and submit a field report, or wait for a clearer satellite image.",
                                 "ಸಾಕ್ಷ್ಯ ತೀರ್ಮಾನಕ್ಕೆ ಸಾಕಾಗುವುದಿಲ್ಲ. ಜಮೀನಿಗೆ ಭೇಟಿ ನೀಡಿ ವರದಿ ಸಲ್ಲಿಸಿ, ಅಥವಾ ಸ್ಪಷ್ಟ ಉಪಗ್ರಹ ಚಿತ್ರಕ್ಕಾಗಿ ಕಾಯಿರಿ.")})
    else:
        top = hyps[0]
        recs.append({"priority": 1 if res["severity"] >= 2 else 2, "kind": "inspect",
                     "action": B("Inspect the affected patch first. Most likely cause to check: {h}. {v}",
                                 "ಮೊದಲು ಪೀಡಿತ ಭಾಗವನ್ನು ಪರಿಶೀಲಿಸಿ. ಪರೀಕ್ಷಿಸಬೇಕಾದ ಸಂಭವನೀಯ ಕಾರಣ: {h}. {v}",
                                 h=top["title"]["en"], v=top["verify"]["en"]) | {"kn": B("", "ಮೊದಲು ಪೀಡಿತ ಭಾಗವನ್ನು ಪರಿಶೀಲಿಸಿ. ಪರೀಕ್ಷಿಸಬೇಕಾದ ಸಂಭವನೀಯ ಕಾರಣ: {h}. {v}", h=top["title"]["kn"], v=top["verify"]["kn"])["kn"]},
                     "rationale": {"hypothesis": top["key"], "share_pct": top["share_pct"]}})
        if res["factors"].get("water", 0) >= 40 and farm["irrigation_type"] != "rainfed":
            recs.append({"priority": 2, "kind": "irrigation_review",
                         "action": B("Review your irrigation schedule for the affected part. Any change to irrigation is your decision; this app does not control equipment.",
                                     "ಪೀಡಿತ ಭಾಗದ ನೀರಾವರಿ ವೇಳಾಪಟ್ಟಿಯನ್ನು ಪರಿಶೀಲಿಸಿ. ನೀರಾವರಿ ಬದಲಾವಣೆ ನಿಮ್ಮ ನಿರ್ಧಾರ; ಈ ಅಪ್ಲಿಕೇಶನ್ ಉಪಕರಣಗಳನ್ನು ನಿಯಂತ್ರಿಸುವುದಿಲ್ಲ.")})
    if not ground:
        recs.append({"priority": 2, "kind": "provide_info",
                     "action": B("Tell us what you see in the field (leaf colour, wilting, pests, recent watering). It makes the next assessment more reliable.",
                                 "ಜಮೀನಿನಲ್ಲಿ ಏನು ಕಾಣುತ್ತಿದೆ ಎಂದು ತಿಳಿಸಿ (ಎಲೆ ಬಣ್ಣ, ಬಾಡುವಿಕೆ, ಕೀಟ, ಇತ್ತೀಚಿನ ನೀರು). ಇದು ಮುಂದಿನ ಮೌಲ್ಯಮಾಪನವನ್ನು ಹೆಚ್ಚು ವಿಶ್ವಾಸಾರ್ಹಗೊಳಿಸುತ್ತದೆ.")})
    if soil["sufficiency"] != "sufficient":
        recs.append({"priority": 3, "kind": "provide_info",
                     "action": B("Add your soil test values to the farm. Missing soil data limits the analysis.",
                                 "ನಿಮ್ಮ ಮಣ್ಣು ಪರೀಕ್ಷೆಯ ಮೌಲ್ಯಗಳನ್ನು ಜಮೀನಿಗೆ ಸೇರಿಸಿ. ಮಣ್ಣಿನ ಮಾಹಿತಿ ಕೊರತೆ ವಿಶ್ಲೇಷಣೆಯನ್ನು ಮಿತಿಗೊಳಿಸುತ್ತದೆ.")})
    recs.append({"priority": 3, "kind": "monitor",
                 "action": B("Check again after the next satellite image. Satellite data alone cannot prove the cause.",
                             "ಮುಂದಿನ ಉಪಗ್ರಹ ಚಿತ್ರದ ನಂತರ ಮತ್ತೆ ನೋಡಿ. ಉಪಗ್ರಹ ಮಾಹಿತಿಯಿಂದ ಮಾತ್ರ ಕಾರಣ ಸಾಬೀತಾಗುವುದಿಲ್ಲ.")})
    return sorted(recs, key=lambda r: r["priority"])


def needs_investigation(res: dict) -> bool:
    return bool(res["meaningful"] or (res["severity"] or 0) >= 1 or res["anomaly_state"] in ("NEW", "ONGOING", "WORSENING"))
