"""Harvest & Yield Intelligence: unit conversion, season handling, summaries and insights from the farmer's OWN recorded harvests.
Pure functions (no database) so the arithmetic can be tested. Nothing here predicts anything; all values are recorded or derived from
recorded values. Insights are only produced when enough comparable records exist."""
from __future__ import annotations

from collections import defaultdict
from typing import Iterable, Optional

UNIT_KG = {"kg": 1.0, "quintal": 100.0, "tonne": 1000.0}
ACRE_PER_HA = 2.47105381
SEASONS = ("kharif", "rabi", "zaid")
SIMILAR_PCT = 5.0                 # differences within +-5 % are described as "similar"


class BadQuantity(ValueError):
    pass


def to_kg(quantity: float, unit: str) -> float:
    if unit not in UNIT_KG:
        raise BadQuantity("Unit must be kg, quintal or tonne.")
    if not (quantity > 0) or quantity != quantity:
        raise BadQuantity("Quantity must be above 0.")
    return round(quantity * UNIT_KG[unit], 6)


def season_type(season: Optional[str]) -> str:
    s = (season or "").strip().lower()
    for k in SEASONS:
        if s.startswith(k):
            return k
    return "other"


def kg_per_ha(kg: float, ha: float) -> float:
    return kg / ha


def per_acre(kg_ha: float) -> float:
    return kg_ha / ACRE_PER_HA


def _w(rows: list[dict]) -> Optional[float]:
    """Area-weighted productivity: total kg / total ha (not the mean of per-record ratios, which over-weights small plots)."""
    ha = sum(r["area_ha"] for r in rows)
    return sum(r["production_kg"] for r in rows) / ha if ha > 0 else None


def _group(rows: Iterable[dict], key) -> list[dict]:
    g: dict = defaultdict(list)
    for r in rows:
        g[key(r)].append(r)
    return [{"key": k, "records": len(v), "total_kg": round(sum(x["production_kg"] for x in v), 1), "area_ha": round(sum(x["area_ha"] for x in v), 4), "yield_kg_ha": round(_w(v), 1) if _w(v) is not None else None} for k, v in g.items()]


def summary(rows: list[dict]) -> dict:
    """rows: dicts with production_kg, area_ha, crop_type, season, harvest_date (date), farm_id, farm_name."""
    if not rows:
        return {"records": 0, "total_kg": 0, "avg_yield_kg_ha": None, "by_season": [], "by_crop": [], "by_farm": [], "timeline": [], "insights": [{"code": "start"}]}
    y = _w(rows)
    order = sorted(rows, key=lambda r: r["harvest_date"])
    by_season = [g for g in _group(rows, lambda r: season_type(r["season"]))]
    by_season.sort(key=lambda g: (SEASONS.index(g["key"]) if g["key"] in SEASONS else 9))
    return {"records": len(rows), "total_kg": round(sum(r["production_kg"] for r in rows), 1), "avg_yield_kg_ha": round(y, 1) if y is not None else None,
            "by_season": by_season, "by_crop": sorted(_group(rows, lambda r: r["crop_type"]), key=lambda g: g["key"]),
            "by_farm": sorted([{**g, "name": next(r["farm_name"] for r in rows if r["farm_id"] == g["key"])} for g in _group(rows, lambda r: r["farm_id"])], key=lambda g: g["name"]),
            "timeline": [{"date": r["harvest_date"].isoformat(), "yield_kg_ha": round(r["production_kg"] / r["area_ha"], 1), "production_kg": r["production_kg"], "crop": r["crop_type"], "farm": r["farm_name"]} for r in order],
            "insights": insights(rows)}


def insights(rows: list[dict]) -> list[dict]:
    """Rule-based comparisons of the farmer's own records. Same crop only; never invents a trend."""
    out: list[dict] = []
    if not rows:
        return [{"code": "start"}]
    by_crop: dict = defaultdict(list)
    for r in sorted(rows, key=lambda r: r["harvest_date"]):
        by_crop[r["crop_type"]].append(r)
    compared = False
    for crop, rs in by_crop.items():
        if len(rs) < 2:
            continue
        a, b = rs[-2], rs[-1]
        ya, yb = a["production_kg"] / a["area_ha"], b["production_kg"] / b["area_ha"]
        if ya <= 0:
            continue
        pct = (yb - ya) / ya * 100.0
        code = "similar" if abs(pct) <= SIMILAR_PCT else "higher" if pct > 0 else "lower"
        out.append({"code": code, "crop": crop, "pct": round(abs(pct), 1), "latest_kg_ha": round(yb), "previous_kg_ha": round(ya), "latest": b["harvest_date"].isoformat(), "previous": a["harvest_date"].isoformat(),
                    "different_season": season_type(a["season"]) != season_type(b["season"]), "different_farm": a["farm_id"] != b["farm_id"]})
        compared = True
        if len(rs) >= 3:
            ys = [r["production_kg"] / r["area_ha"] for r in rs[-3:]]
            if all((ys[i + 1] - ys[i]) / ys[i] * 100 > SIMILAR_PCT for i in range(2) if ys[i] > 0):
                out.append({"code": "rising3", "crop": crop})
            elif all((ys[i] - ys[i + 1]) / ys[i] * 100 > SIMILAR_PCT for i in range(2) if ys[i] > 0):
                out.append({"code": "falling3", "crop": crop})
    if not compared:
        out.append({"code": "need_more", "records": len(rows)})
    out.append({"code": "limits"})
    return out
