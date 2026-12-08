"""Farm decision engine (the "central orchestrator" for what the farmer sees).

The satellite pipeline (services/orchestrator.py) and the specialist services (forecast, irrigation, soil, yield, weather alerts)
already exist. This module does NOT repeat their work. It takes their latest stored/derived results, checks them against each other,
resolves conflicts, ranks risks and produces ONE consistent set of farmer-facing decisions.

Rules, not an LLM: every number comes from a stored record or a transparent calculation. Nothing here invents a measurement.
  * Unknown is never treated as zero; a missing input is listed as missing and lowers confidence.
  * A forecast is labelled a forecast, a satellite value satellite-derived, a typed value farmer-entered, a rule estimate an estimate.
  * "Completed" on an action is the farmer's statement; nothing verifies the physical work.
  * Thresholds are generic starter assumptions, not locally validated.

`decide(ctx)` is pure (no database, no network) so it can be tested with hand-made evidence. `build(farm)` gathers the evidence."""
from __future__ import annotations

import datetime as dt
import math
from typing import Any, Optional

import hashlib

from ..db import jsonb, q_all, q_exec, q_one
from ..domain import CROPS, stage_of
from . import forecast as fcs, irrigation, processing, weather_alerts, yield_intel, yield_model
from .advisor import DIR_EN, DIR_KN
from .alerts_service import CROP_KN

VERSION = "farm-brain-0.1-rules"
STAGES = irrigation.STAGES
STAGE_EN = {"prePlant": "before planting", "establishment": "establishment", "vegetative": "vegetative growth", "reproductive": "flowering and grain filling", "ripening": "ripening"}
STAGE_KN = {"prePlant": "ನಾಟಿಗೆ ಮುನ್ನ", "establishment": "ಆರಂಭಿಕ ಹಂತ", "vegetative": "ಬೆಳವಣಿಗೆ ಹಂತ", "reproductive": "ಹೂ ಮತ್ತು ಕಾಳು ಕಟ್ಟುವ ಹಂತ", "ripening": "ಪಕ್ವತೆಯ ಹಂತ"}
STAGE_CUT = (0.18, 0.5, 0.78)                     # same ratios as domain.stage_of
CONF_Q = {"high": 1.0, "moderate": 0.7, "low": 0.4, "insufficient": 0.2}
LIK_W = {"high": 1.0, "medium": 0.7, "low": 0.4, "unknown": 0.5}
SATELLITE_REVISIT_DAYS = 5                        # Sentinel-2 revisit, before clouds
STALE_SATELLITE_DAYS = 12
SNOOZE_HOURS = 24
EVIDENCE_TYPES = ("measured", "farmer_entered", "satellite_derived", "weather_forecast", "external_modelled", "image_inferred", "ai_interpreted", "unknown")


def B(en: str, kn: str) -> dict:
    return {"en": en, "kn": kn}


def ev(kind: str, source: str, at: Any = None, synthetic: bool = False) -> dict:
    return {"type": kind, "source": source, "observed_at": at.isoformat() if hasattr(at, "isoformat") else at, "synthetic": synthetic}


def _d(x: Any) -> str:
    if isinstance(x, str):
        x = dt.date.fromisoformat(x[:10])
    if isinstance(x, dt.datetime):
        x = x.date()
    return f"{x.day} {x:%b}"


# ----------------------------------------------------------------------------------------------- ranking
def score(severity: int, likelihood: str, hours: float, confidence: str) -> float:
    """severity (0-3) x likelihood x time-sensitivity x evidence quality. Higher = more urgent."""
    t = 1.0 if hours <= 24 else 0.8 if hours <= 72 else 0.6 if hours <= 168 else 0.4
    return round(severity * LIK_W[likelihood] * t * (0.5 + 0.5 * CONF_Q[confidence]), 2)


def bucket(s: float) -> str:
    return "urgent" if s >= 1.5 else "high" if s >= 1.0 else "medium" if s >= 0.5 else "low"


def _cand(key: str, code: str, category: str, severity: int, likelihood: str, hours: float, confidence: str, *, title: dict, what: dict,
          why: dict, do: dict, when: dict, ignore: dict, benefit: dict, evidence: list, missing: Optional[list] = None,
          valid_until: Optional[dt.datetime] = None, method: Optional[dict] = None, kind: str = "immediate", link: Optional[dict] = None) -> dict:
    s = score(severity, likelihood, hours, confidence)
    return {"key": key, "code": code, "category": category, "kind": kind, "severity": severity, "likelihood": likelihood, "hours": hours,
            "score": s, "priority": bucket(s), "confidence": confidence, "title": title, "what": what, "why": why, "do": do, "when": when,
            "ignore": ignore, "benefit": benefit, "evidence": evidence, "missing": missing or [], "method": method,
            "valid_until": valid_until.isoformat() if valid_until else None, "link": link}


# ----------------------------------------------------------------------------------------------- irrigation
def _window(daily: list[dict]) -> Optional[dict]:
    """First of the next 3 forecast days that is dry and not windy. Practical timing only; it is not a soil-based schedule."""
    for i, d in enumerate(daily[:3]):
        if (d.get("rain_mm") or 0) < 2 and (d.get("wind_kmh") or 0) < 30 and (d.get("rain_prob") or 0) < 50:
            return {"date": d["date"], "offset": i, "hot": (d.get("tmax_c") or 0) >= 36}
    return None


def _round_litres(v: float) -> int:
    return int(round(v, -3)) if v >= 100000 else int(round(v, -2))


def irrigation_view(farm: dict, fc: dict, moisture: tuple[Optional[float], Optional[str]], today: dt.date) -> dict:
    """The one irrigation answer used everywhere (dashboard, advisor wording, assistant). Water depth, area and litres are computed from the
    SAME displayed numbers: litres = applied depth (mm) x area (ha) x 10,000 L per mm per ha. A 7-day deficit is a weekly estimate, never
    an instruction to irrigate immediately."""
    day = (today - farm["planting_date"]).days
    stage = stage_of(farm["crop_type"], day)
    daily = (fc.get("daily") or []) if fc.get("status") == "ok" else []
    sm, sm_src = moisture
    ir = irrigation.compute(farm["crop_type"], stage, daily, farm["irrigation_type"], farm["area_ha"], sm, sm_src)
    missing = []
    if sm is None:
        missing.append("soil_moisture")
    if fc.get("status") != "ok":
        missing.append("forecast")
    base = {"status": ir["status"], "stage": stage, "confidence": ir["confidence"], "assumptions": ir["assumptions"], "missing": missing,
            "moisture": {"value": sm, "source": sm_src}, "irrigation_type": farm["irrigation_type"], "area_ha": farm["area_ha"]}
    if ir["status"] != "ok":
        base.update(needed="unknown", headline=B("Not enough information to estimate water need.", "ನೀರಿನ ಅಗತ್ಯ ಅಂದಾಜಿಸಲು ಸಾಕಷ್ಟು ಮಾಹಿತಿ ಇಲ್ಲ."),
                    reason=ir.get("reason"), window=None, chain=[], consistent=True)
        return base
    net, eff, gross, area = ir["net_need_mm"], ir["efficiency"], ir["gross_need_mm"], farm["area_ha"]
    rain3 = sum((d.get("rain_mm") or 0) for d in daily[:3])
    advice = ir["advice"]
    win = _window(daily)
    if advice == "rainfed":
        needed = "rainfed"
    elif advice == "not_needed":
        needed = "no"
    elif advice == "delay":
        needed = "wait"
    elif sm is None:
        needed = "check_first"                         # a weather estimate alone never becomes "irrigate now"
    elif advice == "irrigate_soon":
        needed = "soon"
    else:
        needed = "plan"
    litres = _round_litres(gross * area * 10000) if gross is not None else None
    chain = [{"key": "et0", "value": ir["et0_mm"], "unit": "mm"}, {"key": "kc", "value": ir["kc"], "unit": ""}, {"key": "etc", "value": ir["etc_mm"], "unit": "mm"},
             {"key": "rain", "value": ir["rain_mm"], "unit": "mm"}, {"key": "eff_rain", "value": ir["effective_rain_mm"], "unit": "mm"},
             {"key": "net", "value": net, "unit": "mm"}]
    if gross is not None:
        chain += [{"key": "efficiency", "value": round(eff * 100), "unit": "%"}, {"key": "gross", "value": gross, "unit": "mm"},
                  {"key": "area", "value": round(area, 2), "unit": "ha"}, {"key": "litres", "value": litres, "unit": "L"}]
    # consistency check on the displayed numbers (rounding of litres is deliberate and bounded)
    ok = True
    if gross is not None and litres:
        ok = abs(litres - gross * round(area, 3) * 10000) / litres < 0.012 and abs(ir["etc_mm"] - ir["kc"] * ir["et0_mm"]) < 0.5 and abs(net - max(0, ir["etc_mm"] - ir["effective_rain_mm"])) < 0.3
    base.update(needed=needed, days=ir["days"], et0_mm=ir["et0_mm"], kc=ir["kc"], etc_mm=ir["etc_mm"], rain_mm=ir["rain_mm"], effective_rain_mm=ir["effective_rain_mm"],
                deficit_mm=net, efficiency=eff, gross_mm=gross, litres=litres, m3=round(litres / 1000, 1) if litres else None, rain_next3_mm=round(rain3, 1),
                window=win, chain=chain, consistent=ok)
    mm = f"{net:.0f}"
    if needed == "no":
        h = B("No extra irrigation is likely needed in the next few days.", "ಮುಂದಿನ ಕೆಲವು ದಿನ ಹೆಚ್ಚುವರಿ ನೀರಾವರಿ ಬಹುಶಃ ಬೇಡ.")
    elif needed == "wait":
        h = B(f"Wait: about {rain3:.0f} mm of rain is forecast in the next 3 days. Re-check the soil after the rain.", f"ಕಾಯಿರಿ: ಮುಂದಿನ 3 ದಿನಗಳಲ್ಲಿ ಸುಮಾರು {rain3:.0f} ಮಿ.ಮೀ ಮಳೆ ಮುನ್ಸೂಚನೆ. ಮಳೆಯ ನಂತರ ಮಣ್ಣನ್ನು ಮತ್ತೆ ನೋಡಿ.")
    elif needed == "check_first":
        h = B(f"The crop may need about {mm} mm more water this week than rain will supply, but the soil moisture is not known. Check the soil by hand first; do not irrigate on this estimate alone.",
              f"ಈ ವಾರ ಮಳೆಗಿಂತ ಸುಮಾರು {mm} ಮಿ.ಮೀ ಹೆಚ್ಚು ನೀರು ಬೆಳೆಗೆ ಬೇಕಾಗಬಹುದು, ಆದರೆ ಮಣ್ಣಿನ ತೇವಾಂಶ ತಿಳಿದಿಲ್ಲ. ಮೊದಲು ಮಣ್ಣನ್ನು ಕೈಯಿಂದ ಪರೀಕ್ಷಿಸಿ; ಈ ಅಂದಾಜಿನ ಮೇಲೆ ಮಾತ್ರ ನೀರು ಹಾಕಬೇಡಿ.")
    elif needed == "soon":
        h = B(f"Soil moisture is low and about {mm} mm of water is not covered by rain this week. Plan to irrigate soon.", f"ಮಣ್ಣಿನ ತೇವಾಂಶ ಕಡಿಮೆ ಇದೆ ಮತ್ತು ಈ ವಾರ ಸುಮಾರು {mm} ಮಿ.ಮೀ ನೀರು ಮಳೆಯಿಂದ ಸಿಗುವುದಿಲ್ಲ. ಶೀಘ್ರ ನೀರಾವರಿಗೆ ಯೋಜಿಸಿ.")
    elif needed == "plan":
        h = B(f"About {mm} mm of water is not covered by rain this week. Plan irrigation in the coming days and confirm with a soil check.", f"ಈ ವಾರ ಸುಮಾರು {mm} ಮಿ.ಮೀ ನೀರು ಮಳೆಯಿಂದ ಸಿಗುವುದಿಲ್ಲ. ಮುಂದಿನ ದಿನಗಳಲ್ಲಿ ನೀರಾವರಿಗೆ ಯೋಜಿಸಿ ಮತ್ತು ಮಣ್ಣಿನ ಪರೀಕ್ಷೆಯಿಂದ ಖಚಿತಪಡಿಸಿ.")
    else:
        h = B(f"Rainfed field: crop water use minus useful rain is about {mm} mm this week. No irrigation volume is given for a rainfed field.", f"ಮಳೆಯಾಧಾರಿತ ಹೊಲ: ಈ ವಾರ ಬೆಳೆ ನೀರಿನ ಬಳಕೆ ಮೈನಸ್ ಉಪಯುಕ್ತ ಮಳೆ ಸುಮಾರು {mm} ಮಿ.ಮೀ. ಮಳೆಯಾಧಾರಿತ ಹೊಲಕ್ಕೆ ನೀರಿನ ಪ್ರಮಾಣ ನೀಡುವುದಿಲ್ಲ.")
    base["headline"] = h
    if litres and needed in ("check_first", "soon", "plan"):
        base["volume_text"] = B(f"If you irrigate to cover it: about {gross:.0f} mm applied (the {net:.0f} mm need divided by {round(eff * 100)}% efficiency) over {area:.2f} ha is about {litres:,} litres ({litres / 1000:,.0f} m³) for the week, not for one irrigation.",
                                f"ಅದನ್ನು ಪೂರೈಸಲು ನೀರು ಹಾಕಿದರೆ: ಸುಮಾರು {gross:.0f} ಮಿ.ಮೀ ({net:.0f} ಮಿ.ಮೀ ಅಗತ್ಯ ÷ {round(eff * 100)}% ದಕ್ಷತೆ) × {area:.2f} ಹೆ ≈ {litres:,} ಲೀಟರ್ ({litres / 1000:,.0f} ಘ.ಮೀ) — ಇದು ವಾರಕ್ಕೆ, ಒಂದು ಬಾರಿಗಲ್ಲ.")
    return base


