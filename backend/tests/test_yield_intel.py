"""Harvest & Yield Intelligence: unit normalisation, productivity, edit/delete, filters, summary and honest insights. Needs PostgreSQL."""
import datetime as dt

import pytest

from app.services import yield_intel as yi
from tests.test_advisor import client  # noqa: F401
from tests.test_platform import POLY, _user


# ---- pure arithmetic ---------------------------------------------------------------------------------------------
def test_unit_conversion_is_exact():
    assert yi.to_kg(25, "quintal") == 2500 and yi.to_kg(1.5, "tonne") == 1500 and yi.to_kg(40, "kg") == 40
    for bad in [(0, "kg"), (-3, "kg"), (5, "bag"), (float("nan"), "kg")]:
        with pytest.raises(yi.BadQuantity):
            yi.to_kg(*bad)


def test_season_type_and_acres():
    assert [yi.season_type(x) for x in ("Kharif 2025", " rabi", "ZAID 24", "Summer", None)] == ["kharif", "rabi", "zaid", "other", "other"]
    assert round(yi.per_acre(4000), 1) == 1618.7


def _row(kg, ha, day, crop="rice", season="Kharif 2025", farm="f1"):
    return {"production_kg": kg, "area_ha": ha, "harvest_date": dt.date.fromisoformat(day), "crop_type": crop, "season": season, "farm_id": farm, "farm_name": farm}


def test_average_is_area_weighted_not_mean_of_ratios():
    s = yi.summary([_row(1000, 1, "2025-01-01"), _row(100, 0.1, "2025-06-01", season="Rabi")])
    assert s["avg_yield_kg_ha"] == 1000.0 and s["total_kg"] == 1100 and s["records"] == 2
    assert [g["key"] for g in s["by_season"]] == ["kharif", "rabi"]
    s2 = yi.summary([_row(4000, 1, "2025-01-01"), _row(200, 0.1, "2025-06-01")])          # 4000 and 2000 kg/ha -> weighted 3818.2, not 3000
    assert s2["avg_yield_kg_ha"] == round(4200 / 1.1, 1)


def test_insights_only_when_comparable():
    assert yi.insights([])[0]["code"] == "start"
    assert [i["code"] for i in yi.insights([_row(1000, 1, "2025-01-01")])] == ["need_more", "limits"]
    base = [_row(1000, 1, "2024-10-01")]
    assert yi.insights(base + [_row(1030, 1, "2025-10-01")])[0]["code"] == "similar"
    up = yi.insights(base + [_row(1300, 1, "2025-10-01")])[0]; assert up["code"] == "higher" and up["pct"] == 30.0
    assert yi.insights(base + [_row(700, 1, "2025-10-01")])[0]["code"] == "lower"
    other = yi.insights([_row(1000, 1, "2024-10-01", crop="rice"), _row(3000, 1, "2025-10-01", crop="ragi")])
    assert other[0]["code"] == "need_more"                                                   # different crops are never compared
    r3 = yi.insights([_row(1000, 1, "2023-10-01"), _row(1200, 1, "2024-10-01"), _row(1500, 1, "2025-10-01")])
    assert "rising3" in [i["code"] for i in r3]
    flat = yi.insights([_row(1000, 1, "2023-10-01"), _row(1500, 1, "2024-10-01"), _row(1400, 1, "2025-10-01")])
    assert "rising3" not in [i["code"] for i in flat]


# ---- API ---------------------------------------------------------------------------------------------------------
def _farm(client, h, name="F", crop="rice"):
    r = client.post("/api/farms", headers=h, json={"name": name, "boundary": POLY, "crop_type": crop, "irrigation_type": "rainfed", "planting_date": str(dt.date.today() - dt.timedelta(days=200))})
    assert r.status_code == 201, r.text
    return r.json()["id"], r.json()["area_ha"]


def _post(client, h, fid, **kw):
    body = {"farm_id": fid, "crop_type": "rice", "season": "Kharif 2025", "harvest_date": "2025-11-20", "quantity": 25, "unit": "quintal", **kw}
    return client.post("/api/yield-records", headers=h, json={k: v for k, v in body.items() if v is not None})


def test_save_quintals_normalises_and_uses_farm_area(client):
    h = _user(client); fid, area = _farm(client, h)
    r = _post(client, h, fid); assert r.status_code == 201, r.text
    assert r.json()["production_kg"] == 2500 and r.json()["area_ha"] == area
    row = client.get("/api/yield-records", headers=h).json()[0]
    assert row["entered_quantity"] == 25 and row["entered_unit"] == "quintal" and row["production_kg"] == 2500
    assert row["yield_kg_ha"] == round(2500 / area, 1) and row["yield_kg_acre"] == round(2500 / area / 2.47105381, 1)
    assert client.get("/api/yield-records", headers=h).json()[0]["id"] == row["id"]       # persists across requests


def test_legacy_shape_still_works(client):
    h = _user(client); fid, area = _farm(client, h)
    r = client.post("/api/yield-records", headers=h, json={"farm_id": fid, "crop_type": "rice", "season": "Rabi 2025", "harvest_date": "2025-03-01", "area_ha": 2, "production_kg": 6000})
    assert r.status_code == 201 and r.json()["yield_kg_ha"] == 3000.0
    assert client.get("/api/yield-records", headers=h).json()[0]["entered_unit"] is None


