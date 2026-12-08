"""Farm Advisor: turns the technical results into one plain-language, bilingual advisory per farm.

It only re-states what the other modules produced. Every card carries an evidence tag so the farmer can tell what was MEASURED
(sensor), SATELLITE-derived, FORECAST, ENTERED by the farmer, ESTIMATED by a rule, or is NOT AVAILABLE. Rule-based, not an LLM.
Where there is too little evidence the card says so instead of guessing."""
from __future__ import annotations

import datetime as dt
from typing import Optional

from ..db import q_all, q_one
from ..domain import stage_of
from . import forecast as fcs, irrigation, processing, weather_alerts

DIR_EN = {"north": "northern", "south": "southern", "east": "eastern", "west": "western", "northeast": "north-eastern",
          "northwest": "north-western", "southeast": "south-eastern", "southwest": "south-western", "centre": "central"}
DIR_KN = {"north": "ಉತ್ತರ", "south": "ದಕ್ಷಿಣ", "east": "ಪೂರ್ವ", "west": "ಪಶ್ಚಿಮ", "northeast": "ಈಶಾನ್ಯ", "northwest": "ವಾಯವ್ಯ",
          "southeast": "ಆಗ್ನೇಯ", "southwest": "ನೈಋತ್ಯ", "centre": "ಮಧ್ಯ"}
RANK = {"normal": 0, "insufficient": 1, "watch": 2, "action": 3}


def B(en: str, kn: str) -> dict:
    return {"en": en, "kn": kn}


def ev(kind: str, conf: str, source: str) -> dict:
    return {"type": kind, "confidence": conf, "source": source}


def card(key, title, status, text, evidence, action=None) -> dict:
    return {"key": key, "title": title, "status": status, "text": text, "evidence": evidence, "action": action}


NO_DATA = B("Not enough evidence yet.", "ಇನ್ನೂ ಸಾಕಷ್ಟು ಆಧಾರವಿಲ್ಲ.")


def _crop_card(farm: dict, latest: Optional[dict]) -> tuple[dict, Optional[dict]]:
    if not latest:
        return card("crop", B("Crop health", "ಬೆಳೆ ಆರೋಗ್ಯ"), "insufficient",
                    B("No satellite reading yet, so crop health cannot be judged from space. Run monitoring, or look at the crop and report what you see.",
                      "ಇನ್ನೂ ಉಪಗ್ರಹ ಅಳತೆ ಇಲ್ಲ; ಆದ್ದರಿಂದ ಬೆಳೆ ಆರೋಗ್ಯ ಹೇಳಲಾಗದು. ಮಾನಿಟರಿಂಗ್ ಚಲಾಯಿಸಿ ಅಥವಾ ಬೆಳೆಯನ್ನು ನೋಡಿ ವರದಿ ಮಾಡಿ."),
                    ev("none", "insufficient", "no satellite reading")), None
    st, sev = latest["anomaly_state"], latest["severity"]
    stress, ha = latest.get("pct_stress") or 0, latest.get("area_stress_ha") or 0
    src = "synthetic demo data" if latest["source"] == "synthetic" else "Sentinel-2 satellite"
    conf = "low" if latest["source"] == "synthetic" else ("high" if (latest.get("quality_score") or 0) >= .8 else "moderate")
    loc = None
    if latest.get("stress_mask") is not None and (latest.get("meta") or {}).get("grid") and stress > 0:
        loc = processing.stress_location(bytes(latest["stress_mask"]), latest["meta"]["grid"])
    if st in ("NEW", "ONGOING", "WORSENING") and sev >= 1:
        where_en = where_kn = ""
        if loc:
            d = loc["part"]
            where_en = f" mostly in the {DIR_EN[d]} part" if not loc["scattered"] else " scattered across the field"
            where_kn = f" ಹೆಚ್ಚಾಗಿ {DIR_KN[d]} ಭಾಗದಲ್ಲಿ" if not loc["scattered"] else " ಹೊಲದಾದ್ಯಂತ ಚದುರಿದೆ"
        text = B(f"Part of the field looks weaker than expected: about {stress:.0f}% ({ha:.2f} ha){where_en}. The satellite shows lower greenness; "
                 "it cannot tell the cause. Please check the crop there.",
                 f"ಹೊಲದ ಒಂದು ಭಾಗ ನಿರೀಕ್ಷೆಗಿಂತ ದುರ್ಬಲವಾಗಿ ಕಾಣುತ್ತದೆ: ಸುಮಾರು {stress:.0f}% ({ha:.2f} ಹೆ.){where_kn}. ಉಪಗ್ರಹ ಹಸಿರು ಕಡಿಮೆ ಎಂದು ತೋರಿಸುತ್ತದೆ; "
                 "ಕಾರಣ ಹೇಳಲಾಗದು. ಅಲ್ಲಿ ಬೆಳೆಯನ್ನು ಪರಿಶೀಲಿಸಿ.")
        return card("crop", B("Crop health", "ಬೆಳೆ ಆರೋಗ್ಯ"), "action" if sev >= 2 else "watch", text, ev("synthetic" if latest["source"] == "synthetic" else "satellite", conf, src),
                    B("Walk to the weaker part and look at leaves, soil moisture and pests.", "ದುರ್ಬಲ ಭಾಗಕ್ಕೆ ಹೋಗಿ ಎಲೆ, ಮಣ್ಣಿನ ತೇವಾಂಶ ಮತ್ತು ಕೀಟಗಳನ್ನು ನೋಡಿ.")), loc
    return card("crop", B("Crop health", "ಬೆಳೆ ಆರೋಗ್ಯ"), "normal",
                B("Satellite reading shows the crop within the normal range for this stage.", "ಉಪಗ್ರಹ ಅಳತೆಯ ಪ್ರಕಾರ ಬೆಳೆ ಈ ಹಂತಕ್ಕೆ ಸಾಮಾನ್ಯ ಮಟ್ಟದಲ್ಲಿದೆ."),
                ev("synthetic" if latest["source"] == "synthetic" else "satellite", conf, src)), loc