# ----------------------------------------------------------------------------------------------- helpers over the forecast
def _hail_day(daily: list[dict]) -> Optional[dict]:
    return next((d for d in daily[:3] if d.get("code") in (96, 99)), None)


def _weather_candidates(fc: dict, now: dt.datetime) -> list[dict]:
    if fc.get("status") != "ok":
        return []
    src = ev("weather_forecast", "Open-Meteo forecast", fc.get("fetched_at"))
    out = []
    for a in weather_alerts.detect(fc):
        c, date = a["code"], a.get("date")
        ends = now + dt.timedelta(days=1)
        if c == "heavy_rain":
            out.append(_cand(f"wx_heavy_rain:{date}", c, "weather", 3, "medium", 72, "moderate", title=B("Heavy rain is forecast", "ಭಾರೀ ಮಳೆ ಮುನ್ಸೂಚನೆ"),
                what=B(f"About {a['value']:.0f} mm of rain is forecast for {_d(date)}.", f"{_d(date)} ರಂದು ಸುಮಾರು {a['value']:.0f} ಮಿ.ಮೀ ಮಳೆ ಮುನ್ಸೂಚನೆ."),
                why=B("The weather model expects a heavy rain day. Forecasts can change and the exact amount at your field may differ.", "ಹವಾಮಾನ ಮಾದರಿ ಭಾರೀ ಮಳೆಯ ದಿನ ನಿರೀಕ್ಷಿಸುತ್ತದೆ. ಮುನ್ಸೂಚನೆ ಬದಲಾಗಬಹುದು; ನಿಮ್ಮ ಹೊಲದಲ್ಲಿನ ಪ್ರಮಾಣ ಭಿನ್ನವಾಗಿರಬಹುದು."),
                do=B("Make sure water can drain out of the field and the bunds are in order. Do not irrigate or spray before the rain.", "ಹೊಲದಿಂದ ನೀರು ಹರಿದುಹೋಗುವಂತೆ ನೋಡಿಕೊಳ್ಳಿ, ಬದುಗಳನ್ನು ಸರಿಪಡಿಸಿ. ಮಳೆಗೆ ಮುನ್ನ ನೀರಾವರಿ ಅಥವಾ ಸಿಂಪಡಣೆ ಮಾಡಬೇಡಿ."),
                when=B(f"Before {_d(date)}", f"{_d(date)} ಕ್ಕಿಂತ ಮೊದಲು"),
                ignore=B("Standing water can stress roots and wash away sprays or fertiliser.", "ನಿಂತ ನೀರು ಬೇರಿಗೆ ಒತ್ತಡ ತರಬಹುದು; ಸಿಂಪಡಣೆ ಅಥವಾ ಗೊಬ್ಬರ ಕೊಚ್ಚಿಹೋಗಬಹುದು."),
                benefit=B("Less water-logging and less wasted input.", "ನೀರು ನಿಲ್ಲುವುದು ಮತ್ತು ವ್ಯರ್ಥ ಖರ್ಚು ಕಡಿಮೆ."), evidence=[src], valid_until=dt.datetime.combine(dt.date.fromisoformat(date), dt.time(23, 59), tzinfo=now.tzinfo) if date else ends,
                method=B("Rule: daily rain of 50 mm or more in the forecast.", "ನಿಯಮ: ಮುನ್ಸೂಚನೆಯಲ್ಲಿ ದಿನಕ್ಕೆ 50 ಮಿ.ಮೀ ಅಥವಾ ಹೆಚ್ಚು ಮಳೆ.")))
        elif c == "heat":
            out.append(_cand(f"wx_heat:{date}", c, "weather", 2, "medium", 72, "moderate", title=B("Hot weather expected", "ಬಿಸಿ ಹವಾಮಾನ ನಿರೀಕ್ಷೆ"),
                what=B(f"Maximum temperature near {a['value']:.0f} °C on {_d(date)}.", f"{_d(date)} ರಂದು ಗರಿಷ್ಠ ತಾಪಮಾನ ಸುಮಾರು {a['value']:.0f} °C."),
                why=B("The forecast shows a very hot day, which raises crop water use.", "ಮುನ್ಸೂಚನೆಯಲ್ಲಿ ಬಹಳ ಬಿಸಿ ದಿನ ಕಾಣುತ್ತದೆ; ಇದರಿಂದ ಬೆಳೆಯ ನೀರಿನ ಬಳಕೆ ಹೆಚ್ಚುತ್ತದೆ."),
                do=B("Check the soil before the hot day. If the crop needs water, irrigate in the cooler early morning or evening.", "ಬಿಸಿ ದಿನಕ್ಕೆ ಮುನ್ನ ಮಣ್ಣನ್ನು ಪರೀಕ್ಷಿಸಿ. ಬೆಳೆಗೆ ನೀರು ಬೇಕಿದ್ದರೆ ತಂಪಾದ ಬೆಳಗ್ಗೆ ಅಥವಾ ಸಂಜೆ ನೀಡಿ."),
                when=B(f"Before {_d(date)}", f"{_d(date)} ಕ್ಕಿಂತ ಮೊದಲು"), ignore=B("Heat can dry the soil quickly and stress the crop.", "ಶಾಖ ಮಣ್ಣನ್ನು ಬೇಗ ಒಣಗಿಸಿ ಬೆಳೆಗೆ ಒತ್ತಡ ತರಬಹುದು."),
                benefit=B("Water goes where it is needed, at a better time.", "ನೀರು ಬೇಕಾದಲ್ಲಿ, ಉತ್ತಮ ಸಮಯದಲ್ಲಿ ಸಿಗುತ್ತದೆ."), evidence=[src],
                valid_until=dt.datetime.combine(dt.date.fromisoformat(date), dt.time(23, 59), tzinfo=now.tzinfo), method=B("Rule: forecast maximum of 38 °C or more within 3 days.", "ನಿಯಮ: 3 ದಿನಗಳೊಳಗೆ ಗರಿಷ್ಠ 38 °C ಅಥವಾ ಹೆಚ್ಚು.")))
        elif c == "wind":
            out.append(_cand(f"wx_wind:{date}", c, "weather", 2, "medium", 72, "moderate", title=B("Strong wind expected", "ಬಲವಾದ ಗಾಳಿ ನಿರೀಕ್ಷೆ"),
                what=B(f"Wind up to {a['value']:.0f} km/h on {_d(date)}.", f"{_d(date)} ರಂದು ಗಾಳಿ {a['value']:.0f} ಕಿ.ಮೀ/ಗಂ ವರೆಗೆ."),
                why=B("The forecast shows a windy day.", "ಮುನ್ಸೂಚನೆಯಲ್ಲಿ ಗಾಳಿಯ ದಿನ ಕಾಣುತ್ತದೆ."),
                do=B("Avoid spraying that day. Tall crops may need support or checking afterwards.", "ಆ ದಿನ ಸಿಂಪಡಣೆ ಬೇಡ. ಎತ್ತರದ ಬೆಳೆಗಳನ್ನು ನಂತರ ಪರೀಕ್ಷಿಸಿ."),
                when=B(f"Before {_d(date)}", f"{_d(date)} ಕ್ಕಿಂತ ಮೊದಲು"), ignore=B("Spray drifts away and tall crops can fall over.", "ಸಿಂಪಡಣೆ ಹರಡಿಹೋಗುತ್ತದೆ; ಎತ್ತರದ ಬೆಳೆ ಬೀಳಬಹುದು."),
                benefit=B("Less wasted spray and less crop damage.", "ವ್ಯರ್ಥ ಸಿಂಪಡಣೆ ಮತ್ತು ಬೆಳೆ ಹಾನಿ ಕಡಿಮೆ."), evidence=[src],
                valid_until=dt.datetime.combine(dt.date.fromisoformat(date), dt.time(23, 59), tzinfo=now.tzinfo), method=B("Rule: forecast wind of 40 km/h or more within 3 days.", "ನಿಯಮ: 3 ದಿನಗಳೊಳಗೆ ಗಾಳಿ 40 ಕಿ.ಮೀ/ಗಂ ಅಥವಾ ಹೆಚ್ಚು.")))
        elif c == "rain_24h":
            out.append(_cand(f"wx_rain_24h:{now.date()}", c, "weather", 1, "medium", 24, "moderate", title=B("Rain expected in the next 24 hours", "ಮುಂದಿನ 24 ಗಂಟೆಗಳಲ್ಲಿ ಮಳೆ ನಿರೀಕ್ಷೆ"),
                what=B(f"About {a['value']:.0f} mm of rain is forecast in the next 24 hours.", f"ಮುಂದಿನ 24 ಗಂಟೆಗಳಲ್ಲಿ ಸುಮಾರು {a['value']:.0f} ಮಿ.ಮೀ ಮಳೆ ಮುನ್ಸೂಚನೆ."),
                why=B("The hourly forecast shows a good chance of rain.", "ಗಂಟೆಯ ಮುನ್ಸೂಚನೆಯಲ್ಲಿ ಮಳೆಯ ಉತ್ತಮ ಸಾಧ್ಯತೆ ಇದೆ."),
                do=B("Hold irrigation and any spray that rain could wash off. Check the soil after the rain.", "ನೀರಾವರಿ ಮತ್ತು ಮಳೆ ತೊಳೆಯಬಹುದಾದ ಸಿಂಪಡಣೆಯನ್ನು ನಿಲ್ಲಿಸಿ. ಮಳೆಯ ನಂತರ ಮಣ್ಣನ್ನು ನೋಡಿ."),
                when=B("Today", "ಇಂದು"), ignore=B("You may waste water and spray.", "ನೀರು ಮತ್ತು ಸಿಂಪಡಣೆ ವ್ಯರ್ಥವಾಗಬಹುದು."), benefit=B("Saves water and cost.", "ನೀರು ಮತ್ತು ಖರ್ಚು ಉಳಿತಾಯ."),
                evidence=[src], valid_until=now + dt.timedelta(hours=24), method=B("Rule: 2 mm or more and a 50% or higher chance in the next 24 hours.", "ನಿಯಮ: ಮುಂದಿನ 24 ಗಂಟೆಗಳಲ್ಲಿ 2 ಮಿ.ಮೀ ಅಥವಾ ಹೆಚ್ಚು ಮತ್ತು 50% ಅಥವಾ ಹೆಚ್ಚು ಸಾಧ್ಯತೆ.")))
        elif c == "humid":
            out.append(_cand(f"wx_humid:{now.date()}", c, "weather", 1, "medium", 48, "low", title=B("Long humid spell expected", "ದೀರ್ಘ ತೇವಾಂಶದ ಅವಧಿ ನಿರೀಕ್ಷೆ"),
                what=B(f"Humidity stays at 90% or more for about {a['value']} of the next 48 hours.", f"ಮುಂದಿನ 48 ಗಂಟೆಗಳಲ್ಲಿ ಸುಮಾರು {a['value']} ಗಂಟೆ ತೇವಾಂಶ 90% ಅಥವಾ ಹೆಚ್ಚು."),
                why=B("Very humid weather suits leaf fungi. This is not a diagnosis; it only means conditions are favourable for them.", "ಬಹಳ ತೇವದ ಹವೆ ಎಲೆ ಶಿಲೀಂಧ್ರಕ್ಕೆ ಅನುಕೂಲ. ಇದು ರೋಗನಿರ್ಣಯವಲ್ಲ; ಪರಿಸ್ಥಿತಿ ಅನುಕೂಲಕರ ಎಂದಷ್ಟೇ."),
                do=B("Look at the leaves in the next days. Report what you see in the app.", "ಮುಂದಿನ ದಿನಗಳಲ್ಲಿ ಎಲೆಗಳನ್ನು ನೋಡಿ. ಕಂಡದ್ದನ್ನು ಆ್ಯಪ್‌ನಲ್ಲಿ ತಿಳಿಸಿ."),
                when=B("Within 2 days", "2 ದಿನಗಳೊಳಗೆ"), ignore=B("A problem, if there is one, may be noticed later.", "ಸಮಸ್ಯೆ ಇದ್ದರೆ ತಡವಾಗಿ ಗಮನಕ್ಕೆ ಬರಬಹುದು."), benefit=B("Early look at the leaves.", "ಎಲೆಗಳ ಬಗ್ಗೆ ಮುಂಚಿತ ಪರಿಶೀಲನೆ."),
                evidence=[src], valid_until=now + dt.timedelta(hours=48), method=B("Rule: 90% humidity or more for at least 12 of the next 48 hours.", "ನಿಯಮ: ಮುಂದಿನ 48 ಗಂಟೆಗಳಲ್ಲಿ ಕನಿಷ್ಠ 12 ಗಂಟೆ 90% ಅಥವಾ ಹೆಚ್ಚು ತೇವಾಂಶ.")))
    h = _hail_day(fc.get("daily") or [])
    if h:
        out.append(_cand(f"wx_hail:{h['date']}", "hail", "weather", 2, "low", 72, "low", title=B("Thunderstorm with hail is possible", "ಆಲಿಕಲ್ಲು ಸಹಿತ ಗುಡುಗು ಮಳೆ ಸಾಧ್ಯ"),
            what=B(f"The forecast model shows a thunderstorm with hail on {_d(h['date'])}.", f"{_d(h['date'])} ರಂದು ಆಲಿಕಲ್ಲು ಸಹಿತ ಗುಡುಗು ಮಳೆಯನ್ನು ಮುನ್ಸೂಚನೆ ಮಾದರಿ ತೋರಿಸುತ್ತದೆ."),
            why=B("This is a weather-model code, not an official warning, and hail is very local. It may not happen at your field.", "ಇದು ಹವಾಮಾನ ಮಾದರಿಯ ಸೂಚನೆ, ಅಧಿಕೃತ ಎಚ್ಚರಿಕೆಯಲ್ಲ; ಆಲಿಕಲ್ಲು ಬಹಳ ಸ್ಥಳೀಯ. ನಿಮ್ಮ ಹೊಲದಲ್ಲಿ ಆಗದಿರಬಹುದು."),
            do=B("Check your national weather service for warnings. Plan to inspect the crop after the storm.", "ಎಚ್ಚರಿಕೆಗಳಿಗಾಗಿ ರಾಷ್ಟ್ರೀಯ ಹವಾಮಾನ ಸೇವೆಯನ್ನು ನೋಡಿ. ಬಿರುಗಾಳಿಯ ನಂತರ ಬೆಳೆಯನ್ನು ಪರಿಶೀಲಿಸಲು ಯೋಜಿಸಿ."),
            when=B(f"Around {_d(h['date'])}", f"{_d(h['date'])} ರ ಸುಮಾರಿಗೆ"), ignore=B("Damage may be found late.", "ಹಾನಿ ತಡವಾಗಿ ಗೊತ್ತಾಗಬಹುದು."), benefit=B("Faster check for damage.", "ಹಾನಿಯ ತ್ವರಿತ ಪರಿಶೀಲನೆ."), evidence=[src],
            method=B("Rule: forecast weather code 96 or 99 within 3 days (model output).", "ನಿಯಮ: 3 ದಿನಗಳೊಳಗೆ ಮುನ್ಸೂಚನೆ ಕೋಡ್ 96 ಅಥವಾ 99 (ಮಾದರಿ ಫಲಿತಾಂಶ).")))
    dry = next((i for i in fc.get("insights", []) if i["code"] == "dry_week"), None)
    if dry:
        out.append(_cand(f"wx_dry:{now.date()}", "dry_spell", "weather", 1, "medium", 168, "moderate", title=B("Mostly dry week ahead", "ಹೆಚ್ಚಾಗಿ ಒಣ ವಾರ"),
            what=B(f"Only about {dry['rain_mm']:.0f} mm of rain is forecast against about {dry['et0_mm']:.0f} mm of weather-driven water loss this week.", f"ಈ ವಾರ ಸುಮಾರು {dry['et0_mm']:.0f} ಮಿ.ಮೀ ಹವಾಮಾನ ಕಾರಣದ ನೀರಿನ ನಷ್ಟದ ವಿರುದ್ಧ ಸುಮಾರು {dry['rain_mm']:.0f} ಮಿ.ಮೀ ಮಳೆ ಮಾತ್ರ ಮುನ್ಸೂಚನೆ."),
            why=B("Little rain is expected while the weather keeps drying the soil.", "ಕಡಿಮೆ ಮಳೆ ನಿರೀಕ್ಷೆ, ಹವಾಮಾನ ಮಣ್ಣನ್ನು ಒಣಗಿಸುತ್ತಲೇ ಇರುತ್ತದೆ."),
            do=B("Plan water for the week and check the soil every few days.", "ವಾರದ ನೀರಿಗೆ ಯೋಜಿಸಿ ಮತ್ತು ಕೆಲವು ದಿನಕ್ಕೊಮ್ಮೆ ಮಣ್ಣನ್ನು ನೋಡಿ."), when=B("This week", "ಈ ವಾರ"),
            ignore=B("Water stress may build up unnoticed.", "ನೀರಿನ ಒತ್ತಡ ಗಮನಕ್ಕೆ ಬಾರದೆ ಹೆಚ್ಚಬಹುದು."), benefit=B("Time to plan water use.", "ನೀರಿನ ಬಳಕೆ ಯೋಜಿಸಲು ಸಮಯ."), evidence=[src], kind="preventive",
            method=B("Rule: forecast rain below 30% of reference water loss over 7 days.", "ನಿಯಮ: 7 ದಿನಗಳಲ್ಲಿ ಮುನ್ಸೂಚಿತ ಮಳೆ ನೀರಿನ ನಷ್ಟದ 30% ಕ್ಕಿಂತ ಕಡಿಮೆ.")))
    return out


