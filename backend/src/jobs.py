"""
The Celery application and the one function that puts jobs on the queue.
The database is the source of truth: a job carries only an ID, and a job that
is lost or cannot be published is found again by the sweep (see src/worker.py).
"""
from __future__ import annotations

import logging

from celery import Celery

from src.config import get_settings

logger = logging.getLogger(__name__)

settings = get_settings()

app = Celery("nexus", broker=settings.redis_url)
app.conf.update(
    task_default_queue=settings.celery_queue,
    task_ignore_result=True,
    # Acknowledge after the work, so a dead worker's job is delivered again.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_time_limit=900,
    broker_connection_retry_on_startup=True,
    broker_connection_timeout=2,
    # publishing from a request must give up quickly when Redis is down
    broker_transport_options={"socket_connect_timeout": 2, "visibility_timeout": 3600,
                              "max_retries": 0},
)

PROCESS = "nexus.process_item"
RESUME = "nexus.resume_review"
DELIVER = "nexus.deliver"


def publish(task: str, object_id, countdown: int = 0) -> bool:
    """Best effort. Returns False when the broker is unreachable."""
    try:
        app.send_task(task, args=[str(object_id)], countdown=countdown or None, retry=False)
        return True
    except Exception:
        logger.exception("[JOBS] Could not queue %s %s; the sweep will pick it up", task, object_id)
        return False
