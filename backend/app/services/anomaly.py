"""Anomaly detection, stress probability, evidence confidence, severity and the alert policy.

Everything here is a transparent rule/score model with configurable assumptions. It is not a trained
machine-learning model, and the numbers are estimates, not facts about the field.
"""
from __future__ import annotations

import math
from typing import Optional

from ..domain import CROPS, clamp, dry_index

SEVERITY_NAMES = ["INFORMATIONAL", "LOW", "MODERATE", "HIGH", "CRITICAL"]


def sigmoid(z: float) -> float:
    return 1 / (1 + math.exp(-z))


def heat_index(farm: dict, wx: dict) -> float:
    c = CROPS[farm["crop_type"]]
    return clamp(wx["heat_days14"] / 5 + max(0.0, wx["tmax7"] - c.t_heat + 2) / 6, 0, 1)


def health_status(ndvi: float, expected: float, farm: dict) -> str:
    ratio = ndvi / expected if expected > 0 else 1
    return "healthy" if ratio >= farm["healthy_threshold"] else "moderate" if ratio >= farm["moderate_threshold"] else "stress"


def confidence_level(conf: float) -> str:
    return "high" if conf >= .75 else "moderate" if conf >= .5 else "low"


def contributing_factors(farm: dict, obs: dict, wx: dict, dry: float, heat: float) -> dict:
    """Possible contributing factors, as shares that add up to 100. They are hypotheses to check in the
    field, not diagnoses. Satellite NDVI cannot tell water stress from pests or nutrient problems."""
    g = lambda k, d: farm.get(k) if farm.get(k) is not None else d
    c = CROPS[farm["crop_type"]]
    nutr_def = 1 - (clamp(g("nitrogen_kg_ha", 250) / 280, 0, 1) + clamp(g("phosphorus_kg_ha", 18) / 22, 0, 1)
                    + clamp(g("potassium_kg_ha", 120) / 140, 0, 1)) / 3
    ph = g("soil_ph", 6.5)
    ph_pen = 0 if c.ph[0] <= ph <= c.ph[1] else .3
    patchy = clamp(((obs.get("ndvi_std") or 0) / max(.05, obs.get("ndvi_mean") or .05)) / .35, 0, 1)
    sf = (obs.get("pct_stress") or 0) / 100
    raw = {
        "water": .15 + 1.0 * dry,
        "heat": .10 + .8 * heat,
        "nutrient": .10 + .5 * nutr_def + ph_pen * .4,
        "pest": .08 + .35 * patchy * (1 - dry) * (1 if 0 < sf < .6 else .5),
        "other": .15,
    }
    total = sum(raw.values())
    pct = {k: round(v / total * 100) for k, v in raw.items()}
    pct["other"] += 100 - sum(pct.values())
    return pct


def evaluate(farm: dict, obs: dict, prev_ndvi: Optional[float], prev_days: Optional[int],
             state: dict, wx: dict, overlap: float = 0.0, ground: Optional[dict] = None) -> dict:
    """obs: analysed observation (ndvi_mean, expected_ndvi, pct_stress, quality_score, ...)."""
    ndvi, exp = obs["ndvi_mean"], obs["expected_ndvi"]
    dev = ndvi / exp - 1 if exp > 0 else 0.0
    change = (ndvi - prev_ndvi) / prev_ndvi if prev_ndvi and prev_ndvi > 0 else None
    sf = (obs.get("pct_stress") or 0) / 100
    weak = dev <= -0.12
    base = (change is not None and change <= -0.15) or dev <= -0.25 or sf >= 0.3
    streak = state["streak"] + 1 if (weak or base) else 0
    meaningful = bool(base or (streak >= 2 and dev <= -0.12))

    dry, heat = dry_index(farm, wx), heat_index(farm, wx)
    z = -3.0 + 4.4 * max(0, -dev) + 2 * sf + 0.9 * dry + 0.5 * heat + 0.3 * min(streak, 3)
    prob = sigmoid(z)

    quality = obs.get("quality_score") or 0
    temporal = 1.0 if prev_days is not None and prev_days <= 15 else .6 if prev_ndvi else .3
    agreement = .5 + .5 * overlap if overlap else .5
    weather = 1.0 if wx.get("has_data") else .3
    ground_c = 1.0 if ground else .4
    conf = clamp(.4 * quality + .15 * temporal + .15 * agreement + .1 * weather + .2 * ground_c, 0, 1)

    score = .45 * min(1, abs(min(0, dev)) / .4) + .3 * sf + .15 * min(streak, 3) / 3
    idx = 0 if score < .2 else 1 if score < .35 else 2 if score < .5 else 3 if score < .7 else 4
    if conf < .5:
        idx = max(0, idx - 1)
    severity = idx if meaningful else 0

    # state machine
    prev_s = state["state"]
    calm = state["calm_count"]
    if meaningful:
        calm = 0
        if prev_s in ("NONE", "RESOLVED"):
            new_s = "NEW"
        elif score > state["last_score"] + .08:
            new_s = "WORSENING"
        elif score < state["last_score"] - .08:
            new_s = "IMPROVING"
        else:
            new_s = "ONGOING"
    else:
        if prev_s in ("NONE", "RESOLVED"):
            new_s = "NONE" if prev_s == "NONE" else "RESOLVED"
        else:
            calm += 1
            new_s = "RESOLVED" if calm >= 2 else "IMPROVING"
    factors = contributing_factors(farm, obs, wx, dry, heat)
    top = max(factors, key=lambda k: factors[k] if k != "other" else -1)
    return {
        "previous_ndvi": prev_ndvi, "current_ndvi": ndvi, "change_pct": None if change is None else change * 100,
        "deviation_from_expected": dev, "health_status": health_status(ndvi, exp, farm),
        "meaningful": meaningful, "anomaly_state": new_s, "severity": severity,
        "stress_probability": prob, "evidence_confidence": conf, "confidence_level": confidence_level(conf),
        "factors": factors, "top_factor": top, "streak": streak, "calm_count": calm, "score": score,
        "explanation": {"dry_index": dry, "heat_index": heat, "stress_share": sf, "overlap": overlap,
                        "confidence_parts": {"quality": quality, "temporal": temporal, "agreement": agreement,
                                             "weather": weather, "ground": ground_c}},
    }


def alert_decision(res: dict, state: dict, flags: dict) -> Optional[str]:
    """Which alert, if any, to raise. flags: improving_sent, resolved_sent, ground_asked since the episode began.
    Returns anomaly | escalation | ask_farmer | improving | resolved | None. Repeated alerts at the same
    severity are suppressed so the farmer is not spammed."""
    s, sev = res["anomaly_state"], res["severity"]
    if s in ("NEW", "ONGOING", "WORSENING"):
        if not state["alert_sent"]:
            if res["evidence_confidence"] < .5 and sev < 3:
                return None if flags["ground_asked"] else "ask_farmer"
            return "anomaly"
        if sev > (state["last_alert_severity"] if state["last_alert_severity"] is not None else -1):
            return "escalation"
        return None
    if s == "IMPROVING":
        return "improving" if state["alert_sent"] and not flags["improving_sent"] else None
    if s == "RESOLVED":
        return "resolved" if state["alert_sent"] and not flags["resolved_sent"] and state["state"] != "RESOLVED" else None
    return None
