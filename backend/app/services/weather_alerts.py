"""Weather advisories from the Open-Meteo forecast, de-duplicated and resolvable.

Rules (thresholds are generic assumptions, not validated for any district):
rain in the next 24 h, heavy rain (>=50 mm day), heat (>=38 C), strong wind (>=40 km/h), long very humid spell (>=90% for 12 h in
the next 48 h; this only means conditions that fungi like, never a disease). Open-Meteo gives no official warnings."""
from __future__ import annotations

from typing import Optional

from ..db import jsonb, q_all, q_exec, q_one


def B(en: str, kn: str) -> dict:
    return {"en": en, "kn": kn}


def detect(fc: dict) -> list[dict]:
    """Pure: forecast dict (services.forecast.forecast result) -> list of advisories. Empty when there is no usable forecast."""
    if not fc or fc.get("status") != "ok":
        return []
    out: list[dict] = []
    hourly, daily = fc.get("hourly") or [], fc.get("daily") or []
    r24 = sum(h["rain_mm"] or 0 for h in hourly[:24])
    p24 = max([h["rain_prob"] or 0 for h in hourly[:24]] or [0])
    if r24 >= 2 and p24 >= 50:
        out.append({"code": "rain_24h", "severity": 1, "value": round(r24, 1),
                    "title": B("Rain expected in the next 24 hours", "ಮುಂದಿನ 24 ಗಂಟೆಗಳಲ್ಲಿ ಮಳೆ ನಿರೀಕ್ಷೆ"),
                    "message": B(f"About {r24:.0f} mm of rain is forecast in the next 24 hours. Hold irrigation and spraying that can be washed off.",
                                 f"ಮುಂದಿನ 24 ಗಂಟೆಗಳಲ್ಲಿ ಸುಮಾರು {r24:.0f} ಮಿ.ಮೀ ಮಳೆ ಮುನ್ಸೂಚನೆ. ನೀರಾವರಿ ಮತ್ತು ಔಷಧ ಸಿಂಪಡಣೆಯನ್ನು ಮುಂದೂಡಿ.")})
    heavy = next((d for d in daily if (d["rain_mm"] or 0) >= 50), None)
    if heavy:
        out.append({"code": "heavy_rain", "severity": 3, "value": heavy["rain_mm"], "date": heavy["date"],
                    "title": B("Heavy rain forecast", "ಭಾರೀ ಮಳೆ ಮುನ್ಸೂಚನೆ"),
                    "message": B(f"About {heavy['rain_mm']:.0f} mm is forecast on {heavy['date']}. Make sure water can drain from the field.",
                                 f"{heavy['date']} ರಂದು ಸುಮಾರು {heavy['rain_mm']:.0f} ಮಿ.ಮೀ ಮಳೆ ಮುನ್ಸೂಚನೆ. ಹೊಲದಿಂದ ನೀರು ಹರಿದುಹೋಗುವಂತೆ ನೋಡಿಕೊಳ್ಳಿ.")})
    hot = next((d for d in daily[:3] if (d["tmax_c"] or 0) >= 38), None)
    if hot:
        out.append({"code": "heat", "severity": 2, "value": hot["tmax_c"], "date": hot["date"],
                    "title": B("Heat expected", "ಅತಿಯಾದ ಶಾಖ ನಿರೀಕ್ಷೆ"),
                    "message": B(f"Maximum temperature near {hot['tmax_c']:.0f} °C on {hot['date']}. Irrigate in the cooler part of the day if the crop needs water.",
                                 f"{hot['date']} ರಂದು ಗರಿಷ್ಠ ತಾಪಮಾನ ಸುಮಾರು {hot['tmax_c']:.0f} °C. ಬೆಳೆಗೆ ನೀರು ಬೇಕಿದ್ದರೆ ತಂಪಾದ ಸಮಯದಲ್ಲಿ ನೀಡಿ.")})
    wind = next((d for d in daily[:3] if (d["wind_kmh"] or 0) >= 40), None)
    if wind:
        out.append({"code": "wind", "severity": 2, "value": wind["wind_kmh"], "date": wind["date"],
                    "title": B("Strong wind expected", "ಬಲವಾದ ಗಾಳಿ ನಿರೀಕ್ಷೆ"),
                    "message": B(f"Wind up to {wind['wind_kmh']:.0f} km/h on {wind['date']}. Avoid spraying; tall crops may lodge.",
                                 f"{wind['date']} ರಂದು ಗಾಳಿ {wind['wind_kmh']:.0f} ಕಿ.ಮೀ/ಗಂ ವರೆಗೆ. ಸಿಂಪಡಣೆ ಬೇಡ; ಎತ್ತರದ ಬೆಳೆಗಳು ಬೀಳಬಹುದು.")})
    humid = [h for h in hourly[:48] if (h["humidity"] or 0) >= 90]
    if len(humid) >= 12:
        out.append({"code": "humid", "severity": 1, "value": len(humid),
                    "title": B("Long humid spell", "ದೀರ್ಘ ತೇವಾಂಶದ ಅವಧಿ"),
                    "message": B(f"Humidity stays at 90% or more for about {len(humid)} of the next 48 hours. Such weather suits leaf fungi; check leaves, this is not a diagnosis.",
                                 f"ಮುಂದಿನ 48 ಗಂಟೆಗಳಲ್ಲಿ ಸುಮಾರು {len(humid)} ಗಂಟೆ ತೇವಾಂಶ 90% ಅಥವಾ ಹೆಚ್ಚು. ಇಂತಹ ಹವೆ ಎಲೆ ಶಿಲೀಂಧ್ರಕ್ಕೆ ಅನುಕೂಲ; ಎಲೆಗಳನ್ನು ಪರಿಶೀಲಿಸಿ, ಇದು ರೋಗನಿರ್ಣಯವಲ್ಲ.")})
    return out


def sync(farm: dict, fc: dict) -> dict:
    """Create alerts for new advisories (one active alert per farm+code), resolve those that no longer apply.
    A failed forecast changes nothing (no false 'all clear')."""
    if not fc or fc.get("status") != "ok":
        return {"created": 0, "resolved": 0, "skipped": "no_forecast"}
    cur = {a["code"]: a for a in detect(fc)}
    active = {r["dedupe_key"]: r["id"] for r in q_all(
        "SELECT id, dedupe_key FROM alerts WHERE farm_id=%s AND dedupe_key LIKE 'wx:%%' AND resolved_at IS NULL", (str(farm["id"]),))}
    created = 0
    for code, a in cur.items():
        key = f"wx:{code}"
        if key in active:
            continue
        q_exec("""INSERT INTO alerts (user_id, farm_id, alert_type, severity, title, message, details, dedupe_key)
                  VALUES (%s,%s,'weather',%s,%s,%s,%s,%s)""",
               (farm["user_id"], farm["id"], a["severity"], jsonb(a["title"]), jsonb(a["message"]),
                jsonb({"code": code, "value": a["value"], "source": "open-meteo forecast"}), key))
        created += 1
    resolved = 0
    for key, aid in active.items():
        if key[3:] not in cur:
            resolved += q_exec("UPDATE alerts SET resolved_at=now(), is_read=true WHERE id=%s", (str(aid),))
    return {"created": created, "resolved": resolved}
