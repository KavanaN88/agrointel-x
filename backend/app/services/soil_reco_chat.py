"""AgriAgent AI answers about the user's saved soil-colour / crop-recommendation result.

Every sentence is assembled from the stored recommendation (rule-based, deterministic). Nothing here asks a language
model to invent soil values, and the optional LLM rephrase used elsewhere is deliberately NOT applied to these answers."""
from __future__ import annotations

import re
from typing import Optional

from ..db import q_one

KEYS = ("soil colo", "soil photo", "soil image", "crop recommend", "recommended crop", "recommend this crop", "recommend this", "which crop", "which crops", "what crop", "what should i plant", "what to plant",
        "crop option", "top three", "top 3", "munsell", "before planting", "ಮಣ್ಣಿನ ಬಣ್ಣ", "ಬೆಳೆ ಶಿಫಾರಸು")
WEAK = ("missing", "measurement", "drainage", "improve", "compare", "why did you")
SRC_TXT = {"lab_tested": "lab tested", "sensor_measured": "sensor measured", "verified_dataset": "from a verified dataset", "user_entered": "entered by you", "model_estimated": "a model estimate", "unknown": "unknown"}


def _latest(user_id: str, farm_id: Optional[str]) -> Optional[dict]:
    sql = "SELECT * FROM crop_recommendations WHERE user_id=%s" + (" AND farm_id=%s" if farm_id else "") + " ORDER BY created_at DESC LIMIT 1"
    return q_one(sql, (user_id, farm_id) if farm_id else (user_id,))


def matches(user_id: str, q: str, farm_id: Optional[str]) -> bool:
    ql = q.lower()
    if any(k in ql for k in KEYS):
        return True
    return any(k in ql for k in WEAK) and ("crop" in ql or "soil" in ql or "planting" in ql) and bool(_latest(user_id, None))


def _names(res, cats=("potentially_suitable", "suitable_with_management")):
    return [r for r in res if r["category"] in cats]


def answer(user: dict, question: str, farm_id: Optional[str], lang: str) -> dict:
    row = _latest(str(user["id"]), farm_id) or _latest(str(user["id"]), None)
    if not row:
        return {"answer": "You have not saved a soil colour / crop recommendation yet. Open 'Soil Color & Crop Recommendation', add a soil photo (optional) and the soil details you know, and I can then explain the result. I will not guess soil values.",
                "intent": "soilreco", "ask": []}
    data, ql = row["recommendation_data"], question.lower()
    s = q_one("SELECT * FROM soil_samples WHERE id=%s", (row["soil_sample_id"],))
    meas = q_all_meas(row["soil_sample_id"])
    res = data["results"]; top = _names(res)
    prov = "; ".join(f"{m['property_name']} {m['v']} ({SRC_TXT[m['measurement_source']]})" for m in meas if m["measurement_source"] != "unknown") or "no soil measurements were entered"
    foot = f" What this is based on: {prov}. Colour is a visual observation, measured values come from a lab, a sensor or from you, and anything marked as a model estimate is not a measurement of your field."
    dc = (s or {}).get("detected_color")
    if any(k in ql for k in ("colo", "munsell", "photo")) and "recommend" not in ql:
        if not dc:
            t = "That analysis was saved without a photo, so soil colour played no part in it."
        else:
            q = (s["image_quality"] or {}).get("level")
            t = (f"Your photo's dominant visible colour was classified as '{dc['label']['en']}' (RGB {tuple(dc['rgb'])}; Lab {tuple(dc['lab'])}), with photo quality '{q}'. {dc['interpretation']} "
                 + ("The photo quality was too poor to rely on this colour, so it was ignored in the ranking. " if not dc.get("reliable") else "In the ranking, colour was only a weak hint and never excluded a crop. ")
                 + "No Munsell chart matching was done because a single phone photo cannot be calibrated for that.")
    elif "missing" in ql or "before planting" in ql or "what should i test" in ql or "test before" in ql:
        miss = data["missing"]
        t = ("Still missing or not measured: " + "; ".join(f"{m['label']} (get it from {m['how']})" for m in miss) + ". " if miss else "All the main soil inputs were provided. ") + \
            "A soil test for pH, salinity (EC), organic carbon, N, P and K, plus texture and drainage, would make the ranking more reliable."
    elif "compare" in ql or "top three" in ql or "top 3" in ql:
        if not top:
            t = "No crop is currently in the suitable groups, so there is nothing to compare."
        else:
            t = " ".join(f"{r['rank']}. {r['name']['en']} ({r['category'].replace('_', ' ')}; evidence {r['evidence_label']}): " + ("supports: " + "; ".join(x.split(': ')[0] for x in r["reasons"][:3]) + ". " if r["reasons"] else "") + ("limits: " + "; ".join(x.split(': ')[0] for x in r["limitations"][:3]) + "." if r["limitations"] else "no limits found with the known data.") for r in top[:3])
            t += " The ranking score is a relative ordering, not a probability."
    elif re.search(r"\bph\b", ql):
        ph = next((m for m in meas if m["property_name"] == "ph" and m["measurement_source"] != "unknown"), None)
        if not ph:
            t = "No soil pH was entered, so pH could not be used. Without it crops stay in 'requires testing'. Get a soil test; pH is one of the most important inputs."
        else:
            t = f"Your pH is {ph['v']} ({SRC_TXT[ph['measurement_source']]}). " + " ".join(f"{r['name']['en']}: {next((f['detail'] for f in r['factors'] if f['key']=='ph'), '')}" for r in res[:4])
    elif "drain" in ql or "improve" in ql:
        g = [x for x in data["guidance"] if x["topic"] in ("Drainage", "Soil acidity", "Soil alkalinity", "Soil reaction", "Salinity monitoring", "Organic matter", "Irrigation planning", "Soil-test follow-up")]
        t = " ".join(f"{x['topic']}: {x['text']}" for x in g) or "No improvement need was identified from the values you entered. Drainage was either good or not entered."
    else:
        if not top:
            t = "With the information entered, no crop reached the suitable groups. " + (f"{len(_names(res, ('requires_testing',)))} crops need more testing before they can be judged." if _names(res, ("requires_testing",)) else "")
        else:
            t = "Top crops for this analysis: " + "; ".join(f"{r['name']['en']} ({r['category'].replace('_', ' ')})" for r in top[:3]) + ". Reasons: " + " ".join(f"{r['name']['en']} - " + ("; ".join(x for x in r["reasons"][:2]) or "limited known data") for r in top[:2])
    return {"answer": t + foot + f" (Rule set {data['rule_version']}, {data['rule_review_status'].replace('_', ' ')}.)", "intent": "soilreco", "farm_id": str(row["farm_id"]) if row["farm_id"] else None, "ask": []}


def q_all_meas(sample_id):
    from ..db import q_all
    return q_all("""SELECT property_name, coalesce(text_value, property_value::text || ' ' || coalesce(unit,'')) AS v, measurement_source
                    FROM soil_measurements WHERE soil_sample_id=%s ORDER BY property_name""", (sample_id,))
