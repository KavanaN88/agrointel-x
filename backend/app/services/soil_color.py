"""Visible soil-colour analysis from a photograph.

What this does: decodes and validates the image, removes shadows / blown-out pixels, finds the dominant colour clusters
(deterministic k-means) and reports RGB, HSV and CIELAB (D65) values, a coarse *visual* colour category, and an honest
image-quality assessment.

What this does NOT do: it does not measure fertility, pH, moisture or nutrients, and it does not match the Munsell soil
colour chart (that needs a calibrated reference under controlled light, which a phone photo does not provide). A colour
category is a description of the photo, never a soil-quality diagnosis."""
from __future__ import annotations

import hashlib
import io
import math
from typing import Optional

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

ANALYSIS_VERSION = "soilcolor-1.0"
ALLOWED_FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
from ..config import settings as _settings
MAX_BYTES = int(_settings.soil_image_max_mb) * 1024 * 1024
MAX_PIXELS = 25_000_000            # refuse decompression bombs
MIN_SIDE = 120
STORE_SIDE = 1600                  # stored image is re-encoded (EXIF/GPS stripped) at most this large
THUMB_SIDE = 320

Image.MAX_IMAGE_PIXELS = MAX_PIXELS


class ImageRejected(ValueError):
    """Raised for files that are not acceptable images. The message is safe to show to the user."""


# ------------------------------------------------------------------------------------------- colour maths
def _srgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    c = rgb / 255.0
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    m = np.array([[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750], [0.0193339, 0.1191920, 0.9503041]])
    xyz = lin @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 216 / 24389, np.cbrt(xyz), (24389 / 27 * xyz + 16) / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], axis=-1)


def _rgb_to_hsv(rgb: np.ndarray) -> tuple[float, float, float]:
    r, g, b = (rgb / 255.0).tolist()
    mx, mn = max(r, g, b), min(r, g, b)
    d = mx - mn
    h = 0.0 if d == 0 else (60 * (((g - b) / d) % 6) if mx == r else 60 * ((b - r) / d + 2) if mx == g else 60 * ((r - g) / d + 4))
    return round(h, 1), round(0 if mx == 0 else d / mx, 3), round(mx, 3)


def _hex(rgb) -> str:
    return "#%02X%02X%02X" % tuple(int(round(max(0, min(255, v)))) for v in rgb)


def delta_e(l1: np.ndarray, l2: np.ndarray) -> float:
    return float(np.linalg.norm(l1 - l2))


# ------------------------------------------------------------------------------------------- categories
CATEGORIES = {
    "black_very_dark": {"en": "Black / very dark", "kn": "ಕಪ್ಪು / ತುಂಬಾ ಗಾಢ"},
    "dark_brown": {"en": "Dark brown", "kn": "ಗಾಢ ಕಂದು"},
    "brown": {"en": "Brown", "kn": "ಕಂದು"},
    "reddish_brown": {"en": "Reddish brown", "kn": "ಕೆಂಪು ಮಿಶ್ರಿತ ಕಂದು"},
    "red": {"en": "Red", "kn": "ಕೆಂಪು"},
    "yellowish_brown": {"en": "Yellowish brown", "kn": "ಹಳದಿ ಮಿಶ್ರಿತ ಕಂದು"},
    "light_brown": {"en": "Light brown", "kn": "ತಿಳಿ ಕಂದು"},
    "gray": {"en": "Gray", "kn": "ಬೂದು"},
    "outside_soil_range": {"en": "Colour outside the usual soil range", "kn": "ಸಾಮಾನ್ಯ ಮಣ್ಣಿನ ಬಣ್ಣದ ಹೊರಗೆ"},
}
# Cautious wording on purpose: each line says what the colour MAY relate to and what it does NOT prove.
INTERPRETATION = {
    "black_very_dark": "Very dark soil can be associated with organic matter or with certain clay soils, but dark colour does not prove high fertility. A wet sample also looks darker.",
    "dark_brown": "Dark brown soil can be associated with organic matter in some soils. Dark colour does not prove high fertility or good drainage; measure organic carbon to know.",
    "brown": "Brown is a very common soil colour and on its own says little about fertility, pH or nutrients.",
    "reddish_brown": "Red and reddish-brown colour may reflect iron oxides. It does not tell you about nutrient availability, and such soils are often well drained but can be low in some nutrients; test to find out.",
    "red": "Red colour may reflect iron oxides, often in well-weathered, well-drained soils. It does not establish nutrient availability or pH.",
    "yellowish_brown": "Yellowish-brown colour can reflect hydrated iron oxides. It does not establish fertility, pH or drainage by itself.",
    "light_brown": "Light-coloured soil can have several causes (low organic matter, sandy texture, carbonates, a dry sample). It should not automatically be treated as infertile.",
    "gray": "Gray or mottled soil can sometimes indicate long periods of saturation or restricted drainage, but this needs local context and field checks (e.g. a pit to look for mottles). Gray can also come from carbonates or lighting.",
    "outside_soil_range": "The dominant colour is unusual for soil. Check that the photo shows soil, not a background, leaves, plastic or a coloured object.",
}


