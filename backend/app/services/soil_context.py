"""Existing soil knowledge about a farm, each value with its REAL source: farm profile (farmer entered), recorded soil tests
(laboratory / sensor / field observation), the ISRIC SoilGrids model, and recent OBSERVED weather. Nothing is invented."""
from __future__ import annotations

from typing import Optional

from ..db import q_all, q_one
from . import agents, crop_reco as cr

MAP = {"soil_ph": "ph", "organic_carbon_pct": "organic_carbon", "nitrogen_kg_ha": "nitrogen", "phosphorus_kg_ha": "phosphorus", "potassium_kg_ha": "potassium", "soil_moisture_pct": "moisture"}
TEST_SRC = {"laboratory": "lab_tested", "sensor": "sensor_measured", "field_observation": "user_entered"}


def prefill(farm: dict) -> list[dict]:
    """Everything the platform already knows about this farm's soil, each with its real source. Nothing is invented."""
    out: dict[str, dict] = {}
    # 1. modelled / farmer-entered farm profile (lowest priority)
    s = agents.soil_agent(farm, fetch=False)
    for f, v in s["values"].items():
        k = MAP.get(f) or {"sand_pct": "sand", "silt_pct": "silt", "clay_pct": "clay"}.get(f)
        if k:
            out[k] = {"property": k, "value": v, "source": "model_estimated" if s["origin"][f] == "soilgrids_modelled" else "user_entered",
                      "origin": "ISRIC SoilGrids model (not measured in this field)" if s["origin"][f] == "soilgrids_modelled" else "Entered on the farm profile", "date": None}
    if farm.get("soil_moisture_pct") is not None:
        out["moisture"] = {"property": "moisture", "value": farm["soil_moisture_pct"], "source": "user_entered", "origin": "Entered on the farm profile", "date": None}
    # 2. recorded soil tests (newest wins; they carry their own source type)
    for t in q_all("SELECT * FROM soil_tests WHERE farm_id=%s ORDER BY tested_on DESC, created_at DESC LIMIT 20", (farm["id"],)):
        for col, k in (("ph", "ph"), ("organic_carbon_pct", "organic_carbon"), ("nitrogen_kg_ha", "nitrogen"), ("phosphorus_kg_ha", "phosphorus"), ("potassium_kg_ha", "potassium"),
                       ("moisture_pct", "moisture"), ("sand_pct", "sand"), ("silt_pct", "silt"), ("clay_pct", "clay"), ("ec_ds_m", "ec"), ("texture_class", "texture"), ("drainage_class", "drainage")):
            if t.get(col) is not None and (k not in out or out[k]["date"] is None or out[k]["source"] == "model_estimated" or (out[k]["date"] or "") < t["tested_on"].isoformat()) and not (k in out and out[k].get("from_test")):
                out[k] = {"property": k, ("text" if k in cr.TEXT_PROPS else "value"): t[col], "source": TEST_SRC[t["source_type"]], "origin": f"Soil test recorded on {t['tested_on']}" + (f" ({t['lab_name']})" if t.get("lab_name") else ""),
                          "date": t["tested_on"].isoformat(), "from_test": True}
    for v in out.values():
        v.pop("from_test", None)
    items = list(out.values())
    if "texture" not in out and all(k in out for k in ("sand", "silt", "clay")):
        tx = cr.texture_from_fractions(out["sand"]["value"], out["silt"]["value"], out["clay"]["value"])
        if tx:
            items.append({"property": "texture", "text": tx, "source": out["sand"]["source"], "origin": "Derived from sand / silt / clay", "date": out["sand"]["date"]})
    return items


def weather(farm_id: str) -> Optional[dict]:
    """Recent OBSERVED weather only (synthetic demo weather is never used). This is the last ~30 days, not a seasonal average."""
    r = q_one("""SELECT count(*) AS n, avg((tmax_c + tmin_c) / 2) AS mean_t, sum(rain_mm) AS rain, array_agg(DISTINCT source) AS sources
                 FROM weather_daily WHERE farm_id=%s AND source <> 'synthetic' AND obs_date >= current_date - 30""", (farm_id,))
    if not r or not r["n"] or r["n"] < 10:
        return None
    return {"mean_temp_c": round(float(r["mean_t"]), 1), "rain_last_30d_mm": round(float(r["rain"] or 0), 1), "days": int(r["n"]), "source": ", ".join(r["sources"]),
            "note": "Observed over the last 30 days. It is not a seasonal average and is shown only as context."}


