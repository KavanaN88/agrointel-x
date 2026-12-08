"""Soil scanner report: turns the photo analysis + surface screening into a farmer-readable result.

Three buckets, never mixed:
  OBSERVED  - directly visible in the photo (colour category, visible cracks / stones / pale patches / plant material).
  POSSIBLE  - what that MAY indicate. Requires checking in the field or a test. Never a diagnosis.
  MEASURED  - values supported by a laboratory test, calibrated sensor or farmer-entered value, shown with date and source.
Whatever a photo cannot give is listed as `not_determined`. Nothing is invented; missing values stay missing, never zero.
All sentences are fixed rule-based text in English and Kannada (the Kannada wording needs review by a native speaker)."""
from __future__ import annotations

from typing import Optional

from . import soil_surface as ss

DISCLOSURE = {"en": "Rule-based prototype. No trained soil model is used and its accuracy has not been validated on field photographs.",
              "kn": "ಇದು ನಿಯಮ ಆಧಾರಿತ ಪ್ರಾಯೋಗಿಕ ವಿಧಾನ. ತರಬೇತಿ ಪಡೆದ ಮಣ್ಣಿನ ಮಾದರಿ ಬಳಸಿಲ್ಲ; ಕ್ಷೇತ್ರದ ಫೋಟೋಗಳಲ್ಲಿ ಇದರ ನಿಖರತೆಯನ್ನು ಪರಿಶೀಲಿಸಿಲ್ಲ."}
NOT_DETERMINED = [
    {"key": "ph", "en": "Soil pH", "kn": "ಮಣ್ಣಿನ pH"}, {"key": "npk", "en": "Nitrogen, phosphorus and potassium", "kn": "ಸಾರಜನಕ, ರಂಜಕ ಮತ್ತು ಪೊಟ್ಯಾಸಿಯಂ"},
    {"key": "salinity", "en": "Salinity", "kn": "ಲವಣಾಂಶ"}, {"key": "oc", "en": "Organic carbon", "kn": "ಸಾವಯವ ಇಂಗಾಲ"},
    {"key": "moisture", "en": "Soil moisture", "kn": "ಮಣ್ಣಿನ ತೇವಾಂಶ"}, {"key": "texture", "en": "Sand, silt and clay shares", "kn": "ಮರಳು, ಹೂಳು, ಜೇಡಿ ಪ್ರಮಾಣ"},
]
LEVEL_TXT = {"none_seen": {"en": "none seen", "kn": "ಕಾಣಿಸಿಲ್ಲ"}, "few": {"en": "a few", "kn": "ಕೆಲವು"}, "some": {"en": "some", "kn": "ಸ್ವಲ್ಪ ಹೆಚ್ಚು"}, "many": {"en": "many", "kn": "ಹೆಚ್ಚು"},
             "indeterminate": {"en": "could not be judged", "kn": "ನಿರ್ಧರಿಸಲಾಗಲಿಲ್ಲ"}}

