"""Copernicus Data Space Ecosystem client.

* Scene search uses the public STAC API (no credentials needed).
* Pixel retrieval uses the Sentinel Hub Process API on CDSE, which clips bands to the farm polygon
  server-side, so we never download whole 800 MB scenes. This needs an OAuth client
  (CDSE_CLIENT_ID / CDSE_CLIENT_SECRET).

Band layout returned by the Process API (all float32):
  0 B02 blue, 1 B04 red, 2 B05 red-edge, 3 B08 NIR, 4 B11 SWIR, 5 SCL scene class, 6 dataMask
"""
from __future__ import annotations

import math
import time
from datetime import date, datetime, timedelta, timezone
from typing import Optional

import httpx

from ..config import settings


class CdseError(Exception):
    pass


class CredentialsMissing(CdseError):
    pass


_token: dict = {"value": None, "exp": 0.0}

EVALSCRIPT = """//VERSION=3
function setup() {
  return {
    input: [{ bands: ["B02","B04","B05","B08","B11","SCL","dataMask"],
              units: ["REFLECTANCE","REFLECTANCE","REFLECTANCE","REFLECTANCE","REFLECTANCE","DN","DN"] }],
    output: { bands: 7, sampleType: "FLOAT32" }
  };
}
function evaluatePixel(s) {
  return [s.B02, s.B04, s.B05, s.B08, s.B11, s.SCL, s.dataMask];
}
"""


def has_credentials() -> bool:
    return bool(settings.cdse_client_id and settings.cdse_client_secret)


def get_token() -> str:
    if not has_credentials():
        raise CredentialsMissing("CDSE_CLIENT_ID and CDSE_CLIENT_SECRET are not set")
    if _token["value"] and time.time() < _token["exp"] - 30:
        return _token["value"]
    try:
        r = httpx.post(settings.token_url, timeout=30, data={
            "grant_type": "client_credentials",
            "client_id": settings.cdse_client_id, "client_secret": settings.cdse_client_secret})
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise CdseError(f"Could not get a CDSE access token: {e}") from e
    j = r.json()
    _token["value"], _token["exp"] = j["access_token"], time.time() + int(j.get("expires_in", 600))
    return _token["value"]


def stac_search(geometry: dict, start: date, end: date, collection: str = "sentinel-2-l2a",
                max_cloud: Optional[float] = None, limit: int = 50) -> list[dict]:
    """Scenes whose footprint intersects the farm polygon, newest first."""
    body: dict = {
        "collections": [collection],
        "intersects": geometry,
        "datetime": f"{start.isoformat()}T00:00:00Z/{end.isoformat()}T23:59:59Z",
        "limit": limit,
        "sortby": [{"field": "properties.datetime", "direction": "desc"}],
    }
    if max_cloud is not None and collection == "sentinel-2-l2a":
        body["filter-lang"] = "cql2-json"
        body["filter"] = {"op": "<=", "args": [{"property": "eo:cloud_cover"}, max_cloud]}
    try:
        r = httpx.post(f"{settings.stac_url}/search", json=body, timeout=60)
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise CdseError(f"STAC search failed: {e}") from e
    out = []
    for f in r.json().get("features", []):
        p = f.get("properties", {})
        out.append({"id": f["id"], "datetime": p.get("datetime"), "cloud_cover": p.get("eo:cloud_cover"),
                    "platform": p.get("platform"), "collection": collection})
    return out


def grid_size(bbox: tuple[float, float, float, float], resolution_m: float = 10.0) -> tuple[int, int]:
    minx, miny, maxx, maxy = bbox
    lat = (miny + maxy) / 2
    w_m = (maxx - minx) * 111_320 * math.cos(math.radians(lat))
    h_m = (maxy - miny) * 110_540
    res = resolution_m
    while max(w_m, h_m) / res > 2400:       # Process API limit is 2500 px per side
        res *= 2
    return max(2, math.ceil(w_m / res)), max(2, math.ceil(h_m / res))


def process_scene(geometry: dict, bbox: tuple[float, float, float, float], day: date) -> bytes:
    """Returns a GeoTIFF (EPSG:4326) clipped to the farm polygon for that acquisition day."""
    token = get_token()
    w, h = grid_size(bbox)
    t0 = datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc)
    t1 = t0 + timedelta(days=1)
    payload = {
        "input": {
            "bounds": {"geometry": geometry, "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"}},
            "data": [{"type": "sentinel-2-l2a",
                      "dataFilter": {"timeRange": {"from": t0.isoformat().replace("+00:00", "Z"),
                                                   "to": t1.isoformat().replace("+00:00", "Z")},
                                     "mosaickingOrder": "leastCC"}}],
        },
        "output": {"width": w, "height": h, "responses": [{"identifier": "default", "format": {"type": "image/tiff"}}]},
        "evalscript": EVALSCRIPT,
    }
    try:
        r = httpx.post(settings.process_url, json=payload, timeout=180,
                       headers={"Authorization": f"Bearer {token}", "Accept": "image/tiff"})
    except httpx.HTTPError as e:
        raise CdseError(f"Process API request failed: {e}") from e
    if r.status_code != 200:
        raise CdseError(f"Process API returned {r.status_code}: {r.text[:300]}")
    return r.content
