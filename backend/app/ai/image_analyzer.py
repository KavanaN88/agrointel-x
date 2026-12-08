"""Photo handling for the assistant: validation and a cautious, labelled analysis.

Without a vision-capable LLM the only analysis is the existing colour measurement (services/crop_photo): shares of green / yellow / brown
pixels. It never names a disease, pest or deficiency. With LLM_VISION=true the images are also shown to the model under strict
instructions (observations vs possibilities; no definitive diagnosis). Images are analysed and discarded: only the analysis summary and a
SHA-256 are stored, never the picture."""
from __future__ import annotations

import base64
import hashlib

from ..services import crop_photo

MAX_IMAGES = 3
MAX_BYTES = crop_photo.MAX_BYTES
KINDS = ("crop", "leaf", "soil", "pest", "damage", "report")
MAGIC = (("image/jpeg", b"\xff\xd8\xff"), ("image/png", b"\x89PNG\r\n\x1a\n"))


class ImageError(ValueError):
    pass


def sniff(data: bytes) -> str:
    """The real type from the file's first bytes; the client's declared type is ignored."""
    for mime, sig in MAGIC:
        if data.startswith(sig):
            return mime
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    raise ImageError("Only JPEG, PNG or WebP photos are accepted.")


def prepare(items: list[tuple[str, bytes]]) -> list[dict]:
    """items: [(filename, bytes)] -> validated [{name, mime, sha256, b64, size}]."""
    if len(items) > MAX_IMAGES:
        raise ImageError(f"You can attach up to {MAX_IMAGES} photos at a time.")
    out = []
    for name, data in items:
        if not data:
            raise ImageError("An attached photo is empty.")
        if len(data) > MAX_BYTES:
            raise ImageError(f"A photo is larger than {MAX_BYTES // (1024 * 1024)} MB.")
        mime = sniff(data)
        out.append({"name": (name or "photo")[:80], "mime": mime, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                    "b64": base64.b64encode(data).decode(), "_raw": data})
    return out


def analyse(img: dict, kind: str = "crop") -> dict:
    """Colour measurement for plant photos. Soil photos and lab reports get no pixel analysis here (soil colour is a weak hint at best;
    reports belong in the Soil page's report reader)."""
    if kind in ("soil", "report"):
        return {"status": "not_analysed", "kind": kind}
    r = crop_photo.analyse(img["_raw"])
    r["kind"] = kind
    return r


def summary(res: dict, lg: str) -> str:
    kn = lg == "kn"
    st = res.get("status")
    if st == "ok":
        i = res["indicators"]
        if kn:
            return (f"ಫೋಟೋದ ಬಣ್ಣ ಅಳತೆ (ರೋಗನಿರ್ಣಯವಲ್ಲ): ಹಸಿರು {i['green_pct']}%, ಹಳದಿ {i['yellow_pct']}%, ಕಂದು {i['brown_pct']}%. "
                    "ಬೆಳಕು ಮತ್ತು ಕ್ಯಾಮೆರಾ ಬಣ್ಣವನ್ನು ಬದಲಿಸುತ್ತವೆ; ಇದು ಹತ್ತಿರದಿಂದ ನೋಡಲು ಸೂಚನೆ ಮಾತ್ರ.")
        return (f"Colour measurement of the photo (not a diagnosis): green {i['green_pct']}%, yellow {i['yellow_pct']}%, brown {i['brown_pct']}% of plant-coloured pixels. "
                "Light and camera change colour; this is a hint to look closer, not a finding.")
    if st == "no_plant_detected":
        return res["note"]["kn" if kn else "en"]
    if st == "not_analysed":
        return ("ಈ ರೀತಿಯ ಫೋಟೋವನ್ನು ಇಲ್ಲಿ ಅಳೆಯಲಾಗುವುದಿಲ್ಲ. ಮಣ್ಣಿನ ಬಣ್ಣ ಕೇವಲ ದುರ್ಬಲ ಸೂಚನೆ; ಪ್ರಯೋಗಾಲಯ ವರದಿಗಳನ್ನು ಮಣ್ಣು ಪುಟದಲ್ಲಿ ಅಪ್‌ಲೋಡ್ ಮಾಡಿ." if kn else
                "This kind of photo is not measured here. Soil colour is only a weak hint; upload lab reports on the Soil page.")
    return "ಫೋಟೋ ಓದಲಾಗಲಿಲ್ಲ." if kn else "The photo could not be read."
