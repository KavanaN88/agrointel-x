"""Daily weather per farm. Live data comes from Open-Meteo (free, no key). In synthetic demo mode
the weather is generated and stored with source='synthetic' so it is never mistaken for real data."""
from __future__ import annotations

import logging
import random
from datetime import date, timedelta
from typing import Optional

import httpx

from ..config import settings
from ..db import q_all, q_one, transaction
from ..domain import CROPS

log = logging.getLogger("agriagent.weather")
OPEN_METEO = "https://api.open-meteo.com/v1/forecast"


def _centroid(farm_id: str) -> tuple[float, float]:
    r = q_one("SELECT ST_Y(ST_Centroid(boundary)) AS lat, ST_X(ST_Centroid(boundary)) AS lng FROM farms WHERE id=%s", (farm_id,))
    return r["lat"], r["lng"]


def _upsert(farm_id: str, rows: list[tuple], source: str) -> None:
    with transaction() as c:
        for d, rain, tmax, tmin in rows:
            c.execute(
                """INSERT INTO weather_daily (farm_id, obs_date, rain_mm, tmax_c, tmin_c, source)
                   VALUES (%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (farm_id, obs_date) DO UPDATE
                   SET rain_mm=EXCLUDED.rain_mm, tmax_c=EXCLUDED.tmax_c, tmin_c=EXCLUDED.tmin_c,
                       source=EXCLUDED.source, fetched_at=now()""",
                (farm_id, d, rain, tmax, tmin, source))


def fetch_live(farm_id: str, days: int = 60) -> int:
    """Pulls the last `days` days. Returns the number of rows stored (0 on failure)."""
    lat, lng = _centroid(farm_id)
    try:
        r = httpx.get(OPEN_METEO, timeout=20, params={
            "latitude": round(lat, 4), "longitude": round(lng, 4),
            "daily": "precipitation_sum,temperature_2m_max,temperature_2m_min",
            "past_days": min(days, 92), "forecast_days": 1, "timezone": "auto"})
        r.raise_for_status()
        d = r.json()["daily"]
        rows = [(date.fromisoformat(t), p, hi, lo) for t, p, hi, lo in
                zip(d["time"], d["precipitation_sum"], d["temperature_2m_max"], d["temperature_2m_min"])
                if hi is not None and lo is not None]
        _upsert(farm_id, rows, "open-meteo")
        return len(rows)
    except Exception as e:                                   # network problems must not stop monitoring
        log.warning("Open-Meteo fetch failed for farm %s: %s", farm_id, e)
        return 0


def generate_synthetic(farm_id: str, crop: str, scenario: str, days: int = 60) -> int:
    """Demo weather that fits the scenario (dry and hot for stress scenarios)."""
    rnd = random.Random(hash((farm_id, scenario)) & 0xFFFF)
    stress = scenario in ("stress", "worse", "ongoing")
    today = date.today()
    rows = []
    for i in range(days, -1, -1):
        d = today - timedelta(days=i)
        recent = i < 30
        if stress and recent:
            rain = 0.0 if rnd.random() > .12 else round(rnd.random() * 4, 1)
            tmax = (34 + rnd.random() * 2) if i <= 6 else (31.5 + rnd.random() * 1.5)
        else:
            rain = round(rnd.random() * 16, 1) if rnd.random() < .38 else 0.0
            tmax = 29.5 + rnd.random() * 3
        rows.append((d, rain, round(tmax, 1), round(tmax - 10 - rnd.random() * 2, 1)))
    _upsert(farm_id, rows, "synthetic")
    return len(rows)


def ensure_weather(farm: dict, mode: str, scenario: Optional[str] = None) -> str:
    """Makes sure recent weather exists. Returns the source used."""
    if mode == "synthetic":
        generate_synthetic(str(farm["id"]), farm["crop_type"], scenario or "healthy")
        return "synthetic"
    if settings.weather_enabled and fetch_live(str(farm["id"])) > 0:
        return "open-meteo"
    have = q_one("SELECT count(*) AS n FROM weather_daily WHERE farm_id=%s", (farm["id"],))["n"]
    return "stored" if have else "none"


def summary(farm_id: str, crop: str, end: Optional[date] = None) -> dict:
    """Aggregates used by the models. Falls back to neutral values if no weather is stored."""
    end = end or date.today()
    rows = q_all("""SELECT obs_date, rain_mm, tmax_c, tmin_c FROM weather_daily
                    WHERE farm_id=%s AND obs_date <= %s ORDER BY obs_date DESC LIMIT 60""", (farm_id, end))
    if not rows:
        return {"rain14": 0.0, "rain30": 0.0, "tmax7": 30.0, "tmean7": 26.0, "heat_days14": 0,
                "longest_dry": 0, "days": 0, "has_data": False}
    heat = CROPS[crop].t_heat
    d14, d7, d30 = rows[:14], rows[:7], rows[:30]
    f = lambda v: float(v) if v is not None else 0.0
    best = cur = 0
    for r in reversed(d30):
        cur = cur + 1 if f(r["rain_mm"]) < 1 else 0
        best = max(best, cur)
    return {
        "rain14": sum(f(r["rain_mm"]) for r in d14), "rain30": sum(f(r["rain_mm"]) for r in d30),
        "tmax7": sum(f(r["tmax_c"]) for r in d7) / len(d7),
        "tmean7": sum((f(r["tmax_c"]) + f(r["tmin_c"])) / 2 for r in d7) / len(d7),
        "heat_days14": sum(1 for r in d14 if f(r["tmax_c"]) >= heat),
        "longest_dry": best, "days": len(rows), "has_data": True,
    }