# code -> (title, what is visible / what it may mean, what to check)
FEATURE = {
    "cracks": {
        "obs": {"en": "Thin dark crack-like lines are visible on the surface.", "kn": "ಮೇಲ್ಮೈಯಲ್ಲಿ ತೆಳುವಾದ ಕಪ್ಪು ಬಿರುಕು ಗೆರೆಗಳು ಕಾಣಿಸುತ್ತಿವೆ."},
        "may": {"en": "Cracks can appear when some soils dry and shrink. Other causes are possible; one photo cannot tell.", "kn": "ಕೆಲವು ಮಣ್ಣು ಒಣಗಿ ಕುಗ್ಗಿದಾಗ ಬಿರುಕು ಬರಬಹುದು. ಬೇರೆ ಕಾರಣಗಳೂ ಇರಬಹುದು; ಒಂದು ಫೋಟೋದಿಂದ ಹೇಳಲಾಗದು."},
        "check": {"en": "Check whether the soil is dry a hand-depth down, and how deep the cracks go.", "kn": "ಕೈ ಆಳದಲ್ಲಿ ಮಣ್ಣು ಒಣಗಿದೆಯೇ ಮತ್ತು ಬಿರುಕು ಎಷ್ಟು ಆಳವಿದೆ ಎಂದು ನೋಡಿ."}},
    "coarse_fragments": {
        "obs": {"en": "Stone-like or gravel-like pieces are visible.", "kn": "ಕಲ್ಲು ಅಥವಾ ಜಲ್ಲಿಯಂತಹ ತುಂಡುಗಳು ಕಾಣಿಸುತ್ತಿವೆ."},
        "may": {"en": "A stony surface can affect tillage and how much water the soil holds. Hard clods can look similar to stones.", "kn": "ಕಲ್ಲಿನ ಮೇಲ್ಮೈ ಉಳುಮೆ ಮತ್ತು ಮಣ್ಣು ಹಿಡಿಯುವ ನೀರಿನ ಮೇಲೆ ಪರಿಣಾಮ ಬೀರಬಹುದು. ಗಟ್ಟಿ ಮಣ್ಣಿನ ಹೆಂಟೆಗಳೂ ಕಲ್ಲಿನಂತೆ ಕಾಣಬಹುದು."},
        "check": {"en": "Dig a small hole and see how deep the soil is before stones or rock.", "kn": "ಸಣ್ಣ ಗುಂಡಿ ತೋಡಿ, ಕಲ್ಲು ಅಥವಾ ಬಂಡೆ ತಲುಪುವ ಮೊದಲು ಮಣ್ಣು ಎಷ್ಟು ಆಳವಿದೆ ಎಂದು ನೋಡಿ."}},
    "pale_patches": {
        "obs": {"en": "Pale or whitish patches are visible.", "kn": "ತಿಳಿ ಅಥವಾ ಬಿಳಿಯ ಚುಕ್ಕೆಗಳು ಕಾಣಿಸುತ್ತಿವೆ."},
        "may": {"en": "Pale patches can be dry sand, lime, salt, ash or just reflected light. A photo cannot tell which.", "kn": "ತಿಳಿ ಚುಕ್ಕೆಗಳು ಒಣ ಮರಳು, ಸುಣ್ಣ, ಉಪ್ಪು, ಬೂದಿ ಅಥವಾ ಬೆಳಕಿನ ಪ್ರತಿಬಿಂಬ ಆಗಿರಬಹುದು. ಫೋಟೋದಿಂದ ಯಾವುದೆಂದು ಹೇಳಲಾಗದು."},
        "check": {"en": "If the patches are salt-like, have the soil tested for salinity (EC) before relying on this.", "kn": "ಚುಕ್ಕೆಗಳು ಉಪ್ಪಿನಂತಿದ್ದರೆ, ಲವಣಾಂಶ (EC) ಪರೀಕ್ಷೆ ಮಾಡಿಸಿ."}},
}
COLOUR_POSSIBLE = {
    "red_soil": {"en": "Red colour is often linked to iron oxides, but colour alone does not show fertility.", "kn": "ಕೆಂಪು ಬಣ್ಣ ಸಾಮಾನ್ಯವಾಗಿ ಕಬ್ಬಿಣದ ಆಕ್ಸೈಡ್‌ಗೆ ಸಂಬಂಧಿಸಿದೆ, ಆದರೆ ಬಣ್ಣದಿಂದ ಫಲವತ್ತತೆ ತಿಳಿಯದು."},
    "reddish_brown_soil": {"en": "Reddish-brown colour is often linked to iron oxides, but colour alone does not show fertility.", "kn": "ಕೆಂಪು-ಕಂದು ಬಣ್ಣ ಸಾಮಾನ್ಯವಾಗಿ ಕಬ್ಬಿಣದ ಆಕ್ಸೈಡ್‌ಗೆ ಸಂಬಂಧಿಸಿದೆ, ಆದರೆ ಬಣ್ಣದಿಂದ ಫಲವತ್ತತೆ ತಿಳಿಯದು."},
    "dark_brown_soil": {"en": "Dark colour can come from organic matter, moisture or clay minerals. It does not prove fertile soil.", "kn": "ಗಾಢ ಬಣ್ಣಕ್ಕೆ ಸಾವಯವ ವಸ್ತು, ತೇವಾಂಶ ಅಥವಾ ಜೇಡಿ ಕಾರಣ ಆಗಿರಬಹುದು. ಇದು ಫಲವತ್ತಾದ ಮಣ್ಣು ಎಂದು ಸಾಬೀತು ಮಾಡುವುದಿಲ್ಲ."},
    "black_or_dark_soil": {"en": "Dark colour can come from organic matter, moisture or clay minerals. It does not prove fertile soil.", "kn": "ಗಾಢ ಬಣ್ಣಕ್ಕೆ ಸಾವಯವ ವಸ್ತು, ತೇವಾಂಶ ಅಥವಾ ಜೇಡಿ ಕಾರಣ ಆಗಿರಬಹುದು. ಇದು ಫಲವತ್ತಾದ ಮಣ್ಣು ಎಂದು ಸಾಬೀತು ಮಾಡುವುದಿಲ್ಲ."},
    "yellowish_soil": {"en": "Yellowish colour can come from hydrated iron compounds, but colour alone does not show soil quality.", "kn": "ಹಳದಿ ಬಣ್ಣಕ್ಕೆ ಕಬ್ಬಿಣದ ಸಂಯುಕ್ತಗಳು ಕಾರಣ ಆಗಿರಬಹುದು, ಆದರೆ ಬಣ್ಣದಿಂದ ಮಣ್ಣಿನ ಗುಣಮಟ್ಟ ತಿಳಿಯದು."},
}
GENERIC_COLOUR = {"en": "Soil colour depends on minerals, organic matter, moisture and lighting. It is only a weak hint.", "kn": "ಮಣ್ಣಿನ ಬಣ್ಣ ಖನಿಜ, ಸಾವಯವ ವಸ್ತು, ತೇವಾಂಶ ಮತ್ತು ಬೆಳಕಿನ ಮೇಲೆ ಅವಲಂಬಿತ. ಇದು ದುರ್ಬಲ ಸೂಚನೆ ಮಾತ್ರ."}
RETAKE = {"en": "This photo is not good enough to analyse. Please retake it: natural daylight, no flash, bare soil filling the frame, camera steady.", "kn": "ಈ ಫೋಟೋ ವಿಶ್ಲೇಷಣೆಗೆ ಸಾಕಾಗುವುದಿಲ್ಲ. ದಯವಿಟ್ಟು ಮತ್ತೆ ತೆಗೆಯಿರಿ: ಹಗಲು ಬೆಳಕು, ಫ್ಲ್ಯಾಶ್ ಇಲ್ಲದೆ, ಖಾಲಿ ಮಣ್ಣು ಚೌಕಟ್ಟು ತುಂಬಿರಲಿ, ಕ್ಯಾಮೆರಾ ಸ್ಥಿರವಾಗಿರಲಿ."}
STEP_TEST = {"en": "To know pH and nutrients, collect a representative sample and get it tested (soil testing lab, KVK or agriculture department).", "kn": "pH ಮತ್ತು ಪೋಷಕಾಂಶ ತಿಳಿಯಲು ಪ್ರಾತಿನಿಧಿಕ ಮಾದರಿ ತೆಗೆದು ಪರೀಕ್ಷೆ ಮಾಡಿಸಿ (ಮಣ್ಣು ಪರೀಕ್ಷಾ ಪ್ರಯೋಗಾಲಯ, KVK ಅಥವಾ ಕೃಷಿ ಇಲಾಖೆ)."}
STEP_REPEAT = {"en": "Take the next photo at the same spot, in similar light and soil dampness, so changes can be compared fairly.", "kn": "ಮುಂದಿನ ಫೋಟೋವನ್ನು ಅದೇ ಸ್ಥಳದಲ್ಲಿ, ಇದೇ ರೀತಿಯ ಬೆಳಕು ಮತ್ತು ತೇವಾಂಶದಲ್ಲಿ ತೆಗೆಯಿರಿ; ಆಗ ಬದಲಾವಣೆಯನ್ನು ನ್ಯಾಯವಾಗಿ ಹೋಲಿಸಬಹುದು."}
PLANT = {"obs": {"en": "Green plant material is visible and may affect the colour reading.", "kn": "ಹಸಿರು ಸಸ್ಯ ಭಾಗ ಕಾಣಿಸುತ್ತಿದೆ; ಇದು ಬಣ್ಣದ ಓದಿಗೆ ಪರಿಣಾಮ ಬೀರಬಹುದು."},
         "check": {"en": "Remove leaves and plants from the frame and photograph again.", "kn": "ಎಲೆ ಮತ್ತು ಸಸ್ಯಗಳನ್ನು ಚೌಕಟ್ಟಿನಿಂದ ತೆಗೆದು ಮತ್ತೆ ಫೋಟೋ ತೆಗೆಯಿರಿ."}}
