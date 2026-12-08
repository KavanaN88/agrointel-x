"""Endpoints behind the Weather, Soil, Yield, Reports and 3D field pages. All data is stored in PostgreSQL;
forecast and elevation come from Open-Meteo (cached, no keys); nothing here fabricates values."""
from __future__ import annotations

import csv
import io
import statistics
from datetime import date
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from ..audit import audit
from ..db import q_all, q_one, q_exec
from ..deps import current_user, own_farm, rate_limit
from ..services import agents, forecast, weather, weather_alerts, yield_intel, yield_model

router = APIRouter(prefix="/api", tags=["platform"])


# ------------------------------------------------------------------ weather forecast and elevation
def _centre(farm: dict) -> tuple[float, float]:
    c = q_one("SELECT ST_Y(ST_Centroid(boundary)) AS lat, ST_X(ST_Centroid(boundary)) AS lng FROM farms WHERE id=%s", (farm["id"],))
    return c["lat"], c["lng"]


@router.get("/farms/{farm_id}/weather/forecast")
def weather_forecast(farm: dict = Depends(own_farm), _: dict = Depends(rate_limit("forecast", 30))):
    lat, lng = _centre(farm)
    fc = forecast.forecast(lat, lng)
    alerts: list = []
    if fc.get("status") == "ok":
        weather_alerts.sync(farm, fc)             # creates / de-duplicates / resolves advisories for this farm
        alerts = q_all("""SELECT id, severity, title, message, details, created_at, acknowledged_at FROM alerts
                          WHERE farm_id=%s AND alert_type='weather' AND resolved_at IS NULL ORDER BY severity DESC, created_at DESC""", (str(farm["id"]),))
    # Honest scope of what this feed can do: an hourly model forecast only. No IMD warnings, no radar nowcast.
    return {**fc, "farm": {"id": str(farm["id"]), "name": farm["name"], "crop_type": farm["crop_type"]}, "alerts": alerts,
            "coverage": {"official_warnings": False, "nowcast": False, "forecast_step": "hourly"}}


@router.get("/farms/{farm_id}/elevation")
def farm_elevation(farm: dict = Depends(own_farm), _: dict = Depends(rate_limit("elevation", 20))):
    b = q_one("""SELECT ST_YMin(boundary::geometry) AS s, ST_XMin(boundary::geometry) AS w, ST_YMax(boundary::geometry) AS n,
                        ST_XMax(boundary::geometry) AS e FROM farms WHERE id=%s""", (farm["id"],))
    padlat, padlng = max((b["n"] - b["s"]) * 0.25, 0.0004), max((b["e"] - b["w"]) * 0.25, 0.0004)
    return forecast.elevation_grid(b["s"] - padlat, b["w"] - padlng, b["n"] + padlat, b["e"] + padlng)


# ------------------------------------------------------------------ soil
SOIL_TEST_FIELDS = ("ph", "organic_carbon_pct", "nitrogen_kg_ha", "phosphorus_kg_ha", "potassium_kg_ha", "sand_pct", "silt_pct", "clay_pct", "moisture_pct", "soil_temp_c")


class SoilTestIn(BaseModel):
    tested_on: date
    source_type: Literal["laboratory", "sensor", "field_observation"]
    lab_name: Optional[str] = Field(None, max_length=120)
    ph: Optional[float] = Field(None, ge=3, le=10)
    organic_carbon_pct: Optional[float] = Field(None, ge=0, le=100)
    nitrogen_kg_ha: Optional[float] = Field(None, ge=0, le=5000)
    phosphorus_kg_ha: Optional[float] = Field(None, ge=0, le=5000)
    potassium_kg_ha: Optional[float] = Field(None, ge=0, le=5000)
    sand_pct: Optional[float] = Field(None, ge=0, le=100)
    silt_pct: Optional[float] = Field(None, ge=0, le=100)
    clay_pct: Optional[float] = Field(None, ge=0, le=100)
    moisture_pct: Optional[float] = Field(None, ge=0, le=100)
    soil_temp_c: Optional[float] = Field(None, ge=-20, le=70)
    notes: Optional[str] = Field(None, max_length=500)


