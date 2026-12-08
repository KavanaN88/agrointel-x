"""Visible soil-SURFACE screening from one photograph (OpenCV + NumPy).

Screens three things that can be seen: thin dark crack-like lines, compact coarse fragments (stones / gravel / hard clods) and
pale or whitish patches. It reports how much of each is VISIBLE ("none seen / few / some / many") and nothing more.

It does NOT detect or diagnose: surface crusting, erosion, exposed roots, standing water, compaction, drainage, salinity or
nutrients. Those are listed in `not_screened` so the farmer is never told "nothing found" for something that was never checked.
This is a rule-based prototype. Its thresholds (data/soil_surface_config.json) are unvalidated heuristics and no trained model is
used. Output is labelled accordingly and is never an exact percentage of anything agronomic."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

VERSION = "soil-surface-0.1-prototype"
CONFIG_PATH = Path(__file__).resolve().parents[1] / "data" / "soil_surface_config.json"
LEVELS = ["none_seen", "few", "some", "many"]
NOT_SCREENED = ["surface_crust", "erosion", "exposed_roots", "standing_water", "compaction", "drainage", "salinity", "nutrients"]


@lru_cache
def config() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def _level(v: float, few_max: float, some_max: float) -> str:
    if v <= 0:
        return "none_seen"
    return "few" if v <= few_max else "some" if v <= some_max else "many"


def _cracks(gray: np.ndarray, mask: np.ndarray, cfg: dict) -> dict:
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (cfg["blackhat_kernel"],) * 2)
    bh = cv2.morphologyEx(cv2.GaussianBlur(gray, (3, 3), 0), cv2.MORPH_BLACKHAT, k)
    thr = ((bh >= cfg["min_contrast"]) & mask).astype(np.uint8) * 255
    thr = cv2.morphologyEx(thr, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(thr, 8)
    side = max(gray.shape)
    dist = cv2.distanceTransform(thr, cv2.DIST_L2, 3)
    area = 0; count = 0
    for i in range(1, n):
        x, y, w, h, a = (int(v) for v in stats[i])
        if a < 25:
            continue
        reach = float(np.hypot(w, h))                       # how far the line stretches across the picture
        thick = 2.0 * float(dist[labels == i].max())        # its widest point; real cracks are thin, stones and shadows are not
        if reach >= cfg["min_length_frac"] * side and thick <= cfg["max_thickness_px"] and a / reach <= cfg["max_thickness_px"]:
            area += a; count += 1
    frac = area / max(int(mask.sum()), 1)
    return {"level": _level(frac if count else 0, cfg["few_max"], cfg["some_max"]), "metrics": {"line_count": count, "area_fraction": round(frac, 4)}}


def _fragments(L: np.ndarray, mask: np.ndarray, cfg: dict) -> dict:
    bg = cv2.medianBlur(np.clip(L * 255 / 100, 0, 255).astype(np.uint8), cfg["bg_median_kernel"]).astype(np.float32) * 100 / 255
    diff = np.abs(L - bg)
    m = ((diff >= cfg["min_diff_L"]) & mask).astype(np.uint8) * 255
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    total = float(mask.sum())
    cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    count = 0; area_sum = 0.0
    for c in cnts:
        a = cv2.contourArea(c)
        if not (cfg["min_area_frac"] * total <= a <= cfg["max_area_frac"] * total):
            continue
        hull = cv2.contourArea(cv2.convexHull(c))
        if hull > 0 and a / hull >= cfg["min_solidity"]:
            count += 1; area_sum += a
    lvl = "none_seen" if count == 0 else "few" if count <= cfg["few_max_count"] else "some" if count <= cfg["some_max_count"] else "many"
    return {"level": lvl, "metrics": {"count": count, "area_fraction": round(area_sum / max(total, 1), 4)}}


def _pale(L: np.ndarray, chroma: np.ndarray, mask: np.ndarray, cfg: dict) -> dict:
    med = float(np.median(L[mask]))
    m = ((L >= med + cfg["delta_L_min"]) & (chroma <= cfg["max_chroma"]) & mask).astype(np.uint8) * 255
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    total = float(mask.sum())
    n, _, stats, _ = cv2.connectedComponentsWithStats(m, 8)
    area = sum(int(stats[i, cv2.CC_STAT_AREA]) for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] >= cfg["min_area_frac"] * total)
    frac = area / max(total, 1)
    return {"level": _level(frac, cfg["few_max"], cfg["some_max"]), "metrics": {"area_fraction": round(frac, 4)}}


def screen(bgr: np.ndarray, mask: np.ndarray) -> dict:
    """bgr: working-size image; mask: boolean soil mask (same shape). Returns indeterminate features when too little soil is visible."""
    cfg = config()
    if int(mask.sum()) < cfg["min_mask_pixels"]:
        feats = {k: {"level": "indeterminate", "metrics": {}} for k in ("cracks", "coarse_fragments", "pale_patches")}
    else:
        lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
        L = lab[..., 0] * 100.0 / 255.0
        chroma = np.hypot(lab[..., 1] - 128.0, lab[..., 2] - 128.0)
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        feats = {"cracks": _cracks(gray, mask, cfg["cracks"]), "coarse_fragments": _fragments(L, mask, cfg["coarse_fragments"]), "pale_patches": _pale(L, chroma, mask, cfg["pale_patches"])}
    return {"version": VERSION, "status": "prototype_unvalidated", "features": feats, "not_screened": NOT_SCREENED,
            "note": "Rule-based prototype with unvalidated thresholds. It reports what is visible in this one photo, not a soil diagnosis."}
