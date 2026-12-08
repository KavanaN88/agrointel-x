"""Transparent, rule-based crop suitability ranking.

Inputs: measured / entered soil properties (each with a source), optional soil-colour result, the farm's irrigation and
any climate figures. Output: crops grouped into suitability categories with the reasons, limits, missing information and
next steps for each.

Design rules (see also the UI text):
  * An unknown value stays unknown. It is never treated as zero or as "fine".
  * A crop is excluded ONLY by a rule in the stored rule set and ONLY when the deciding value is reliable
    (lab tested, sensor measured or entered by the farmer as a measurement). Modelled or dataset values can lower a
    crop's category to "needs testing" but cannot exclude it.
  * Soil colour is a weak hint. It never excludes a crop, and it only ever adds a caution about drainage when drainage is unknown.
  * The ranking number is a RELATIVE heuristic score for ordering crops. It is not a probability and not a yield forecast.
  * The rule set is a versioned starter dataset that has not been reviewed by an agronomist."""
from __future__ import annotations

import hashlib
import json
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from ..db import jsonb, q_one, transaction
from ..domain import IRRIGATION_RELIABILITY

ENGINE_VERSION = "crop-reco-engine-1.0"
RULES_PATH = Path(__file__).resolve().parents[1] / "data" / "crop_rules_v1.json"

SOURCES = ("lab_tested", "sensor_measured", "verified_dataset", "user_entered", "model_estimated", "unknown")
RELIABLE = {"lab_tested", "sensor_measured", "user_entered"}      # may decide an exclusion
TEXTURES = ("sand", "sandy_loam", "loam", "silt_loam", "clay_loam", "clay")
DRAINAGE = ("well", "moderate", "poor", "very_poor")
SEASONS = ("kharif", "rabi", "summer")

# property -> (canonical unit, allowed input units with factor to canonical, (min, max))
UNITS: dict[str, dict] = {
    "ph": {"unit": "pH", "units": {"pH": 1.0}, "range": (3.0, 10.0)},
    "ec": {"unit": "dS/m", "units": {"dS/m": 1.0, "mS/cm": 1.0, "µS/cm": 0.001, "uS/cm": 0.001}, "range": (0.0, 40.0)},
    "organic_carbon": {"unit": "%", "units": {"%": 1.0, "% organic matter": 1 / 1.724}, "range": (0.0, 60.0)},
    "nitrogen": {"unit": "kg/ha", "units": {"kg/ha": 1.0, "mg/kg": 2.24, "ppm": 2.24}, "range": (0.0, 5000.0)},
    "phosphorus": {"unit": "kg/ha", "units": {"kg/ha": 1.0, "mg/kg": 2.24, "ppm": 2.24}, "range": (0.0, 5000.0)},
    "potassium": {"unit": "kg/ha", "units": {"kg/ha": 1.0, "mg/kg": 2.24, "ppm": 2.24}, "range": (0.0, 5000.0)},
    "moisture": {"unit": "%", "units": {"%": 1.0}, "range": (0.0, 100.0)},
    "sand": {"unit": "%", "units": {"%": 1.0}, "range": (0.0, 100.0)},
    "silt": {"unit": "%", "units": {"%": 1.0}, "range": (0.0, 100.0)},
    "clay": {"unit": "%", "units": {"%": 1.0}, "range": (0.0, 100.0)},
    "depth": {"unit": "cm", "units": {"cm": 1.0, "m": 100.0}, "range": (1.0, 500.0)},
}
TEXT_PROPS = {"texture": TEXTURES, "drainage": DRAINAGE}
LABEL = {"ph": "Soil pH", "ec": "Electrical conductivity (salinity)", "organic_carbon": "Organic carbon", "nitrogen": "Available nitrogen",
         "phosphorus": "Available phosphorus", "potassium": "Available potassium", "moisture": "Soil moisture", "texture": "Soil texture",
         "drainage": "Drainage", "depth": "Soil depth", "sand": "Sand", "silt": "Silt", "clay": "Clay"}
