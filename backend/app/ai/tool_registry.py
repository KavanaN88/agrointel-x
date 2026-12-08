"""Controlled tool registry. The model never touches the database: each tool is a fixed, read-only function that takes an ALREADY
ownership-checked farm row and returns plain facts plus a record of what was read. Tools are chosen by transparent rules from the question
(see `select`), not by the model, so every "information used" line in the UI is something that was really read."""
from __future__ import annotations

from typing import Callable, Optional

from ..services import assistant, farm_brain

# evidence kinds shown to the farmer
MEASURED, ENTERED, SATELLITE, FORECAST, ESTIMATED, SYNTHETIC = "measured", "entered", "satellite_derived", "forecast", "estimated", "synthetic"


def _used(key: str, en: str, kn: str, kind: str, missing: bool = False) -> dict:
    return {"key": key, "label": {"en": en, "kn": kn}, "kind": kind, "missing": missing}


def farm_profile(farm: dict, ctx: dict) -> list[dict]:
    return [_used("farm_profile", "Farm details you entered (crop, area, planting date)", "ನೀವು ನಮೂದಿಸಿದ ಜಮೀನು ವಿವರ (ಬೆಳೆ, ವಿಸ್ತೀರ್ಣ, ನಾಟಿ ದಿನಾಂಕ)", ENTERED)]


def satellite(farm: dict, ctx: dict) -> list[dict]:
    cv = ctx["brain"]["crop_health"]
    if cv.get("status") != "ok":
        return [_used("satellite", "Satellite crop-health reading", "ಉಪಗ್ರಹ ಬೆಳೆ ಆರೋಗ್ಯ ಅಳತೆ", SATELLITE, missing=True)]
    synth = bool(cv.get("synthetic"))
    return [_used("satellite", "Latest satellite crop-health reading", "ಇತ್ತೀಚಿನ ಉಪಗ್ರಹ ಬೆಳೆ ಆರೋಗ್ಯ ಅಳತೆ", SYNTHETIC if synth else SATELLITE)]


def forecast(farm: dict, ctx: dict) -> list[dict]:
    ok = "forecast" not in ctx["brain"]["irrigation"].get("missing", [])
    return [_used("forecast", "Weather forecast (Open-Meteo)", "ಹವಾಮಾನ ಮುನ್ಸೂಚನೆ (Open-Meteo)", FORECAST, missing=not ok)]


def irrigation_est(farm: dict, ctx: dict) -> list[dict]:
    irr = ctx["brain"]["irrigation"]
    out = [_used("irrigation", "Water-need estimate (crop stage + forecast)", "ನೀರಿನ ಅಗತ್ಯ ಅಂದಾಜು (ಬೆಳೆ ಹಂತ + ಮುನ್ಸೂಚನೆ)", ESTIMATED, missing=irr["status"] != "ok")]
    if "soil_moisture" in irr.get("missing", []):
        out.append(_used("soil_moisture", "Soil moisture reading", "ಮಣ್ಣಿನ ತೇವಾಂಶ ಅಳತೆ", MEASURED, missing=True))
    return out


def soil_records(farm: dict, ctx: dict) -> list[dict]:
    return [_used("soil", "Soil values stored for this farm", "ಈ ಜಮೀನಿಗೆ ಸಂಗ್ರಹಿಸಿದ ಮಣ್ಣಿನ ಮೌಲ್ಯಗಳು", ENTERED)]


def yield_records(farm: dict, ctx: dict) -> list[dict]:
    return [_used("yield", "Harvest records you entered", "ನೀವು ನಮೂದಿಸಿದ ಕೊಯ್ಲು ದಾಖಲೆಗಳು", ENTERED)]


def actions(farm: dict, ctx: dict) -> list[dict]:
    return [_used("actions", "Today's priority actions from the decision engine", "ನಿರ್ಧಾರ ಎಂಜಿನ್‌ನ ಇಂದಿನ ಆದ್ಯತೆಯ ಕ್ರಮಗಳು", ESTIMATED)]


# the whole allow-list. Nothing outside this dict can be invoked on behalf of a model or a request.
TOOLS: dict[str, Callable[[dict, dict], list[dict]]] = {
    "farm_profile": farm_profile, "satellite": satellite, "forecast": forecast, "irrigation": irrigation_est,
    "soil": soil_records, "yield": yield_records, "actions": actions,
}
PLAN = {   # intent -> tools it reads (what assistant.answer / farm_brain really read for that intent)
    "irrigation": ("farm_profile", "irrigation", "forecast"),
    "tomorrow": ("farm_profile", "forecast"), "weather": ("farm_profile", "forecast"),
    "soil": ("farm_profile", "soil"), "yield": ("farm_profile", "yield"),
    "advisor": ("farm_profile", "actions", "satellite", "forecast"), "action": ("farm_profile", "satellite"),
    "recheck": ("farm_profile", "satellite"), "why": ("farm_profile", "satellite"), "trend": ("farm_profile", "satellite"),
    "status": ("farm_profile", "satellite"),
}


def select(intent: Optional[str]) -> tuple[str, ...]:
    return PLAN.get(intent or "", ())


def run(names: tuple[str, ...], farm: dict, ctx: dict) -> list[dict]:
    seen, out = set(), []
    for n in names:
        fn = TOOLS.get(n)            # unknown names are ignored, never executed
        if not fn:
            continue
        for u in fn(farm, ctx):
            if u["key"] not in seen:
                seen.add(u["key"])
                out.append(u)
    return out
