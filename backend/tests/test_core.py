from datetime import date, timedelta

from app.domain import expected_ndvi
from app.security import hash_password, verify_password, password_problems, create_access_token, decode_access_token
from app.services import anomaly


def test_argon2_roundtrip():
    h = hash_password("Farm@1234")
    assert h.startswith("$argon2id$") and verify_password("Farm@1234", h) and not verify_password("x", h)


def test_password_rules():
    assert password_problems("abc") and not password_problems("Farm@1234")


def test_jwt():
    t = create_access_token("u1", "farmer", "s1")
    assert decode_access_token(t)["sid"] == "s1" and decode_access_token(t + "x") is None


def test_expected_curve_rises():
    assert expected_ndvi("rice", 60) > expected_ndvi("rice", 10)


def test_state_machine_new_then_resolved():
    farm = {"crop_type": "rice", "healthy_threshold": .8, "moderate_threshold": .55, "irrigation_type": "rainfed"}
    wx = {"rain14": 0, "rain30": 0, "tmax7": 34, "tmean7": 28, "heat_days14": 4, "longest_dry": 14, "days": 30, "has_data": True}
    st = {"state": "NONE", "streak": 0, "calm_count": 0, "last_score": 0, "alert_sent": False, "last_alert_severity": None}
    bad = {"ndvi_mean": .3, "expected_ndvi": .7, "pct_stress": 60, "quality_score": .95, "ndvi_std": .1}
    r = anomaly.evaluate(farm, bad, .65, 5, st, wx)
    assert r["meaningful"] and r["anomaly_state"] == "NEW" and r["severity"] >= 2 and sum(r["factors"].values()) == 100
    good = {"ndvi_mean": .7, "expected_ndvi": .7, "pct_stress": 0, "quality_score": .95, "ndvi_std": .05}
    st2 = {**st, "state": "NEW", "last_score": r["score"], "alert_sent": True}
    r2 = anomaly.evaluate(farm, good, .3, 5, st2, wx)
    assert r2["anomaly_state"] == "IMPROVING"