@router.get("/farms/{farm_id}/soil-tests")
def list_soil_tests(farm: dict = Depends(own_farm)):
    return q_all("SELECT * FROM soil_tests WHERE farm_id=%s ORDER BY tested_on DESC, created_at DESC LIMIT 200", (farm["id"],))


@router.post("/farms/{farm_id}/soil-tests", status_code=201)
def add_soil_test(body: SoilTestIn, request: Request, farm: dict = Depends(own_farm), user: dict = Depends(current_user)):
    vals = body.model_dump()
    if body.tested_on > date.today():
        raise HTTPException(422, "tested_on cannot be in the future")
    if not any(vals[f] is not None for f in SOIL_TEST_FIELDS):
        raise HTTPException(422, "Enter at least one measurement")
    if sum(vals[f] or 0 for f in ("sand_pct", "silt_pct", "clay_pct")) > 100.5:
        raise HTTPException(422, "sand + silt + clay cannot exceed 100%")
    cols = ["farm_id", "user_id", *vals.keys()]
    row = q_one(f"INSERT INTO soil_tests ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))}) RETURNING *",
                (farm["id"], user["id"], *vals.values()))
    audit("soil_test_added", str(user["id"]), request, farm_id=str(farm["id"]))
    return row


@router.delete("/soil-tests/{test_id}", status_code=204)
def delete_soil_test(test_id: UUID, user: dict = Depends(current_user)):
    if not q_exec("DELETE FROM soil_tests WHERE id=%s AND user_id=%s", (str(test_id), user["id"])):
        raise HTTPException(404, "Not found")


@router.get("/farms/{farm_id}/soil")
def soil_overview(farm: dict = Depends(own_farm)):
    """Everything known about the soil, separated by where it came from."""
    fid = str(farm["id"])
    tests = q_all("SELECT * FROM soil_tests WHERE farm_id=%s ORDER BY tested_on DESC, created_at DESC LIMIT 50", (fid,))
    entered = {f: farm.get(f) for f in agents.SOIL_FIELDS + ("soil_moisture_pct",) if farm.get(f) is not None}
    modelled = agents.soil_agent(farm, fetch=False)
    ndmi = q_all("""SELECT acquired_at, ndmi_mean, source FROM satellite_observations
                    WHERE farm_id=%s AND usable AND ndmi_mean IS NOT NULL ORDER BY acquired_at DESC LIMIT 24""", (fid,))
    wx = weather.summary(fid, farm["crop_type"])
    return {
        "farm_entered": entered,
        "tests": tests,
        "modelled": {"status": modelled.get("soilgrids_status"), "values": {k: v for k, v in modelled["values"].items() if modelled["origin"].get(k) == "soilgrids_modelled"},
                     "note": "Modelled values come from the ISRIC SoilGrids global 250 m model (0-5 cm). They are not measurements of this field."},
        "satellite": {"ndmi": list(reversed(ndmi)), "note": "NDMI is a canopy water-content index from Sentinel-2. It is NOT soil moisture, soil pH or soil nutrients."},
        "weather_based": {"rain14_mm": wx["rain14"], "rain30_mm": wx["rain30"], "longest_dry_days": wx["longest_dry"], "days": wx["days"], "has_data": wx["has_data"],
                          "note": "Calculated from observed rainfall and temperature, not measured soil moisture."},
        "sensor_measurements": {"status": "none_connected", "note": "No soil-moisture sensor is connected. You can record sensor readings as a soil test."},
    }


