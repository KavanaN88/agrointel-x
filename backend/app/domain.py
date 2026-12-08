"""Crop knowledge and the early-stage (pre-satellite) risk model.

All numbers here are configurable assumptions, not scientific truth. Thresholds depend on crop,
growth stage, season, sensor and local conditions, so farmers can tune them per farm.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional


def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def smoothstep(x: float) -> float:
    return x * x * (3 - 2 * x)


@dataclass(frozen=True)
class Crop:
    ph: tuple[float, float]
    t_opt: tuple[float, float]
    t_heat: float
    water_mm_week: float      # approximate weekly water need
    cycle_days: int
    rise_days: int            # days to peak canopy
    peak_ndvi: float
    sat_days: int             # days after planting before NDVI is a meaningful health measure
    oc_need: float            # organic carbon %
    texture_group: str


CROPS: dict[str, Crop] = {
    "rice":      Crop((5.5, 7.0), (22, 32), 35, 35, 130, 65, .78, 22, .75, "heavy"),
    "ragi":      Crop((5.0, 7.5), (20, 30), 36, 15, 115, 60, .70, 28, .60, "light"),
    "maize":     Crop((5.8, 7.5), (21, 30), 35, 25, 110, 60, .82, 25, .65, "medium"),
    "sugarcane": Crop((6.0, 7.8), (24, 34), 38, 40, 330, 150, .85, 40, .75, "heavy"),
    "cotton":    Crop((6.0, 8.0), (21, 32), 37, 22, 170, 90, .75, 35, .60, "medium"),
    "tur":       Crop((6.0, 7.5), (20, 30), 36, 15, 160, 85, .72, 35, .55, "light"),
    "groundnut": Crop((5.8, 7.0), (22, 30), 35, 20, 110, 60, .74, 25, .55, "light"),
}
IRRIGATION_RELIABILITY = {"canal": .6, "borewell": .8, "drip": .85, "sprinkler": .7, "tank": .5, "rainfed": 0.0}
TEXTURE_PREF = {
    "heavy":  {"clay": 1, "clayLoam": 1, "siltLoam": .8, "loam": .85, "sandyLoam": .5, "sand": .3},
    "light":  {"sandyLoam": 1, "loam": 1, "siltLoam": .8, "clayLoam": .75, "clay": .55, "sand": .6},
    "medium": {"loam": 1, "siltLoam": .95, "clayLoam": .9, "sandyLoam": .75, "clay": .65, "sand": .4},
}
FACTORS = ("water", "heat", "nutrient", "pest", "other")


def expected_ndvi(crop: str, day: int) -> float:
    """Typical canopy curve for the crop: rise to a peak, then senescence. day = days after planting."""
    c = CROPS[crop]
    v = .12 + (c.peak_ndvi - .12) * smoothstep(clamp((day - 8) / (c.rise_days - 8), 0, 1))
    sen = c.cycle_days * .78
    if day > sen:
        v = v + (.28 - v) * clamp((day - sen) / (c.cycle_days * .22), 0, 1)
    return v


def stage_of(crop: str, day: int) -> str:
    if day < 0:
        return "prePlant"
    r = day / CROPS[crop].cycle_days
    return "establishment" if r < .18 else "vegetative" if r < .5 else "reproductive" if r < .78 else "ripening"


def tex_class(sand: float, silt: float, clay: float) -> str:
    if clay >= 40: return "clay"
    if clay >= 27: return "clayLoam"
    if sand >= 85: return "sand"
    if sand >= 52: return "sandyLoam"
    if silt >= 50: return "siltLoam"
    return "loam"


def risk_level(p: float) -> str:
    return "low" if p < .3 else "moderate" if p < .55 else "high"


def mode_for(farm: dict, today: Optional[date] = None, latest_ndvi: Optional[float] = None) -> str:
    """'early' until the crop has enough canopy for NDVI, then 'satellite'."""
    today = today or date.today()
    day = (today - farm["planting_date"]).days
    c = CROPS[farm["crop_type"]]
    if day >= c.sat_days and (latest_ndvi is None or latest_ndvi >= .25):
        return "satellite"
    return "early"


def irrigation_supply(farm: dict, adj: Optional[dict] = None) -> float:
    c = CROPS[farm["crop_type"]]
    rel = 1.0 if adj and adj.get("water_full") else IRRIGATION_RELIABILITY.get(farm["irrigation_type"], 0.0)
    return c.water_mm_week * 2 * rel * .8


def dry_index(farm: dict, wx: dict) -> float:
    c = CROPS[farm["crop_type"]]
    return clamp(1 - (wx["rain14"] + irrigation_supply(farm) * .5) / (c.water_mm_week * 2), 0, 1)


def _range_score(v: float, rng: tuple[float, float], soft: float) -> float:
    if rng[0] <= v <= rng[1]:
        return 1.0
    d = rng[0] - v if v < rng[0] else v - rng[1]
    return clamp(1 - d / soft, 0, 1)


def early_risk(farm: dict, wx: dict, adj: Optional[dict] = None) -> dict:
    """Model-based estimate of establishment risk before reliable vegetation appears.
    It is an estimate from soil, weather and crop needs. It is not a guarantee of survival."""
    adj = adj or {}
    c = CROPS[farm["crop_type"]]
    g = lambda k, d: farm.get(k) if farm.get(k) is not None else d
    tex = tex_class(g("sand_pct", 35), g("silt_pct", 30), g("clay_pct", 35))
    ph_s = _range_score(g("soil_ph", 6.5), c.ph, 1.2)
    oc_s = clamp(g("organic_carbon_pct", .6) / c.oc_need, 0, 1)
    nutr = (clamp(g("nitrogen_kg_ha", 250) / 280, 0, 1) + clamp(g("phosphorus_kg_ha", 18) / 22, 0, 1)
            + clamp(g("potassium_kg_ha", 120) / 140, 0, 1)) / 3
    tex_s = TEXTURE_PREF[c.texture_group][tex]
    soil_suit = .25 * ph_s + .15 * oc_s + .25 * nutr + .35 * tex_s

    temp_s = _range_score(wx["tmean7"], c.t_opt, 6)
    supply = wx["rain14"] + (adj.get("rain_add", 0) or 0) + irrigation_supply(farm, adj)
    adequacy = clamp(supply / (c.water_mm_week * 2), 0, 1.2)
    sm = farm.get("soil_moisture_pct")
    sm_n = clamp((sm / 100 - .08) / .24, 0, 1) if sm is not None else .5
    weather_suit = .45 * temp_s + .4 * min(1, adequacy) + .15 * .7
    water_risk = clamp(1 - (min(1, adequacy) * .6 + sm_n * .4), 0, 1)
    heat_risk = clamp(wx["heat_days14"] / 5 + max(0, wx["tmax7"] - c.t_heat + 2) / 6, 0, 1)
    estab = clamp(.35 * soil_suit + .27 * weather_suit + .23 * (1 - water_risk) + .15 * (1 - heat_risk), 0, 1)
    overall = clamp((1 - estab) * .4 + max(water_risk, heat_risk) * .6, 0, 1)
    env = clamp((water_risk + heat_risk + (1 - weather_suit)) / 3, 0, 1)
    soil_fields = ["soil_ph", "organic_carbon_pct", "nitrogen_kg_ha", "phosphorus_kg_ha", "potassium_kg_ha",
                   "sand_pct", "silt_pct", "clay_pct", "soil_moisture_pct"]
    filled = sum(1 for k in soil_fields if farm.get(k) is not None) / len(soil_fields)
    conf = clamp(.8 * (.35 * filled + .3 * min(1, wx["days"] / 30) + .2 + .15 * .6), 0, 1)
    return {
        "texture": tex, "crop_suitability": .5 * soil_suit + .5 * weather_suit,
        "establishment_probability": estab, "soil_suitability": soil_suit, "weather_suitability": weather_suit,
        "water_risk": water_risk, "heat_risk": heat_risk, "environmental_risk": env,
        "overall_risk": overall, "overall_level": risk_level(overall),
        "levels": {"water": risk_level(water_risk), "heat": risk_level(heat_risk), "environment": risk_level(env)},
        "model_confidence": conf,
        "scores": {"ph": ph_s, "organic_carbon": oc_s, "nutrients": nutr, "texture": tex_s, "temperature": temp_s, "water_adequacy": min(1, adequacy)},
        "disclaimer": "model_based_estimate",
    }