# ----------------------------------------------------------------------------------------------- the decision
def decide(ctx: dict) -> dict:
    """ctx: farm, now, latest, loc, history, fc, moisture, soil, yields, photo, states, sensor_age_h. Pure function."""
    farm, now = ctx["farm"], ctx["now"]
    today = now.date()
    day = (today - farm["planting_date"]).days
    stage = stage_of(farm["crop_type"], day)
    latest, fc = ctx.get("latest"), ctx["fc"]
    fc_ok = fc.get("status") == "ok"
    irr = irrigation_view(farm, fc, ctx.get("moisture") or (None, None), today)
    cands: list[dict] = []
    conflicts: list[dict] = []

    # ---- crop health (satellite)
    sat_age = (now - latest["acquired_at"]).days if latest else None
    synth = bool(latest and latest["source"] == "synthetic")
    usable = bool(latest and latest.get("usable", True))
    if latest and usable and sat_age is not None and sat_age <= STALE_SATELLITE_DAYS:
        sev = latest["severity"] or 0
        if latest["anomaly_state"] in ("NEW", "ONGOING", "WORSENING") and sev >= 1:
            q = latest.get("quality_score") or 0
            conf = "low" if synth else ("high" if q >= 0.8 else "moderate")
            where = ""
            where_kn = ""
            if ctx.get("loc"):
                part = ctx["loc"]["part"]
                where = "scattered across the field" if ctx["loc"]["scattered"] else f"mostly in the {DIR_EN.get(part, part)} part"
                where_kn = "ಹೊಲದಾದ್ಯಂತ ಚದುರಿದೆ" if ctx["loc"]["scattered"] else f"ಹೆಚ್ಚಾಗಿ {DIR_KN.get(part, part)} ಭಾಗದಲ್ಲಿ"
            pct, ha = latest.get("pct_stress") or 0, latest.get("area_stress_ha") or 0
            cands.append(_cand(f"crop_stress:{latest['acquired_at'].date()}", "crop_stress", "crop", min(3, max(1, sev)), "medium", 48, conf,
                title=B("Part of the crop looks weaker than expected", "ಬೆಳೆಯ ಒಂದು ಭಾಗ ನಿರೀಕ್ಷೆಗಿಂತ ದುರ್ಬಲವಾಗಿ ಕಾಣುತ್ತದೆ"),
                what=B(f"The satellite image of {_d(latest['acquired_at'])} shows about {pct:.0f}% of the field ({ha:.2f} ha) is less green than expected{(', ' + where) if where else ''}.",
                       f"{_d(latest['acquired_at'])} ರ ಉಪಗ್ರಹ ಚಿತ್ರದಲ್ಲಿ ಹೊಲದ ಸುಮಾರು {pct:.0f}% ({ha:.2f} ಹೆ.) ಭಾಗ ನಿರೀಕ್ಷೆಗಿಂತ ಕಡಿಮೆ ಹಸಿರಾಗಿದೆ{(', ' + where_kn) if where_kn else ''}."),
                why=B("The crop is less green there than expected for this stage. The satellite cannot tell the cause: water, heat, nutrients, pests or something else are all possible. It is not a disease diagnosis.",
                      "ಈ ಹಂತಕ್ಕೆ ನಿರೀಕ್ಷಿತಕ್ಕಿಂತ ಅಲ್ಲಿ ಬೆಳೆ ಕಡಿಮೆ ಹಸಿರಾಗಿದೆ. ಉಪಗ್ರಹ ಕಾರಣ ಹೇಳಲಾಗದು: ನೀರು, ಶಾಖ, ಪೋಷಕಾಂಶ, ಕೀಟ ಅಥವಾ ಇತರ ಕಾರಣ ಇರಬಹುದು. ಇದು ರೋಗನಿರ್ಣಯವಲ್ಲ."),
                do=B("Walk to the weaker part. Look at leaf colour, wilting, soil dampness and pests. Report what you see in the app.", "ದುರ್ಬಲ ಭಾಗಕ್ಕೆ ಹೋಗಿ. ಎಲೆಯ ಬಣ್ಣ, ಬಾಡುವಿಕೆ, ಮಣ್ಣಿನ ತೇವ ಮತ್ತು ಕೀಟಗಳನ್ನು ನೋಡಿ. ಕಂಡದ್ದನ್ನು ಆ್ಯಪ್‌ನಲ್ಲಿ ತಿಳಿಸಿ."),
                when=B("Within 1 to 2 days", "1–2 ದಿನಗಳೊಳಗೆ"), ignore=B("If it is a real problem it may take longer to find and could reduce yield. If it is not, nothing is lost.", "ನಿಜವಾದ ಸಮಸ್ಯೆಯಾಗಿದ್ದರೆ ಪತ್ತೆ ತಡವಾಗಿ ಇಳುವರಿ ಕಡಿಮೆಯಾಗಬಹುದು. ಇಲ್ಲದಿದ್ದರೆ ನಷ್ಟವಿಲ್ಲ."),
                benefit=B("Finds the cause early, before guessing at treatment.", "ಚಿಕಿತ್ಸೆ ಊಹಿಸುವ ಮೊದಲೇ ಕಾರಣ ಬೇಗ ಸಿಗುತ್ತದೆ."),
                evidence=[ev("satellite_derived", "Sentinel-2" if not synth else "SYNTHETIC DEMO satellite data", latest["acquired_at"], synth)],
                valid_until=latest["acquired_at"] + dt.timedelta(days=SATELLITE_REVISIT_DAYS), method=B("Satellite greenness (NDVI) compared with the expected curve for this crop and stage.", "ಈ ಬೆಳೆ ಮತ್ತು ಹಂತದ ನಿರೀಕ್ಷಿತ ವಕ್ರರೇಖೆಯೊಂದಿಗೆ ಹೋಲಿಸಿದ ಉಪಗ್ರಹ ಹಸಿರು (NDVI)."),
                link={"to": "/app/health", "label": B("Open crop health", "ಬೆಳೆ ಆರೋಗ್ಯ ತೆರೆಯಿರಿ")}))
    else:
        reason = "none" if not latest else "unusable" if not usable else "old"
        cands.append(_cand(f"crop_no_view:{today}", "crop_no_view", "evidence", 1, "unknown", 48, "insufficient",
            title=B("No recent clear satellite view", "ಇತ್ತೀಚಿನ ಸ್ಪಷ್ಟ ಉಪಗ್ರಹ ಚಿತ್ರ ಇಲ್ಲ"),
            what=B("There is no clear satellite image from the last 12 days, so crop health cannot be judged from space right now." if reason != "none" else "There is no satellite image for this farm yet.",
                   "ಕಳೆದ 12 ದಿನಗಳಲ್ಲಿ ಸ್ಪಷ್ಟ ಉಪಗ್ರಹ ಚಿತ್ರ ಇಲ್ಲ; ಆದ್ದರಿಂದ ಉಪಗ್ರಹದಿಂದ ಬೆಳೆ ಆರೋಗ್ಯ ಈಗ ಹೇಳಲಾಗದು." if reason != "none" else "ಈ ಜಮೀನಿಗೆ ಇನ್ನೂ ಉಪಗ್ರಹ ಚಿತ್ರ ಇಲ್ಲ."),
            why=B("Clouds or a gap between satellite passes. A missing image is not a sign the crop is fine.", "ಮೋಡ ಅಥವಾ ಉಪಗ್ರಹ ಹಾದುಹೋಗುವ ನಡುವಿನ ಅಂತರ. ಚಿತ್ರ ಇಲ್ಲದಿರುವುದು ಬೆಳೆ ಚೆನ್ನಾಗಿದೆ ಎಂದಲ್ಲ."),
            do=B("Look at the crop yourself. A crop photo check on the Advisor page can add a simple colour reading.", "ಬೆಳೆಯನ್ನು ನೀವೇ ನೋಡಿ. ಸಲಹೆಗಾರ ಪುಟದ ಬೆಳೆ ಫೋಟೋ ಪರಿಶೀಲನೆ ಸರಳ ಬಣ್ಣದ ಅಳತೆ ಸೇರಿಸುತ್ತದೆ."),
            when=B("This week", "ಈ ವಾರ"), ignore=B("Problems would only be noticed when you next visit.", "ನೀವು ಮುಂದಿನ ಬಾರಿ ಭೇಟಿ ನೀಡಿದಾಗ ಮಾತ್ರ ಸಮಸ್ಯೆ ಗೊತ್ತಾಗುತ್ತದೆ."), benefit=B("A direct check where the satellite cannot help.", "ಉಪಗ್ರಹ ಸಹಾಯ ಮಾಡದಿರುವಲ್ಲಿ ನೇರ ಪರಿಶೀಲನೆ."),
            evidence=[ev("unknown", "no usable satellite image")], missing=["satellite_image"], kind="preventive", valid_until=now + dt.timedelta(days=1),
            method=B("Rule: no usable image in 12 days.", "ನಿಯಮ: 12 ದಿನಗಳಲ್ಲಿ ಬಳಸಬಹುದಾದ ಚಿತ್ರ ಇಲ್ಲ.")))

    # ---- weather
    wx = _weather_candidates(fc, now)
    cands += wx
    rain_hold = any(c["code"] in ("rain_24h", "heavy_rain") for c in wx)

    # ---- irrigation (ONE decision; weather risks are reconciled with it, never two competing messages)
    ir_src = [ev("weather_forecast", "Open-Meteo forecast (evapotranspiration and rain)", fc.get("fetched_at"))] if fc_ok else []
    needed = irr["needed"]
    if irr["status"] == "ok" and needed in ("check_first", "soon", "plan", "wait", "rainfed") and (irr["deficit_mm"] or 0) >= 5:
        if rain_hold and needed in ("soon", "plan", "check_first"):
            conflicts.append({"between": ["irrigation", "rain_forecast"], "resolved_to": "wait",
                              "reason": B("Rain is forecast within 24 hours, so irrigation is held until after the rain.", "24 ಗಂಟೆಗಳೊಳಗೆ ಮಳೆ ಮುನ್ಸೂಚನೆ ಇರುವುದರಿಂದ ಮಳೆಯ ನಂತರದವರೆಗೆ ನೀರಾವರಿ ತಡೆಹಿಡಿಯಲಾಗಿದೆ.")})
            needed = "wait"
            irr["needed"] = "wait"
            irr["conflict_note"] = conflicts[-1]["reason"]
        if irr.get("moisture", {}).get("value") is not None:
            ir_src.append(ev("measured" if irr["moisture"]["source"] == "sensor" else "farmer_entered", "soil moisture " + ("sensor" if irr["moisture"]["source"] == "sensor" else "entered by you")))
        conf = irr["confidence"]
        win = irr.get("window")
        when_txt = B("Check the soil today", "ಇಂದು ಮಣ್ಣನ್ನು ಪರೀಕ್ಷಿಸಿ")
        if win:
            wd = "today" if win["offset"] == 0 else _d(win["date"])
            wd_kn = "ಇಂದು" if win["offset"] == 0 else _d(win["date"])
            tod = "early morning or evening" if not win["hot"] else "early morning or late evening, avoiding the hottest hours"
            tod_kn = "ಬೆಳಗ್ಗೆ ಬೇಗ ಅಥವಾ ಸಂಜೆ" if not win["hot"] else "ಬೆಳಗ್ಗೆ ಬೇಗ ಅಥವಾ ತಡ ಸಂಜೆ, ಅತಿ ಬಿಸಿ ಸಮಯ ತಪ್ಪಿಸಿ"
            window_txt = B(f"If the soil is dry, the next suitable dry day is {wd}, in the {tod}.", f"ಮಣ್ಣು ಒಣಗಿದ್ದರೆ, ಮುಂದಿನ ಸೂಕ್ತ ಒಣ ದಿನ {wd_kn}, {tod_kn}.")
        else:
            window_txt = B("No suitable dry day in the next 3 days. Decide after the rain.", "ಮುಂದಿನ 3 ದಿನಗಳಲ್ಲಿ ಸೂಕ್ತ ಒಣ ದಿನ ಇಲ್ಲ. ಮಳೆಯ ನಂತರ ನಿರ್ಧರಿಸಿ.")
        miss = list(irr["missing"])
        vt = irr.get("volume_text")
        if needed == "wait":
            cands.append(_cand(f"irrigation_wait:{today}", "irrigation_wait", "water", 1, "medium", 24, conf, title=B("Wait before irrigating", "ನೀರಾವರಿಗೆ ಮೊದಲು ಕಾಯಿರಿ"),
                what=irr["headline"] if not irr.get("conflict_note") else irr["conflict_note"],
                why=B("Rain is coming that can cover part of the crop's water need, so irrigating now could waste water.", "ಬರಲಿರುವ ಮಳೆ ಬೆಳೆಯ ನೀರಿನ ಅಗತ್ಯದ ಒಂದು ಭಾಗವನ್ನು ಪೂರೈಸಬಹುದು; ಈಗ ನೀರು ಹಾಕಿದರೆ ವ್ಯರ್ಥವಾಗಬಹುದು."),
                do=B("Do not irrigate yet. After the rain, check the soil by hand and decide.", "ಇನ್ನೂ ನೀರು ಹಾಕಬೇಡಿ. ಮಳೆಯ ನಂತರ ಮಣ್ಣನ್ನು ಕೈಯಿಂದ ಪರೀಕ್ಷಿಸಿ ನಿರ್ಧರಿಸಿ."),
                when=B("Until the rain has passed", "ಮಳೆ ಮುಗಿಯುವವರೆಗೆ"), ignore=B("Irrigating before rain wastes water and pumping cost.", "ಮಳೆಗೆ ಮುನ್ನ ನೀರು ಹಾಕಿದರೆ ನೀರು ಮತ್ತು ಪಂಪ್ ಖರ್ಚು ವ್ಯರ್ಥ."),
                benefit=B("Saves water and pumping cost.", "ನೀರು ಮತ್ತು ಪಂಪ್ ಖರ್ಚು ಉಳಿತಾಯ."), evidence=ir_src, missing=miss, valid_until=now + dt.timedelta(days=1),
                method=B("FAO-56 style estimate (ETc = Kc x ET0, minus useful rain), reconciled with the rain forecast.", "FAO-56 ಶೈಲಿ ಅಂದಾಜು (ETc = Kc × ET0, ಉಪಯುಕ್ತ ಮಳೆ ಕಳೆದು), ಮಳೆ ಮುನ್ಸೂಚನೆಯೊಂದಿಗೆ ಹೊಂದಿಸಲಾಗಿದೆ."), kind="immediate"))
        elif needed in ("check_first", "plan", "soon"):
            sev = 2
            code = {"check_first": "irrigation_check", "plan": "irrigation_plan", "soon": "irrigation_soon"}[needed]
            title = {"check_first": B("Check soil moisture before irrigating", "ನೀರು ಹಾಕುವ ಮೊದಲು ಮಣ್ಣಿನ ತೇವ ನೋಡಿ"), "plan": B("Plan irrigation this week", "ಈ ವಾರ ನೀರಾವರಿಗೆ ಯೋಜಿಸಿ"),
                     "soon": B("Irrigate soon", "ಶೀಘ್ರ ನೀರಾವರಿ ಮಾಡಿ")}[needed]
            do = {"check_first": B("Push a finger or a stick 10 to 15 cm into the soil. Irrigate only if it is dry. This estimate alone is not enough.", "ಮಣ್ಣಿನೊಳಗೆ 10–15 ಸೆಂ.ಮೀ ಬೆರಳು ಅಥವಾ ಕೋಲು ಹಾಕಿ ನೋಡಿ. ಒಣಗಿದ್ದರೆ ಮಾತ್ರ ನೀರು ಹಾಕಿ. ಈ ಅಂದಾಜು ಮಾತ್ರ ಸಾಕಾಗದು."),
                  "plan": B("Confirm with a soil check, then irrigate on a dry day.", "ಮಣ್ಣಿನ ಪರೀಕ್ಷೆಯಿಂದ ಖಚಿತಪಡಿಸಿ, ನಂತರ ಒಣ ದಿನ ನೀರು ಹಾಕಿ."),
                  "soon": B("Irrigate on the next suitable day. Check the soil again afterwards.", "ಮುಂದಿನ ಸೂಕ್ತ ದಿನ ನೀರು ಹಾಕಿ. ನಂತರ ಮತ್ತೆ ಮಣ್ಣನ್ನು ನೋಡಿ.")}[needed]
            cands.append(_cand(f"{code}:{today}", code, "water", sev, "high" if needed == "soon" else "medium", 24, conf, title=title,
                what=B(irr["headline"]["en"] + " " + window_txt["en"] + ((" " + vt["en"]) if vt else ""), irr["headline"]["kn"] + " " + window_txt["kn"] + ((" " + vt["kn"]) if vt else "")),
                why=B("Crop water use over the week is higher than the rain forecast can supply. This is a weather-based estimate; satellite images cannot measure soil moisture.", "ವಾರದ ಬೆಳೆ ನೀರಿನ ಬಳಕೆ ಮುನ್ಸೂಚಿತ ಮಳೆಗಿಂತ ಹೆಚ್ಚು. ಇದು ಹವಾಮಾನ ಆಧಾರಿತ ಅಂದಾಜು; ಉಪಗ್ರಹ ಚಿತ್ರಗಳಿಂದ ಮಣ್ಣಿನ ತೇವ ಅಳೆಯಲಾಗದು."),
                do=do, when=when_txt, ignore=B("If the crop is short of water it may be stressed. If you irrigate without checking, you may waste water.", "ಬೆಳೆಗೆ ನೀರಿನ ಕೊರತೆ ಇದ್ದರೆ ಒತ್ತಡವಾಗಬಹುದು. ಪರೀಕ್ಷಿಸದೆ ನೀರು ಹಾಕಿದರೆ ನೀರು ವ್ಯರ್ಥವಾಗಬಹುದು."),
                benefit=B("The right amount of water at the right time.", "ಸರಿಯಾದ ಸಮಯಕ್ಕೆ ಸರಿಯಾದ ಪ್ರಮಾಣದ ನೀರು."), evidence=ir_src, missing=miss, valid_until=now + dt.timedelta(days=1),
                method=B("FAO-56 style estimate: ETc = Kc x ET0 for 7 days, minus useful rain, divided by application efficiency. Starter values, not locally calibrated.", "FAO-56 ಶೈಲಿ ಅಂದಾಜು: 7 ದಿನಗಳ ETc = Kc × ET0, ಉಪಯುಕ್ತ ಮಳೆ ಕಳೆದು, ಅನ್ವಯ ದಕ್ಷತೆಯಿಂದ ಭಾಗಿಸಿ. ಆರಂಭಿಕ ಮೌಲ್ಯಗಳು, ಸ್ಥಳೀಯವಾಗಿ ಹೊಂದಿಸಿಲ್ಲ."),
                kind="immediate", link={"to": "/app/advisor", "label": B("Add soil moisture", "ಮಣ್ಣಿನ ತೇವ ಸೇರಿಸಿ")}))
        elif needed == "rainfed" and irr["deficit_mm"] >= 15:
            cands.append(_cand(f"rainfed_deficit:{today}", "rainfed_deficit", "water", 1, "medium", 168, conf, title=B("Rainfed field: water gap this week", "ಮಳೆಯಾಧಾರಿತ ಹೊಲ: ಈ ವಾರ ನೀರಿನ ಕೊರತೆ"),
                what=irr["headline"], why=B("Forecast rain is lower than the crop's estimated water use.", "ಮುನ್ಸೂಚಿತ ಮಳೆ ಬೆಳೆಯ ಅಂದಾಜು ನೀರಿನ ಬಳಕೆಗಿಂತ ಕಡಿಮೆ."),
                do=B("Watch for wilting in the afternoon. Mulching or protective irrigation, if you have a source, are options to consider.", "ಮಧ್ಯಾಹ್ನ ಬಾಡುವಿಕೆ ಗಮನಿಸಿ. ಮೂಲ ಇದ್ದರೆ ಹೊದಿಕೆ ಅಥವಾ ರಕ್ಷಣಾತ್ಮಕ ನೀರಾವರಿ ಪರಿಗಣಿಸಬಹುದು."), when=B("This week", "ಈ ವಾರ"),
                ignore=B("Dry spells can reduce growth.", "ಒಣ ಅವಧಿ ಬೆಳವಣಿಗೆ ಕಡಿಮೆ ಮಾಡಬಹುದು."), benefit=B("Earlier awareness of water stress.", "ನೀರಿನ ಒತ್ತಡದ ಬಗ್ಗೆ ಮುಂಚಿತ ಅರಿವು."), evidence=ir_src, missing=miss, kind="preventive",
                method=B("FAO-56 style estimate with starter values.", "ಆರಂಭಿಕ ಮೌಲ್ಯಗಳ FAO-56 ಶೈಲಿ ಅಂದಾಜು.")))

    # ---- soil
    soil = ctx.get("soil") or {}
    if not soil.get("has_any"):
        cands.append(_cand(f"soil_test:{today.isocalendar()[0]}-{today.isocalendar()[1]}", "soil_test", "soil", 1, "unknown", 336, "insufficient", title=B("Get a soil test", "ಮಣ್ಣಿನ ಪರೀಕ್ಷೆ ಮಾಡಿಸಿ"),
            what=B("There is no soil test or soil value on record for this farm.", "ಈ ಜಮೀನಿಗೆ ಮಣ್ಣಿನ ಪರೀಕ್ಷೆ ಅಥವಾ ಮಣ್ಣಿನ ಮೌಲ್ಯದ ದಾಖಲೆ ಇಲ್ಲ."),
            why=B("Without soil information, advice on fertiliser and some crop problems cannot be reliable. A photo cannot measure pH or nutrients.", "ಮಣ್ಣಿನ ಮಾಹಿತಿ ಇಲ್ಲದೆ ಗೊಬ್ಬರ ಮತ್ತು ಕೆಲವು ಬೆಳೆ ಸಮಸ್ಯೆಗಳ ಸಲಹೆ ನಂಬಲರ್ಹವಲ್ಲ. ಫೋಟೋದಿಂದ pH ಅಥವಾ ಪೋಷಕಾಂಶ ಅಳೆಯಲಾಗದು."),
            do=B("Take a soil sample to a soil-testing lab, then add the result in Soil Intelligence. Do not choose fertiliser amounts before that.", "ಮಣ್ಣಿನ ಮಾದರಿಯನ್ನು ಪ್ರಯೋಗಾಲಯಕ್ಕೆ ಕೊಂಡೊಯ್ಯಿ, ಫಲಿತಾಂಶವನ್ನು ಮಣ್ಣಿನ ಬುದ್ಧಿಮತ್ತೆಯಲ್ಲಿ ಸೇರಿಸಿ. ಅದಕ್ಕೆ ಮುನ್ನ ಗೊಬ್ಬರ ಪ್ರಮಾಣ ಆರಿಸಬೇಡಿ."),
            when=B("Before the next fertiliser decision", "ಮುಂದಿನ ಗೊಬ್ಬರ ನಿರ್ಧಾರದ ಮೊದಲು"), ignore=B("Fertiliser may be wasted or wrongly chosen.", "ಗೊಬ್ಬರ ವ್ಯರ್ಥ ಅಥವಾ ತಪ್ಪಾಗಿ ಆಯ್ಕೆಯಾಗಬಹುದು."), benefit=B("Spend only on what the soil needs.", "ಮಣ್ಣಿಗೆ ಬೇಕಾದುದಕ್ಕೆ ಮಾತ್ರ ಖರ್ಚು."),
            evidence=[ev("unknown", "no soil record")], missing=["soil_test"], kind="preventive", link={"to": "/app/soil", "label": B("Open Soil Intelligence", "ಮಣ್ಣಿನ ಬುದ್ಧಿಮತ್ತೆ ತೆರೆಯಿರಿ")},
            method=B("Rule: no soil test, entered value or soil scan on record.", "ನಿಯಮ: ಮಣ್ಣಿನ ಪರೀಕ್ಷೆ, ನಮೂದಿತ ಮೌಲ್ಯ ಅಥವಾ ಮಣ್ಣಿನ ಸ್ಕ್ಯಾನ್ ದಾಖಲೆ ಇಲ್ಲ.")))

    # ---- what comes next in the crop calendar (planned from dates, not observed)
    nxt = next_stage(farm["crop_type"], day, farm["planting_date"])
    if nxt and (nxt[1] - today).days <= 14:
        nm, when_d = nxt
        cands.append(_cand(f"stage:{nm}", "next_stage", "crop", 1, "medium", (nxt[1] - today).days * 24.0, "moderate", title=B(f"Prepare for the {STAGE_EN[nm]} stage", f"{STAGE_KN[nm]}ಕ್ಕೆ ಸಿದ್ಧರಾಗಿ"),
            what=B(f"Your {farm['crop_type']} is expected to reach the {STAGE_EN[nm]} stage around {_d(when_d)}. This date is estimated from the planting date, not observed.", f"ನಿಮ್ಮ {CROP_KN.get(farm['crop_type'], farm['crop_type'])} ಸುಮಾರು {_d(when_d)} ರ ಹೊತ್ತಿಗೆ {STAGE_KN[nm]} ತಲುಪುವ ನಿರೀಕ್ಷೆ. ಈ ದಿನಾಂಕ ನಾಟಿ ದಿನಾಂಕದಿಂದ ಅಂದಾಜಿಸಿದ್ದು, ಗಮನಿಸಿದ್ದಲ್ಲ."),
            why=B("Crop water needs and what to watch for change with the stage.", "ಹಂತಕ್ಕೆ ತಕ್ಕಂತೆ ಬೆಳೆಯ ನೀರಿನ ಅಗತ್ಯ ಮತ್ತು ಗಮನಿಸಬೇಕಾದ ವಿಷಯಗಳು ಬದಲಾಗುತ್ತವೆ."),
            do=B("Walk the field around that date and confirm the stage by looking. Check irrigation arrangements and review any soil-test result you have. No fertiliser amount is suggested here.", "ಆ ದಿನಾಂಕದ ಸುಮಾರಿಗೆ ಹೊಲದಲ್ಲಿ ಓಡಾಡಿ ಹಂತವನ್ನು ನೋಡಿ ಖಚಿತಪಡಿಸಿ. ನೀರಾವರಿ ವ್ಯವಸ್ಥೆ ಮತ್ತು ಇರುವ ಮಣ್ಣಿನ ಪರೀಕ್ಷಾ ಫಲಿತಾಂಶ ಪರಿಶೀಲಿಸಿ. ಇಲ್ಲಿ ಗೊಬ್ಬರದ ಪ್ರಮಾಣ ಸೂಚಿಸಿಲ್ಲ."),
            when=B(f"Around {_d(when_d)}", f"{_d(when_d)} ರ ಸುಮಾರಿಗೆ"), ignore=B("You may be caught unprepared when needs change.", "ಅಗತ್ಯ ಬದಲಾದಾಗ ಸಿದ್ಧತೆ ಇಲ್ಲದಿರಬಹುದು."), benefit=B("Smoother transition between stages.", "ಹಂತಗಳ ನಡುವೆ ಸುಗಮ ಪರಿವರ್ತನೆ."),
            evidence=[ev("farmer_entered", "planting date you entered, with a generic crop calendar")], kind="future", valid_until=dt.datetime.combine(when_d, dt.time(23, 59), tzinfo=now.tzinfo),
            method=B("Planting date and a generic crop-cycle length; not locally calibrated.", "ನಾಟಿ ದಿನಾಂಕ ಮತ್ತು ಸಾಮಾನ್ಯ ಬೆಳೆ ಅವಧಿ; ಸ್ಥಳೀಯವಾಗಿ ಹೊಂದಿಸಿಲ್ಲ.")))
    hd = farm.get("expected_harvest_date")
    n_yield = len(ctx.get("yields") or [])
    if hd and -10 <= (hd - today).days <= 21:
        gone = (hd - today).days < 0
        cands.append(_cand(f"harvest:{hd}", "harvest_prep", "harvest", 1, "medium", max(0, (hd - today).days) * 24.0, "moderate",
            title=B("Record your harvest" if gone and n_yield == 0 else "Prepare for harvest", "ಕೊಯ್ಲು ದಾಖಲಿಸಿ" if gone and n_yield == 0 else "ಕೊಯ್ಲಿಗೆ ಸಿದ್ಧರಾಗಿ"),
            what=B(f"The harvest date you entered is {_d(hd)}.", f"ನೀವು ನಮೂದಿಸಿದ ಕೊಯ್ಲು ದಿನಾಂಕ {_d(hd)}."),
            why=B("This is your own planned date, not a satellite or model estimate of readiness.", "ಇದು ನಿಮ್ಮದೇ ಯೋಜಿತ ದಿನಾಂಕ; ಉಪಗ್ರಹ ಅಥವಾ ಮಾದರಿಯ ಸಿದ್ಧತೆ ಅಂದಾಜಲ್ಲ."),
            do=B("Check the crop is ready by looking, plan labour and storage, and record the harvest on the Harvest & Yield page afterwards.", "ಬೆಳೆ ಸಿದ್ಧವಾಗಿದೆಯೇ ನೋಡಿ, ಕೆಲಸಗಾರರು ಮತ್ತು ಸಂಗ್ರಹಣೆ ಯೋಜಿಸಿ, ನಂತರ ಕೊಯ್ಲು ಮತ್ತು ಇಳುವರಿ ಪುಟದಲ್ಲಿ ದಾಖಲಿಸಿ."),
            when=B(f"Around {_d(hd)}", f"{_d(hd)} ರ ಸುಮಾರಿಗೆ"), ignore=B("Late planning can delay harvest or leave no record for next season.", "ತಡವಾದ ಯೋಜನೆ ಕೊಯ್ಲು ವಿಳಂಬ ಅಥವಾ ಮುಂದಿನ ಋತುವಿಗೆ ದಾಖಲೆ ಇಲ್ಲದಂತೆ ಮಾಡಬಹುದು."),
            benefit=B("Better records for comparing seasons.", "ಋತುಗಳನ್ನು ಹೋಲಿಸಲು ಉತ್ತಮ ದಾಖಲೆ."), evidence=[ev("farmer_entered", "harvest date you entered")], kind="future",
            link={"to": "/app/yield", "label": B("Open Harvest & Yield", "ಕೊಯ್ಲು ಮತ್ತು ಇಳುವರಿ ತೆರೆಯಿರಿ")}, method=B("Your entered harvest date.", "ನೀವು ನಮೂದಿಸಿದ ಕೊಯ್ಲು ದಿನಾಂಕ.")))

    # ---- merge the farmer's responses; rank
    states = ctx.get("states") or {}
    pending, snoozed, completed, dismissed = [], [], [], []
    for c in cands:
        s = states.get(c["key"])
        c["state"] = "pending"
        if s:
            if s["status"] == "completed":
                c["state"] = "completed"; c["state_at"] = s["updated_at"].isoformat(); completed.append(c); continue
            if s["status"] == "dismissed":
                c["state"] = "dismissed"; dismissed.append(c); continue
            if s["status"] == "snoozed" and s["snoozed_until"] and s["snoozed_until"] > now:
                c["state"] = "snoozed"; c["snoozed_until"] = s["snoozed_until"].isoformat(); snoozed.append(c); continue
        pending.append(c)
    order = {"immediate": 0, "preventive": 1, "future": 2}
    pending.sort(key=lambda c: (-c["score"], order[c["kind"]], c["key"]))
    risks = sorted([c for c in cands if c["category"] in ("weather", "crop", "water") and c["severity"] >= 1 and c["kind"] != "future" and c["state"] != "dismissed"],
                   key=lambda c: -c["score"])

    return {"farm": {"id": str(farm["id"]), "name": farm["name"], "crop_type": farm["crop_type"], "stage": stage, "days_after_planting": day, "area_ha": farm["area_ha"],
                     "irrigation_type": farm["irrigation_type"], "planting_date": farm["planting_date"].isoformat()},
            "situation": situation(farm, stage, latest, sat_age, usable, fc, wx, irr, cands, pending, ctx),
            "actions": pending, "snoozed": snoozed, "completed": completed, "dismissed": [{"key": c["key"], "title": c["title"]} for c in dismissed],
            "all_keys": [c["key"] for c in cands], "risks": risks, "conflicts": conflicts, "irrigation": irr,
            "evidence_mix": _mix(pending), "version": VERSION}


