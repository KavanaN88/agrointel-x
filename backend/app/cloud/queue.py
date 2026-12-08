"""Optional Amazon SQS transport for the existing PostgreSQL job table.

PostgreSQL (monitor_jobs) stays the source of truth for job state, retries and idempotency. In QUEUE_BACKEND=sqs mode
each new job is also published to SQS so several worker containers get it quickly and a dead-letter queue (configured
in infra/terraform) collects poison messages. A lost or failed publish is harmless: the reconciler in the worker loop
claims queued jobs straight from PostgreSQL, so work is never silently dropped."""
from __future__ import annotations

import json
import logging
from typing import Optional

from ..config import settings

log = logging.getLogger("agriagent.queue")
_client = None


def enabled() -> bool:
    return settings.queue_backend == "sqs" and bool(settings.sqs_queue_url)


def client():
    global _client
    if _client is None:
        import boto3
        from botocore.config import Config
        kw = {"config": Config(retries={"max_attempts": 5, "mode": "standard"}, connect_timeout=5, read_timeout=30)}
        if settings.aws_region:
            kw["region_name"] = settings.aws_region
        _client = boto3.client("sqs", **kw)
    return _client


def reset() -> None:
    global _client
    _client = None


def publish(job_id: str, delay_seconds: int = 0) -> bool:
    """Best effort. Returns False (and logs) when SQS is unavailable; the job stays queued in PostgreSQL."""
    if not enabled():
        return False
    try:
        client().send_message(QueueUrl=settings.sqs_queue_url, MessageBody=json.dumps({"job_id": str(job_id)}),
                              DelaySeconds=min(max(delay_seconds, 0), 900))
        return True
    except Exception:
        log.exception("SQS publish failed for job %s; reconciler will pick it up", job_id)
        return False


def receive(max_messages: int = 1) -> list[dict]:
    r = client().receive_message(QueueUrl=settings.sqs_queue_url, MaxNumberOfMessages=max_messages,
                                 WaitTimeSeconds=settings.sqs_wait_seconds,
                                 VisibilityTimeout=settings.sqs_visibility_seconds)
    return r.get("Messages", [])


def delete(receipt: str) -> None:
    client().delete_message(QueueUrl=settings.sqs_queue_url, ReceiptHandle=receipt)


def parse(message: dict) -> Optional[str]:
    try:
        return str(json.loads(message["Body"])["job_id"])
    except Exception:
        return None


def depth() -> Optional[dict]:
    if not enabled():
        return None
    a = client().get_queue_attributes(QueueUrl=settings.sqs_queue_url, AttributeNames=[
        "ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"])["Attributes"]
    return {"visible": int(a["ApproximateNumberOfMessages"]), "in_flight": int(a["ApproximateNumberOfMessagesNotVisible"])}