HOW = {"ph": "a soil pH meter or a soil test (Soil Health Card / KVK / university lab)", "ec": "an EC meter or a lab test for salinity",
       "organic_carbon": "a soil test for organic carbon", "nitrogen": "a soil test for available N", "phosphorus": "a soil test for available P",
       "potassium": "a soil test for available K", "texture": "a lab texture analysis or the field hand-feel test", "drainage": "how long water stands after heavy rain, or a field pit",
       "irrigation": "your actual water source", "rainfall": "local seasonal rainfall (IMD / KSNDMC / your KVK)"}


# ------------------------------------------------------------------------------------------- rules storage
@lru_cache
def load_rules() -> dict:
    return json.loads(RULES_PATH.read_text(encoding="utf-8"))


def rules_sha() -> str:
    return hashlib.sha256(RULES_PATH.read_bytes()).hexdigest()


def ensure_rule_version() -> str:
    """Stores the rule set in PostgreSQL once, so every saved recommendation can point at the exact rules it used."""
    r = load_rules()
    if not q_one("SELECT 1 AS x FROM agronomic_rule_versions WHERE version=%s", (r["version"],)):
        with transaction() as c:
            c.execute("""INSERT INTO agronomic_rule_versions (version, title, review_status, rules, sha256) VALUES (%s,%s,%s,%s,%s)
                         ON CONFLICT (version) DO NOTHING""", (r["version"], r["title"], r["review_status"], jsonb(r), rules_sha()))
    return r["version"]


# ------------------------------------------------------------------------------------------- measurements
def canonical(prop: str, value: Any, unit: Optional[str]) -> dict:
    """Validates a measurement and converts it to the canonical unit. Raises ValueError with a user-safe message."""
    if prop in TEXT_PROPS:
        v = str(value).strip().lower().replace(" ", "_")
        if v not in TEXT_PROPS[prop]:
            raise ValueError(f"{LABEL[prop]} must be one of: {', '.join(TEXT_PROPS[prop])}")
        return {"text": v, "value": None, "unit": None, "original_value": None, "original_unit": None}
    spec = UNITS.get(prop)
    if spec is None:
        raise ValueError(f"Unknown soil property '{prop}'")
    u = unit or spec["unit"]
    if u not in spec["units"]:
        raise ValueError(f"{LABEL[prop]}: unit '{u}' is not supported (use {', '.join(spec['units'])})")
    try:
        x = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{LABEL[prop]} must be a number")
    if x != x or x in (float("inf"), float("-inf")):
        raise ValueError(f"{LABEL[prop]} must be a finite number")
    lo, hi = spec["range"]
    if prop == "organic_carbon" and u == "% organic matter":
        lo, hi = 0.0, 100.0
    if prop == "organic_carbon" and u == "% organic matter":
        in_range = lo <= x <= hi
    else:                                    # range is expressed in the canonical unit, so compare the converted value
        in_range = lo <= x * spec["units"][u] <= hi + 1e-9
    if not in_range:
        raise ValueError(f"{LABEL[prop]} must be between {lo:g} and {hi:g} {spec['unit']} (after converting from {u})" if u != spec["unit"] else f"{LABEL[prop]} must be between {lo:g} and {hi:g} {u}")
    return {"text": None, "value": round(x * spec["units"][u], 4), "unit": spec["unit"], "original_value": x, "original_unit": u}


def texture_from_fractions(sand: float, silt: float, clay: float) -> Optional[str]:
    """USDA texture triangle collapsed to six classes. Needs the three fractions to add up to roughly 100 %."""
    if abs(sand + silt + clay - 100) > 5:
        return None
    if clay >= 40 or (clay >= 35 and sand >= 45):
        return "clay"
    if clay >= 27:
        return "clay_loam"
    if silt >= 50 and clay < 27:
        return "silt_loam"
    if sand >= 70 and clay < 15:
        return "sand" if sand >= 85 else "sandy_loam"
    if sand >= 52 and clay < 20:
        return "sandy_loam"
    return "loam"


def classify_value(rules: dict, key: str, v: float) -> Optional[str]:
    for name, rng in rules["classes"][key].items():
        if isinstance(rng, list) and rng[0] <= v < rng[1]:
            return name
    return None


def season_for(d: date, rules: dict) -> str:
    for s, months in rules["seasons_by_month"].items():
        if d.month in months:
            return s
    return "kharif"


