from app.services import irrigation as ir

DAILY = [{"rain_mm": 0, "et0_mm": 5.0}] * 7


def test_et_based_not_fixed_quantity():
    a = ir.compute("maize", "vegetative", DAILY, "drip", 1.0)
    b = ir.compute("maize", "reproductive", DAILY, "drip", 1.0)
    assert a["etc_mm"] == round(0.85 * 35, 1) and b["etc_mm"] > a["etc_mm"]          # Kc changes with stage
    assert abs(a["litres"] - a["net_need_mm"] / 0.9 * 10000) < 1000


def test_rain_reduces_need_and_delays():
    wet = [{"rain_mm": 20, "et0_mm": 5.0}] * 7
    r = ir.compute("maize", "vegetative", wet, "drip", 1.0)
    assert r["net_need_mm"] == 0 and r["advice"] == "not_needed"
    d = ir.compute("maize", "vegetative", [{"rain_mm": 16, "et0_mm": 12.0}] * 3 + [{"rain_mm": 0, "et0_mm": 12.0}] * 4, "drip", 1.0)
    assert d["advice"] == "delay"


def test_rainfed_gives_no_volume_and_missing_data_is_not_faked():
    assert ir.compute("rice", "vegetative", DAILY, "rainfed", 2.0)["litres"] is None
    r = ir.compute("rice", "vegetative", [], "drip", 2.0)
    assert r["status"] == "insufficient_data" and "litres" not in r


def test_moisture_changes_confidence_and_advice():
    assert ir.compute("maize", "vegetative", DAILY, "canal", 1.0)["confidence"] == "low"
    m = ir.compute("maize", "vegetative", DAILY, "canal", 1.0, 20.0, "sensor")
    assert m["confidence"] == "moderate" and m["advice"] == "irrigate_soon"
    assert ir.compute("maize", "vegetative", DAILY, "canal", 1.0, 70.0, "sensor")["advice"] == "not_needed"