# ------------------------------------------------------------------ yield
class YieldIn(BaseModel):
    """Two accepted shapes. New: `quantity` + `unit` (kg | quintal | tonne), area taken from the farm when omitted. Old: `production_kg` (+ `area_ha`)."""
    farm_id: UUID
    crop_type: str = Field(min_length=2, max_length=40)
    season: str = Field(min_length=2, max_length=40)
    harvest_date: date
    area_ha: Optional[float] = Field(None, gt=0, le=5000)
    production_kg: Optional[float] = Field(None, ge=0, le=1e9)
    quantity: Optional[float] = Field(None, gt=0, le=1e9)
    unit: Optional[str] = None
    notes: Optional[str] = Field(None, max_length=300)


YIELD_SQL = """SELECT y.id, y.farm_id, f.name AS farm_name, y.crop_type, y.season, y.harvest_date, y.area_ha, y.production_kg,
                      round((y.production_kg / 1000.0 / y.area_ha)::numeric, 3)::float AS yield_t_ha,
                      round((y.production_kg / y.area_ha)::numeric, 1)::float AS yield_kg_ha,
                      round((y.production_kg / y.area_ha / 2.47105381)::numeric, 1)::float AS yield_kg_acre,
                      y.entered_quantity, y.entered_unit, y.notes
               FROM yield_records y JOIN farms f ON f.id=y.farm_id WHERE y.user_id=%s"""


def _yield_rows(user_id, farm_id=None, crop=None, year_from=None, year_to=None, season=None) -> list[dict]:
    sql, p = YIELD_SQL, [user_id]
    if farm_id:
        sql += " AND y.farm_id=%s"; p.append(str(farm_id))
    if crop:
        sql += " AND y.crop_type=%s"; p.append(crop)
    if year_from:
        sql += " AND extract(year from y.harvest_date) >= %s"; p.append(year_from)
    if year_to:
        sql += " AND extract(year from y.harvest_date) <= %s"; p.append(year_to)
    if season:
        if season == "other":
            sql += " AND y.season !~* '^(kharif|rabi|zaid)'"
        elif season in yield_intel.SEASONS:
            sql += " AND y.season ~* %s"; p.append("^" + season)
        else:
            raise HTTPException(422, "season must be kharif, rabi, zaid or other")
    return q_all(sql + " ORDER BY y.harvest_date DESC, y.created_at DESC LIMIT 500", p)


@router.get("/yield-records")
def list_yield(user: dict = Depends(current_user), farm_id: Optional[UUID] = None, crop: Optional[str] = None, season: Optional[str] = None,
               year_from: Optional[int] = Query(None, ge=1990, le=2100), year_to: Optional[int] = Query(None, ge=1990, le=2100)):
    return _yield_rows(user["id"], farm_id, crop, year_from, year_to, season)


@router.get("/analytics/yield-summary")
def yield_summary(user: dict = Depends(current_user), farm_id: Optional[UUID] = None, crop: Optional[str] = None, season: Optional[str] = None,
                  year_from: Optional[int] = Query(None, ge=1990, le=2100), year_to: Optional[int] = Query(None, ge=1990, le=2100)):
    """Totals, area-weighted productivity, season / crop / farm comparisons, timeline and rule-based insights, all from the farmer's recorded harvests."""
    return {**yield_intel.summary(_yield_rows(user["id"], farm_id, crop, year_from, year_to, season)), "model": yield_model.status(), "acre_per_ha": yield_intel.ACRE_PER_HA}


def _resolve_yield(body: YieldIn, user: dict, existing: Optional[dict] = None) -> tuple[float, float, Optional[float], Optional[str]]:
    """Returns (area_ha, production_kg, entered_quantity, entered_unit) after validation."""
    farm = q_one("SELECT area_ha FROM farms WHERE id=%s AND user_id=%s", (str(body.farm_id), user["id"]))
    if not farm:
        raise HTTPException(404, "Farm not found")
    if body.harvest_date > date.today():
        raise HTTPException(422, "harvest_date cannot be in the future (record actual harvests only)")
    if (body.quantity is None) == (body.production_kg is None):
        raise HTTPException(422, "Send either quantity and unit, or production_kg.")
    if body.quantity is not None:
        try:
            kg = yield_intel.to_kg(body.quantity, body.unit or "")
        except yield_intel.BadQuantity as e:
            raise HTTPException(422, str(e))
        eq, eu = body.quantity, body.unit
    else:
        kg, eq, eu = body.production_kg, None, None
    area = body.area_ha if body.area_ha is not None else (existing["area_ha"] if existing else farm["area_ha"])
    y = kg / 1000 / area
    if y > 100:
        raise HTTPException(422, f"{y:.1f} t/ha is not plausible; check the quantity, unit and area")
    return area, kg, eq, eu