def _mix(items: list[dict]) -> dict:
    m: dict = {}
    for c in items:
        for e in c["evidence"]:
            m[e["type"]] = m.get(e["type"], 0) + 1
    return m


def next_stage(crop: str, day: int, planting: dt.date) -> Optional[tuple[str, dt.date]]:
    cyc = CROPS[crop].cycle_days
    for name, r in zip(STAGES[1:], STAGE_CUT):
        b = math.ceil(r * cyc)
        if day < b:
            return name, planting + dt.timedelta(days=b)
    return None


# ----------------------------------------------------------------------------------------------- Section A: today's situation
LABELS = {"healthy": B("Healthy", "ಆರೋಗ್ಯಕರ"), "attention": B("Needs attention", "ಗಮನ ಬೇಕು"), "high_risk": B("High risk", "ಹೆಚ್ಚಿನ ಅಪಾಯ"), "insufficient": B("Insufficient information", "ಸಾಕಷ್ಟು ಮಾಹಿತಿ ಇಲ್ಲ")}
RANK = {"healthy": 0, "insufficient": 1, "attention": 2, "high_risk": 3}


def situation(farm, stage, latest, sat_age, usable, fc, wx, irr, cands, pending, ctx) -> dict:
    def item(status: str, note: dict, conf: str, ev_type: str) -> dict:
        return {"status": status, "label": LABELS[status], "note": note, "confidence": conf, "evidence_type": ev_type}
    # crop
    stress = next((c for c in cands if c["code"] == "crop_stress"), None)
    if stress:
        crop = item("high_risk" if stress["severity"] >= 3 else "attention", B("Part of the field looks weaker than expected on the satellite image.", "ಉಪಗ್ರಹ ಚಿತ್ರದಲ್ಲಿ ಹೊಲದ ಒಂದು ಭಾಗ ನಿರೀಕ್ಷೆಗಿಂತ ದುರ್ಬಲವಾಗಿ ಕಾಣುತ್ತದೆ."), stress["confidence"], "satellite_derived")
    elif latest and usable and sat_age is not None and sat_age <= STALE_SATELLITE_DAYS:
        crop = item("healthy", B("The latest satellite image shows normal greenness for this stage. A satellite cannot see every problem.", "ಇತ್ತೀಚಿನ ಉಪಗ್ರಹ ಚಿತ್ರ ಈ ಹಂತಕ್ಕೆ ಸಾಮಾನ್ಯ ಹಸಿರು ತೋರಿಸುತ್ತದೆ. ಉಪಗ್ರಹ ಎಲ್ಲ ಸಮಸ್ಯೆಗಳನ್ನು ನೋಡಲಾಗದು."),
                    "low" if latest["source"] == "synthetic" else ("high" if (latest.get("quality_score") or 0) >= .8 else "moderate"), "satellite_derived")
    else:
        crop = item("insufficient", B("No recent clear satellite image.", "ಇತ್ತೀಚಿನ ಸ್ಪಷ್ಟ ಉಪಗ್ರಹ ಚಿತ್ರ ಇಲ್ಲ."), "insufficient", "unknown")
    # weather
    if fc.get("status") != "ok":
        weather = item("insufficient", B("The forecast is not available right now.", "ಈಗ ಮುನ್ಸೂಚನೆ ಲಭ್ಯವಿಲ್ಲ."), "insufficient", "unknown")
    elif wx:
        top = max(wx, key=lambda c: c["score"])
        weather = item("high_risk" if top["severity"] >= 3 else "attention", top["title"], "moderate", "weather_forecast")
    else:
        weather = item("healthy", B("No weather risk is flagged in the forecast.", "ಮುನ್ಸೂಚನೆಯಲ್ಲಿ ಹವಾಮಾನ ಅಪಾಯ ಕಂಡುಬಂದಿಲ್ಲ."), "moderate", "weather_forecast")
    # water
    n = irr.get("needed")
    if irr["status"] != "ok":
        water = item("insufficient", irr["headline"], "insufficient", "unknown")
    elif n in ("no", "wait"):
        water = item("healthy", irr["headline"], irr["confidence"], "weather_forecast")
    elif n in ("check_first", "plan", "soon"):
        water = item("attention", irr["headline"], irr["confidence"], "weather_forecast")
    elif n == "rainfed":
        water = item("attention" if (irr.get("deficit_mm") or 0) >= 25 else "healthy", irr["headline"], irr["confidence"], "weather_forecast")
    else:
        water = item("insufficient", irr["headline"], "insufficient", "unknown")
    parts = {"crop": crop, "weather": weather, "water": water}
    top = max(parts.values(), key=lambda p: RANK[p["status"]])["status"]
    essential_missing = crop["status"] == "insufficient" or weather["status"] == "insufficient"
    overall = "insufficient" if (top == "healthy" and essential_missing) or top == "insufficient" else top
    note = {"healthy": B("Nothing needs urgent attention today.", "ಇಂದು ತುರ್ತು ಗಮನ ಬೇಕಾದದ್ದು ಏನೂ ಇಲ್ಲ."),
            "attention": B("A few things need your attention.", "ಕೆಲವು ವಿಷಯಗಳಿಗೆ ನಿಮ್ಮ ಗಮನ ಬೇಕು."),
            "high_risk": B("Something needs action soon.", "ಏನೋ ಒಂದಕ್ಕೆ ಶೀಘ್ರ ಕ್ರಮ ಬೇಕು."),
            "insufficient": B("No problem found, but important information is missing, so we cannot say the farm is fine.", "ಸಮಸ್ಯೆ ಕಂಡುಬಂದಿಲ್ಲ, ಆದರೆ ಮುಖ್ಯ ಮಾಹಿತಿ ಇಲ್ಲ; ಆದ್ದರಿಂದ ಜಮೀನು ಚೆನ್ನಾಗಿದೆ ಎಂದು ಹೇಳಲಾಗದು.") if top == "healthy" else B("There is not enough information yet.", "ಇನ್ನೂ ಸಾಕಷ್ಟು ಮಾಹಿತಿ ಇಲ್ಲ.")}[overall]
    return {**parts, "overall": item(overall, note, "moderate", None)}