# ------------------------------------------------------------------------------------------- engine
W = {"ph": .22, "texture": .14, "drainage": .10, "salinity": .08, "water": .18, "season": .12, "temperature": .06, "nutrients": .06, "organic_carbon": .02, "color": .02}
VAL = {"good": 1.0, "ok": .85, "marginal": .6, "limit": .3, "excluded": 0.0}
LABELS = {"ph": "Soil pH", "texture": "Soil texture", "drainage": "Drainage", "salinity": "Salinity (EC)", "water": "Water supply", "season": "Season",
          "temperature": "Temperature", "nutrients": "Nutrients (N, P, K)", "organic_carbon": "Organic carbon", "color": "Soil colour (weak hint)"}
CATEGORY_ORDER = {"potentially_suitable": 0, "suitable_with_management": 1, "requires_testing": 2, "not_recommended": 3}


def _f(key, status, detail, source=None, critical=False):
    return {"key": key, "label": LABELS[key], "status": status, "detail": detail, "source": source, "weight": W[key], "critical": critical}


def _unk(key, why):
    return _f(key, "unknown", why)


def evaluate(soil: dict, context: dict, color: Optional[dict], rules: Optional[dict] = None) -> dict:
    """soil: {prop: {"value"|"text", "unit", "source"}} in canonical units. context: irrigation, season, rainfall_mm, mean_temp_c (+ *_source)."""
    rules = rules or load_rules()
    res = [_rank_crop(c, soil, context, color, rules) for c in rules["crops"]]
    res.sort(key=lambda r: (CATEGORY_ORDER[r["category"]], -r["relative_score"]))
    for i, r in enumerate(res, 1):
        r["rank"] = i
    missing = _missing(soil, context)
    return {"results": res, "missing": missing, "completeness": _completeness(soil, context), "guidance": _guidance(soil, context, res, rules),
            "color_use": _color_use(color), "rule_version": rules["version"], "rule_review_status": rules["review_status"],
            "engine_version": ENGINE_VERSION, "score_note": "Relative ranking score (0-100) used only to order crops. It is not a probability of success and not a yield forecast.",
            "disclaimers": DISCLAIMERS}


DISCLAIMERS = [
    "Soil colour alone cannot determine fertility, pH, moisture or nutrient levels. It is used here only as a weak hint.",
    "The crop rules are a starter dataset that has not been reviewed by an agronomist. Confirm with your local agricultural extension service (KVK) before sowing.",
    "This is not a yield or profit forecast. Local weather, variety, pests and management decide the outcome.",
    "Unknown values are treated as unknown, not as zero. Recommendations are less certain when information is missing.",
]