WET = {"obs": {"en": "The surface looks dark and shiny, which can mean wet soil.", "kn": "ಮೇಲ್ಮೈ ಕಪ್ಪಾಗಿ ಹೊಳೆಯುತ್ತಿದೆ; ಇದು ಒದ್ದೆ ಮಣ್ಣು ಎಂದು ಅರ್ಥವಾಗಬಹುದು."},
       "may": {"en": "Wet soil looks darker than dry soil, so the colour may read darker than it is when dry. This is not a moisture measurement.", "kn": "ಒದ್ದೆ ಮಣ್ಣು ಒಣ ಮಣ್ಣಿಗಿಂತ ಗಾಢವಾಗಿ ಕಾಣುತ್ತದೆ. ಇದು ತೇವಾಂಶದ ಅಳತೆಯಲ್ಲ."}}


def _item(code: str, cat: str, en: str, kn: str, check_en: str = "", check_kn: str = "", level: Optional[str] = None) -> dict:
    return {"code": code, "category": cat, "text": {"en": en, "kn": kn}, "check": {"en": check_en, "kn": check_kn} if check_en else None, "level": level,
            "level_text": LEVEL_TXT.get(level) if level else None}


def build(photo: dict, surface: dict) -> dict:
    """photo: soil_image_service.analyse_photo output; surface: soil_surface.screen output."""
    q = photo["quality"]; dc = photo["detected_color"]
    if not q["suitable_for_analysis"]:
        return {"suitable": False, "retake": True, "summary": RETAKE, "observed": [], "possible": [], "next_steps": [RETAKE], "not_determined": [], "quality_warnings": q["warnings"], "disclosure": DISCLOSURE}
    obs: list[dict] = []; pos: list[dict] = []; steps: list[dict] = []
    vc = photo["visual_category"]
    short = vc["label"].lower().replace(" soil", "")
    obs.append(_item("colour", "observed", f"The soil in this photo looks {short}.", f"ಈ ಫೋಟೋದಲ್ಲಿ ಮಣ್ಣು ಕಾಣುವುದು: {vc.get('label_kn') or vc['label']}."))
    pos.append(_item("colour_meaning", "possible", *(lambda m: (m["en"], m["kn"]))(COLOUR_POSSIBLE.get(vc["key"], GENERIC_COLOUR))))
    for code, f in surface["features"].items():
        lv = f["level"]; d = FEATURE[code]
        if lv in ("few", "some", "many"):
            obs.append(_item(code, "observed", f"{d['obs']['en']} Amount: {LEVEL_TXT[lv]['en']}.", f"{d['obs']['kn']} ಪ್ರಮಾಣ: {LEVEL_TXT[lv]['kn']}.", level=lv))
            pos.append(_item(code + "_meaning", "possible", d["may"]["en"], d["may"]["kn"], d["check"]["en"], d["check"]["kn"]))
            steps.append(d["check"])
    if photo["plant_material"]["possible_plant_material"]:
        obs.append(_item("plant_material", "observed", PLANT["obs"]["en"], PLANT["obs"]["kn"], PLANT["check"]["en"], PLANT["check"]["kn"])); steps.append(PLANT["check"])
    if photo["visible_wetness"]["cue"] == "possible_wet_looking":
        obs.append(_item("wet_look", "observed", WET["obs"]["en"], WET["obs"]["kn"]))
        pos.append(_item("wet_meaning", "possible", WET["may"]["en"], WET["may"]["kn"]))
    seen = [c for c, f in surface["features"].items() if f["level"] in ("few", "some", "many")]
    quiet = {"en": "No cracks, stones or pale patches were picked up by this prototype screening. That does not prove the soil is healthy.", "kn": "ಈ ಪ್ರಾಯೋಗಿಕ ಪರಿಶೀಲನೆಯಲ್ಲಿ ಬಿರುಕು, ಕಲ್ಲು ಅಥವಾ ತಿಳಿ ಚುಕ್ಕೆಗಳು ಕಂಡುಬಂದಿಲ್ಲ. ಇದರರ್ಥ ಮಣ್ಣು ಆರೋಗ್ಯಕರ ಎಂದಲ್ಲ."}
    if not seen:
        obs.append(_item("nothing_flagged", "observed", quiet["en"], quiet["kn"]))
    steps += [STEP_TEST, STEP_REPEAT]
    summary = {"en": f"Your soil looks {short} in this photo. " + (f"Visible: {', '.join(LEVEL_TXT[surface['features'][c]['level']]['en'] + ' ' + c.replace('_', ' ') for c in seen)}. " if seen else "Nothing unusual was picked up on the surface. ") + "pH and nutrients cannot be known from a photo.",
               "kn": f"ಈ ಫೋಟೋದಲ್ಲಿ ನಿಮ್ಮ ಮಣ್ಣು {vc.get('label_kn') or vc['label']} ಆಗಿ ಕಾಣುತ್ತದೆ. " + ("ಮೇಲ್ಮೈಯಲ್ಲಿ ಕೆಲವು ಅಂಶಗಳು ಕಾಣಿಸಿವೆ. " if seen else "ಮೇಲ್ಮೈಯಲ್ಲಿ ಅಸಾಮಾನ್ಯವಾದುದು ಕಂಡುಬಂದಿಲ್ಲ. ") + "pH ಮತ್ತು ಪೋಷಕಾಂಶಗಳನ್ನು ಫೋಟೋದಿಂದ ತಿಳಿಯಲಾಗದು."}
    return {"suitable": True, "retake": False, "summary": summary, "observed": obs, "possible": pos, "next_steps": steps, "not_determined": NOT_DETERMINED,
            "not_screened": surface["not_screened"], "quality_warnings": q["warnings"], "disclosure": DISCLOSURE}