# ----------------------------------------------------------------------------------------------- sections: weather, crop, soil, yield
def weather_view(fc: dict) -> dict:
    if fc.get("status") != "ok":
        return {"status": fc.get("status", "unavailable"), "detail": fc.get("detail")}
    return {"status": "ok", "source": fc.get("source", "open-meteo"), "fetched_at": fc.get("fetched_at"), "current": fc["current"], "hourly": fc["hourly"][:24], "daily": fc["daily"],
            "water_balance": fc.get("water_balance"), "resolution": {"hourly_hours": min(24, len(fc["hourly"])), "daily_days": len(fc["daily"])},
            "nowcast": {"status": "not_available", "detail": "No 10-, 30- or 60-minute rain nowcast source is connected. The forecast is hourly for 24 hours and daily for 7 days."},
            "official_alerts": fc.get("alerts")}


def crop_view(farm: dict, latest: Optional[dict], history: list[dict], loc: Optional[dict], now: dt.datetime) -> dict:
    if not latest:
        return {"status": "none", "history": []}
    series = [{"date": h["acquired_at"].date().isoformat(), "ndvi": h["ndvi_mean"], "expected": h.get("expected_ndvi"), "source": h["source"]} for h in history]
    prev = next((h for h in history[-2::-1] if h["ndvi_mean"] is not None), None) if len(history) >= 2 else None
    delta = round(latest["ndvi_mean"] - prev["ndvi_mean"], 3) if prev and latest.get("ndvi_mean") is not None and prev["ndvi_mean"] is not None else None
    age = (now - latest["acquired_at"]).days
    next_check = latest["acquired_at"].date() + dt.timedelta(days=SATELLITE_REVISIT_DAYS)
    if latest["anomaly_state"] in ("NEW", "ONGOING", "WORSENING"):
        next_check = min(next_check, now.date() + dt.timedelta(days=2))
    return {"status": "ok", "observed_at": latest["acquired_at"].isoformat(), "age_days": age, "source": latest["source"], "synthetic": latest["source"] == "synthetic",
            "usable": latest.get("usable", True), "quality": latest.get("quality_score"), "cloud": latest.get("cloud_cover_farm"),
            "indices": {k: latest.get(k) for k in ("ndvi_mean", "ndre_mean", "ndmi_mean", "evi_mean")}, "expected_ndvi": latest.get("expected_ndvi"),
            "state": latest["anomaly_state"], "severity": latest["severity"], "pct_stress": latest.get("pct_stress"), "area_stress_ha": latest.get("area_stress_ha"),
            "where": {"part": loc["part"], "scattered": loc["scattered"]} if loc else None, "change_vs_previous": delta, "history": series, "observations_used": len(history),
            "next_inspection": next_check.isoformat(), "stale": age > STALE_SATELLITE_DAYS}