def _rank_crop(c: dict, soil: dict, ctx: dict, color: Optional[dict], rules: dict) -> dict:
    fs: list[dict] = []
    # ---- pH
    ph = soil.get("ph")
    if not ph:
        fs.append(_unk("ph", "Soil pH is not known, so pH suitability cannot be judged."))
    else:
        v, src = ph["value"], ph["source"]; lo, hi = c["ph_opt"]; alo, ahi = c["ph_abs"]; rel = src in RELIABLE
        if lo <= v <= hi:
            fs.append(_f("ph", "good", f"pH {v:g} is within the usual range for this crop ({lo:g}-{hi:g}).", src))
        elif alo <= v <= ahi:
            gap = (lo - v) if v < lo else (v - hi)
            fs.append(_f("ph", "marginal" if gap <= .5 else "limit", f"pH {v:g} is outside the usual {lo:g}-{hi:g} but inside the tolerable {alo:g}-{ahi:g}; management may be needed.", src))
        else:
            fs.append(_f("ph", "excluded" if rel else "limit", f"pH {v:g} is outside the tolerable {alo:g}-{ahi:g} for this crop." + ("" if rel else " This value is not a reliable measurement, so please test before deciding."), src, critical=rel))
    # ---- texture
    tx = soil.get("texture")
    if not tx:
        fs.append(_unk("texture", "Soil texture is not known."))
    else:
        t, src = tx["text"], tx["source"]; tt = c["textures"]
        st, msg = (("good", "suits this crop") if t in tt["good"] else ("ok", "is acceptable for this crop") if t in tt["ok"] else ("limit", "is not ideal for this crop") if t in tt["poor"] else ("marginal", "is a less common choice for this crop"))
        fs.append(_f("texture", st, f"{t.replace('_', ' ').title()} texture {msg}.", src))
    # ---- drainage
    dr = soil.get("drainage")
    if not dr:
        hint = ""
        if color and color.get("reliable") and color["category"] == "gray" and c["drainage"] == "sensitive":
            fs.append(_f("color", "marginal", "Gray soil colour can sometimes mean restricted drainage, and this crop dislikes waterlogging. This is only a hint: check drainage in the field.", "visual"))
        fs.append(_unk("drainage", "Drainage is not known." + hint))
    else:
        d, src = dr["text"], dr["source"]; rel = src in RELIABLE; kind = c["drainage"]
        table = {"needs_wet": {"well": ("marginal", "Water drains quickly, which makes it harder to keep the field flooded."), "moderate": ("good", "Drainage is workable."), "poor": ("good", "Slow drainage suits flooded cultivation."), "very_poor": ("good", "Slow drainage suits flooded cultivation.")},
                 "sensitive": {"well": ("good", "Well-drained soil suits this waterlogging-sensitive crop."), "moderate": ("ok", "Moderate drainage is acceptable; avoid standing water."), "poor": ("limit", "Poor drainage is a risk for this waterlogging-sensitive crop."), "very_poor": ("excluded" if rel else "limit", "Waterlogged soil is unsuitable for this crop.")},
                 "moderate": {"well": ("good", "Well-drained soil is fine."), "moderate": ("good", "Drainage is fine."), "poor": ("marginal", "Poor drainage may reduce growth."), "very_poor": ("limit", "Waterlogging can damage this crop.")}}
        st, msg = table[kind][d]
        fs.append(_f("drainage", st, f"{d.replace('_', ' ').capitalize()} drainage. {msg}", src, critical=(st == "excluded")))
    # ---- salinity
    ec = soil.get("ec")
    if not ec:
        fs.append(_unk("salinity", "Electrical conductivity (salinity) is not known."))
    else:
        v, src, thr = ec["value"], ec["source"], c["ec_threshold_dS_m"]; rel = src in RELIABLE
        if thr is None:
            if v <= 1:
                fs.append(_f("salinity", "good", f"EC {v:g} dS/m is low (normal).", src))
            elif v <= 4:
                fs.append(_f("salinity", "marginal", f"EC {v:g} dS/m is moderate; this crop's salt tolerance is not in the rule set, so check with your extension officer.", src))
            else:
                fs.append(_f("salinity", "limit", f"EC {v:g} dS/m is high; most crops are affected and this crop's tolerance is not in the rule set.", src))
        elif v <= thr:
            fs.append(_f("salinity", "good", f"EC {v:g} dS/m is at or below the crop's tolerance threshold ({thr:g}).", src))
        elif v <= 1.5 * thr:
            fs.append(_f("salinity", "marginal", f"EC {v:g} dS/m is above the threshold ({thr:g}); some yield loss is possible.", src))
        elif v <= 2.5 * thr:
            fs.append(_f("salinity", "limit", f"EC {v:g} dS/m is well above the threshold ({thr:g}); salinity is a significant limit.", src))
        else:
            fs.append(_f("salinity", "excluded" if rel else "limit", f"EC {v:g} dS/m is far above this crop's tolerance ({thr:g}).", src, critical=rel))
    # ---- season
    se = ctx.get("season")
    if se not in SEASONS:
        fs.append(_unk("season", "No growing season was selected."))
    elif se in c["seasons"]:
        fs.append(_f("season", "good", f"{se.capitalize()} is a usual season for this crop in the rule set.", ctx.get("season_source")))
    else:
        fs.append(_f("season", "excluded", f"{se.capitalize()} is not a usual season for this crop in the rule set (usual: {', '.join(c['seasons'])}). Check your local crop calendar.", ctx.get("season_source"), critical=True))
    # ---- water
    fs.append(_water(c, ctx))
    # ---- temperature
    t = ctx.get("mean_temp_c")
    if t is None:
        fs.append(_unk("temperature", "No temperature figure is available."))
    else:
        lo, hi = c["temp_opt_c"]; alo, ahi = c["temp_abs_c"]; src = ctx.get("mean_temp_source")
        fs.append(_f("temperature", "good" if lo <= t <= hi else "marginal" if alo <= t <= ahi else "limit", f"Mean temperature {t:g} °C vs usual {lo}-{hi} °C for this crop.", src))
    # ---- nutrients and organic carbon (never exclude: nutrients can be managed)
    fs.append(_nutrients(c, soil, rules))
    fs.append(_oc(soil, rules))
    # ---- assemble
    fs = [f for f in fs if f["key"] in W]
    keyset = {f["key"] for f in fs}
    for k in W:
        if k not in keyset and k != "color":
            fs.append(_unk(k, ""))
    tot = sum(f["weight"] for f in fs if f["key"] != "color" or f["status"] != "unknown")
    known = sum(f["weight"] for f in fs if f["status"] != "unknown" and (f["key"] != "color"))
    score = sum(f["weight"] * VAL.get(f["status"], .5) for f in fs if f["status"] != "unknown") + sum(f["weight"] * .5 for f in fs if f["status"] == "unknown" and f["key"] != "color")
    base = sum(W[k] for k in W if k != "color")
    colorf = next((f for f in fs if f["key"] == "color"), None)
    denom = base + (W["color"] if colorf else 0)
    rel_score = round(100 * score / denom)
    coverage = known / base
    excl = [f for f in fs if f["status"] == "excluded" and f["critical"]]
    phf = next(f for f in fs if f["key"] == "ph"); txf = next(f for f in fs if f["key"] == "texture")
    key_unverified = phf["status"] == "unknown" or phf["source"] not in (RELIABLE | {"verified_dataset"}) or txf["status"] == "unknown"
    if excl:
        cat = "not_recommended"
    elif key_unverified:
        cat = "requires_testing"
    elif any(f["status"] == "limit" for f in fs):
        cat = "suitable_with_management"
    else:
        cat = "potentially_suitable"
    limits = [f"{f['label']}: {f['detail']}" for f in fs if f["status"] in ("limit", "marginal", "excluded")]
    reasons = [f"{f['label']}: {f['detail']}" for f in fs if f["status"] in ("good", "ok") and f["key"] != "color"]
    missing = [f"{f['label']}: {f['detail']}" for f in fs if f["status"] == "unknown" and f["detail"] and f["key"] != "color"]
    nxt = {"potentially_suitable": "Confirm with your local KVK or agricultural officer, then plan sowing for the chosen season.",
           "suitable_with_management": "Address the listed limits (see guidance) and confirm with a soil test before sowing.",
           "requires_testing": "Get a soil test (pH and texture at minimum) before deciding. The result will change how this crop ranks.",
           "not_recommended": "Not recommended with the conditions you entered. If a deciding value was entered incorrectly, correct it and run again."}[cat]
    return {"crop": c["id"], "name": c["name"], "emoji": c["emoji"], "group": c["group"], "category": cat, "relative_score": rel_score,
            "evidence_coverage": round(coverage, 2), "evidence_label": "low" if coverage < .35 else "moderate" if coverage < .65 else "higher",
            "factors": fs, "reasons": reasons, "limitations": limits, "missing": missing, "next_action": nxt,
            "requirements": {"ph_opt": c["ph_opt"], "ph_tolerable": c["ph_abs"], "water_mm_season": c["water_mm_season"], "irrigation_need": c["irrigation_need"],
                             "rainfed_ok": c["rainfed_ok"], "temp_opt_c": c["temp_opt_c"], "seasons": c["seasons"], "ec_threshold_dS_m": c["ec_threshold_dS_m"],
                             "nutrient_demand": c["nutrient_demand"], "preferred_textures": c["textures"]["good"], "drainage_type": c["drainage"]},
            "sources": {"rule_set": rules["version"], "review_status": rules["review_status"]}}


