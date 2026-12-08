"""Turns a clipped Sentinel-2 GeoTIFF into vegetation indices, statistics and an NDVI overlay.

Indices:
  NDVI = (NIR - Red) / (NIR + Red)        B08, B04
  NDRE = (NIR - RedEdge) / (NIR + RedEdge) B08, B05
  NDMI = (NIR - SWIR) / (NIR + SWIR)       B08, B11
  EVI  = 2.5 (NIR - Red) / (NIR + 6 Red - 7.5 Blue + 1)   B08, B04, B02
Cloud handling uses the Scene Classification Layer (SCL): 3 shadow, 8/9 cloud, 10 cirrus are masked.
"""
from __future__ import annotations

import io
from datetime import date
from typing import Optional

import numpy as np
from PIL import Image

from ..config import settings
from ..domain import clamp, expected_ndvi

CLOUD_CLASSES = (3, 8, 9, 10)
VALID_CLASSES = (4, 5, 7)           # vegetation, not-vegetated, unclassified


def _ramp() -> np.ndarray:
    stops = [(0.0, (140, 90, 43)), (.2, (201, 162, 74)), (.4, (230, 214, 103)),
             (.6, (140, 193, 82)), (.8, (63, 155, 63)), (1.0, (23, 100, 47))]
    lut = np.zeros((256, 3), dtype=np.uint8)
    for i in range(256):
        v = i / 255
        for a, b in zip(stops, stops[1:]):
            if a[0] <= v <= b[0]:
                u = (v - a[0]) / (b[0] - a[0])
                lut[i] = [round(a[1][k] + (b[1][k] - a[1][k]) * u) for k in range(3)]
                break
    return lut


_LUT = _ramp()