def soil_view(farm: dict, soil: dict) -> dict:
    """What soil information exists, where it came from, and what is missing. A photo scan never supplies a measured value."""
    fields = ("soil_ph", "organic_carbon_pct", "nitrogen_kg_ha", "phosphorus_kg_ha", "potassium_kg_ha", "sand_pct", "silt_pct", "clay_pct")
    entered = {f: farm[f] for f in fields if farm.get(f) is not None}
    test = soil.get("test")
    prof = soil.get("profile") or {}
    modelled = {f: v for f, v in (prof.get("properties") or {}).items() if f in fields and f not in entered}
    missing = [f for f in fields if f not in entered and f not in modelled and not (test and test.get(f.replace("soil_", "")) is not None)]
    sources = []
    if test:
        sources.append({"type": "measured" if test["source_type"] in ("laboratory", "sensor") else "farmer_entered", "label": f"{test['source_type']} test, {test['tested_on']}"})
    if entered:
        sources.append({"type": "farmer_entered", "label": "values on the farm record"})
    if modelled:
        sources.append({"type": "external_modelled", "label": "SoilGrids global model (about 250 m)"})
    if soil.get("scans"):
        sources.append({"type": "image_inferred", "label": f"{soil['scans']} soil photo scan(s): visible surface only"})
    return {"has_any": bool(soil.get("has_any")), "sources": sources, "entered": entered, "modelled": modelled, "latest_test": {"date": str(test["tested_on"]), "source_type": test["source_type"]} if test else None,
            "photo_scans": soil.get("scans", 0), "missing": missing,
            "limits": ["A photo cannot measure pH, nutrients or moisture.", "Modelled values are for a 250 m cell and can differ from your field.", "No fertiliser amount is suggested without a measured soil test."]}


