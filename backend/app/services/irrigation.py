"""ET-based irrigation guidance (FAO-56 style): ETc = Kc x ET0, minus effective rain, divided by application efficiency.

HONESTY: the Kc values, the effective-rain fraction and the efficiencies below are STARTER ASSUMPTIONS (generic FAO-56-style
values, with the nearest crop used for ragi, tur and groundnut). They are not calibrated for the farmer's district or variety and
have not been agronomically validated. The result is a planning estimate, not an irrigation schedule. Soil moisture from a sensor
is MEASURED; one the farmer typed is ENTERED; with neither, confidence is low and the result says so."""
from __future__ import annotations

from typing import Optional

# Kc per growth stage (establishment, vegetative, reproductive, ripening). Starter assumptions.
KC = {"rice": (1.05, 1.15, 1.20, 0.90), "ragi": (0.35, 0.85, 1.10, 0.50), "maize": (0.40, 0.85, 1.20, 0.60),
      "sugarcane": (0.40, 1.00, 1.25, 0.75), "cotton": (0.35, 0.80, 1.15, 0.65), "tur": (0.40, 0.80, 1.10, 0.50),
      "groundnut": (0.40, 0.80, 1.10, 0.60)}
STAGES = ("establishment", "vegetative", "reproductive", "ripening")
EFFICIENCY = {"drip": 0.90, "sprinkler": 0.75, "canal": 0.60, "borewell": 0.60, "tank": 0.60}   # rainfed -> no irrigation source
EFFECTIVE_RAIN = 0.8          # share of forecast rain assumed useful (runoff and drainage ignored otherwise)
WET_SOIL, DRY_SOIL = 60.0, 25.0   # generic volumetric-moisture bands; soil-specific values differ


def kc_for(crop: str, stage: str) -> Optional[float]:
    row = KC.get(crop)
    return row[STAGES.index(stage)] if row and stage in STAGES else None


def compute(crop: str, stage: str, daily: list[dict], irrigation_type: str, area_ha: float,
            soil_moisture_pct: Optional[float] = None, moisture_source: Optional[str] = None) -> dict:
    """Pure function. `daily` items need rain_mm and et0_mm (Open-Meteo daily). Returns a status, never invented numbers."""
    kc = kc_for(crop, stage)
    days = [d for d in daily if d.get("et0_mm") is not None][:7]
    if kc is None or not days:
        return {"status": "insufficient_data", "reason": "no_et0" if not days else "no_kc", "confidence": "insufficient",
                "assumptions": _assumptions()}
    et0 = sum(d["et0_mm"] for d in days)
    etc = kc * et0
    rain = sum(d.get("rain_mm") or 0 for d in days)
    eff_rain = EFFECTIVE_RAIN * rain
    net = max(0.0, etc - eff_rain)
    eff = EFFICIENCY.get(irrigation_type)
    rain_next3 = sum(d.get("rain_mm") or 0 for d in days[:3])
    out = {"status": "ok", "stage": stage, "kc": kc, "days": len(days), "et0_mm": round(et0, 1), "etc_mm": round(etc, 1),
           "rain_mm": round(rain, 1), "effective_rain_mm": round(eff_rain, 1), "net_need_mm": round(net, 1),
           "irrigation_type": irrigation_type, "efficiency": eff, "soil_moisture_pct": soil_moisture_pct,
           "moisture_source": moisture_source if soil_moisture_pct is not None else None,
           "assumptions": _assumptions()}
    if eff is None:                                   # rainfed: say what the deficit is, but give no water volume
        out.update(gross_need_mm=None, litres=None, advice="rainfed")
    else:
        gross = net / eff
        out.update(gross_need_mm=round(gross, 1), litres=int(round(gross * area_ha * 10000)))
        if net < 5 or (soil_moisture_pct is not None and soil_moisture_pct >= WET_SOIL):
            out["advice"] = "not_needed"
        elif rain_next3 >= 15:
            out["advice"] = "delay"
        elif soil_moisture_pct is not None and soil_moisture_pct <= DRY_SOIL:
            out["advice"] = "irrigate_soon"
        else:
            out["advice"] = "irrigate"
    out["confidence"] = "moderate" if soil_moisture_pct is not None else "low"
    return out


def _assumptions() -> dict:
    return {"kc": "FAO-56-style starter values; nearest-crop proxy for ragi, tur and groundnut; not locally calibrated",
            "effective_rain": f"{int(EFFECTIVE_RAIN * 100)}% of forecast rain assumed useful",
            "efficiency": "drip 90%, sprinkler 75%, surface/canal/borewell/tank 60% (generic)",
            "validated": False}
