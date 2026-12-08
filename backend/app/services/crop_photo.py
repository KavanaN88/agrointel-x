"""Crop photo check: measurable colour indicators only.

HONESTY: no trained disease or pest model is installed (see TRAINING.md). This module measures what a pixel count can measure:
the share of green, yellow, brown and dark-spot pixels in the photo. It NEVER names a disease or a pest. Colour depends on light,
camera and background, so these are hints to look closer, not a diagnosis."""
from __future__ import annotations

import cv2
import numpy as np

MAX_BYTES = 8 * 1024 * 1024


def analyse(data: bytes) -> dict:
    arr = np.frombuffer(data, np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR) if arr.size else None
    if img is None:
        return {"status": "invalid_image"}
    h, w = img.shape[:2]
    s = 400 / max(h, w)
    if s < 1:
        img = cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    H, S, V = hsv[..., 0].astype(int), hsv[..., 1].astype(int), hsv[..., 2].astype(int)     # OpenCV hue 0-179
    colourful = (S >= 50) & (V >= 50)
    green = colourful & (H >= 35) & (H <= 85)
    yellow = colourful & (H >= 20) & (H < 35)
    brown = (S >= 50) & (V >= 40) & (H >= 8) & (H < 20)
    dark = V < 45
    n = H.size
    plant = int((green | yellow | brown).sum())
    if plant < 0.05 * n:
        return {"status": "no_plant_detected", "pixels": n,
                "note": {"en": "Very little leaf colour was found. Take a closer, well-lit photo of leaves.",
                         "kn": "ಎಲೆಯ ಬಣ್ಣ ಬಹಳ ಕಡಿಮೆ ಕಂಡುಬಂದಿದೆ. ಎಲೆಗಳ ಹತ್ತಿರದ, ಚೆನ್ನಾಗಿ ಬೆಳಕಿರುವ ಫೋಟೋ ತೆಗೆಯಿರಿ."}}
    pct = lambda m: round(100 * int(m.sum()) / plant, 1)
    ind = {"green_pct": pct(green), "yellow_pct": pct(yellow), "brown_pct": pct(brown),
           "dark_spot_pct_of_image": round(100 * int(dark.sum()) / n, 1)}
    watch = ind["yellow_pct"] >= 20 or ind["brown_pct"] >= 15
    return {"status": "ok", "indicators": ind, "level": "look_closer" if watch else "no_visible_colour_concern",
            "model": "none (pixel colour fractions only)", "disease_model_installed": False,
            "note": {"en": ("A large share of the leaf colour is yellow or brown. This can have many causes (water, nutrients, age, "
                            "pests, disease). Walk the field and look at the leaves; ask your agriculture officer if unsure.") if watch else
                           "No strong yellow or brown share was measured in this photo. This does not rule out disease or pests.",
                     "kn": ("ಎಲೆಯ ಬಣ್ಣದಲ್ಲಿ ಹಳದಿ ಅಥವಾ ಕಂದು ಪ್ರಮಾಣ ಹೆಚ್ಚು ಇದೆ. ನೀರು, ಪೋಷಕಾಂಶ, ವಯಸ್ಸು, ಕೀಟ ಅಥವಾ ರೋಗ ಸೇರಿದಂತೆ ಹಲವು ಕಾರಣಗಳಿರಬಹುದು. "
                            "ಹೊಲದಲ್ಲಿ ಎಲೆಗಳನ್ನು ಪರಿಶೀಲಿಸಿ; ಅನುಮಾನವಿದ್ದರೆ ಕೃಷಿ ಅಧಿಕಾರಿಯನ್ನು ಕೇಳಿ.") if watch else
                           "ಈ ಫೋಟೋದಲ್ಲಿ ಹಳದಿ ಅಥವಾ ಕಂದು ಬಣ್ಣದ ಹೆಚ್ಚಿನ ಪ್ರಮಾಣ ಕಂಡುಬಂದಿಲ್ಲ. ಇದರಿಂದ ರೋಗ ಅಥವಾ ಕೀಟ ಇಲ್ಲ ಎಂದು ಹೇಳಲಾಗದು."}}