def _water(c: dict, ctx: dict) -> dict:
    irr = ctx.get("irrigation") or "rainfed"; src = ctx.get("irrigation_source")
    rain = ctx.get("rainfall_mm"); lo, hi = c["water_mm_season"]; need = c["irrigation_need"]
    rel = IRRIGATION_RELIABILITY.get(irr, 0.0)
    if ctx.get("irrigation") is None:
        return _unk("water", "Irrigation access was not provided.")
    has_irr = irr != "rainfed"
    if rain is not None:
        rsrc = ctx.get("rainfall_source") or "user_entered"
        if rain >= lo:
            return _f("water", "good", f"Expected seasonal rainfall ({rain:g} mm) meets the crop's approximate need ({lo}-{hi} mm).", rsrc)
        if has_irr and rel >= .6:
            return _f("water", "good", f"Rainfall ({rain:g} mm) is below the crop's need ({lo}-{hi} mm) but {irr} irrigation can make up the gap.", rsrc)
        if has_irr:
            return _f("water", "marginal", f"Rainfall ({rain:g} mm) is below the need ({lo}-{hi} mm) and {irr} irrigation is less dependable.", rsrc)
        return _f("water", "marginal" if rain >= .6 * lo else "limit", f"Rainfed with about {rain:g} mm expected vs a need of {lo}-{hi} mm: drought risk.", rsrc)
    if has_irr:
        if need == "high" and rel < .6:
            return _f("water", "marginal", f"This crop needs a lot of water ({lo}-{hi} mm) and {irr} irrigation may not be dependable enough.", src)
        return _f("water", "good", f"{irr.capitalize()} irrigation is available for a crop needing about {lo}-{hi} mm per season.", src)
    if not c["rainfed_ok"]:
        return _f("water", "limit", f"This crop normally needs irrigation or very high rainfall ({lo}-{hi} mm) and the field is rainfed.", src)
    return _unk("water", f"Rainfed, but seasonal rainfall was not provided, so the {lo}-{hi} mm need cannot be checked.")