def _weather_card(fc: dict, adv: list[dict]) -> dict:
    if fc.get("status") != "ok":
        return card("weather", B("Weather", "ಹವಾಮಾನ"), "insufficient",
                    B("Forecast is not available right now.", "ಈಗ ಮುನ್ಸೂಚನೆ ಲಭ್ಯವಿಲ್ಲ."), ev("none", "insufficient", fc.get("detail", "forecast unavailable")))
    if adv:
        top = max(adv, key=lambda a: a["severity"])
        return card("weather", B("Weather", "ಹವಾಮಾನ"), "action" if top["severity"] >= 3 else "watch",
                    B(" ".join(a["message"]["en"] for a in adv), " ".join(a["message"]["kn"] for a in adv)), ev("forecast", "moderate", "Open-Meteo forecast"))
    rain = sum(d["rain_mm"] or 0 for d in fc["daily"])
    return card("weather", B("Weather", "ಹವಾಮಾನ"), "normal",
                B(f"No weather risk flagged for the next days. About {rain:.0f} mm rain is forecast this week.",
                  f"ಮುಂದಿನ ದಿನಗಳಲ್ಲಿ ಹವಾಮಾನ ಅಪಾಯ ಕಂಡುಬಂದಿಲ್ಲ. ಈ ವಾರ ಸುಮಾರು {rain:.0f} ಮಿ.ಮೀ ಮಳೆ ಮುನ್ಸೂಚನೆ."),
                ev("forecast", "moderate", "Open-Meteo forecast"))