def _norm_diff(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        return (a - b) / (a + b)


def read_bands(tif: bytes):
    import rasterio
    from rasterio.io import MemoryFile
    with MemoryFile(tif) as mf:
        with mf.open() as ds:
            if ds.count < 7:
                raise ValueError(f"expected 7 bands, got {ds.count}")
            arr = ds.read().astype("float32")
            b = ds.bounds
            return arr, [[b.bottom, b.left], [b.top, b.right]]


def render_png(ndvi: np.ndarray, valid: np.ndarray, cloud: np.ndarray, inside: np.ndarray, scale: int = 1) -> bytes:
    idx = np.clip(np.nan_to_num(ndvi, nan=0.0) / .9 * 255, 0, 255).astype(np.uint8)
    rgb = _LUT[idx]
    rgba = np.zeros(ndvi.shape + (4,), dtype=np.uint8)
    rgba[..., :3] = rgb
    rgba[..., 3] = np.where(valid, 235, 0)
    rgba[cloud & inside] = [235, 238, 242, 150]
    img = Image.fromarray(rgba, "RGBA")
    if scale > 1:
        img = img.resize((img.width * scale, img.height * scale), Image.NEAREST)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def render_stress_png(mask_bytes: bytes, grid: list) -> bytes:
    """Translucent red overlay of the stored stress mask (same grid and scale as the NDVI PNG)."""
    h, w = int(grid[0]), int(grid[1])
    stress = np.unpackbits(np.frombuffer(mask_bytes, dtype=np.uint8))[: h * w].reshape(h, w).astype(bool)
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[stress] = [255, 100, 107, 170]
    img = Image.fromarray(rgba, "RGBA")
    scale = 1 if max(h, w) >= 60 else int(np.ceil(60 / max(h, w)))
    if scale > 1:
        img = img.resize((w * scale, h * scale), Image.NEAREST)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def analyse(tif: bytes, farm: dict, acquired: date, scene_cloud: Optional[float]) -> dict:
    """Returns a dict ready to be stored in satellite_observations. Never raises on poor imagery;
    unusable images come back with usable=False and a reason."""
    arr, bounds = read_bands(tif)
    blue, red, rededge, nir, swir, scl, mask_band = (arr[i] for i in range(7))
    inside = mask_band > 0.5
    n_in = int(inside.sum())
    out: dict = {"ndvi_bounds": bounds, "grid": list(red.shape)}
    if n_in == 0:
        return {**out, "usable": False, "unusable_reason": "no_data", "cloud_cover_farm": None,
                "observable_frac": 0.0, "quality_score": 0.0}
    sc = np.rint(scl).astype(int)
    cloud = inside & np.isin(sc, CLOUD_CLASSES)
    finite = np.isfinite(red) & np.isfinite(nir) & ((red + nir) > 0)
    valid = inside & np.isin(sc, VALID_CLASSES) & ~cloud & finite
    cloud_frac = float(cloud.sum() / n_in)
    observable = float(valid.sum() / n_in)
    quality = clamp(1 - 1.4 * cloud_frac - .25 * ((scene_cloud or 0) / 100), 0, 1)
    out.update(cloud_cover_farm=cloud_frac, observable_frac=observable, quality_score=quality)
    if cloud_frac > settings.max_farm_cloud:
        return {**out, "usable": False, "unusable_reason": "cloud"}
    if valid.sum() < 10:
        return {**out, "usable": False, "unusable_reason": "too_few_valid_pixels"}

    ndvi = _norm_diff(nir, red)
    ndre = _norm_diff(nir, rededge)
    ndmi = _norm_diff(nir, swir)
    with np.errstate(divide="ignore", invalid="ignore"):
        evi = 2.5 * (nir - red) / (nir + 6 * red - 7.5 * blue + 1)
    v = ndvi[valid]
    day = (acquired - farm["planting_date"]).days
    exp = expected_ndvi(farm["crop_type"], day)
    ht, mt = farm["healthy_threshold"], farm["moderate_threshold"]
    healthy = valid & (ndvi >= exp * ht)
    moderate = valid & ~healthy & (ndvi >= exp * mt)
    stress = valid & ~healthy & ~moderate
    n = int(valid.sum())
    ha_px = farm["area_ha"] / n_in
    scale = 1 if max(ndvi.shape) >= 60 else int(np.ceil(60 / max(ndvi.shape)))
    out.update(
        usable=True, unusable_reason=None, expected_ndvi=exp,
        ndvi_mean=float(v.mean()), ndvi_min=float(v.min()), ndvi_max=float(v.max()), ndvi_std=float(v.std()),
        ndre_mean=float(np.nanmean(ndre[valid])), ndmi_mean=float(np.nanmean(ndmi[valid])), evi_mean=float(np.nanmean(evi[valid])),
        pct_healthy=float(healthy.sum() / n * 100), pct_moderate=float(moderate.sum() / n * 100), pct_stress=float(stress.sum() / n * 100),
        area_healthy_ha=float(healthy.sum() * ha_px), area_moderate_ha=float(moderate.sum() * ha_px), area_stress_ha=float(stress.sum() * ha_px),
        ndvi_png=render_png(ndvi, valid, cloud, inside, scale),
        stress_mask=np.packbits(stress.ravel()).tobytes(),
    )
    return out


def mask_overlap(mask_a: Optional[bytes], mask_b: Optional[bytes], shape_a, shape_b) -> float:
    """Share of the stressed area in A that was also stressed in B (spatial persistence)."""
    if not mask_a or not mask_b or list(shape_a or []) != list(shape_b or []):
        return 0.0
    n = int(np.prod(shape_a))
    a = np.unpackbits(np.frombuffer(mask_a, dtype=np.uint8))[:n].astype(bool)
    b = np.unpackbits(np.frombuffer(mask_b, dtype=np.uint8))[:n].astype(bool)
    return float((a & b).sum() / a.sum()) if a.sum() else 0.0


def stress_location(mask_bytes: bytes, grid: list) -> Optional[dict]:
    """Where in the field the stress pixels are concentrated, as a compass part (the image is north-up). None when there is no stress."""
    h, w = int(grid[0]), int(grid[1])
    m = np.unpackbits(np.frombuffer(mask_bytes, dtype=np.uint8))[: h * w].reshape(h, w).astype(bool)
    if not m.any():
        return None
    ys, xs = np.nonzero(m)
    fy, fx = float(ys.mean()) / max(h - 1, 1), float(xs.mean()) / max(w - 1, 1)
    ns = "north" if fy < 0.4 else "south" if fy > 0.6 else ""
    ew = "west" if fx < 0.4 else "east" if fx > 0.6 else ""
    part = (ns + ew) or "centre"
    spread = float(max(ys.std() / max(h, 1), xs.std() / max(w, 1)))
    return {"part": part, "scattered": spread > 0.25}
