"""Builds bilingual (English + Kannada) alerts, stores them and delivers them per user preferences."""
from __future__ import annotations

from typing import Optional

from ..db import q_one, transaction, jsonb
from . import notify
from .anomaly import SEVERITY_NAMES

CROP_KN = {"rice": "ಭತ್ತ", "ragi": "ರಾಗಿ", "maize": "ಮೆಕ್ಕೆಜೋಳ", "sugarcane": "ಕಬ್ಬು", "cotton": "ಹತ್ತಿ",
           "tur": "ತೊಗರಿ", "groundnut": "ಕಡಲೆಕಾಯಿ"}
FACTOR_EN = {"water": "water shortage", "heat": "heat stress", "nutrient": "nutrient shortage",
             "pest": "pest or disease pressure", "other": "other causes"}
FACTOR_KN = {"water": "ನೀರಿನ ಕೊರತೆ", "heat": "ಅತಿಯಾದ ಶಾಖ", "nutrient": "ಪೋಷಕಾಂಶಗಳ ಕೊರತೆ",
             "pest": "ಕೀಟ ಅಥವಾ ರೋಗದ ಒತ್ತಡ", "other": "ಇತರ ಕಾರಣಗಳು"}
SEV_KN = ["ಮಾಹಿತಿ", "ಕಡಿಮೆ", "ಮಧ್ಯಮ", "ಹೆಚ್ಚು", "ಗಂಭೀರ"]
CONF_EN = {"high": "high", "moderate": "moderate", "low": "low"}
CONF_KN = {"high": "ಹೆಚ್ಚು", "moderate": "ಮಧ್ಯಮ", "low": "ಕಡಿಮೆ"}


ACTION_EN = {
    "water": "Check soil moisture and irrigation in the affected part of the field.",
    "heat": "Look for heat damage and consider irrigating in the cooler part of the day.",
    "nutrient": "Check leaf colour and consider a soil test before applying fertiliser.",
    "pest": "Walk through the affected patch and look for pests or disease on the leaves.",
    "other": "Visit the affected patch, note what you see and report it in the app.",
}
ACTION_KN = {
    "water": "ಬಾಧಿತ ಭಾಗದಲ್ಲಿ ಮಣ್ಣಿನ ತೇವಾಂಶ ಮತ್ತು ನೀರಾವರಿಯನ್ನು ಪರಿಶೀಲಿಸಿ.",
    "heat": "ಶಾಖದಿಂದ ಹಾನಿಯಾಗಿದೆಯೇ ನೋಡಿ; ತಂಪಾದ ಸಮಯದಲ್ಲಿ ನೀರು ಹಾಕುವುದನ್ನು ಪರಿಗಣಿಸಿ.",
    "nutrient": "ಎಲೆಯ ಬಣ್ಣ ನೋಡಿ; ಗೊಬ್ಬರ ಹಾಕುವ ಮೊದಲು ಮಣ್ಣಿನ ಪರೀಕ್ಷೆ ಮಾಡಿಸುವುದನ್ನು ಪರಿಗಣಿಸಿ.",
    "pest": "ಬಾಧಿತ ಭಾಗದಲ್ಲಿ ಓಡಾಡಿ ಎಲೆಗಳ ಮೇಲೆ ಕೀಟ ಅಥವಾ ರೋಗ ಇದೆಯೇ ನೋಡಿ.",
    "other": "ಬಾಧಿತ ಭಾಗಕ್ಕೆ ಭೇಟಿ ನೀಡಿ, ಕಂಡದ್ದನ್ನು ಗಮನಿಸಿ ಆ್ಯಪ್‌ನಲ್ಲಿ ತಿಳಿಸಿ.",
}