def classify(lab: np.ndarray) -> str:
    L, a, b = (float(v) for v in lab)
    C = math.hypot(a, b)
    h = math.degrees(math.atan2(b, a)) % 360
    if C > 60 or (C > 14 and not (15 <= h <= 110)):
        return "outside_soil_range"
    if L < 18:
        return "black_very_dark"
    if C < 5:
        return "gray"
    if h <= 54 and C >= 26:
        return "red" if (C >= 36 and L < 52) else "reddish_brown"
    if h >= 72 and C >= 28 and L >= 40:
        return "yellowish_brown"
    if L >= 58:
        return "light_brown"
    if L < 32:
        return "dark_brown"
    return "brown"


# ------------------------------------------------------------------------------------------- decoding
def decode(data: bytes, max_bytes: Optional[int] = None, min_side: Optional[int] = None) -> tuple[Image.Image, str]:
    """Validates size, decodes fully, rejects malformed files and unsupported formats. Returns an RGB image (EXIF rotation applied)."""
    if not data:
        raise ImageRejected("The file is empty.")
    limit = max_bytes or MAX_BYTES
    if len(data) > limit:
        raise ImageRejected(f"The image is larger than {limit // (1024 * 1024)} MB.")
    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt = probe.format
            if fmt not in ALLOWED_FORMATS:
                raise ImageRejected("Unsupported image type. Use JPG, PNG or WebP.")
            if probe.width * probe.height > MAX_PIXELS:
                raise ImageRejected("The image has too many pixels. Please use a smaller photo.")
            probe.verify()                                   # structural check
        img = Image.open(io.BytesIO(data)); img.load()       # full decode (verify() invalidates the first handle)
    except ImageRejected:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError, MemoryError):
        raise ImageRejected("The file could not be read as an image. It may be damaged or not an image.")
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        bg = Image.new("RGB", img.size, (255, 255, 255)); rgba = img.convert("RGBA"); bg.paste(rgba, mask=rgba.split()[3]); img = bg
    else:
        img = img.convert("RGB")
    need = min_side or MIN_SIDE
    if min(img.size) < need:
        raise ImageRejected(f"The image is too small (at least {need} pixels on each side).")
    return img, ALLOWED_FORMATS[fmt]


def reencode(img: Image.Image) -> tuple[bytes, bytes, tuple[int, int]]:
    """Stored copy: JPEG, metadata (EXIF/GPS) dropped, bounded size; plus a thumbnail."""
    full = img.copy(); full.thumbnail((STORE_SIDE, STORE_SIDE))
    buf = io.BytesIO(); full.save(buf, "JPEG", quality=85, optimize=True)
    th = img.copy(); th.thumbnail((THUMB_SIDE, THUMB_SIDE)); tb = io.BytesIO(); th.save(tb, "JPEG", quality=78)
    return buf.getvalue(), tb.getvalue(), full.size


# ------------------------------------------------------------------------------------------- analysis
def _kmeans(x: np.ndarray, k: int, iters: int = 14) -> tuple[np.ndarray, np.ndarray]:
    """Deterministic k-means in Lab: centres initialised at luminance quantiles, so the same photo always gives the same result."""
    order = np.argsort(x[:, 0])
    centres = np.array([x[order[int(q * (len(x) - 1))]] for q in np.linspace(0.15, 0.85, k)])
    lab = np.zeros(len(x), dtype=int)
    for _ in range(iters):
        d = ((x[:, None, :] - centres[None, :, :]) ** 2).sum(-1)
        lab = d.argmin(1)
        new = np.array([x[lab == i].mean(0) if (lab == i).any() else centres[i] for i in range(k)])
        if np.allclose(new, centres, atol=0.05):
            break
        centres = new
    return centres, lab