def _dup(user_id, body: YieldIn, kg: float, exclude: Optional[str] = None) -> bool:
    sql = "SELECT 1 AS x FROM yield_records WHERE user_id=%s AND farm_id=%s AND crop_type=%s AND season=%s AND harvest_date=%s AND abs(production_kg-%s) < 0.001"
    p: list = [user_id, str(body.farm_id), body.crop_type, body.season.strip(), body.harvest_date, kg]
    if exclude:
        sql += " AND id<>%s"; p.append(exclude)
    return bool(q_one(sql, p))


@router.post("/yield-records", status_code=201)
def add_yield(body: YieldIn, request: Request, user: dict = Depends(current_user)):
    area, kg, eq, eu = _resolve_yield(body, user)
    if _dup(user["id"], body, kg):
        raise HTTPException(409, "This harvest is already recorded (same farm, crop, season, date and quantity).")
    row = q_one("""INSERT INTO yield_records (farm_id, user_id, crop_type, season, harvest_date, area_ha, production_kg, entered_quantity, entered_unit, notes)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                (str(body.farm_id), user["id"], body.crop_type, body.season.strip(), body.harvest_date, area, kg, eq, eu, body.notes))
    audit("yield_added", str(user["id"]), request, farm_id=str(body.farm_id))
    return {**row, "production_kg": kg, "area_ha": area, "yield_kg_ha": round(kg / area, 1)}


@router.put("/yield-records/{rec_id}")
def update_yield(rec_id: UUID, body: YieldIn, request: Request, user: dict = Depends(current_user)):
    cur = q_one("SELECT id, farm_id, area_ha FROM yield_records WHERE id=%s AND user_id=%s", (str(rec_id), user["id"]))
    if not cur:
        raise HTTPException(404, "Not found")
    if str(cur["farm_id"]) != str(body.farm_id):
        raise HTTPException(422, "The farm of a recorded harvest cannot be changed. Delete it and record it again.")
    area, kg, eq, eu = _resolve_yield(body, user, existing=cur)
    if _dup(user["id"], body, kg, exclude=str(rec_id)):
        raise HTTPException(409, "Another record with the same farm, crop, season, date and quantity already exists.")
    q_exec("UPDATE yield_records SET crop_type=%s, season=%s, harvest_date=%s, area_ha=%s, production_kg=%s, entered_quantity=%s, entered_unit=%s, notes=%s WHERE id=%s AND user_id=%s",
           (body.crop_type, body.season.strip(), body.harvest_date, area, kg, eq, eu, body.notes, str(rec_id), user["id"]))
    audit("yield_updated", str(user["id"]), request, record_id=str(rec_id))
    return {"id": str(rec_id), "production_kg": kg, "area_ha": area, "yield_kg_ha": round(kg / area, 1)}


@router.delete("/yield-records/{rec_id}", status_code=204)
def delete_yield(rec_id: UUID, user: dict = Depends(current_user)):
    if not q_exec("DELETE FROM yield_records WHERE id=%s AND user_id=%s", (str(rec_id), user["id"])):
        raise HTTPException(404, "Not found")


def baseline(values: list[float]) -> dict:
    """Planning baseline from the farmer's own recorded yields. Not a forecast, and never a model output."""
    n = len(values)
    if n == 0:
        return {"status": "no_history", "n": 0}
    out = {"n": n, "mean_t_ha": round(statistics.fmean(values), 3), "min_t_ha": round(min(values), 3), "max_t_ha": round(max(values), 3)}
    if n < 2:
        return {**out, "status": "insufficient_history", "detail": "At least 2 recorded harvests are needed for a range."}
    return {**out, "status": "ok", "sd_t_ha": round(statistics.stdev(values), 3),
            "label": "Average of your own recorded harvests with the observed range. This is a planning baseline, not a forecast."}


@router.get("/analytics/yield-baseline")
def yield_baseline(user: dict = Depends(current_user), farm_id: Optional[UUID] = None):
    rows = _yield_rows(user["id"], farm_id)
    by: dict = {}
    for r in rows:
        by.setdefault(r["crop_type"], []).append(r["yield_t_ha"])
    return {"by_crop": {c: baseline(v) for c, v in by.items()},
            "model": yield_model.status()}


# ------------------------------------------------------------------ CSV reports
def _safe(v):
    """Stops spreadsheet formula injection from user-entered text."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


REPORTS = {
    "farms": ("""SELECT f.name, f.crop_type, f.area_ha, f.planting_date, f.irrigation_type, f.monitoring_status,
                        ST_Y(ST_Centroid(f.boundary)) AS centre_lat, ST_X(ST_Centroid(f.boundary)) AS centre_lng
                 FROM farms f WHERE f.user_id=%s ORDER BY f.name""", 1),
    "observations": ("""SELECT f.name AS farm, o.acquired_at, o.source, o.usable, o.cloud_cover_farm, o.quality_score, o.ndvi_mean, o.ndre_mean, o.ndmi_mean,
                               o.pct_healthy, o.pct_moderate, o.pct_stress, o.area_stress_ha, r.health_status, r.anomaly_state, r.stress_probability, r.evidence_confidence
                        FROM satellite_observations o JOIN farms f ON f.id=o.farm_id LEFT JOIN crop_health_results r ON r.observation_id=o.id
                        WHERE f.user_id=%s ORDER BY f.name, o.acquired_at DESC""", 1),
    "anomalies": ("""SELECT f.name AS farm, e.created_at, e.from_state, e.to_state, e.severity, e.stress_probability, e.evidence_confidence, e.alert_kind
                     FROM anomaly_events e JOIN farms f ON f.id=e.farm_id WHERE f.user_id=%s ORDER BY e.created_at DESC""", 1),
    "yield": (YIELD_SQL.replace("y.id, y.farm_id, ", "") + " ORDER BY y.harvest_date DESC", 1),
    "soil-tests": ("""SELECT f.name AS farm, s.tested_on, s.source_type, s.lab_name, s.ph, s.organic_carbon_pct, s.nitrogen_kg_ha, s.phosphorus_kg_ha, s.potassium_kg_ha,
                             s.sand_pct, s.silt_pct, s.clay_pct, s.moisture_pct, s.soil_temp_c, s.notes
                      FROM soil_tests s JOIN farms f ON f.id=s.farm_id WHERE f.user_id=%s ORDER BY s.tested_on DESC""", 1),
}


@router.get("/reports/{kind}.csv")
def report_csv(kind: str, request: Request, user: dict = Depends(current_user)):
    if kind not in REPORTS:
        raise HTTPException(404, f"report must be one of {sorted(REPORTS)}")
    rows = q_all(REPORTS[kind][0], (user["id"],))
    buf = io.StringIO()
    if rows:
        w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
        w.writeheader()
        for r in rows:
            w.writerow({k: _safe(v) for k, v in r.items()})
    audit("report_export", str(user["id"]), request, kind=kind, rows=len(rows))
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="agriagent-{kind}-{date.today()}.csv"'})


@router.get("/assistant/status")
def assistant_status(user: dict = Depends(current_user)):
    """Tells the UI honestly how answers are produced. Never returns the key itself."""
    from ..config import settings
    return {"mode": "rule_based", "llm_rephrase": bool(settings.llm_api_key),
            "note": "Answers are assembled from your stored data by rules. An optional language model may rephrase them; it never adds facts."}
