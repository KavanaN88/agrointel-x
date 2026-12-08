"""Scheduled monitoring: on every tick each active farm gets a queued job (idempotent per time bucket).
Runs without any farmer being logged in. Live monitoring needs CDSE credentials; without them ticks are skipped."""
import asyncio
import logging
import time

from ..config import settings
from ..db import q_all
from . import jobs, satellite

log = logging.getLogger("agriagent.scheduler")


def interval_s() -> int:
    return max(5, settings.monitor_interval_minutes) * 60


def tick() -> int:
    bucket = int(time.time() // interval_s())
    n = 0
    for f in q_all("SELECT id, user_id FROM farms WHERE monitoring_status='active'"):
        j = jobs.enqueue(str(f["id"]), str(f["user_id"]), "live", None, "scheduler", idempotency_key=f"sched:{f['id']}:{bucket}")
        n += 0 if j.get("deduplicated") else 1
    return n


async def loop() -> None:
    while True:
        if not satellite.live_available():
            log.info("scheduler tick skipped: no live satellite provider is available")
        else:
            try:
                n = await asyncio.to_thread(tick)
                log.info("scheduler tick queued %s job(s)", n)
            except Exception:
                log.exception("scheduler tick failed")
        await asyncio.sleep(interval_s())
