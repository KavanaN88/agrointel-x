"""Background housekeeping loop: service heartbeat, real resource samples, scheduled backups. Runs wherever the scheduler runs
(the API process locally, the worker container in Docker)."""
import asyncio
import logging

from ..config import settings
from . import backup, events, metrics

log = logging.getLogger("agriagent.cloud.maintenance")


def tick() -> None:
    events.heartbeat("maintenance", backup_schedule=events.get("backup_schedule"))
    metrics.sample()
    if backup.maybe_scheduled():
        log.info("scheduled backup started")


async def loop() -> None:
    events.install_error_handler()
    await asyncio.sleep(3)
    while True:
        try:
            await asyncio.to_thread(tick)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("maintenance tick failed")
        await asyncio.sleep(30)
