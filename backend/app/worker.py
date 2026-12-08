"""Standalone worker + scheduler: `python -m app.worker`. Use this (or the API process) to run background monitoring."""
import asyncio
import logging

from . import db, logging_setup
from .config import settings
from .cloud import maintenance
from .services import jobs, scheduler

logging_setup.setup()


async def main() -> None:
    problems = settings.validate_runtime()
    if problems:
        raise SystemExit("Invalid configuration: " + "; ".join(problems))
    db.init_pool()
    await asyncio.gather(jobs.worker_loop(), scheduler.loop(), maintenance.loop())


if __name__ == "__main__":
    asyncio.run(main())