def yield_view(rows: list[dict]) -> dict:
    s = yield_intel.summary(rows)
    return {"records": s["records"], "total_kg": s["total_kg"], "avg_yield_kg_ha": s["avg_yield_kg_ha"], "by_season": s["by_season"], "timeline": s["timeline"][-8:], "insights": s["insights"],
            "model": yield_model.status(), "note": "These are your own recorded harvests. They are history, not a forecast."}


# ----------------------------------------------------------------------------------------------- Section: what happens next
def timeline(ctx: dict, dec: dict) -> dict:
    now, fc, farm = ctx["now"], ctx["fc"], ctx["farm"]
    today = now.date()
    ranges = {"hours": [], "24h": [], "3d": [], "7d": [], "14d": []}
    fc_ok = fc.get("status") == "ok"
    def add(rng, when, kind, text, source, ev_type, **kw):
        ranges[rng].append({"when": when, "kind": kind, "text": text, "source": source, "evidence_type": ev_type, **kw})
    if fc_ok:
        hourly = fc.get("hourly") or []
        wet = [h for h in hourly[:12] if (h["rain_prob"] or 0) >= 50 and (h["rain_mm"] or 0) >= 0.5]
        if wet:
            h0 = wet[0]
            add("hours", h0["time"], "weather", B(f"Rain likely from about {h0['time'][11:16]} ({h0['rain_prob']:.0f}% chance, about {h0['rain_mm']:.1f} mm that hour).", f"ಸುಮಾರು {h0['time'][11:16]} ರಿಂದ ಮಳೆ ಸಾಧ್ಯತೆ ({h0['rain_prob']:.0f}% ಸಾಧ್ಯತೆ, ಆ ಗಂಟೆಗೆ ಸುಮಾರು {h0['rain_mm']:.1f} ಮಿ.ಮೀ)."), "forecast", "weather_forecast")
        for i, d in enumerate(fc["daily"]):
            rng = "24h" if i <= 1 else "3d" if i <= 3 else "7d"
            if (d["rain_mm"] or 0) >= 5 and (d["rain_prob"] or 0) >= 40:
                add(rng, d["date"], "weather", B(f"Rain about {d['rain_mm']:.0f} mm ({d['rain_prob']:.0f}% chance).", f"ಸುಮಾರು {d['rain_mm']:.0f} ಮಿ.ಮೀ ಮಳೆ ({d['rain_prob']:.0f}% ಸಾಧ್ಯತೆ)."), "forecast", "weather_forecast")
            if (d["tmax_c"] or 0) >= 36:
                add(rng, d["date"], "weather", B(f"Hot: up to {d['tmax_c']:.0f} °C.", f"ಬಿಸಿ: {d['tmax_c']:.0f} °C ವರೆಗೆ."), "forecast", "weather_forecast")
            if (d["wind_kmh"] or 0) >= 30:
                add(rng, d["date"], "weather", B(f"Windy: up to {d['wind_kmh']:.0f} km/h.", f"ಗಾಳಿ: {d['wind_kmh']:.0f} ಕಿ.ಮೀ/ಗಂ ವರೆಗೆ."), "forecast", "weather_forecast")
    irr = dec["irrigation"]
    if irr.get("status") == "ok" and irr["needed"] in ("check_first", "plan", "soon", "wait") and (irr.get("deficit_mm") or 0) >= 5:
        win = irr.get("window")
        if irr["needed"] == "wait" or not win:
            d0 = today + dt.timedelta(days=3)
            add("3d", d0.isoformat(), "irrigation", B("Re-check soil moisture after the rain and decide on irrigation.", "ಮಳೆಯ ನಂತರ ಮಣ್ಣಿನ ತೇವ ಪರಿಶೀಲಿಸಿ, ನೀರಾವರಿ ನಿರ್ಧರಿಸಿ."), "planned", "unknown")
        else:
            add("24h" if win["offset"] <= 1 else "3d", win["date"], "irrigation", B("Suggested day for irrigation, if a soil check shows the soil is dry.", "ಮಣ್ಣಿನ ಪರೀಕ್ಷೆಯಲ್ಲಿ ಒಣಗಿದೆ ಎಂದು ಕಂಡರೆ ನೀರಾವರಿಗೆ ಸೂಚಿತ ದಿನ."), "planned", "weather_forecast")
    latest = ctx.get("latest")
    nxt = (latest["acquired_at"].date() + dt.timedelta(days=SATELLITE_REVISIT_DAYS)) if latest else None
    if nxt:
        nxt = max(nxt, today)
        k = (nxt - today).days
        add("24h" if k <= 1 else "3d" if k <= 3 else "7d", nxt.isoformat(), "crop", B("Next satellite pass expected. A new usable image depends on clouds.", "ಮುಂದಿನ ಉಪಗ್ರಹ ಹಾದುಹೋಗುವಿಕೆ ನಿರೀಕ್ಷೆ. ಹೊಸ ಬಳಸಬಹುದಾದ ಚಿತ್ರ ಮೋಡವನ್ನು ಅವಲಂಬಿಸಿದೆ."), "planned", "unknown")
    for c in dec["actions"]:
        if c["kind"] == "future":
            if c["code"] == "next_stage":
                nm = c["key"].split(":")[1]
                d0 = next_stage(farm["crop_type"], dec["farm"]["days_after_planting"], farm["planting_date"])
                if d0:
                    k = (d0[1] - today).days
                    add("24h" if k <= 1 else "3d" if k <= 3 else "7d" if k <= 7 else "14d", d0[1].isoformat(), "stage", B(f"Expected to enter the {STAGE_EN[nm]} stage (estimated from planting date).", f"{STAGE_KN[nm]} ಪ್ರವೇಶ ನಿರೀಕ್ಷೆ (ನಾಟಿ ದಿನಾಂಕದಿಂದ ಅಂದಾಜು)."), "planned", "farmer_entered")
            elif c["code"] == "harvest_prep":
                hd = farm["expected_harvest_date"]
                k = (hd - today).days
                add("24h" if k <= 1 else "3d" if k <= 3 else "7d" if k <= 7 else "14d", hd.isoformat(), "harvest", B("Your planned harvest date.", "ನಿಮ್ಮ ಯೋಜಿತ ಕೊಯ್ಲು ದಿನಾಂಕ."), "farm_record", "farmer_entered")
    for c in dec["actions"]:
        if c["code"] == "crop_stress":
            d0 = today + dt.timedelta(days=2)
            add("24h", today.isoformat(), "crop", B("Walk to the weaker part of the field.", "ಹೊಲದ ದುರ್ಬಲ ಭಾಗಕ್ಕೆ ಹೋಗಿ ನೋಡಿ."), "planned", "satellite_derived")
            add("3d", d0.isoformat(), "crop", B("Check again whether the weaker area has changed.", "ದುರ್ಬಲ ಭಾಗ ಬದಲಾಗಿದೆಯೇ ಎಂದು ಮತ್ತೆ ನೋಡಿ."), "planned", "unknown")
    for r in ranges.values():
        r.sort(key=lambda x: x["when"])
    notes = {"hours": None if fc_ok else B("Hourly forecast is not available.", "ಗಂಟೆಯ ಮುನ್ಸೂಚನೆ ಲಭ್ಯವಿಲ್ಲ."),
             "14d": B("The weather forecast here covers 7 days. Days 8 to 14 show only planned checks from your crop calendar, not weather.", "ಇಲ್ಲಿನ ಹವಾಮಾನ ಮುನ್ಸೂಚನೆ 7 ದಿನಗಳಿಗೆ. 8 ರಿಂದ 14 ನೇ ದಿನ ನಿಮ್ಮ ಬೆಳೆ ಕ್ಯಾಲೆಂಡರ್‌ನ ಯೋಜಿತ ಪರಿಶೀಲನೆ ಮಾತ್ರ, ಹವಾಮಾನ ಅಲ್ಲ.")}
    return {"ranges": ranges, "notes": notes}


