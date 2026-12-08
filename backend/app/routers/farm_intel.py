"""AI Farm Intelligence (farmer-facing). One call returns the decisions, timeline, irrigation, weather, crop, soil, yield and activity
for a farm the signed-in farmer owns. The decisions come from services/farm_brain.py (rules over stored evidence); nothing is invented.
Viewing the page also (a) syncs weather advisories into the farmer's alerts, de-duplicated, and (b) records that the decision-support
agent ran, so the technical monitor shows real executions."""
from __future__ import annotations

import datetime as dt
import re
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..audit import audit
from ..config import settings
from ..db import jsonb, q_all, q_exec, q_one
from ..deps import current_user, own_farm, rate_limit
from ..services import farm_brain, forecast as fcs, weather_alerts

router = APIRouter(prefix="/api/farm-intel", tags=["farm-intelligence"])
KEY_RE = re.compile(r"^[a-z_]{3,30}(:[0-9A-Za-z_\-]{1,30}){0,2}$")


def tech_roles() -> set[str]:
    return {r.strip() for r in settings.tech_monitor_roles.split(",") if r.strip()}


@router.get("/access")
def access(user: dict = Depends(current_user)):
    """Whether this account may open Technical monitoring. The server enforces it on /api/intelligence/*; this only lets the menu hide the link."""
    return {"technical_monitoring": user["role"] in tech_roles(), "role": user["role"]}


@router.get("/farms/{farm_id}")
def dashboard(farm: dict = Depends(own_farm), _: dict = Depends(rate_limit("farm-intel", 30))):
    out = farm_brain.build(farm)
    ctx_fc_ok = out["weather"].get("status") == "ok"
    sync = None
    if ctx_fc_ok:
        c = q_one("SELECT ST_Y(ST_Centroid(boundary)) AS lat, ST_X(ST_Centroid(boundary)) AS lng FROM farms WHERE id=%s", (str(farm["id"]),))
        sync = weather_alerts.sync(farm, fcs.forecast(c["lat"], c["lng"]))          # cached forecast; de-duplicated; resolves cleared advisories
    farm_brain.record_decision(farm, out, sync, "page")
    out["alert_sync"] = sync
    return out


class ActionIn(BaseModel):
    key: str = Field(min_length=3, max_length=80)
    status: Literal["completed", "snoozed", "dismissed", "pending"]
    note: Optional[str] = Field(None, max_length=300)


@router.post("/farms/{farm_id}/actions")
def set_action(body: ActionIn, request: Request, farm: dict = Depends(own_farm), user: dict = Depends(rate_limit("farm-action", 60))):
    """Records what the FARMER says they did. 'completed' is not verified. 'pending' re-opens an action. Keys must belong to a current recommendation."""
    if not KEY_RE.match(body.key):
        raise HTTPException(422, "Unknown action")
    fid = str(farm["id"])
    if body.status == "pending":
        q_exec("DELETE FROM farm_actions WHERE farm_id=%s AND action_key=%s", (fid, body.key))
        return {"key": body.key, "status": "pending"}
    ctx = farm_brain.gather(farm)
    dec = farm_brain.decide(ctx)
    cand = next((c for c in dec["actions"] + dec["snoozed"] + dec["completed"] if c["key"] == body.key), None)
    title = cand["title"] if cand else None
    if not cand:                                               # may be a dismissed one being changed
        title = next((d["title"] for d in dec["dismissed"] if d["key"] == body.key), None)
    if not title:
        raise HTTPException(404, "This recommendation is no longer current")
    until = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=farm_brain.SNOOZE_HOURS) if body.status == "snoozed" else None
    q_exec("""INSERT INTO farm_actions (farm_id, user_id, action_key, code, title, status, snoozed_until, note) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
              ON CONFLICT (farm_id, action_key) DO UPDATE SET status=EXCLUDED.status, snoozed_until=EXCLUDED.snoozed_until, note=EXCLUDED.note, updated_at=now()""",
           (fid, user["id"], body.key, body.key.split(":")[0], jsonb(title), body.status, until, (body.note or "").strip() or None))
    audit("farm_action", user["id"], request, farm_id=fid, key=body.key, status=body.status)
    return {"key": body.key, "status": body.status, "snoozed_until": until, "verified": False}
