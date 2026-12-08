import cv2
import numpy as np

from app.services import crop_photo


def _png(bgr):
    return cv2.imencode(".png", bgr)[1].tobytes()


def test_green_leaf_has_no_concern_and_never_names_a_disease():
    r = crop_photo.analyse(_png(np.full((100, 100, 3), (40, 160, 50), np.uint8)))
    assert r["status"] == "ok" and r["indicators"]["green_pct"] > 90 and r["level"] == "no_visible_colour_concern"
    assert r["disease_model_installed"] is False and "disease" not in r["model"].replace("none", "")


def test_yellow_leaf_says_look_closer_only():
    r = crop_photo.analyse(_png(np.full((100, 100, 3), (30, 200, 220), np.uint8)))      # BGR yellow
    assert r["level"] == "look_closer" and r["indicators"]["yellow_pct"] > 80


def test_non_plant_and_bad_input():
    assert crop_photo.analyse(_png(np.full((50, 50, 3), 128, np.uint8)))["status"] == "no_plant_detected"
    assert crop_photo.analyse(b"not an image")["status"] == "invalid_image"
