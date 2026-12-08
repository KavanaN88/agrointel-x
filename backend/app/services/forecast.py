"""Weather forecast and elevation from Open-Meteo (free, no key, no secrets). Everything returned is labelled with its
source. Rule-based agronomic notes are derived from the forecast numbers only. Network failures return a status instead
of fake values."""
from __future__ import annotations

import time
from typing import Any, Optional

import httpx

from ..config import settings

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ELEVATION_URL = "https://api.open-meteo.com/v1/elevation"
_cache: dict[tuple, tuple[float, Any]] = {}
TTL = 900


def _get_cached(key: tuple) -> Optional[Any]:
    hit = _cache.get(key)
    return hit[1] if hit and time.time() - hit[0] < TTL else None


def _num(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) else None


def normalize(p: dict, hours: int = 24) -> dict:
    """Pure function: Open-Meteo payload -> the structure the UI uses."""
    cur, hr, dy = p.get("current") or {}, p.get("hourly") or {}, p.get("daily") or {}
    times = hr.get("time") or []
    now = cur.get("time") or (times[0] if times else "")
    start = next((i for i, t in enumerate(times) if t >= now[:13]), 0)
    hourly = [{"time": times[i], "temp_c": _num(hr["temperature_2m"][i]), "rain_prob": _num(hr["precipitation_probability"][i]),
               "rain_mm": _num(hr["precipitation"][i]), "humidity": _num(hr["relative_humidity_2m"][i]),
               "wind_kmh": _num(hr["wind_speed_10m"][i]), "code": hr["weather_code"][i]}
              for i in range(start, min(start + hours, len(times)))]
    daily = [{"date": d, "tmax_c": _num(dy["temperature_2m_max"][i]), "tmin_c": _num(dy["temperature_2m_min"][i]),
              "rain_mm": _num(dy["precipitation_sum"][i]), "rain_prob": _num(dy["precipitation_probability_max"][i]),
              "wind_kmh": _num(dy["wind_speed_10m_max"][i]), "et0_mm": _num(dy["et0_fao_evapotranspiration"][i]),
              "code": dy["weather_code"][i]} for i, d in enumerate(dy.get("time") or [])]
    current = {"time": cur.get("time"), "temp_c": _num(cur.get("temperature_2m")), "feels_c": _num(cur.get("apparent_temperature")),
               "humidity": _num(cur.get("relative_humidity_2m")), "rain_mm": _num(cur.get("precipitation")),
               "wind_kmh": _num(cur.get("wind_speed_10m")), "code": cur.get("weather_code")}
    rain7 = sum(d["rain_mm"] or 0 for d in daily)
    et07 = sum(d["et0_mm"] or 0 for d in daily)
    return {"current": current, "hourly": hourly, "daily": daily, "timezone": p.get("timezone"),
            "water_balance": {"days": len(daily), "rain_mm": round(rain7, 1), "et0_mm": round(et07, 1), "balance_mm": round(rain7 - et07, 1)} if daily else None,
            "insights": insights(daily)}


def insights(daily: list[dict]) -> list[dict]:
    """Rule-based notes from forecast numbers. Each has a code the UI turns into text, plus the numbers it used."""
    out: list[dict] = []
    if not daily:
        return out
    hot = [d for d in daily if (d["tmax_c"] or 0) >= 38]
    if hot:
        out.append({"code": "heat", "severity": "warn", "date": hot[0]["date"], "value": max(d["tmax_c"] for d in hot)})
    heavy = [d for d in daily if (d["rain_mm"] or 0) >= 50]
    if heavy:
        out.append({"code": "heavy_rain", "severity": "warn", "date": heavy[0]["date"], "value": max(d["rain_mm"] for d in heavy)})
    wind = [d for d in daily if (d["wind_kmh"] or 0) >= 40]
    if wind:
        out.append({"code": "wind", "severity": "warn", "date": wind[0]["date"], "value": max(d["wind_kmh"] for d in wind)})
    rain, et0 = sum(d["rain_mm"] or 0 for d in daily), sum(d["et0_mm"] or 0 for d in daily)
    if et0 >= 20 and rain < 0.3 * et0:
        out.append({"code": "dry_week", "severity": "info", "value": round(rain, 1), "rain_mm": round(rain, 1), "et0_mm": round(et0, 1)})   # value = total forecast rain (mm), as the label says
    if rain >= 0.8 * et0 and rain > 10:
        out.append({"code": "wet_week", "severity": "info", "value": round(rain, 1)})
    return out


def forecast(lat: float, lng: float) -> dict:
    key = ("fc", round(lat, 2), round(lng, 2))
    hit = _get_cached(key)
    if hit:
        return hit
    if not settings.weather_enabled:
        return {"status": "not_configured", "source": "open-meteo", "detail": "Weather is disabled on this server."}
    try:
        r = httpx.get(FORECAST_URL, timeout=20, params={
            "latitude": round(lat, 4), "longitude": round(lng, 4), "timezone": "auto", "forecast_days": 7, "wind_speed_unit": "kmh",
            "current": "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m",
            "hourly": "temperature_2m,precipitation_probability,precipitation,relative_humidity_2m,wind_speed_10m,weather_code",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max,wind_speed_10m_max,et0_fao_evapotranspiration"})
        r.raise_for_status()
        out = {"status": "ok", "source": "open-meteo", "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "location": {"lat": round(lat, 4), "lng": round(lng, 4)}, **normalize(r.json()),
               "alerts": {"status": "not_provided", "detail": "Open-Meteo does not publish official severe-weather warnings. Check your national weather service."}}
        _cache[key] = (time.time(), out)
        return out
    except Exception as e:                                   # never fake values when the provider is unreachable
        return {"status": "unavailable", "source": "open-meteo", "detail": f"Forecast request failed: {str(e)[:120]}"}


def elevation_grid(south: float, west: float, north: float, east: float, n: int = 9) -> dict:
    """n x n elevation samples over the bounding box from the Copernicus DEM (~90 m) via Open-Meteo."""
    key = ("el", round(south, 4), round(west, 4), round(north, 4), round(east, 4), n)
    hit = _get_cached(key)
    if hit:
        return hit
    lats = [north - (north - south) * i / (n - 1) for i in range(n)]
    lngs = [west + (east - west) * j / (n - 1) for j in range(n)]
    la = [round(a, 5) for a in lats for _ in lngs]
    lo = [round(b, 5) for _ in lats for b in lngs]
    try:
        r = httpx.get(ELEVATION_URL, timeout=20, params={"latitude": ",".join(map(str, la)), "longitude": ",".join(map(str, lo))})
        r.raise_for_status()
        z = r.json().get("elevation") or []
        if len(z) != n * n or any(v is None for v in z):
            return {"status": "unavailable", "detail": "The elevation service returned incomplete data."}
        out = {"status": "ok", "source": "Copernicus DEM GLO-90 via Open-Meteo", "resolution_m": 90, "rows": n, "cols": n,
               "bbox": [south, west, north, east], "grid": [z[i * n:(i + 1) * n] for i in range(n)],
               "note": "About 90 m resolution: on a small farm it shows the general slope, not field-level relief."}
        _cache[key] = (time.time(), out)
        return out
    except Exception as e:
        return {"status": "unavailable", "detail": f"Elevation request failed: {str(e)[:120]}"}
