"""PostgreSQL-backed task queue and worker. Jobs survive restarts; workers claim rows with FOR UPDATE SKIP LOCKED,
so several workers can run safely. Temporary failures retry with bounded exponential backoff; jobs stuck in
'running' are recovered after job_stale_minutes. Manual and scheduled runs never block an API request."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Optional

from ..config import settings
from ..db import jsonb, q_all, q_one, transaction
from ..cloud import events as cevents
from ..cloud import queue as sqs
from . import orchestrator

log = logging.getLogger("agriagent.jobs")


def enqueue(farm_id: str, user_id: Optional[str], mode: str, scenario: Optional[str], trigger: str,
            idempotency_key: Optional[str] = None) -> dict:
    """Returns the new job, or the existing active/duplicate job (so repeated clicks do not pile up work)."""
    active = q_one("SELECT * FROM monitor_jobs WHERE farm_id=%s AND status IN ('queued','running') ORDER BY created_at DESC LIMIT 1", (farm_id,))
    if active:
        return {**active, "deduplicated": True}
    with transaction() as c:
        row = c.execute("""INSERT INTO monitor_jobs (farm_id, user_id, mode, scenario, trigger, idempotency_key, max_attempts)
                           VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (idempotency_key) DO NOTHING RETURNING *""",
                        (farm_id, user_id, mode, scenario, trigger, idempotency_key, settings.job_max_attempts)).fetchone()
    if row is None:
        return {**q_one("SELECT * FROM monitor_jobs WHERE idempotency_key=%s", (idempotency_key,)), "deduplicated": True}
    sqs.publish(str(row["id"]))
    return {**row, "deduplicated": False}


def recover_stale() -> int:
    with transaction() as c:
        return c.execute("""UPDATE monitor_jobs SET status=CASE WHEN attempts >= max_attempts THEN 'dead' ELSE 'queued' END,
                              error='worker stopped before finishing', locked_at=NULL
                            WHERE status='running' AND locked_at < now() - make_interval(mins => %s)""", (settings.job_stale_minutes,)).rowcount


def claim(job_id: Optional[str] = None) -> Optional[dict]:
    """Claims one due job (a specific one when job_id is given, used for SQS messages)."""
    with transaction() as c:
        return c.execute("""UPDATE monitor_jobs SET status='running', locked_at=now(), attempts=attempts+1, started_at=COALESCE(started_at, now())
                            WHERE id = (SELECT id FROM monitor_jobs WHERE status='queued' AND run_after <= now()
                                        AND (%s::uuid IS NULL OR id=%s::uuid)
                                        ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *""",
                         (job_id, job_id)).fetchone()


def process(job: dict) -> None:
    jid = job["id"]
    try:
        out = orchestrator.run_workflow(str(job["farm_id"]), job["mode"], job["scenario"], job["trigger"])
        with transaction() as c:
            c.execute("UPDATE monitor_jobs SET status='succeeded', result=%s, run_id=%s, error=NULL, finished_at=now(), locked_at=NULL WHERE id=%s",
                      (jsonb({k: (str(v) if v is not None else None) for k, v in out.items()}), out["run_id"], jid))
    except Exception as e:
        retry = not orchestrator.non_retryable(e) and job["attempts"] < job["max_attempts"]
        delay = min(30 * 2 ** (job["attempts"] - 1), 900)
        status = "queued" if retry else ("dead" if not orchestrator.non_retryable(e) else "failed")
        log.warning("job %s attempt %s failed (%s): %s", jid, job["attempts"], status, e)
        with transaction() as c:
            c.execute("""UPDATE monitor_jobs SET status=%s, error=%s, run_id=COALESCE(%s, run_id), locked_at=NULL,
                           run_after=now() + make_interval(secs => %s), finished_at=CASE WHEN %s THEN NULL ELSE now() END WHERE id=%s""",
                      (status, str(e)[:500], getattr(e, "run_id", None), delay, retry, jid))
        if retry:
            sqs.publish(str(jid), delay)


def run_pending(limit: int = 10) -> int:
    """Synchronous drain used by tests and by the worker."""
    n = 0
    recover_stale()
    while n < limit and (job := claim()):
        process(job)
        n += 1
    return n


async def sqs_worker_loop() -> None:
    """SQS mode: long-poll the queue, claim the named job in PostgreSQL, process it, then delete the message.
    A message is deleted only when the job is no longer runnable (finished, claimed elsewhere, or re-queued with its
    own new message). If this worker dies mid-job the message reappears after the visibility timeout and the stale-job
    recovery makes the job claimable again. Every minute a reconciler claims any queued job whose message was lost."""
    sem = asyncio.Semaphore(max(1, settings.worker_concurrency))
    tasks: set = set()

    async def one(job, receipt):
        try:
            await asyncio.to_thread(process, job)
            if receipt:
                await asyncio.to_thread(sqs.delete, receipt)
        except Exception:
            log.exception("job %s handling failed", job["id"])
        finally:
            sem.release()

    last = 0.0
    last_beat = 0.0
    while True:
        try:
            if time.monotonic() - last_beat > 20:
                await asyncio.to_thread(cevents.heartbeat, "worker", mode="sqs", concurrency=settings.worker_concurrency)
                last_beat = time.monotonic()
            if time.monotonic() - last > 60:
                await asyncio.to_thread(recover_stale)
                last = time.monotonic()
                # reconciler: queued jobs older than 2 minutes whose SQS message may have been lost
                orphan = await asyncio.to_thread(claim_orphan)
                if orphan:
                    await sem.acquire()
                    t = asyncio.create_task(one(orphan, None))
                    tasks.add(t); t.add_done_callback(tasks.discard)
            await sem.acquire()
            msgs = await asyncio.to_thread(sqs.receive, 1)
            if not msgs:
                sem.release()
                continue
            m = msgs[0]
            jid = sqs.parse(m)
            job = await asyncio.to_thread(claim, jid) if jid else None
            if job is None:
                sem.release()
                # not runnable now: finished, running elsewhere, or malformed -> drop it (state lives in PostgreSQL)
                row = await asyncio.to_thread(q_one, "SELECT status, run_after > now() AS later FROM monitor_jobs WHERE id=%s", (jid,)) if jid else None
                if row is None or row["status"] != "queued" or not row["later"]:
                    await asyncio.to_thread(sqs.delete, m["ReceiptHandle"])
                continue
            t = asyncio.create_task(one(job, m["ReceiptHandle"]))
            tasks.add(t); t.add_done_callback(tasks.discard)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("sqs worker loop error")
            await asyncio.sleep(5)


def claim_orphan() -> Optional[dict]:
    with transaction() as c:
        return c.execute("""UPDATE monitor_jobs SET status='running', locked_at=now(), attempts=attempts+1, started_at=COALESCE(started_at, now())
                            WHERE id = (SELECT id FROM monitor_jobs WHERE status='queued' AND run_after <= now()
                                        AND created_at < now() - interval '2 minutes' ORDER BY created_at
                                        FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *""").fetchone()


async def worker_loop() -> None:
    if sqs.enabled():
        return await sqs_worker_loop()
    sem = asyncio.Semaphore(max(1, settings.worker_concurrency))
    tasks: set = set()

    async def one(job):
        try:
            await asyncio.to_thread(process, job)
        finally:
            sem.release()

    last_recover = 0.0
    last_beat = 0.0
    while True:
        try:
            if time.monotonic() - last_beat > 20:
                await asyncio.to_thread(cevents.heartbeat, "worker", mode="database-queue", concurrency=settings.worker_concurrency)
                last_beat = time.monotonic()
            if time.monotonic() - last_recover > 60:
                await asyncio.to_thread(recover_stale)
                last_recover = time.monotonic()
            await sem.acquire()
            job = await asyncio.to_thread(claim)
            if job is None:
                sem.release()
                await asyncio.sleep(2)
                continue
            t = asyncio.create_task(one(job))
            tasks.add(t)
            t.add_done_callback(tasks.discard)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("worker loop error")
            await asyncio.sleep(5)
