"""Farm Advisor API: advisory, irrigation, ESP32 sensors, crop-photo check and the PDF report. Every route is scoped to the signed-in farmer."""
from __future__ import annotations

import hashlib
import hmac
import secrets
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, Field

from ..audit import audit
from ..cloud import files as cfiles
from ..db import jsonb, q_all, q_exec, q_one
from ..deps import current_user, own_farm, rate_limit
from ..services import advisor, crop_photo, forecast as fcs, report_pdf, weather_alerts

router = APIRouter(prefix="/api", tags=["advisor"])


def _centre(fid) -> tuple[float, float]:
    c = q_one("SELECT ST_Y(ST_Centroid(boundary)) AS lat, ST_X(ST_Centroid(boundary)) AS lng FROM farms WHERE id=%s", (str(fid),))
    return c["lat"], c["lng"]


@router.get("/farms/{farm_id}/advisor")
def get_advisor(farm: dict = Depends(own_farm), _: dict = Depends(rate_limit("advisor", 30))):
    out = advisor.build(farm)
    lat, lng = _centre(farm["id"])
    out["alert_sync"] = weather_alerts.sync(farm, fcs.forecast(lat, lng))       # de-duplicated; resolves cleared advisories
    return out


# ---------------------------------------------------------------- sensors
class DeviceIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)


class ReadingIn(BaseModel):
    soil_moisture_pct: Optional[float] = Field(None, ge=0, le=100)
    soil_temp_c: Optional[float] = Field(None, ge=-10, le=70)
    air_temp_c: Optional[float] = Field(None, ge=-20, le=60)
    humidity_pct: Optional[float] = Field(None, ge=0, le=100)
    ph: Optional[float] = Field(None, ge=3, le=10)


def _hash(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()


@router.post("/farms/{farm_id}/sensors", status_code=201)
def add_device(body: DeviceIn, request: Request, farm: dict = Depends(own_farm), user: dict = Depends(current_user)):
    if q_one("SELECT count(*) AS n FROM sensor_devices WHERE farm_id=%s", (str(farm["id"]),))["n"] >= 5:
        raise HTTPException(409, "At most 5 devices per farm")
    tok = "agx_" + secrets.token_urlsafe(24)
    row = q_one("INSERT INTO sensor_devices (user_id, farm_id, name, token_hash) VALUES (%s,%s,%s,%s) RETURNING id",
                (user["id"], str(farm["id"]), body.name.strip(), _hash(tok)))
    audit("sensor_created", user["id"], request, farm_id=str(farm["id"]))
    return {"id": str(row["id"]), "name": body.name.strip(), "token": tok,
            "note": "Copy this token into the ESP32 now. It is shown once and only its hash is stored."}


@router.get("/farms/{farm_id}/sensors")
def list_devices(farm: dict = Depends(own_farm)):
    return q_all("SELECT id, name, last_seen_at, created_at FROM sensor_devices WHERE farm_id=%s ORDER BY created_at", (str(farm["id"]),))


@router.delete("/sensors/{device_id}", status_code=204)
def delete_device(device_id: UUID, user: dict = Depends(current_user)):
    q_exec("DELETE FROM sensor_devices WHERE id=%s AND user_id=%s", (str(device_id), user["id"]))


@router.get("/farms/{farm_id}/sensors/readings")
def readings(farm: dict = Depends(own_farm), limit: int = 48):
    return q_all("""SELECT recorded_at, soil_moisture_pct, soil_temp_c, air_temp_c, humidity_pct, ph FROM sensor_readings
                    WHERE farm_id=%s ORDER BY recorded_at DESC LIMIT %s""", (str(farm["id"]), max(1, min(limit, 500))))


@router.post("/sensors/ingest", status_code=201)
def ingest(body: ReadingIn, x_device_token: str = Header(default="")):
    """Called by the ESP32 with its token. Unknown token -> 401. Empty readings are rejected, nothing is filled in."""
    dev = q_one("SELECT id, farm_id, token_hash FROM sensor_devices WHERE token_hash=%s", (_hash(x_device_token),)) if x_device_token else None
    if not dev or not hmac.compare_digest(dev["token_hash"], _hash(x_device_token)):
        raise HTTPException(401, "Unknown device token")
    vals = body.model_dump()
    if all(v is None for v in vals.values()):
        raise HTTPException(422, "No measurement in the request")
    q_exec("""INSERT INTO sensor_readings (device_id, farm_id, soil_moisture_pct, soil_temp_c, air_temp_c, humidity_pct, ph)
              VALUES (%s,%s,%s,%s,%s,%s,%s)""", (dev["id"], dev["farm_id"], vals["soil_moisture_pct"], vals["soil_temp_c"], vals["air_temp_c"], vals["humidity_pct"], vals["ph"]))
    q_exec("UPDATE sensor_devices SET last_seen_at=now() WHERE id=%s", (dev["id"],))
    return {"stored": True}


# ---------------------------------------------------------------- crop photo
@router.post("/farms/{farm_id}/crop-photo", status_code=201)
async def crop_photo_check(farm: dict = Depends(own_farm), user: dict = Depends(rate_limit("crop-photo", 20)),
                           file: UploadFile = File(...), note: Optional[str] = Form(None)):
    data = await file.read(crop_photo.MAX_BYTES + 1)
    if len(data) > crop_photo.MAX_BYTES:
        raise HTTPException(413, "Photo is larger than 8 MB")
    res = crop_photo.analyse(data)
    if res["status"] == "invalid_image":
        raise HTTPException(422, "This file is not a readable image")
    q_exec("INSERT INTO crop_photo_checks (farm_id, user_id, indicators, note) VALUES (%s,%s,%s,%s)",
           (str(farm["id"]), user["id"], jsonb(res), (note or "")[:300] or None))
    return res


@router.get("/farms/{farm_id}/crop-photo")
def crop_photo_history(farm: dict = Depends(own_farm)):
    return q_all("SELECT id, indicators, note, created_at FROM crop_photo_checks WHERE farm_id=%s ORDER BY created_at DESC LIMIT 10", (str(farm["id"]),))


# ---------------------------------------------------------------- PDF report
@router.get("/farms/{farm_id}/report.pdf")
def report(farm: dict = Depends(own_farm), _: dict = Depends(rate_limit("report", 10))):
    adv = advisor.build(farm)
    hist = q_all("""SELECT o.acquired_at, o.ndvi_mean, o.source, r.anomaly_state FROM satellite_observations o
                    LEFT JOIN crop_health_results r ON r.observation_id=o.id WHERE o.farm_id=%s AND o.usable ORDER BY o.acquired_at DESC LIMIT 8""", (str(farm["id"]),))
    pdf = report_pdf.render(adv, hist)
    cfiles.save_generated({"id": farm["user_id"]}, f"farm-report-{str(farm['id'])[:8]}-{__import__('datetime').date.today()}.pdf", pdf, "pdf_reports", str(farm["id"]), {"generated": "farm_report"})
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="farm-report-{str(farm["id"])[:8]}.pdf"'})
