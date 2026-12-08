"""Renders what the satellite delivered (the stored 7-band GeoTIFF) as viewable images and a plain-language receipt.

Only bands we actually hold are used: B02 blue, B04 red, B05 red-edge, B08 NIR, B11 SWIR, SCL scene class. There is NO green band
in the stored file, so a natural-colour (true-colour) picture cannot be made and is not offered. Each composite below is a
false-colour view and is labelled as such. Pixels outside the farm polygon are transparent. Pixels are shown at their real
resolution (enlarged without smoothing), never interpolated.
"""
from __future__ import annotations

import io
from typing import Optional

import numpy as np
from PIL import Image

from . import processing

KINDS = {
    "false_color": {"label": "False colour (NIR · Red · Blue)", "bands": (3, 1, 0), "note": "Healthy, leafy crops look bright red/pink; bare soil looks grey-cyan; water looks dark."},
    "agriculture": {"label": "Agriculture (SWIR · NIR · Blue)", "bands": (4, 3, 0), "note": "Green = vigorous vegetation, brown/orange = bare or dry soil, dark = water."},
    "cloud": {"label": "Cloud / quality mask (Scene Classification)", "bands": None, "note": "Grey/white = cloud or cirrus, dark grey = cloud shadow, green = vegetation, tan = bare soil, blue = water."},
}
SCL_COLOURS = {0: (0, 0, 0), 1: (255, 0, 0), 2: (70, 70, 70), 3: (110, 80, 110), 4: (60, 170, 60), 5: (210, 180, 110), 6: (40, 90, 200),
               7: (170, 170, 170), 8: (210, 210, 210), 9: (245, 245, 245), 10: (190, 220, 245), 11: (255, 255, 255)}


def _stretch(band: np.ndarray, inside: np.ndarray) -> np.ndarray:
    v = band[inside & np.isfinite(band)]
    if v.size < 4:
        return np.zeros(band.shape, dtype=np.uint8)
    lo, hi = np.percentile(v, [2, 98])
    if hi - lo < 1e-6:
        hi = lo + 1e-6
    return (np.clip((np.nan_to_num(band, nan=lo) - lo) / (hi - lo), 0, 1) * 255).astype(np.uint8)


def render(tif: bytes, kind: str, target: int = 520) -> bytes:
    if kind not in KINDS:
        raise ValueError("unknown composite")
    arr, _ = processing.read_bands(tif)
    inside = arr[6] > 0.5
    h, w = inside.shape
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    if kind == "cloud":
        scl = np.rint(np.nan_to_num(arr[5], nan=0)).astype(int)
        for k, c in SCL_COLOURS.items():
            rgba[scl == k, :3] = c
    else:
        for i, b in enumerate(KINDS[kind]["bands"]):
            rgba[..., i] = _stretch(arr[b], inside)
    rgba[..., 3] = np.where(inside, 255, 0)
    img = Image.fromarray(rgba, "RGBA")
    f = max(1, target // max(h, w))
    if f > 1:
        img = img.resize((w * f, h * f), Image.NEAREST)
    buf = io.BytesIO(); img.save(buf, "PNG")
    return buf.getvalue()


def receipt(o: dict, geotiff_bytes: Optional[int]) -> dict:
    """Plain-language 'image received' message built only from stored facts."""
    meta = o.get("meta") or {}
    synthetic = o["source"] == "synthetic"
    platform = "SYNTHETIC DEMO" if synthetic else (meta.get("platform") or "Sentinel-2")
    when = o["acquired_at"].strftime("%d %b %Y, %H:%M UTC")
    cf = o.get("cloud_cover_farm")
    cloud_txt = f" Cloud over the farm: {cf * 100:.0f}%." if cf is not None else ""
    if synthetic:
        msg = f"SYNTHETIC DEMO image generated for testing ({when}). It is not a real satellite image.{cloud_txt}"
    elif o["usable"]:
        msg = f"{platform} image captured {when} was received and analysed.{cloud_txt}"
    else:
        msg = f"{platform} image captured {when} was received but not used ({(o.get('unusable_reason') or 'unusable').replace('_', ' ')}).{cloud_txt}"
    return {
        "observation_id": str(o["id"]), "message": msg, "synthetic": synthetic, "usable": o["usable"], "unusable_reason": o.get("unusable_reason"),
        "platform": platform, "provider": meta.get("provider") or ("synthetic generator" if synthetic else None), "product": None if synthetic else "Sentinel-2 Level-2A (surface reflectance)",
        "scene_id": o["scene_id"], "acquired_at": o["acquired_at"].isoformat(), "received_at": o["created_at"].isoformat(),
        "cloud_cover_scene_pct": o.get("cloud_cover_scene"), "cloud_cover_farm_pct": None if cf is None else round(cf * 100, 1),
        "observable_pct": None if o.get("observable_frac") is None else round(o["observable_frac"] * 100, 1),
        "grid": meta.get("grid"), "pixel_size_m": None if synthetic else 10, "bands": ["B02 blue", "B04 red", "B05 red-edge", "B08 NIR", "B11 SWIR", "SCL scene class", "data mask"],
        "geotiff_bytes": geotiff_bytes, "processing_version": meta.get("processing_version"),
        "views": [{"kind": "ndvi", "label": "NDVI (plant greenness)", "note": "Computed from NIR and Red. Higher = denser green vegetation."}] + [{"kind": k, **{x: v[x] for x in ("label", "note")}} for k, v in KINDS.items()],
        "not_available": "Natural-colour (true-colour) view: the stored data has no green band.",
    }