def build(kind: str, farm: dict, obs: dict, res: Optional[dict]) -> tuple[dict, dict, dict]:
    name, crop = farm["name"], farm["crop_type"]
    day = obs["acquired_at"].date().isoformat() if obs and obs.get("acquired_at") else ""
    if kind == "ask_farmer":
        return (
            {"en": f"Please check your field: {name}", "kn": f"ದಯವಿಟ್ಟು ನಿಮ್ಮ ಹೊಲವನ್ನು ಪರಿಶೀಲಿಸಿ: {name}"},
            {"en": "We could not get a clear satellite view (clouds or too few usable pixels), so we cannot judge crop health "
                   "from space right now. Please look at the crop and report what you see (leaf colour, wilting, pests, recent watering).",
             "kn": "ಮೋಡ ಅಥವಾ ಸಾಕಷ್ಟು ಸ್ಪಷ್ಟ ಪಿಕ್ಸೆಲ್‌ಗಳಿಲ್ಲದ ಕಾರಣ ಉಪಗ್ರಹದಿಂದ ಬೆಳೆ ಆರೋಗ್ಯವನ್ನು ಈಗ ಅಂದಾಜಿಸಲು ಸಾಧ್ಯವಾಗಿಲ್ಲ. "
                   "ದಯವಿಟ್ಟು ಬೆಳೆಯನ್ನು ನೋಡಿ ಎಲೆಯ ಬಣ್ಣ, ಬಾಡುವಿಕೆ, ಕೀಟಗಳು ಮತ್ತು ಇತ್ತೀಚಿನ ನೀರಾವರಿಯ ಬಗ್ಗೆ ತಿಳಿಸಿ."},
            {"reason": "no_usable_image",
             "action": {"en": "Look at the crop and report what you see in the app (Tell us what you see).",
                        "kn": "ಬೆಳೆಯನ್ನು ನೋಡಿ ಆ್ಯಪ್‌ನಲ್ಲಿ (ನೀವು ಏನು ನೋಡುತ್ತಿದ್ದೀರಿ ತಿಳಿಸಿ) ವರದಿ ಮಾಡಿ."}})
    ndvi, exp = res["current_ndvi"], obs["expected_ndvi"]
    stress_pct, stress_ha = obs.get("pct_stress") or 0, obs.get("area_stress_ha") or 0
    f = res["top_factor"]
    cl = res["confidence_level"]
    sev = res["severity"]
    common = {"ndvi": round(ndvi, 2), "expected_ndvi": round(exp, 2), "stress_pct": round(stress_pct), "date": day}
    if kind in ("anomaly", "escalation"):
        head = "Crop stress signal" if kind == "anomaly" else "Crop stress signal getting worse"
        head_kn = "ಬೆಳೆ ಒತ್ತಡದ ಸೂಚನೆ" if kind == "anomaly" else "ಬೆಳೆ ಒತ್ತಡದ ಸೂಚನೆ ಹೆಚ್ಚಾಗಿದೆ"
        en = (f"The satellite image of {day} shows NDVI {ndvi:.2f}, against about {exp:.2f} expected for {crop} at this stage. "
              f"About {stress_pct:.0f}% of the field ({stress_ha:.2f} ha) is below the stress level. "
              f"Possible contributing factor: {FACTOR_EN[f]} ({res['factors'][f]}%). Evidence confidence: {CONF_EN[cl]}. "
              f"Severity: {SEVERITY_NAMES[sev].title()}. This is an estimate from satellite data, not a diagnosis; please check the field.")
        kn = (f"{day}ರ ಉಪಗ್ರಹ ಚಿತ್ರದಲ್ಲಿ NDVI {ndvi:.2f} ಇದೆ; ಈ ಹಂತದಲ್ಲಿ {CROP_KN[crop]}ಗೆ ಸುಮಾರು {exp:.2f} ನಿರೀಕ್ಷಿತ. "
              f"ಹೊಲದ ಸುಮಾರು {stress_pct:.0f}% ({stress_ha:.2f} ಹೆ.) ಒತ್ತಡ ಮಟ್ಟಕ್ಕಿಂತ ಕಡಿಮೆ ಇದೆ. "
              f"ಸಂಭವನೀಯ ಕಾರಣ: {FACTOR_KN[f]} ({res['factors'][f]}%). ವಿಶ್ವಾಸ: {CONF_KN[cl]}. ತೀವ್ರತೆ: {SEV_KN[sev]}. "
              f"ಇದು ಉಪಗ್ರಹ ಡೇಟಾದ ಅಂದಾಜು, ರೋಗನಿರ್ಣಯವಲ್ಲ; ದಯವಿಟ್ಟು ಹೊಲವನ್ನು ಪರಿಶೀಲಿಸಿ.")
        return ({"en": f"{head} on {name}", "kn": f"{name} ಜಮೀನಿನಲ್ಲಿ {head_kn}"}, {"en": en, "kn": kn},
                {**common, "top_factor": f, "factors": res["factors"], "confidence": cl,
                 "action": {"en": ACTION_EN[f], "kn": ACTION_KN[f]}})
    if kind == "improving":
        return ({"en": f"Crop health improving on {name}", "kn": f"{name} ಜಮೀನಿನಲ್ಲಿ ಬೆಳೆ ಆರೋಗ್ಯ ಸುಧಾರಿಸುತ್ತಿದೆ"},
                {"en": f"The latest image ({day}) shows NDVI {ndvi:.2f} and the stressed share is going down. Keep watching the field.",
                 "kn": f"ಇತ್ತೀಚಿನ ಚಿತ್ರದಲ್ಲಿ ({day}) NDVI {ndvi:.2f} ಇದ್ದು ಒತ್ತಡದ ಪ್ರದೇಶ ಕಡಿಮೆಯಾಗುತ್ತಿದೆ. ಹೊಲವನ್ನು ಗಮನಿಸುತ್ತಿರಿ."}, common)
    return ({"en": f"Crop stress signal cleared on {name}", "kn": f"{name} ಜಮೀನಿನಲ್ಲಿ ಬೆಳೆ ಒತ್ತಡದ ಸೂಚನೆ ಕಡಿಮೆಯಾಗಿದೆ"},
            {"en": f"The last two usable images ({day}) are back within the normal range (NDVI {ndvi:.2f}). No action needed.",
             "kn": f"ಕೊನೆಯ ಎರಡು ಸ್ಪಷ್ಟ ಚಿತ್ರಗಳಲ್ಲಿ ({day}) ಬೆಳೆ ಸಾಮಾನ್ಯ ಮಟ್ಟಕ್ಕೆ ಮರಳಿದೆ (NDVI {ndvi:.2f}). ಯಾವುದೇ ಕ್ರಮ ಅಗತ್ಯವಿಲ್ಲ."}, common)