def _irrigation_card(ir: dict) -> dict:
    t = B("Water and irrigation", "ನೀರು ಮತ್ತು ನೀರಾವರಿ")
    if ir["status"] != "ok":
        return card("irrigation", t, "insufficient", NO_DATA, ev("none", "insufficient", "no ET0 forecast"))
    src = "forecast ET0 with starter Kc assumptions"
    e = ev("estimated", ir["confidence"], src)
    a, mm, L = ir["advice"], ir["net_need_mm"], ir.get("litres")
    if a == "rainfed":
        return card("irrigation", t, "normal" if mm < 10 else "watch",
                    B(f"Rainfed field. Crop water use minus useful rain is about {mm:.0f} mm this week.", f"ಮಳೆಯಾಧಾರಿತ ಹೊಲ. ಈ ವಾರ ಬೆಳೆ ನೀರಿನ ಬಳಕೆ ಮೈನಸ್ ಉಪಯುಕ್ತ ಮಳೆ ಸುಮಾರು {mm:.0f} ಮಿ.ಮೀ."), e)
    L = (round(L, -3) if L >= 100000 else round(L, -2)) if L else L
    vol = B(f" If you cover it, that is about {L:,.0f} litres for the whole field over the week.", f" ಅದನ್ನು ಪೂರೈಸಿದರೆ ವಾರಕ್ಕೆ ಇಡೀ ಹೊಲಕ್ಕೆ ಸುಮಾರು {L:,.0f} ಲೀಟರ್.") if L else B("", "")
    txt = {"not_needed": B("Irrigation is probably not needed in the next few days.", "ಮುಂದಿನ ಕೆಲವು ದಿನ ನೀರಾವರಿ ಬಹುಶಃ ಬೇಡ."),
           "delay": B("Useful rain is coming in the next 3 days. Consider delaying irrigation.", "ಮುಂದಿನ 3 ದಿನಗಳಲ್ಲಿ ಉಪಯುಕ್ತ ಮಳೆ ಬರಲಿದೆ. ನೀರಾವರಿ ಮುಂದೂಡುವುದನ್ನು ಪರಿಗಣಿಸಿ."),
           "irrigate": B(f"About {mm:.0f} mm of the crop's water need this week is not covered by rain (about {ir['gross_need_mm']} mm to apply at {round((ir['efficiency'] or 1) * 100)}% efficiency).",
                         f"ಈ ವಾರ ಬೆಳೆಯ ನೀರಿನ ಅಗತ್ಯದ ಸುಮಾರು {mm:.0f} ಮಿ.ಮೀ ಮಳೆಯಿಂದ ಪೂರೈಕೆಯಾಗುವುದಿಲ್ಲ ({round((ir['efficiency'] or 1) * 100)}% ದಕ್ಷತೆಯಲ್ಲಿ ಸುಮಾರು {ir['gross_need_mm']} ಮಿ.ಮೀ ನೀಡಬೇಕು)."),
           "irrigate_soon": B(f"Soil is dry and about {mm:.0f} mm of this week's need is not covered by rain (about {ir['gross_need_mm']} mm to apply). Irrigate soon.",
                              f"ಮಣ್ಣು ಒಣಗಿದೆ; ಈ ವಾರದ ಸುಮಾರು {mm:.0f} ಮಿ.ಮೀ ಅಗತ್ಯ ಮಳೆಯಿಂದ ಪೂರೈಕೆಯಾಗುವುದಿಲ್ಲ (ಸುಮಾರು {ir['gross_need_mm']} ಮಿ.ಮೀ ನೀಡಬೇಕು). ಶೀಘ್ರ ನೀರು ನೀಡಿ.")}[a]
    guess = B(" Add a soil-moisture reading to make this more reliable.", " ಇದನ್ನು ಹೆಚ್ಚು ನಂಬಿಕೆಯಾಗಿಸಲು ಮಣ್ಣಿನ ತೇವಾಂಶ ಅಳತೆ ಸೇರಿಸಿ.") if ir["confidence"] == "low" else B("", "")
    status = "action" if a == "irrigate_soon" else "watch" if a in ("irrigate",) else "normal"
    return card("irrigation", t, status, B(txt["en"] + vol["en"] + guess["en"], txt["kn"] + vol["kn"] + guess["kn"]), e,
                B("Check the soil by hand before irrigating.", "ನೀರು ಹಾಕುವ ಮೊದಲು ಮಣ್ಣನ್ನು ಕೈಯಿಂದ ಪರೀಕ್ಷಿಸಿ.") if a in ("irrigate", "irrigate_soon") else None)


def _sensor_card(s: Optional[dict]) -> dict:
    t = B("Field sensor", "ಹೊಲದ ಸೆನ್ಸರ್")
    if not s:
        return card("sensor", t, "insufficient", B("No sensor connected. Soil moisture is not measured.", "ಯಾವುದೇ ಸೆನ್ಸರ್ ಸಂಪರ್ಕಿಸಿಲ್ಲ. ಮಣ್ಣಿನ ತೇವಾಂಶ ಅಳೆಯುತ್ತಿಲ್ಲ."), ev("none", "insufficient", "no device"))
    age_h = (dt.datetime.now(dt.timezone.utc) - s["recorded_at"]).total_seconds() / 3600
    vals = ", ".join(f"{k} {s[k]:.1f}{u}" for k, u in (("soil_moisture_pct", "%"), ("soil_temp_c", " °C"), ("air_temp_c", " °C"), ("humidity_pct", "%")) if s.get(k) is not None)
    if age_h > 24:
        return card("sensor", t, "watch", B(f"Last reading is {age_h:.0f} hours old ({vals}). Check the device.", f"ಕೊನೆಯ ಅಳತೆ {age_h:.0f} ಗಂಟೆ ಹಳೆಯದು ({vals}). ಸಾಧನ ಪರಿಶೀಲಿಸಿ."), ev("measured", "low", "sensor reading older than 24 h"))
    return card("sensor", t, "normal", B(f"Latest reading: {vals}.", f"ಇತ್ತೀಚಿನ ಅಳತೆ: {vals}."), ev("measured", "high", "field sensor"))


