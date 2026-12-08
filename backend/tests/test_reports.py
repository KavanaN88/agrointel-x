"""Farmer reports (validation, persistence, ownership) and the pre-planting rule. Needs PostgreSQL; skips otherwise."""
import datetime as dt

import pytest

from tests.test_advisor import client  # noqa: F401  (shared module-scoped fixture)
from tests.test_platform import POLY, _user


def _farm(client, h, days_ago=40):
    r = client.post("/api/farms", headers=h, json={"name": "R", "boundary": POLY, "crop_type": "rice", "irrigation_type": "canal",
                                                   "planting_date": str(dt.date.today() - dt.timedelta(days=days_ago))})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_report_saved_returned_and_persisted(client):
    h = _user(client); fid = _farm(client, h)
    r = client.post(f"/api/farms/{fid}/ground-reports", headers=h, json={"answers": {"leaf": "yellow", "area": "section", "note": " lower corner "}})
    assert r.status_code == 201
    j = r.json()
    assert j["id"] and j["status"] == "submitted" and j["created_at"] and j["answers"]["note"] == "lower corner"
    lst = client.get(f"/api/farms/{fid}/ground-reports", headers=h).json()
    assert [x["id"] for x in lst] == [j["id"]] and lst[0]["status"] == "submitted"


@pytest.mark.parametrize("answers", [{}, {"leaf": "green"}, {"leaf": "purple"}, {"wilting": "yes"}, {"note": "x" * 501}, {"kind": "other", "leaf": "yellow"}])
def test_invalid_reports_are_rejected_and_not_saved(client, answers):
    h = _user(client); fid = _farm(client, h)
    assert client.post(f"/api/farms/{fid}/ground-reports", headers=h, json={"answers": answers}).status_code == 422
    assert client.get(f"/api/farms/{fid}/ground-reports", headers=h).json() == []


def test_early_care_answers_saved(client):
    h = _user(client); fid = _farm(client, h)
    assert client.post(f"/api/farms/{fid}/ground-reports", headers=h, json={"answers": {"kind": "early_care", "water": "low", "growth": "slow", "rain": "no"}}).status_code == 201
    assert client.post(f"/api/farms/{fid}/ground-reports", headers=h, json={"answers": {"kind": "early_care"}}).status_code == 422


def test_other_farmers_cannot_read_or_write_reports(client):
    a, b = _user(client), _user(client); fid = _farm(client, a)
    assert client.post(f"/api/farms/{fid}/ground-reports", headers=b, json={"answers": {"leaf": "yellow"}}).status_code in (403, 404)
    assert client.get(f"/api/farms/{fid}/ground-reports", headers=b).status_code in (403, 404)


def test_pre_planting_image_is_not_current_crop_health(client):
    h = _user(client); fid = _farm(client, h, days_ago=-5)          # planting is 5 days in the future
    r = client.post(f"/api/farms/{fid}/monitor?mode=synthetic&scenario=healthy", headers=h)
    assert r.status_code in (200, 201, 202), r.text
    d = client.get(f"/api/farms/{fid}", headers=h).json()
    assert d["latest"] and d["latest"]["pre_planting"] is True        # an observation exists, captured before planting
    assert d["latest_valid"] is None
    adv = client.get(f"/api/farms/{fid}/advisor", headers=h).json()
    assert {c["key"]: c for c in adv["cards"]}["crop"]["status"] == "insufficient"


def test_post_planting_image_counts(client):
    h = _user(client); fid = _farm(client, h, days_ago=40)
    client.post(f"/api/farms/{fid}/monitor?mode=synthetic&scenario=healthy", headers=h)
    d = client.get(f"/api/farms/{fid}", headers=h).json()
    assert d["latest"]["pre_planting"] is False and d["latest_valid"] is not None
