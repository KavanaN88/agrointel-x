from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from ..db import q_all, q_one, q_exec
from ..deps import current_user
from ..schemas import PrefsIn

router = APIRouter(prefix="/api", tags=["alerts"])


@router.get("/alerts")
def list_alerts(user: dict = Depends(current_user), unread_only: bool = False, farm_id: Optional[UUID] = None,
                limit: int = Query(50, ge=1, le=200), state: Optional[str] = Query(None, pattern="^(active|resolved)$")):
    sql = """SELECT a.id, a.farm_id, f.name AS farm_name, a.alert_type, a.severity, a.anomaly_state, a.title, a.message, a.details,
                    a.is_read, a.created_at, a.resolved_at, a.acknowledged_at,
                    COALESCE((SELECT json_agg(json_build_object('channel', n.channel, 'status', n.status, 'detail', n.detail) ORDER BY n.channel)
                              FROM notifications n WHERE n.alert_id=a.id), '[]'::json) AS deliveries
             FROM alerts a JOIN farms f ON f.id=a.farm_id WHERE a.user_id=%s"""
    p: list = [user["id"]]
    if unread_only:
        sql += " AND NOT a.is_read"
    if farm_id:
        sql += " AND a.farm_id=%s"
        p.append(str(farm_id))
    if state == "active":
        sql += " AND a.resolved_at IS NULL"
    elif state == "resolved":
        sql += " AND a.resolved_at IS NOT NULL"
    return q_all(sql + " ORDER BY a.created_at DESC LIMIT %s", (*p, limit))


@router.get("/alerts/unread-count")
def unread(user: dict = Depends(current_user)):
    return {"count": q_one("SELECT count(*) AS n FROM alerts WHERE user_id=%s AND NOT is_read", (user["id"],))["n"]}


@router.post("/alerts/read-all", status_code=204)
def read_all(user: dict = Depends(current_user)):
    q_exec("UPDATE alerts SET is_read=true WHERE user_id=%s", (user["id"],))


@router.post("/alerts/{alert_id}/read", status_code=204)
def read_one(alert_id: UUID, user: dict = Depends(current_user)):
    q_exec("UPDATE alerts SET is_read=true WHERE id=%s AND user_id=%s", (str(alert_id), user["id"]))


@router.patch("/alerts/{alert_id}/acknowledge")
def acknowledge(alert_id: UUID, user: dict = Depends(current_user)):
    n = q_exec("UPDATE alerts SET acknowledged_at=COALESCE(acknowledged_at, now()), is_read=true WHERE id=%s AND user_id=%s", (str(alert_id), user["id"]))
    if not n:
        raise HTTPException(404, "Alert not found")
    return {"acknowledged": True}


@router.get("/notification-preferences")
def get_prefs(user: dict = Depends(current_user)):
    row = q_one("SELECT inapp, email, sms, push, min_severity, quiet_start, quiet_end FROM notification_preferences WHERE user_id=%s", (user["id"],))
    return row or {"inapp": True, "email": True, "sms": True, "push": True, "min_severity": 0, "quiet_start": None, "quiet_end": None}


@router.put("/notification-preferences")
def put_prefs(body: PrefsIn, user: dict = Depends(current_user)):
    q_exec("""INSERT INTO notification_preferences (user_id, inapp, email, sms, push, min_severity, quiet_start, quiet_end, updated_at)
              VALUES (%s,%s,%s,%s,%s,%s,%s,%s,now())
              ON CONFLICT (user_id) DO UPDATE SET inapp=EXCLUDED.inapp, email=EXCLUDED.email, sms=EXCLUDED.sms, push=EXCLUDED.push,
                min_severity=EXCLUDED.min_severity, quiet_start=EXCLUDED.quiet_start, quiet_end=EXCLUDED.quiet_end, updated_at=now()""",
           (user["id"], body.inapp, body.email, body.sms, body.push, body.min_severity, body.quiet_start, body.quiet_end))
    return get_prefs(user)


@router.patch("/alerts/{alert_id}/resolve")
def resolve(alert_id: UUID, user: dict = Depends(current_user)):
    n = q_exec("UPDATE alerts SET resolved_at=COALESCE(resolved_at, now()), is_read=true WHERE id=%s AND user_id=%s", (str(alert_id), user["id"]))
    if not n:
        raise HTTPException(404, "Alert not found")
    return {"resolved": True}
