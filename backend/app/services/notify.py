"""Delivery channels. In-app is always stored. Email is sent only when SMTP is configured.
SMS and push have no provider wired up, so they are recorded as 'not_configured' instead of pretending."""
from __future__ import annotations

import logging
import smtplib
from datetime import datetime, time
from email.message import EmailMessage
from typing import Optional

from ..config import settings

log = logging.getLogger("agriagent.notify")


def email_configured() -> bool:
    return bool(settings.smtp_host)


def send_email(to: str, subject: str, body: str) -> tuple[str, str]:
    if not email_configured():
        return "not_configured", "SMTP_HOST is not set"
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = settings.smtp_from, to, subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as s:
            s.starttls()
            if settings.smtp_user:
                s.login(settings.smtp_user, settings.smtp_password)
            s.send_message(msg)
        return "sent", "smtp"
    except Exception as e:
        log.warning("email failed: %s", e)
        return "failed", str(e)[:200]


def in_quiet_hours(start: Optional[time], end: Optional[time], now: Optional[time] = None) -> bool:
    if not start or not end or start == end:
        return False
    now = now or datetime.now().time()
    return start <= now < end if start < end else (now >= start or now < end)