QUESTIONS = {
    "water_stays": {"en": "Does water stay on the land for a long time after rain?", "kn": "ಮಳೆಯ ನಂತರ ಜಮೀನಿನಲ್ಲಿ ನೀರು ಬಹಳ ಹೊತ್ತು ನಿಲ್ಲುತ್ತದೆಯೇ?",
                    "yes": ("Water may collect in parts of the field.", "ಜಮೀನಿನ ಕೆಲವು ಭಾಗಗಳಲ್ಲಿ ನೀರು ಸಂಗ್ರಹವಾಗಬಹುದು."), "check": ("Look at where water stands and for how many hours or days; ask an expert about drainage if it is long.", "ನೀರು ಎಲ್ಲಿ ಎಷ್ಟು ಗಂಟೆ/ದಿನ ನಿಲ್ಲುತ್ತದೆ ಎಂದು ಗಮನಿಸಿ; ಹೆಚ್ಚು ಕಾಲ ನಿಂತರೆ ಒಳಚರಂಡಿ ಬಗ್ಗೆ ತಜ್ಞರನ್ನು ಕೇಳಿ.")},
    "hard_when_dry": {"en": "Does the soil become very hard when dry?", "kn": "ಒಣಗಿದಾಗ ಮಣ್ಣು ತುಂಬಾ ಗಟ್ಟಿಯಾಗುತ್ತದೆಯೇ?",
                      "yes": ("The soil may harden or crack as it dries.", "ಮಣ್ಣು ಒಣಗಿದಂತೆ ಗಟ್ಟಿಯಾಗಬಹುದು ಅಥವಾ ಬಿರುಕು ಬಿಡಬಹುದು."), "check": ("Try pushing a stick or screwdriver in: note how deep it goes when dry and after rain.", "ಒಂದು ಕಡ್ಡಿ ಅಥವಾ ಸ್ಕ್ರೂಡ್ರೈವರ್ ಚುಚ್ಚಿ ನೋಡಿ: ಒಣಗಿದಾಗ ಮತ್ತು ಮಳೆಯ ನಂತರ ಎಷ್ಟು ಆಳ ಹೋಗುತ್ತದೆ ಎಂದು ಗಮನಿಸಿ.")},
    "salt_patches": {"en": "Do you see white, salt-like patches on the soil?", "kn": "ಮಣ್ಣಿನ ಮೇಲೆ ಉಪ್ಪಿನಂತಹ ಬಿಳಿ ಚುಕ್ಕೆಗಳು ಕಾಣುತ್ತವೆಯೇ?",
                     "yes": ("White patches may be salts, but they could also be lime or something else.", "ಬಿಳಿ ಚುಕ್ಕೆಗಳು ಲವಣ ಆಗಿರಬಹುದು, ಆದರೆ ಸುಣ್ಣ ಅಥವಾ ಬೇರೆ ಏನಾದರೂ ಆಗಿರಬಹುದು."), "check": ("Get the soil tested for salinity (EC) before deciding anything.", "ಏನೇ ನಿರ್ಧರಿಸುವ ಮೊದಲು ಲವಣಾಂಶ (EC) ಪರೀಕ್ಷೆ ಮಾಡಿಸಿ.")},
    "many_stones": {"en": "Does the soil contain many stones?", "kn": "ಮಣ್ಣಿನಲ್ಲಿ ಬಹಳಷ್ಟು ಕಲ್ಲುಗಳಿವೆಯೇ?",
                    "yes": ("A stony soil may be shallow or drain quickly.", "ಕಲ್ಲಿನ ಮಣ್ಣು ಆಳ ಕಡಿಮೆ ಇರಬಹುದು ಅಥವಾ ನೀರು ಬೇಗ ಇಳಿಯಬಹುದು."), "check": ("Dig a small hole to see how deep the soil is.", "ಮಣ್ಣು ಎಷ್ಟು ಆಳವಿದೆ ಎಂದು ನೋಡಲು ಸಣ್ಣ ಗುಂಡಿ ತೋಡಿ.")},
}
FEEL = {"sandy": ("Soil that feels sandy usually drains fast and holds little water.", "ಮರಳಿನಂತೆ ಅನಿಸುವ ಮಣ್ಣು ಸಾಮಾನ್ಯವಾಗಿ ನೀರನ್ನು ಬೇಗ ಬಿಡುತ್ತದೆ ಮತ್ತು ಕಡಿಮೆ ಹಿಡಿಯುತ್ತದೆ."),
        "sticky": ("Soil that feels sticky is often clay-rich: it can hold water and become hard when dry.", "ಅಂಟಿಕೊಳ್ಳುವ ಮಣ್ಣು ಸಾಮಾನ್ಯವಾಗಿ ಜೇಡಿ ಹೆಚ್ಚಿರುತ್ತದೆ: ನೀರು ಹಿಡಿಯುತ್ತದೆ, ಒಣಗಿದಾಗ ಗಟ್ಟಿಯಾಗುತ್ತದೆ.")}
