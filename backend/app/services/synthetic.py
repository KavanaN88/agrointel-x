"""Synthetic Sentinel-2 style GeoTIFFs for demos and tests when no CDSE credentials are available.
The bytes have exactly the same 7-band layout as the Process API output, so they go through the same
processing code. Observations built from them are stored with source='synthetic' and labelled in the UI."""
from __future__ import annotations

import math
from datetime import date

import numpy as np
from shapely.geometry import shape

from ..domain import expected_ndvi
from .cdse import grid_size

# mean NDVI as a share of the expected NDVI, stressed share of the farm, cloud fraction
SCENARIOS = {
    "healthy":   dict(rel=.97, stress=.00, cloud=.03),
    "stress":    dict(rel=.72, stress=.55, cloud=.05),
    "ongoing":   dict(rel=.70, stress=.55, cloud=.05),
    "worse":     dict(rel=.52, stress=.80, cloud=.05),
    "cloudy":    dict(rel=.90, stress=.00, cloud=.60),
    "improving": dict(rel=.86, stress=.30, cloud=.05),
    "recovered": dict(rel=.99, stress=.02, cloud=.03),
}


def _noise(h: int, w: int, seed: int, cells: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    base = rng.random((cells + 1, cells + 1))
    ys, xs = np.linspace(0, cells, h), np.linspace(0, cells, w)
    y0, x0 = np.floor(ys).astype(int).clip(0, cells - 1), np.floor(xs).astype(int).clip(0, cells - 1)
    fy, fx = (ys - y0)[:, None], (xs - x0)[None, :]
    a, b = base[np.ix_(y0, x0)], base[np.ix_(y0, x0 + 1)]
    c, d = base[np.ix_(y0 + 1, x0)], base[np.ix_(y0 + 1, x0 + 1)]
    return a * (1 - fx) * (1 - fy) + b * fx * (1 - fy) + c * (1 - fx) * fy + d * fx * fy


def make_geotiff(farm: dict, geometry: dict, bbox: tuple, acquired: date, scenario: str, seed: int) -> bytes:
    import rasterio
    from rasterio.features import geometry_mask
    from rasterio.io import MemoryFile
    from rasterio.transform import from_bounds

    sc = SCENARIOS.get(scenario, SCENARIOS["healthy"])
    w, h = grid_size(bbox)
    transform = from_bounds(*bbox, w, h)
    inside = ~geometry_mask([shape(geometry)], out_shape=(h, w), transform=transform, all_touched=True)
    day = (acquired - farm["planting_date"]).days
    target = max(.12, expected_ndvi(farm["crop_type"], day) * sc["rel"])

    field = 1 + .10 * (_noise(h, w, seed, 4) - .5) * 2 + .04 * (_noise(h, w, seed + 1, 9) - .5) * 2
    yy, xx = np.mgrid[0:h, 0:w]
    cx, cy = .5 + (_noise(1, 1, seed + 2, 2)[0, 0] - .5) * .35, .5 + (_noise(1, 1, seed + 3, 2)[0, 0] - .5) * .35
    d = np.hypot((xx / w - cx) * min(1.6, w / h), yy / h - cy)
    radius = .12 + .40 * sc["stress"]
    p = np.clip(1 - d / radius, 0, 1)
    p = p * p * (3 - 2 * p)
    raw = field * (1 - .85 * sc["stress"] * p ** .6)
    scale = target / max(1e-6, raw[inside].mean())
    ndvi = np.clip(raw * scale * 1.0, .02, .93)

    red = .03 + .12 * (1 - ndvi)
    nir = red * (1 + ndvi) / (1 - ndvi)
    blue = .02 + .03 * (1 - ndvi)
    rededge = red + (nir - red) * (.30 + .04 * (_noise(h, w, seed + 5, 6) - .5))
    swir = .17 + .2 * (1 - ndvi) * .9 + .1 * sc["stress"] * p ** .9

    scl = np.full((h, w), 4, dtype=np.float32)
    if sc["cloud"] > 0:
        cn = _noise(h, w, seed + 9, 5) + .05 * np.random.default_rng(seed + 11).random((h, w))
        thr = np.quantile(cn[inside], 1 - sc["cloud"])
        scl[(cn >= thr) & inside] = 9
    mask = inside.astype(np.float32)
    bands = [blue, red, rededge, nir, swir, scl, mask]
    for b in bands[:5]:
        b[~inside] = 0
    with MemoryFile() as mf:
        with mf.open(driver="GTiff", height=h, width=w, count=7, dtype="float32", crs="EPSG:4326", transform=transform) as ds:
            for i, b in enumerate(bands, 1):
                ds.write(b.astype("float32"), i)
        return mf.read()
