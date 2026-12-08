"""Earth Search (Element84) Sentinel-2 L2A client: free, open, NO account or API key.

* Scenes are found with the public STAC API (https://earth-search.aws.element84.com/v1).
* Pixels are read straight from the public Cloud-Optimized GeoTIFFs on AWS, only the part that covers the farm,
  reprojected onto a lat/lon grid and clipped to the farm polygon. Whole scenes are never downloaded.
* The output is the same 7-band GeoTIFF the Copernicus path produces, so the rest of the pipeline is unchanged:
  0 B02 blue, 1 B04 red, 2 B05 red-edge, 3 B08 NIR, 4 B11 SWIR, 5 SCL scene class, 6 dataMask (float32, reflectance 0..1)

Reflectance = DN * scale + offset, taken from each asset's `raster:bands` metadata when present. If it is missing the
documented Sentinel-2 L2A defaults for processing baseline >= 04.00 are used (scale 0.0001, offset -0.1).
"""
from __future__ import annotations

from datetime import date
from typing import Optional

import httpx
import numpy as np

from ..config import settings


class EarthSearchError(Exception):
    pass


# (output band, asset-key candidates, resampling, is_reflectance)
BANDS = [("B02", ("blue", "B02"), "bilinear", True), ("B04", ("red", "B04"), "bilinear", True), ("B05", ("rededge1", "B05"), "bilinear", True),
         ("B08", ("nir", "B08"), "bilinear", True), ("B11", ("swir16", "B11"), "bilinear", True), ("SCL", ("scl", "SCL"), "nearest", False)]
DEFAULT_SCALE, DEFAULT_OFFSET = 0.0001, -0.1


def available() -> bool:
    return bool(settings.earth_search_url)


def stac_search(geometry: dict, start: date, end: date, collection: str = "sentinel-2-l2a", max_cloud: Optional[float] = None, limit: int = 50) -> list[dict]:
    body = {"collections": [collection], "intersects": geometry, "datetime": f"{start.isoformat()}T00:00:00Z/{end.isoformat()}T23:59:59Z", "limit": limit,
            "sortby": [{"field": "properties.datetime", "direction": "desc"}]}
    try:
        r = httpx.post(f"{settings.earth_search_url.rstrip('/')}/search", json=body, timeout=60)
        r.raise_for_status()
        feats = r.json().get("features", [])
    except (httpx.HTTPError, ValueError) as e:
        raise EarthSearchError(f"Earth Search STAC search failed: {e}") from e
    out = []
    for f in feats:
        p = f.get("properties", {})
        cc = p.get("eo:cloud_cover")
        if max_cloud is not None and collection == "sentinel-2-l2a" and cc is not None and cc > max_cloud:
            continue                                  # filtered here so we do not depend on server-side filter support
        out.append({"id": f["id"], "datetime": p.get("datetime"), "cloud_cover": cc, "platform": p.get("platform"), "collection": collection, "_assets": f.get("assets", {})})
    return out


def _asset(assets: dict, keys: tuple[str, ...]) -> dict:
    for k in keys:
        if k in assets and assets[k].get("href"):
            return assets[k]
    raise EarthSearchError(f"The scene has no '{keys[0]}' band asset")


def scale_offset(asset: dict) -> tuple[float, float]:
    rb = (asset.get("raster:bands") or [{}])[0]
    return float(rb.get("scale", DEFAULT_SCALE)), float(rb.get("offset", DEFAULT_OFFSET))


def to_reflectance(dn: np.ndarray, scale: float, offset: float) -> np.ndarray:
    out = dn.astype("float32") * scale + offset
    out[dn <= 0] = np.nan                              # DN 0 is the no-data value
    return np.clip(out, 0.0, 1.5)


def _read(href: str, shape: tuple[int, int], transform, resampling: str) -> np.ndarray:
    import rasterio
    from rasterio.warp import Resampling, reproject
    dst = np.zeros(shape, dtype="float32")
    env = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif,.TIF,.tiff", GDAL_HTTP_MAX_RETRY="3", GDAL_HTTP_RETRY_DELAY="1", GDAL_HTTP_TIMEOUT="60")
    try:
        with rasterio.Env(**env), rasterio.open(href) as src:
            reproject(rasterio.band(src, 1), dst, dst_transform=transform, dst_crs="EPSG:4326", src_nodata=0, dst_nodata=0,
                      resampling=Resampling.nearest if resampling == "nearest" else Resampling.bilinear)
    except Exception as e:                            # rasterio raises many error types for network/format problems
        raise EarthSearchError(f"Could not read band data from {href.split('?')[0].rsplit('/', 1)[-1]}: {e}") from e
    return dst


def process_scene(geometry: dict, bbox: tuple[float, float, float, float], assets: dict) -> bytes:
    """GeoTIFF (EPSG:4326, 7 float32 bands) clipped to the farm polygon for one scene."""
    import rasterio
    from rasterio.features import geometry_mask
    from rasterio.io import MemoryFile
    from rasterio.transform import from_bounds
    from shapely.geometry import shape
    from .cdse import grid_size
    w, h = grid_size(bbox)
    transform = from_bounds(*bbox, w, h)
    layers = []
    for name, keys, resampling, refl in BANDS:
        a = _asset(assets, keys)
        dn = _read(a["href"], (h, w), transform, resampling)
        if refl:
            sc, off = scale_offset(a)
            layers.append(to_reflectance(dn, sc, off))
        else:
            layers.append(dn)
    red = layers[1]
    inside = ~geometry_mask([shape(geometry)], out_shape=(h, w), transform=transform, all_touched=True)
    data_mask = (inside & np.isfinite(red)).astype("float32")
    stack = np.stack(layers + [data_mask]).astype("float32")
    with MemoryFile() as mem:
        with mem.open(driver="GTiff", height=h, width=w, count=7, dtype="float32", crs="EPSG:4326", transform=transform, compress="deflate") as dst:
            dst.write(stack)
        return mem.read()