def analyse(img: Image.Image, region: Optional[tuple[float, float, float, float]] = None) -> dict:
    """region = (x, y, w, h) as fractions of the image: the part of the photo that shows the soil sample."""
    W, H = img.size
    rect = None
    if region:
        x, y, w, h = region
        if not (0 <= x < 1 and 0 <= y < 1 and 0 < w <= 1 and 0 < h <= 1 and x + w <= 1.0001 and y + h <= 1.0001) or w < 0.1 or h < 0.1:
            raise ImageRejected("The selected area is invalid or too small.")
        img = img.crop((int(x * W), int(y * H), int((x + w) * W), int((y + h) * H))); rect = [round(x, 4), round(y, 4), round(w, 4), round(h, 4)]
    else:                                                     # no selection: use the central 70 % (edges are usually background)
        x0, y0 = int(W * .15), int(H * .15); img = img.crop((x0, y0, W - x0, H - y0)); rect = [0.15, 0.15, 0.70, 0.70]
    small = img.copy(); small.thumbnail((400, 400))
    arr = np.asarray(small, dtype=np.float64)
    h_, w_ = arr.shape[:2]
    flat = arr.reshape(-1, 3)
    lum = flat @ np.array([0.2126, 0.7152, 0.0722])
    sat = (flat.max(1) - flat.min(1)) / np.maximum(flat.max(1), 1)

    shadow = lum < 14
    blown = (lum > 240) | ((lum > 215) & (sat < 0.08))        # sky, white card, specular glare
    keep = ~(shadow | blown)
    frac_keep = float(keep.mean())
    warnings: list[dict] = []

    def warn(code: str, text: str, severity: str = "warn"):
        warnings.append({"code": code, "text": text, "severity": severity})

    gray = lum.reshape(h_, w_)
    lap = gray[1:-1, 1:-1] * 4 - gray[:-2, 1:-1] - gray[2:, 1:-1] - gray[1:-1, :-2] - gray[1:-1, 2:]
    sharp = float(lap.var())
    mean_lum = float(lum.mean())

    if min(W, H) < 300:
        warn("low_resolution", "The photo has low resolution; fine detail and colour may be unreliable.")
    if sharp < 8:
        warn("blurry", "The photo looks blurry or very smooth. Retake it in focus.")
    if mean_lum < 30:
        warn("too_dark", "The photo is very dark (dark soil and under-exposure look alike). Retake it in diffuse daylight.", "bad")
    if mean_lum > 205:
        warn("too_bright", "The photo is very bright or washed out. Avoid direct sun and flash.", "bad")
    if float(shadow.mean()) > 0.25:
        warn("shadows", "Large shadowed areas were ignored. Shadows change the apparent colour.")
    if float((lum > 240).mean()) > 0.15:
        warn("glare", "Bright or glare areas were ignored. Avoid direct sun and shiny wet surfaces.")
    if frac_keep < 0.35:
        warn("few_usable_pixels", "Too few usable soil pixels remain after removing shadows and glare.", "bad")

    reliable = frac_keep >= 0.35 and not any(w["severity"] == "bad" for w in warnings)
    px = flat[keep] if keep.sum() >= 200 else flat
    if len(px) > 20000:
        px = px[np.linspace(0, len(px) - 1, 20000).astype(int)]
    labs = _srgb_to_lab(px)
    k = 3 if len(px) >= 600 else 1
    centres, assign = _kmeans(labs, k)
    sizes = np.array([(assign == i).sum() for i in range(k)], dtype=float) / len(px)
    order = np.argsort(-sizes)
    clusters = []
    for i in order:
        members = px[assign == i]
        mean_rgb = members.mean(0) if len(members) else np.array([0, 0, 0])
        lab = _srgb_to_lab(mean_rgb[None, :])[0]
        clusters.append({"fraction": round(float(sizes[i]), 3), "hex": _hex(mean_rgb), "rgb": [int(round(v)) for v in mean_rgb],
                         "lab": [round(float(v), 1) for v in lab], "category": classify(lab)})
    dom = clusters[0]
    dom_rgb = np.array(dom["rgb"], dtype=float); dom_lab = np.array(dom["lab"])
    hsv = _rgb_to_hsv(dom_rgb)
    cat = dom["category"]

    if cat == "outside_soil_range":
        warn("not_soil_colour", "The dominant colour is outside the usual soil range. Check that the photo shows soil.", "bad"); reliable = False
    spread = max((delta_e(np.array(c["lab"]), dom_lab) for c in clusters[1:] if c["fraction"] > 0.2), default=0.0)
    if spread > 22:
        warn("mixed_colours", "The sample contains clearly different colours (debris, stones, roots or background?). Use a more uniform, cleaned sample.")
    if dom["fraction"] < 0.45 and spread > 10:
        warn("no_dominant_colour", "No single colour dominates, so the dominant colour is less certain.")
    warn("unverified_calibration", "Colour was not calibrated against a reference card, so camera white balance and lighting can shift it. Treat the category as approximate.", "info")

    level = "poor" if not reliable else ("fair" if any(w["severity"] == "warn" for w in warnings) else "good")
    return {
        "detected_color": {"category": cat, "label": CATEGORIES[cat], "hex": dom["hex"], "rgb": dom["rgb"], "hsv": {"h": hsv[0], "s": hsv[1], "v": hsv[2]},
                           "lab": dom["lab"], "interpretation": INTERPRETATION[cat], "reliable": reliable,
                           "munsell": {"status": "not_performed", "reason": "Munsell matching needs a calibrated reference and controlled lighting; a single phone photo cannot support it."},
                           "kind": "visual_color_classification"},
        "color_features": {"clusters": clusters, "mean_luminance": round(mean_lum, 1), "mean_saturation": round(float(sat.mean()), 3),
                           "sharpness": round(sharp, 1), "usable_pixel_fraction": round(frac_keep, 3), "analysed_pixels": int(len(px))},
        "image_quality": {"level": level, "reliable_for_color": reliable, "warnings": warnings, "image_size": [W, H]},
        "analysis_region": rect, "method": "kmeans-lab-d65", "version": ANALYSIS_VERSION,
    }


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