def _nutrients(c: dict, soil: dict, rules: dict) -> dict:
    parts, worst, src_used = [], "good", None
    order = ["good", "ok", "marginal", "limit"]
    for sym, key in (("N", "nitrogen"), ("P", "phosphorus"), ("K", "potassium")):
        m = soil.get(key)
        if not m:
            continue
        cls = classify_value(rules, f"{key}_kg_ha", m["value"]); dem = c["nutrient_demand"][sym]
        st = {("low", "high"): "limit", ("low", "medium"): "marginal", ("low", "low"): "ok", ("medium", "high"): "ok"}.get((cls, dem), "good")
        parts.append(f"{sym} is {cls} (demand {dem}) -> {st}")
        if order.index(st) > order.index(worst):
            worst = st
        src_used = m["source"]
    if not parts:
        return _unk("nutrients", "N, P and K were not provided.")
    return _f("nutrients", worst, "; ".join(parts) + ". Class limits follow common Indian soil-test ratings and assume the standard lab methods.", src_used)


def _oc(soil: dict, rules: dict) -> dict:
    m = soil.get("organic_carbon")
    if not m:
        return _unk("organic_carbon", "Organic carbon was not provided.")
    cls = classify_value(rules, "organic_carbon_pct", m["value"])
    return _f("organic_carbon", "marginal" if cls == "low" else "good", f"Organic carbon {m['value']:g}% is {cls}.", m["source"])


def _color_use(color: Optional[dict]) -> dict:
    if not color:
        return {"used": False, "note": "No soil photo was analysed; colour played no part."}
    if not color.get("reliable"):
        return {"used": False, "note": "The photo quality was too poor for a reliable colour reading, so colour was ignored."}
    return {"used": True, "category": color["category"], "note": "Colour was used only as a weak hint (it can add a drainage caution when drainage is unknown). It never excludes a crop."}


def _missing(soil: dict, ctx: dict) -> list[dict]:
    out = []
    for k in ("ph", "texture", "drainage", "ec", "organic_carbon", "nitrogen", "phosphorus", "potassium"):
        m = soil.get(k)
        if not m:
            out.append({"property": k, "label": LABEL[k], "how": HOW[k], "effect": "Without it, crops that depend on it cannot be judged fully."})
        elif m["source"] in ("model_estimated", "verified_dataset"):
            out.append({"property": k, "label": LABEL[k], "how": HOW[k], "effect": f"The value is {m['source'].replace('_', ' ')}, not a measurement from this field, so it cannot exclude a crop."})
    if ctx.get("irrigation") is None:
        out.append({"property": "irrigation", "label": "Irrigation access", "how": HOW["irrigation"], "effect": "Water suitability cannot be judged."})
    if ctx.get("rainfall_mm") is None:
        out.append({"property": "rainfall", "label": "Expected seasonal rainfall", "how": HOW["rainfall"], "effect": "Rainfed water suitability stays uncertain."})
    return out