def create_and_deliver(kind: str, farm: dict, obs: Optional[dict], res: Optional[dict]) -> str:
    title, message, details = build(kind, farm, obs or {}, res)
    sev = 1 if kind == "ask_farmer" else 0 if kind in ("improving", "resolved") else res["severity"]
    db_kind = {"escalation": "anomaly", "ask_farmer": "ground_info"}.get(kind, kind)
    user = q_one("SELECT id, email, preferred_language FROM users WHERE id=%s", (farm["user_id"],))
    prefs = q_one("SELECT * FROM notification_preferences WHERE user_id=%s", (farm["user_id"],)) or {
        "inapp": True, "email": True, "sms": True, "push": True, "min_severity": 0, "quiet_start": None, "quiet_end": None}
    lang = user["preferred_language"]
    with transaction() as c:
        alert = c.execute(
            """INSERT INTO alerts (user_id, farm_id, observation_id, alert_type, severity, anomaly_state, title, message, details)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
            (farm["user_id"], farm["id"], obs.get("id") if obs else None, db_kind, sev,
             res["anomaly_state"] if res else None, jsonb(title), jsonb(message), jsonb(details))).fetchone()
        aid = alert["id"]

        def log(channel: str, status: str, detail: str = "") -> None:
            c.execute("INSERT INTO notifications (alert_id, user_id, channel, language, status, detail) VALUES (%s,%s,%s,%s,%s,%s)",
                      (aid, farm["user_id"], channel, lang, status, detail))

        log("inapp", "sent" if prefs["inapp"] else "skipped", "" if prefs["inapp"] else "disabled by user")
        quiet = notify.in_quiet_hours(prefs["quiet_start"], prefs["quiet_end"]) and sev < 4
        external_ok = sev >= prefs["min_severity"] and not quiet
        why = "" if external_ok else ("quiet hours" if quiet else "below minimum severity")
        for ch in ("email", "sms", "push"):
            if not prefs[ch]:
                log(ch, "skipped", "disabled by user")
            elif not external_ok:
                log(ch, "skipped", why)
            elif ch == "email":
                status, detail = notify.send_email(user["email"], title[lang], message[lang])
                log(ch, status, detail)
            else:
                log(ch, "not_configured", "no provider connected")
    return str(aid)