def _photo_card(p: Optional[dict]) -> dict:
    t = B("Crop photo", "ಬೆಳೆ ಫೋಟೋ")
    if not p:
        return card("photo", t, "insufficient", B("No crop photo checked yet.", "ಇನ್ನೂ ಬೆಳೆ ಫೋಟೋ ಪರಿಶೀಲಿಸಿಲ್ಲ."), ev("none", "insufficient", "no photo"))
    i = p["indicators"]
    if i.get("status") != "ok":
        return card("photo", t, "insufficient", i.get("note") or NO_DATA, ev("none", "insufficient", "photo not usable"))
    return card("photo", t, "watch" if i["level"] == "look_closer" else "normal", i["note"], ev("estimated", "low", "photo colour fractions, no disease model"))


def build(farm: dict) -> dict:
    fid = str(farm["id"])
    day = (dt.date.today() - farm["planting_date"]).days
    stage = stage_of(farm["crop_type"], day)
    latest = q_one("""SELECT r.*, o.acquired_at, o.source, o.quality_score, o.pct_stress, o.area_stress_ha, o.stress_mask, o.meta
                      FROM crop_health_results r JOIN satellite_observations o ON o.id=r.observation_id
                      WHERE r.farm_id=%s AND o.acquired_at::date >= %s ORDER BY o.acquired_at DESC LIMIT 1""", (fid, farm["planting_date"]))
    c = q_one("SELECT ST_Y(ST_Centroid(boundary)) AS lat, ST_X(ST_Centroid(boundary)) AS lng FROM farms WHERE id=%s", (fid,))
    fc = fcs.forecast(c["lat"], c["lng"])
    adv = weather_alerts.detect(fc)
    sensor = q_one("SELECT * FROM sensor_readings WHERE farm_id=%s ORDER BY recorded_at DESC LIMIT 1", (fid,))
    photo = q_one("SELECT indicators, created_at FROM crop_photo_checks WHERE farm_id=%s ORDER BY created_at DESC LIMIT 1", (fid,))
    if sensor and sensor.get("soil_moisture_pct") is not None and (dt.datetime.now(dt.timezone.utc) - sensor["recorded_at"]).total_seconds() < 86400:
        sm, sm_src = sensor["soil_moisture_pct"], "sensor"
    elif farm.get("soil_moisture_pct") is not None:
        sm, sm_src = farm["soil_moisture_pct"], "entered"
    else:
        sm, sm_src = None, None
    ir = irrigation.compute(farm["crop_type"], stage, (fc.get("daily") or []) if fc.get("status") == "ok" else [], farm["irrigation_type"], farm["area_ha"], sm, sm_src)

    crop, loc = _crop_card(farm, latest)
    cards = [crop, _weather_card(fc, adv), _irrigation_card(ir), _sensor_card(sensor), _photo_card(photo)]
    soil_known = [k for k in ("soil_ph", "organic_carbon_pct", "nitrogen_kg_ha") if farm.get(k) is not None]
    cards.append(card("soil", B("Soil", "ಮಣ್ಣು"), "normal" if soil_known else "insufficient",
                      B("Soil values are on record (entered by you or from a test).", "ಮಣ್ಣಿನ ಮೌಲ್ಯಗಳು ದಾಖಲಾಗಿವೆ (ನೀವು ನಮೂದಿಸಿದ ಅಥವಾ ಪರೀಕ್ಷೆಯಿಂದ).") if soil_known else
                      B("No soil test on record. Do a soil test before choosing fertiliser.", "ಮಣ್ಣಿನ ಪರೀಕ್ಷೆ ದಾಖಲೆ ಇಲ್ಲ. ಗೊಬ್ಬರ ಆಯ್ಕೆ ಮಾಡುವ ಮೊದಲು ಮಣ್ಣಿನ ಪರೀಕ್ಷೆ ಮಾಡಿಸಿ."),
                      ev("entered", "moderate", "farm record") if soil_known else ev("none", "insufficient", "no soil record")))

    real = [x for x in cards if x["status"] != "insufficient"]
    status = max((x["status"] for x in cards), key=lambda s: RANK[s]) if real else "insufficient"
    core_missing = any(x["status"] == "insufficient" for x in cards if x["key"] in ("crop", "weather"))
    if real and status == "insufficient":
        status = "normal"
    limited = status == "normal" and core_missing          # never say "all normal" when crop or weather could not be checked
    if limited:
        status = "insufficient"
    head = {"normal": B("Everything looks normal today", "ಇಂದು ಎಲ್ಲವೂ ಸಾಮಾನ್ಯವಾಗಿದೆ"),
            "watch": B("Keep an eye on a few things", "ಕೆಲವು ವಿಷಯಗಳನ್ನು ಗಮನಿಸಿ"),
            "action": B("Action needed", "ಕ್ರಮ ಅಗತ್ಯ"),
            "insufficient": B("No problem found, but evidence is limited", "ಯಾವುದೇ ಸಮಸ್ಯೆ ಕಂಡುಬಂದಿಲ್ಲ, ಆದರೆ ಆಧಾರ ಸೀಮಿತವಾಗಿದೆ") if limited else B("Not enough evidence yet", "ಇನ್ನೂ ಸಾಕಷ್ಟು ಆಧಾರವಿಲ್ಲ")}[status]
    flagged = [x for x in cards if x["status"] in ("action", "watch")]
    todo = [x["action"] for x in sorted(flagged, key=lambda x: -RANK[x["status"]]) if x.get("action")]
    if not todo:
        todo = [B("No action needed today. Keep checking the field as usual.", "ಇಂದು ಯಾವುದೇ ಕ್ರಮ ಬೇಕಿಲ್ಲ. ಎಂದಿನಂತೆ ಹೊಲವನ್ನು ಗಮನಿಸುತ್ತಿರಿ.")] if status == "normal" else \
               [B("Add a satellite reading, a sensor or a soil test to get a clearer picture.", "ಸ್ಪಷ್ಟ ಚಿತ್ರಣಕ್ಕಾಗಿ ಉಪಗ್ರಹ ಅಳತೆ, ಸೆನ್ಸರ್ ಅಥವಾ ಮಣ್ಣಿನ ಪರೀಕ್ಷೆ ಸೇರಿಸಿ.")]
    why = [x["text"] for x in flagged] or [B("No concern found in the available data.", "ಲಭ್ಯ ಮಾಹಿತಿಯಲ್ಲಿ ಯಾವುದೇ ಆತಂಕ ಕಂಡುಬಂದಿಲ್ಲ.")]
    nxt = B("Weather and irrigation guidance refresh from the next forecast; satellite when a new clear image arrives (about every 5 days).",
            "ಮುಂದಿನ ಮುನ್ಸೂಚನೆಯೊಂದಿಗೆ ಹವಾಮಾನ ಮತ್ತು ನೀರಾವರಿ ಸಲಹೆ ನವೀಕರಣಗೊಳ್ಳುತ್ತದೆ; ಹೊಸ ಸ್ಪಷ್ಟ ಚಿತ್ರ ಬಂದಾಗ ಉಪಗ್ರಹ ಮಾಹಿತಿ (ಸುಮಾರು 5 ದಿನಕ್ಕೊಮ್ಮೆ).")
    gaps = [x["key"] for x in cards if x["status"] == "insufficient"]
    return {"farm": {"id": fid, "name": farm["name"], "crop_type": farm["crop_type"], "stage": stage, "days_after_planting": day, "area_ha": farm["area_ha"]},
            "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(), "status": status, "headline": head,
            "summary": {"what_happened": head, "where": crop["text"] if loc or crop["status"] in ("watch", "action") else B("No weak area found.", "ದುರ್ಬಲ ಭಾಗ ಕಂಡುಬಂದಿಲ್ಲ.") if latest else B("Location of any problem is unknown without a satellite reading.", "ಉಪಗ್ರಹ ಅಳತೆ ಇಲ್ಲದೆ ಸಮಸ್ಯೆಯ ಸ್ಥಳ ತಿಳಿಯದು."),
                        "why": why, "what_to_do": todo, "what_next": nxt},
            "cards": cards, "irrigation": ir, "weather_advisories": adv, "data_gaps": gaps,
            "labels": {"measured": "measured by a sensor", "synthetic": "SYNTHETIC DEMO data", "satellite": "from satellite", "forecast": "weather forecast", "entered": "entered by you",
                       "estimated": "estimated by a rule", "none": "not available"},
            "disclaimer": B("Rule-based advice from your data, not a diagnosis. Thresholds are generic assumptions and not locally validated.",
                            "ನಿಮ್ಮ ಮಾಹಿತಿಯ ಆಧಾರದ ನಿಯಮಾಧಾರಿತ ಸಲಹೆ, ರೋಗನಿರ್ಣಯವಲ್ಲ. ಮಿತಿಗಳು ಸಾಮಾನ್ಯ ಊಹೆಗಳು; ಸ್ಥಳೀಯವಾಗಿ ಪರಿಶೀಲಿಸಲಾಗಿಲ್ಲ.")}
