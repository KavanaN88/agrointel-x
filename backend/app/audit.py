"""Security / data-change audit trail stored in PostgreSQL (audit_logs). Never stores passwords or tokens."""
import logging
from typing import Optional

from fastapi import Request

from .db import jsonb, q_exec

log = logging.getLogger("agriagent.audit")


def audit(event: str, user_id: Optional[str] = None, request: Optional[Request] = None, **detail) -> None:
    try:
        q_exec("INSERT INTO audit_logs (user_id, event, ip_address, user_agent, detail) VALUES (%s,%s,%s,%s,%s)",
               (user_id, event, request.client.host if request and request.client else None,
                (request.headers.get("user-agent") or "")[:200] if request else None, jsonb(detail)))
    except Exception:                                  # auditing must never break the request
        log.exception("could not write audit log")
