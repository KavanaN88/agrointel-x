"""Infrastructure event history, service heartbeats and the persisted settings store of the Cloud Control Center.
Everything here is written by the services themselves, so what the dashboard shows is what actually happened."""
from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Any, Optional

from ..config import settings
from ..db import jsonb, q_all, q_exec, q_one

log = logging.getLogger("agriagent.cloud.events")


def event(level: str, source: str, message: str, **detail) -> None:
    try:
        q_exec("INSERT INTO cloud_events (level, source, message, detail) VALUES (%s,%s,%s,%s)", (level, source, message[:300], jsonb(detail)))
    except Exception:                                          # recording an event must never break the operation
        log.exception("could not record cloud event")


def heartbeat(service: str, **info) -> None:
    try:
        q_exec("""INSERT INTO cloud_heartbeats (service, beat_at, info) VALUES (%s, now(), %s)
                  ON CONFLICT (service) DO UPDATE SET beat_at=now(), info=EXCLUDED.info""", (service, jsonb(info)))
    except Exception:
        log.exception("heartbeat failed")


def heartbeats() -> dict:
    return {r["service"]: {"age_s": float(r["age"]), "info": r["info"]} for r in
            q_all("SELECT service, EXTRACT(EPOCH FROM now()-beat_at) AS age, info FROM cloud_heartbeats")}


# ---- settings (database overrides environment defaults)
SCHEDULES = ("manual", "daily", "weekly", "monthly")
DEFAULTS = lambda: {"backup_schedule": settings.backup_schedule, "backup_keep": settings.backup_keep, "backup_dir": settings.backup_dir,  # noqa: E731
                    "storage_quota_mb": settings.storage_quota_mb, "max_upload_mb": settings.max_upload_mb}


def validate(key: str, value: Any) -> Any:
    if key == "backup_schedule":
        if value not in SCHEDULES:
            raise ValueError(f"backup_schedule must be one of {', '.join(SCHEDULES)}")
        return value
    if key in ("backup_keep", "storage_quota_mb", "max_upload_mb"):
        lim = {"backup_keep": (1, 90), "storage_quota_mb": (10, 1_000_000), "max_upload_mb": (1, 200)}[key]
        if isinstance(value, bool) or not isinstance(value, int) or not lim[0] <= value <= lim[1]:
            raise ValueError(f"{key} must be a whole number between {lim[0]} and {lim[1]}")
        return value
    if key == "backup_dir":
        if not isinstance(value, str) or not value.strip() or len(value) > 300 or "\0" in value:
            raise ValueError("backup_dir must be a folder path")
        d = Path(value).expanduser()
        try:
            d.mkdir(parents=True, exist_ok=True)
            probe = d / f".write-test-{os.getpid()}"
            probe.write_bytes(b"ok"); probe.unlink()
        except OSError as e:
            raise ValueError(f"backup_dir is not writable: {e.strerror or e}")
        return str(d)
    raise ValueError("unknown setting")


def get_all() -> dict:
    out = DEFAULTS()
    out["_source"] = {k: "environment" for k in out}
    for r in q_all("SELECT key, value FROM cloud_settings"):
        if r["key"] in out and not r["key"].startswith("_"):
            out[r["key"]] = r["value"]
            out["_source"][r["key"]] = "saved in the Cloud page"
    return out


def get(key: str):
    return get_all()[key]


def put(key: str, value: Any, user_id: Optional[str]) -> Any:
    v = validate(key, value)
    q_exec("""INSERT INTO cloud_settings (key, value, updated_by) VALUES (%s,%s,%s)
              ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value, updated_by=EXCLUDED.updated_by, updated_at=now()""", (key, jsonb(v), user_id))
    return v


class _DbHandler(logging.Handler):
    """Copies application ERROR logs into cloud_events (rate limited) so the Cloud page can list real errors."""
    def __init__(self):
        super().__init__(logging.ERROR); self._last = 0.0; self._busy = False

    def emit(self, record):
        import time
        if self._busy or record.name.startswith(("agriagent.cloud.events", "psycopg")) or time.monotonic() - self._last < 1.0:
            return
        self._busy = True
        try:
            self._last = time.monotonic()
            event("error", "application", re.sub(r"\s+", " ", record.getMessage())[:250], logger=record.name)
        except Exception:
            pass
        finally:
            self._busy = False


def install_error_handler() -> None:
    root = logging.getLogger("agriagent")
    if not any(isinstance(h, _DbHandler) for h in root.handlers):
        root.addHandler(_DbHandler())