def _completeness(soil: dict, ctx: dict) -> dict:
    keys = ("ph", "texture", "drainage", "ec", "organic_carbon", "nitrogen", "phosphorus", "potassium")
    have = [k for k in keys if soil.get(k) and soil[k]["source"] != "unknown"]
    measured = [k for k in have if soil[k]["source"] in ("lab_tested", "sensor_measured")]
    n = len(have)
    return {"known": have, "measured_lab_or_sensor": measured, "count": n, "of": len(keys),
            "level": "low" if n <= 2 else "moderate" if n <= 5 else "higher",
            "note": "Level reflects how many soil properties were provided, not how accurate they are."}


def _guidance(soil: dict, ctx: dict, res: list[dict], rules: dict) -> list[dict]:
    g: list[dict] = []
    top = [r for r in res if r["category"] in ("potentially_suitable", "suitable_with_management")][:3]
    miss = [m["label"] for m in _missing(soil, ctx) if soil.get(m["property"]) is None]
    if miss:
        g.append({"topic": "Soil-test follow-up", "text": f"Missing: {', '.join(miss)}. Take a representative composite sample (several spots, 0-15 cm) to a soil laboratory, a KVK or through the Soil Health Card scheme. No amendment should be applied on the basis of colour alone."})
    ph = soil.get("ph")
    if ph and ph["source"] in RELIABLE:
        v = ph["value"]
        if v < 5.5:
            g.append({"topic": "Soil acidity", "text": f"pH {v:g} is strongly acidic. A lime requirement test (not colour or pH alone) is needed before any liming; the right amount depends on soil buffering and the crop. Ask your KVK."})
        elif v > 8.5:
            g.append({"topic": "Soil alkalinity", "text": f"pH {v:g} is strongly alkaline. Check for sodicity (ESP/SAR) in a lab before using any gypsum; the right amendment depends on that result."})
        elif v < 6.0 or v > 7.8:
            g.append({"topic": "Soil reaction", "text": f"pH {v:g} is outside the best range for several crops. Choose crops tolerant of this pH, or consult your KVK about management; do not apply amendments without a recommendation based on a soil test."})
    ec = soil.get("ec")
    if ec and ec["source"] in RELIABLE and ec["value"] > 2:
        g.append({"topic": "Salinity monitoring", "text": f"EC {ec['value']:g} dS/m can affect many crops. Improve drainage and leaching where water quality allows, choose tolerant crops, and re-test after the season."})
    dr = soil.get("drainage")
    if dr and dr["text"] in ("poor", "very_poor"):
        g.append({"topic": "Drainage", "text": "Poor drainage limits many crops. Options include field drains, raised beds or ridges, and avoiding sowing before heavy-rain periods. Rice is the main crop here that tolerates standing water."})
    oc = soil.get("organic_carbon")
    if oc and oc["source"] in RELIABLE and classify_value(rules, "organic_carbon_pct", oc["value"]) == "low":
        g.append({"topic": "Organic matter", "text": "Organic carbon is low. Returning crop residue, compost or farmyard manure, and green manuring generally raise organic matter over seasons. Rates depend on the crop and local guidance."})
    if not (ctx.get("irrigation") and ctx["irrigation"] != "rainfed"):
        g.append({"topic": "Irrigation planning", "text": "The field is rainfed or irrigation was not stated. Favour crops that suit rainfall in your area and plan protective irrigation if a source is available."})
    for r in top:
        lim = [f for f in r["factors"] if f["status"] in ("limit", "marginal")]
        if lim:
            g.append({"topic": f"{r['name']['en']}: points to manage", "crop": r["crop"], "text": " ".join(f"{f['label']}: {f['detail']}" for f in lim[:3])})
    g.append({"topic": "Amendment rates", "text": "This tool does not give lime, gypsum or fertiliser quantities. Specific rates need measured values and a recommendation method for your crop and region."})
    return g
