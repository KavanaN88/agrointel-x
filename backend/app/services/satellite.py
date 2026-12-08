"""Chooses where live Sentinel-2 data comes from.

SATELLITE_PROVIDER=auto (default): Copernicus if CDSE_CLIENT_ID/SECRET are set, otherwise Earth Search (free, no account).
                      earth_search | cdse | none  force one provider (none = live mode disabled, synthetic demo only).
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from ..config import settings
from . import cdse, earthsearch

LiveError = (cdse.CdseError, earthsearch.EarthSearchError)


def provider() -> Optional[str]:
    p = (settings.satellite_provider or "auto").lower()
    if p == "cdse":
        return "cdse" if cdse.has_credentials() else None
    if p == "earth_search":
        return "earth_search" if earthsearch.available() else None
    if p == "none":
        return None
    if cdse.has_credentials():
        return "cdse"
    return "earth_search" if earthsearch.available() else None


def live_available() -> bool:
    return provider() is not None


LABEL = {"cdse": "Copernicus Data Space (Sentinel-2 L2A)", "earth_search": "Earth Search / AWS open data (Sentinel-2 L2A)"}


def require() -> str:
    p = provider()
    if p is None:
        raise cdse.CredentialsMissing("Live satellite data is not available: no provider is configured (SATELLITE_PROVIDER=" + (settings.satellite_provider or "auto")
                                      + "). Earth Search needs no account; for Copernicus set CDSE_CLIENT_ID and CDSE_CLIENT_SECRET. Or use synthetic demo mode.")
    return p


def search(geometry: dict, start: date, end: date, collection: str = "sentinel-2-l2a", max_cloud: Optional[float] = None, limit: int = 50) -> list[dict]:
    p = require()
    mod = cdse if p == "cdse" else earthsearch
    return mod.stac_search(geometry, start, end, collection=collection, max_cloud=max_cloud, limit=limit)


def fetch(geometry: dict, bbox: tuple, scene: dict, acquired: datetime) -> bytes:
    p = require()
    if p == "cdse":
        return cdse.process_scene(geometry, bbox, acquired.date())
    return earthsearch.process_scene(geometry, bbox, scene.get("_assets") or {})


def source_tag() -> str:
    return "sentinel-2"