# ----------------------------------------------------------------------------------------------- gather + build
def gather(farm: dict, now: Optional[dt.datetime] = None) -> dict:
    now = now or dt.datetime.now(dt.timezone.utc)
    fid = str(farm["id"])
    latest = q_one("""SELECT r.*, o.acquired_at, o.source, o.usable, o.quality_score, o.cloud_cover_farm, o.ndvi_mean, o.ndre_mean, o.ndmi_mean, o.evi_mean, o.expected_ndvi,
                             o.pct_stress, o.area_stress_ha, o.stress_mask, o.meta
                      FROM crop_health_results r JOIN satellite_observations o ON o.id=r.observation_id
                      WHERE r.farm_id=%s AND o.acquired_at::date >= %s ORDER BY o.acquired_at DESC LIMIT 1""", (fid, farm["planting_date"]))
    loc = None
    if latest and latest.get("stress_mask") is not None and (latest.get("meta") or {}).get("grid") and (latest.get("pct_stress") or 0) > 0:
        loc = processing.stress_location(bytes(latest["stress_mask"]), latest["meta"]["grid"])
    history = q_all("""SELECT acquired_at, ndvi_mean, expected_ndvi, source FROM satellite_observations WHERE farm_id=%s AND usable AND acquired_at::date >= %s
                       ORDER BY acquired_at DESC LIMIT 24""", (fid, farm["planting_date"]))[::-1]
    c = q_one("SELECT ST_Y(ST_Centroid(boundary)) AS lat, ST_X(ST_Centroid(boundary)) AS lng FROM farms WHERE id=%s", (fid,))
    fc = fcs.forecast(c["lat"], c["lng"])
    sensor = q_one("SELECT soil_moisture_pct, recorded_at FROM sensor_readings WHERE farm_id=%s AND soil_moisture_pct IS NOT NULL ORDER BY recorded_at DESC LIMIT 1", (fid,))
    if sensor and (now - sensor["recorded_at"]).total_seconds() < 86400:
        moisture = (sensor["soil_moisture_pct"], "sensor")
    elif farm.get("soil_moisture_pct") is not None:
        moisture = (farm["soil_moisture_pct"], "entered")
    else:
        moisture = (None, None)
    test = q_one("SELECT * FROM soil_tests WHERE farm_id=%s ORDER BY tested_on DESC, created_at DESC LIMIT 1", (fid,))
    prof = q_one("SELECT properties, status FROM soil_profiles WHERE farm_id=%s AND status='ok'", (fid,))
    scans = q_one("SELECT count(*) AS n FROM soil_observations WHERE farm_id=%s AND kind='photo'", (fid,))["n"]
    has_any = bool(test or scans or any(farm.get(f) is not None for f in ("soil_ph", "organic_carbon_pct", "nitrogen_kg_ha", "phosphorus_kg_ha", "potassium_kg_ha", "sand_pct", "silt_pct", "clay_pct")))
    yields = q_all("""SELECT y.*, f.name AS farm_name FROM yield_records y JOIN farms f ON f.id=y.farm_id WHERE y.farm_id=%s ORDER BY harvest_date""", (fid,))
    states = {r["action_key"]: r for r in q_all("SELECT action_key, status, snoozed_until, updated_at FROM farm_actions WHERE farm_id=%s", (fid,))}
    return {"farm": farm, "now": now, "latest": latest, "loc": loc, "history": history, "fc": fc, "moisture": moisture,
            "soil": {"has_any": has_any, "test": test, "profile": prof, "scans": scans}, "yields": yields, "states": states}


def build(farm: dict, now: Optional[dt.datetime] = None) -> dict:
    ctx = gather(farm, now)
    dec = decide(ctx)
    tl = timeline(ctx, dec)
    return {"generated_at": ctx["now"].isoformat(), **dec, "timeline": tl, "weather": weather_view(ctx["fc"]),
            "crop_health": crop_view(farm, ctx["latest"], ctx["history"], ctx["loc"], ctx["now"]), "soil": soil_view(farm, ctx["soil"]), "yield": yield_view(ctx["yields"]),
            "activity": activity(str(farm["id"])), "tracking": tracking(str(farm["id"]))}


def tracking(farm_id: str) -> dict:
    r = q_all("SELECT status, count(*) AS n FROM farm_actions WHERE farm_id=%s GROUP BY status", (farm_id,))
    return {x["status"]: x["n"] for x in r}


def activity(farm_id: str, limit: int = 40) -> list[dict]:
    """Chronological record assembled from stored records (satellite, alerts, farmer actions, photos, soil, harvests, agent runs). Nothing is generated."""
    items: list[dict] = []
    for o in q_all("SELECT acquired_at AS at, source, usable, ndvi_mean, unusable_reason FROM satellite_observations WHERE farm_id=%s ORDER BY acquired_at DESC LIMIT 8", (farm_id,)):
        if o["usable"]:
            items.append({"at": o["at"], "kind": "satellite", "title": B(f"New satellite image analysed (greenness {o['ndvi_mean']:.2f})", f"ಹೊಸ ಉಪಗ್ರಹ ಚಿತ್ರ ವಿಶ್ಲೇಷಿಸಲಾಗಿದೆ (ಹಸಿರು {o['ndvi_mean']:.2f})") if o["ndvi_mean"] is not None else B("New satellite image analysed", "ಹೊಸ ಉಪಗ್ರಹ ಚಿತ್ರ ವಿಶ್ಲೇಷಿಸಲಾಗಿದೆ"), "synthetic": o["source"] == "synthetic", "evidence_type": "satellite_derived"})
        else:
            items.append({"at": o["at"], "kind": "satellite", "title": B("Satellite image found but not usable (clouds or poor quality)", "ಉಪಗ್ರಹ ಚಿತ್ರ ಸಿಕ್ಕಿದೆ ಆದರೆ ಬಳಸಲಾಗದು (ಮೋಡ ಅಥವಾ ಕಳಪೆ ಗುಣಮಟ್ಟ)"), "synthetic": o["source"] == "synthetic", "evidence_type": "unknown"})
    for a in q_all("SELECT created_at AS at, title, alert_type, severity, resolved_at FROM alerts WHERE farm_id=%s ORDER BY created_at DESC LIMIT 10", (farm_id,)):
        items.append({"at": a["at"], "kind": "alert", "title": a["title"], "severity": a["severity"], "resolved": a["resolved_at"] is not None, "evidence_type": "weather_forecast" if a["alert_type"] == "weather" else "satellite_derived"})
    for x in q_all("SELECT updated_at AS at, status, title FROM farm_actions WHERE farm_id=%s ORDER BY updated_at DESC LIMIT 10", (farm_id,)):
        verb = {"completed": B("You marked as done", "ನೀವು ಮುಗಿಸಿದೆ ಎಂದು ಗುರುತಿಸಿದ್ದೀರಿ"), "snoozed": B("You asked for a reminder", "ನೀವು ಜ್ಞಾಪನೆ ಕೇಳಿದ್ದೀರಿ"), "dismissed": B("You dismissed", "ನೀವು ತಿರಸ್ಕರಿಸಿದ್ದೀರಿ")}[x["status"]]
        items.append({"at": x["at"], "kind": "action", "title": B(f"{verb['en']}: {x['title']['en']}", f"{verb['kn']}: {x['title']['kn']}"), "evidence_type": "farmer_entered"})
    for p in q_all("SELECT created_at AS at FROM crop_photo_checks WHERE farm_id=%s ORDER BY created_at DESC LIMIT 4", (farm_id,)):
        items.append({"at": p["at"], "kind": "photo", "title": B("Crop photo colour check done", "ಬೆಳೆ ಫೋಟೋ ಬಣ್ಣ ಪರಿಶೀಲನೆ ಮಾಡಲಾಗಿದೆ"), "evidence_type": "image_inferred"})
    for s in q_all("SELECT created_at AS at, kind FROM soil_observations WHERE farm_id=%s ORDER BY created_at DESC LIMIT 4", (farm_id,)):
        items.append({"at": s["at"], "kind": "soil", "title": B("Soil photo scan saved" if s["kind"] == "photo" else "Soil field answers saved", "ಮಣ್ಣಿನ ಫೋಟೋ ಸ್ಕ್ಯಾನ್ ಉಳಿಸಲಾಗಿದೆ" if s["kind"] == "photo" else "ಮಣ್ಣಿನ ಕ್ಷೇತ್ರ ಉತ್ತರಗಳನ್ನು ಉಳಿಸಲಾಗಿದೆ"), "evidence_type": "image_inferred" if s["kind"] == "photo" else "farmer_entered"})
    for s in q_all("SELECT created_at AS at, source_type FROM soil_tests WHERE farm_id=%s ORDER BY created_at DESC LIMIT 3", (farm_id,)):
        items.append({"at": s["at"], "kind": "soil", "title": B("Soil test added", "ಮಣ್ಣಿನ ಪರೀಕ್ಷೆ ಸೇರಿಸಲಾಗಿದೆ"), "evidence_type": "measured" if s["source_type"] != "field_observation" else "farmer_entered"})
    for y in q_all("SELECT created_at AS at, season FROM yield_records WHERE farm_id=%s ORDER BY created_at DESC LIMIT 3", (farm_id,)):
        items.append({"at": y["at"], "kind": "harvest", "title": B(f"Harvest recorded ({y['season']})", f"ಕೊಯ್ಲು ದಾಖಲಿಸಲಾಗಿದೆ ({y['season']})"), "evidence_type": "farmer_entered"})
    for r in q_all("SELECT COALESCE(finished_at, created_at) AS at, status, decision, trigger FROM agent_runs WHERE farm_id=%s AND agent='orchestrator' ORDER BY created_at DESC LIMIT 5", (farm_id,)):
        ok = r["status"] == "succeeded"
        items.append({"at": r["at"], "kind": "agent", "title": B("Monitoring run finished" if ok else "Monitoring run failed" if r["status"] == "failed" else "Monitoring run started", "ಮೇಲ್ವಿಚಾರಣೆ ಓಟ ಮುಗಿದಿದೆ" if ok else "ಮೇಲ್ವಿಚಾರಣೆ ಓಟ ವಿಫಲವಾಗಿದೆ" if r["status"] == "failed" else "ಮೇಲ್ವಿಚಾರಣೆ ಓಟ ಆರಂಭವಾಗಿದೆ"), "evidence_type": "unknown"})
    items.sort(key=lambda x: x["at"], reverse=True)
    return [{**i, "at": i["at"].isoformat()} for i in items[:limit]]


# ----------------------------------------------------------------------------------------------- agent trace
def record_decision(farm: dict, dec: dict, sync: Optional[dict], trigger: str = "page", run_id: Optional[str] = None) -> None:
    """Writes real agent_events: decision_support (when the decision set changed or 6 h passed) and alert (when advisories were created or resolved)."""
    fid = str(farm["id"])
    fp = hashlib.sha1("|".join(f"{c['key']}:{c['priority']}" for c in dec["actions"]).encode()).hexdigest()[:12]
    last = q_one("SELECT detail, created_at FROM agent_events WHERE farm_id=%s AND agent='decision_support' ORDER BY created_at DESC LIMIT 1", (fid,))
    fresh = last and (dt.datetime.now(dt.timezone.utc) - last["created_at"]).total_seconds() < 6 * 3600 and (last["detail"] or {}).get("fingerprint") == fp
    if not fresh or run_id:
        q_exec("INSERT INTO agent_events (run_id, farm_id, agent, event, status, detail) VALUES (%s,%s,'decision_support','decide','ok',%s)",
               (run_id, fid, jsonb({"fingerprint": fp, "trigger": trigger, "actions": len(dec["actions"]), "priorities": [c["priority"] for c in dec["actions"]][:8],
                                    "conflicts_resolved": len(dec["conflicts"]), "overall": dec["situation"]["overall"]["status"], "engine": dec["version"]})))
    if sync and (sync.get("created") or sync.get("resolved")):
        q_exec("INSERT INTO agent_events (run_id, farm_id, agent, event, status, detail) VALUES (%s,%s,'alert','weather_advisories','ok',%s)",
               (run_id, fid, jsonb({"created": sync["created"], "resolved": sync["resolved"], "channel": "in-app"})))


def refresh(farm: dict, trigger: str, run_id: Optional[str] = None) -> dict:
    """Used by the page and by the scheduled workflow, so scheduled runs also decide and raise (de-duplicated) weather alerts."""
    ctx = gather(farm)
    dec = decide(ctx)
    sync = weather_alerts.sync(farm, ctx["fc"])
    record_decision(farm, dec, sync, trigger, run_id)
    return dec