ANSWERS = {"yes", "no", "unsure"}


class BadAnswers(ValueError):
    pass


def field_report(a: dict) -> dict:
    """a: {water_stays, hard_when_dry, salt_patches, many_stones: yes|no|unsure, texture_feel: sandy|sticky|neither|unsure}. Raises BadAnswers."""
    clean: dict = {}
    for k in QUESTIONS:
        v = a.get(k, "unsure")
        if v not in ANSWERS:
            raise BadAnswers(f"{k} must be yes, no or unsure")
        clean[k] = v
    f = a.get("texture_feel", "unsure")
    if f not in ("sandy", "sticky", "neither", "unsure"):
        raise BadAnswers("texture_feel must be sandy, sticky, neither or unsure")
    clean["texture_feel"] = f
    if all(v == "unsure" for v in clean.values()):
        raise BadAnswers("Answer at least one question")
    pos = []; steps = []; unknown = [k for k in QUESTIONS if clean[k] == "unsure"]
    for k, d in QUESTIONS.items():
        if clean[k] == "yes":
            pos.append(_item(k, "possible", "You said yes. " + d["yes"][0], "ನೀವು ಹೌದು ಎಂದಿರಿ. " + d["yes"][1], d["check"][0], d["check"][1])); steps.append({"en": d["check"][0], "kn": d["check"][1]})
    if f in FEEL:
        pos.append(_item("feel", "possible", "You said it feels " + f + ". " + FEEL[f][0], "ನೀವು ಹೇಳಿದ್ದು: " + ("ಮರಳಿನಂತೆ" if f == "sandy" else "ಅಂಟಿಕೊಳ್ಳುವಂತೆ") + ". " + FEEL[f][1]))
    steps.append(STEP_TEST)
    reported = [_item(k, "farmer_reported", "You reported: " + clean[k] + " - " + QUESTIONS[k]["en"], "ನೀವು ತಿಳಿಸಿದ್ದು: " + {"yes": "ಹೌದು", "no": "ಇಲ್ಲ"}[clean[k]] + " - " + QUESTIONS[k]["kn"]) for k in QUESTIONS if clean[k] in ("yes", "no")]
    note = {"en": "These are your own answers, not measurements. They guide what to check; they do not prove a soil problem.", "kn": "ಇವು ನಿಮ್ಮ ಸ್ವಂತ ಉತ್ತರಗಳು, ಅಳತೆಗಳಲ್ಲ. ಏನು ಪರಿಶೀಲಿಸಬೇಕು ಎಂದು ಇವು ಸೂಚಿಸುತ್ತವೆ; ಮಣ್ಣಿನ ಸಮಸ್ಯೆ ಇದೆ ಎಂದು ಸಾಬೀತುಮಾಡುವುದಿಲ್ಲ."}
    return {"answers": clean, "farmer_reported": reported, "possible": pos, "next_steps": steps, "unanswered": unknown, "not_determined": NOT_DETERMINED, "note": note}
