"""Soil PHOTOGRAPH analysis (OpenCV + NumPy).

What it reports: dominant colour (RGB / HSV / CIELAB), a visual colour category, brightness, colour distribution, the share of the
picture that looks like soil, visible surface texture and aggregates, possible plant material, image quality and whether the
photo is suitable.

What it does NOT report (and never fabricates): pH, EC, organic carbon, N, P, K, a moisture percentage, sand/silt/clay, texture
class or drainage. An ordinary photo cannot measure those. Visual cues are labelled as preliminary. No machine-learning model is
shipped; a validated model can be plugged in through `ModelRegistry` (see below) and until then soil type stays Unknown.
All thresholds live in data/soil_visual_config.json."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from ..config import settings
from . import soil_color as sc

CONFIG_PATH = Path(__file__).resolve().parents[1] / "data" / "soil_visual_config.json"
SERVICE_VERSION = "soil-image-1.0"


@lru_cache
def config() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


# ------------------------------------------------------------------------------------------- optional ML model
class ModelRegistry:
    """Extension point for a trained soil-type classifier. NONE is shipped, so `status()` reports it as unavailable.

    A model is accepted only when SOIL_MODEL_DIR contains a manifest.json with `validated: true` and recorded validation
    metrics (dataset, n_samples, accuracy, date). Without that, nothing is loaded and no 'soil type' is ever predicted."""

    @staticmethod
    def status() -> dict:
        d = (settings.soil_model_dir or "").strip()
        if not d:
            return {"available": False, "reason": "No validated soil-type model is installed. Soil type is therefore reported as Unknown.", "model_version": None}
        mf = Path(d) / "manifest.json"
        try:
            m = json.loads(mf.read_text(encoding="utf-8"))
        except Exception:
            return {"available": False, "reason": "A model directory is configured but manifest.json is missing or unreadable.", "model_version": None}
        v = m.get("validation") or {}
        if not (m.get("validated") is True and v.get("dataset") and v.get("n_samples") and v.get("accuracy") is not None):
            return {"available": False, "reason": "The configured model has no recorded validation results, so it is not used.", "model_version": m.get("version")}
        return {"available": False, "reason": "A validated manifest was found but this build contains no inference adapter for it. Add one in ModelRegistry before use.", "model_version": m.get("version")}


# ------------------------------------------------------------------------------------------- segmentation
def _soil_mask(bgr: np.ndarray) -> tuple[np.ndarray, float]:
    """Pixels that look like soil: not sky/water-blue, not vegetation-green, not near-white/black. Returns (mask, soil fraction)."""
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    L = lab[..., 0] * 100.0 / 255.0
    a, b = lab[..., 1] - 128.0, lab[..., 2] - 128.0
    chroma = np.hypot(a, b)
    hue = (np.degrees(np.arctan2(b, a)) + 360) % 360
    soil_hue = ((hue >= 10) & (hue <= 115)) | (chroma < 8)       # reds, browns, yellows, or neutral
    mask = soil_hue & (L > 12) & (L < 92) & (chroma < 62)
    m = mask.astype(np.uint8) * 255
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, k)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, k)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(m, 8)
    if n <= 1:
        return np.zeros(m.shape, bool), 0.0
    big = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    keep = labels == big
    return keep, float(keep.mean())


# ------------------------------------------------------------------------------------------- surface texture
def _texture(bgr: np.ndarray, mask: np.ndarray) -> dict:
    cfg = config()["texture_surface"]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    if mask.sum() < 2500:
        return {"surface": "indeterminate", "label": cfg["labels"]["indeterminate"], "status": "indeterminate", "explanation": "Too little soil area to judge the surface."}
    blur = cv2.GaussianBlur(gray, (3, 3), 0)
    edges = cv2.Canny(blur, 40, 110)
    eden = float((edges > 0)[mask].mean())
    # aggregates: blobs of locally-darker/lighter material, measured as connected components of an adaptive threshold
    thr = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 4)
    thr = cv2.bitwise_and(thr, thr, mask=mask.astype(np.uint8) * 255)
    thr = cv2.morphologyEx(thr, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, _, stats, _ = cv2.connectedComponentsWithStats(thr, 8)
    area = stats[1:, cv2.CC_STAT_AREA].astype(np.float64) if n > 1 else np.array([])
    total = float(mask.sum())
    area = area[area >= 12]
    fr = area / total if len(area) else np.array([])
    med = float(np.median(fr)) if len(fr) else 0.0
    large = float((fr >= cfg["coarse_aggregate_frac_min"]).sum()) if len(fr) else 0.0
    local_sd = float(gray[mask].std())
    if eden <= cfg["fine_edge_density_max"] and large == 0:
        s = "smooth_fine"
    elif large >= 3:
        s = "cloddy"
    else:
        s = "granular"
    return {"surface": s, "label": cfg["labels"][s], "status": "preliminary", "metrics": {"edge_density": round(eden, 4), "aggregate_count": int(len(fr)), "large_aggregate_count": int(large),
            "median_aggregate_area_frac": round(med, 5), "brightness_variation": round(local_sd, 1)},
            "explanation": "Heuristic description of the visible surface only. It does not give sand, silt or clay percentages or a texture class."}


def _vegetation(bgr: np.ndarray, mask_all: np.ndarray) -> dict:
    cfg = config()["vegetation"]
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    h = hsv[..., 0].astype(np.float32) * 2.0
    s, v = hsv[..., 1] / 255.0, hsv[..., 2] / 255.0
    green = (h >= cfg["hue_min"]) & (h <= cfg["hue_max"]) & (s >= cfg["min_saturation"]) & (v >= cfg["min_value"])
    f = float(green.mean())
    return {"green_fraction": round(f, 4), "possible_plant_material": f >= cfg["flag_fraction"], "status": "preliminary",
            "explanation": "Green pixels may be leaves, grass or crop residue (or a green object). This is a visual cue only; dried residue is not detected."}


# ------------------------------------------------------------------------------------------- main entry
def analyse_photo(data: bytes, region: Optional[tuple[float, float, float, float]] = None) -> dict:
    """Decodes safely (size, pixel count, real format) and analyses. Raises soil_color.ImageRejected with a user-safe message."""
    if len(data) > sc.MAX_BYTES:
        raise sc.ImageRejected(f"The photo is larger than {settings.soil_image_max_mb} MB.")
    img, mime = sc.decode(data)
    cfg = config()
    W, H = img.size
    work = img.copy(); work.thumbnail((cfg["segmentation"]["work_side"],) * 2)
    bgr = cv2.cvtColor(np.asarray(work), cv2.COLOR_RGB2BGR)
    mask, soil_frac = _soil_mask(bgr)

    # automatic area selection: if the user did not select an area and the soil occupies only part of the frame, analyse its bounding box
    auto_region = None
    if region is None and cfg["segmentation"]["min_soil_fraction_usable"] <= soil_frac < 0.80:
        ys, xs = np.where(mask)
        if len(xs):
            hh, ww = mask.shape
            x0, x1, y0, y1 = xs.min() / ww, (xs.max() + 1) / ww, ys.min() / hh, (ys.max() + 1) / hh
            if (x1 - x0) >= 0.15 and (y1 - y0) >= 0.15:
                auto_region = (round(float(x0), 4), round(float(y0), 4), round(float(x1 - x0), 4), round(float(y1 - y0), 4))
    base = sc.analyse(img, region or auto_region)

    # texture / aggregates on the soil-looking pixels (inside the analysed area when the farmer selected one)
    tex_bgr, tex_mask = bgr, mask
    if region:
        hh, ww = mask.shape; x, y, w, h = region
        sl = (slice(int(y * hh), int((y + h) * hh)), slice(int(x * ww), int((x + w) * ww)))
        tex_bgr, tex_mask = bgr[sl], np.ones(bgr[sl].shape[:2], bool)
    texture = _texture(tex_bgr, tex_mask)
    veg = _vegetation(bgr, mask)

    dc = base["detected_color"]
    cmap = cfg["category_map"][dc["category"]]
    visual = {"key": cmap["key"], "label": cmap["label"], "label_kn": cmap["kn"]}
    sandy = cfg["sandy_looking"]
    L, C = dc["lab"][0], float(np.hypot(dc["lab"][1], dc["lab"][2]))
    m = texture.get("metrics") or {}
    if dc["reliable"] and L >= sandy["min_L"] and C <= sandy["max_chroma"] and m.get("edge_density", 0) >= sandy["min_grain_edge_density"] and m.get("median_aggregate_area_frac", 1) <= sandy["max_median_aggregate_frac"]:
        visual = {"key": "sandy_looking_soil", "label": sandy["label"], "label_kn": sandy["kn"]}

    glare = float((np.asarray(work.convert("L")) > 235).mean())
    wet_cfg = cfg["wetness_cue"]
    wet = ("possible_wet_looking" if (glare >= wet_cfg["glare_fraction_min"] and L <= wet_cfg["max_L"]) else "no_clear_cue")

    warnings = list(base["image_quality"]["warnings"])
    if soil_frac < cfg["segmentation"]["min_soil_fraction_usable"]:
        warnings.append({"code": "little_soil_visible", "severity": "bad", "text": "Very little of the picture looks like soil. Fill the frame with soil and remove other objects."})
    elif soil_frac < cfg["segmentation"]["min_soil_fraction_ok"] and region is None:
        warnings.append({"code": "background_interference", "severity": "warn", "text": "Other objects or background take up much of the picture. Only the soil-looking area was analysed; crop to the soil for a better result."})
    if veg["possible_plant_material"]:
        warnings.append({"code": "plant_material_visible", "severity": "info", "text": "Green plant material is visible. Remove it or crop it out; it can distort the colour."})
    suitable = bool(dc["reliable"] and soil_frac >= cfg["segmentation"]["min_soil_fraction_usable"])

    return {
        "service_version": SERVICE_VERSION, "color_method": base["method"], "color_version": base["version"], "mime": mime, "image_size": [W, H],
        "detected_color": dc, "visual_category": visual, "color_features": base["color_features"],
        "segmentation": {"soil_fraction": round(soil_frac, 3), "auto_cropped": auto_region is not None, "analysed_region": base["analysis_region"],
                         "note": "Soil area is found by colour; it can be wrong on unusual backgrounds. Select the soil area manually if needed."},
        "surface_texture": texture, "plant_material": veg,
        "visible_wetness": {"cue": wet, "status": "preliminary", "explanation": "A glossy, dark surface may mean wet soil, but this is NOT a moisture measurement. Use a moisture sensor or oven-dry test."},
        "quality": {"level": base["image_quality"]["level"], "suitable_for_analysis": suitable, "warnings": warnings},
        "soil_type_model": ModelRegistry.status(),
    }