@pytest.mark.parametrize("kw", [dict(quantity=0), dict(quantity=-5), dict(unit="bag"), dict(unit=None), dict(harvest_date="2999-01-01"), dict(quantity=9e8, unit="tonne")])
def test_invalid_harvests_rejected(client, kw):
    h = _user(client); fid, _ = _farm(client, h)
    assert _post(client, h, fid, **kw).status_code == 422
    assert client.get("/api/yield-records", headers=h).json() == []


def test_both_or_neither_quantity_forms_rejected(client):
    h = _user(client); fid, _ = _farm(client, h)
    base = {"farm_id": fid, "crop_type": "rice", "season": "Kharif 2025", "harvest_date": "2025-11-20"}
    assert client.post("/api/yield-records", headers=h, json=base).status_code == 422
    assert client.post("/api/yield-records", headers=h, json={**base, "quantity": 5, "unit": "kg", "production_kg": 5}).status_code == 422


def test_duplicate_submission_blocked(client):
    h = _user(client); fid, _ = _farm(client, h)
    assert _post(client, h, fid).status_code == 201
    assert _post(client, h, fid).status_code == 409
    assert _post(client, h, fid, quantity=26).status_code == 201
    assert len(client.get("/api/yield-records", headers=h).json()) == 2


def test_edit_and_delete(client):
    h = _user(client); fid, area = _farm(client, h)
    rid = _post(client, h, fid).json()["id"]
    r = client.put(f"/api/yield-records/{rid}", headers=h, json={"farm_id": fid, "crop_type": "rice", "season": "Kharif 2025", "harvest_date": "2025-11-21", "quantity": 3, "unit": "tonne", "notes": "second look"})
    assert r.status_code == 200 and r.json()["production_kg"] == 3000
    row = client.get("/api/yield-records", headers=h).json()[0]
    assert row["production_kg"] == 3000 and row["entered_unit"] == "tonne" and row["notes"] == "second look" and row["area_ha"] == area
    other, _ = _farm(client, h, "Other")
    assert client.put(f"/api/yield-records/{rid}", headers=h, json={"farm_id": other, "crop_type": "rice", "season": "x1", "harvest_date": "2025-11-21", "quantity": 1, "unit": "kg"}).status_code == 422
    assert client.delete(f"/api/yield-records/{rid}", headers=h).status_code == 204
    assert client.get("/api/yield-records", headers=h).json() == []
    assert client.delete(f"/api/yield-records/{rid}", headers=h).status_code == 404


def test_other_farmer_cannot_touch_records(client):
    h1 = _user(client); h2 = _user(client); f1, _ = _farm(client, h1); f2, _ = _farm(client, h2)
    rid = _post(client, h1, f1).json()["id"]
    assert _post(client, h2, f1).status_code == 404
    assert client.get("/api/yield-records", headers=h2).json() == []
    assert client.put(f"/api/yield-records/{rid}", headers=h2, json={"farm_id": f2, "crop_type": "rice", "season": "x1", "harvest_date": "2025-11-21", "quantity": 1, "unit": "kg"}).status_code == 404
    assert client.delete(f"/api/yield-records/{rid}", headers=h2).status_code == 404
    assert client.get("/api/analytics/yield-summary", headers=h2).json()["records"] == 0


def test_filters_and_summary(client):
    h = _user(client); f1, a1 = _farm(client, h, "A"); f2, a2 = _farm(client, h, "B", "ragi")
    _post(client, h, f1, quantity=20, harvest_date="2024-11-10", season="Kharif 2024")
    _post(client, h, f1, quantity=30, harvest_date="2025-03-10", season="Rabi 2025")
    _post(client, h, f2, crop_type="ragi", quantity=500, unit="kg", harvest_date="2025-12-01", season="Kharif 2025")
    g = lambda q: client.get("/api/yield-records?" + q, headers=h).json()
    assert len(g("")) == 3 and len(g("season=kharif")) == 2 and len(g("season=rabi")) == 1 and len(g("crop=ragi")) == 1 and len(g(f"farm_id={f1}")) == 2
    assert len(g("year_from=2025&year_to=2025")) == 2 and g("season=other") == []
    assert client.get("/api/yield-records?season=winter", headers=h).status_code == 422
    s = client.get(f"/api/analytics/yield-summary?farm_id={f1}", headers=h).json()
    assert s["records"] == 2 and s["total_kg"] == 5000 and s["avg_yield_kg_ha"] == round(5000 / (2 * a1), 1)
    assert {x["key"] for x in s["by_season"]} == {"kharif", "rabi"} and [t["date"] for t in s["timeline"]] == ["2024-11-10", "2025-03-10"]
    assert s["insights"][0]["code"] in ("higher", "lower", "similar") and s["insights"][0]["different_season"] is True
    allv = client.get("/api/analytics/yield-summary", headers=h).json()
    assert {x["name"] for x in allv["by_farm"]} == {"A", "B"} and {x["key"] for x in allv["by_crop"]} == {"rice", "ragi"}


def test_no_fabricated_prediction(client):
    h = _user(client); fid, _ = _farm(client, h)
    s = client.get("/api/analytics/yield-summary", headers=h).json()
    assert s["records"] == 0 and s["avg_yield_kg_ha"] is None and s["insights"] == [{"code": "start"}]
    assert s["model"]["status"] == "not_configured"
    assert not any(k in s for k in ("predicted_kg", "prediction", "forecast"))
    b = client.get("/api/analytics/yield-baseline", headers=h).json()
    assert b["model"]["status"] == "not_configured" and b["by_crop"] == {}
