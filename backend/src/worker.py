"""
Celery tasks and the schedule.

  celery -A src.worker worker    processes items and sends replies
  celery -A src.worker beat      sweeps for stuck work and polls Gmail
"""
from __future__ import annotations

import logging
import os

from dotenv import load_dotenv

load_dotenv()

import redis  # noqa: E402  (must follow load_dotenv)
from celery.signals import (  # noqa: E402  (must follow load_dotenv)
    setup_logging as celery_logging, worker_init, worker_process_init, worker_ready,
)

from src import jobs, syncdb  # noqa: E402  (must follow load_dotenv)
from src.config import get_settings  # noqa: E402  (must follow load_dotenv)
from src.observability import setup_logging, setup_sentry  # noqa: E402
from src.services import actions, outbox, processing  # noqa: E402  (must follow load_dotenv)
from src.services.sweep import sweep  # noqa: E402  (must follow load_dotenv)

logger = logging.getLogger(__name__)

get_settings().check_startup()
setup_logging()
setup_sentry()

app = jobs.app
app.conf.beat_schedule = {
    "sweep": {"task": "nexus.sweep", "schedule": float(get_settings().sweep_seconds)},
    "gmail": {"task": "nexus.poll_gmail", "schedule": 300.0},
}


@celery_logging.connect
def _keep_our_logging(**_):
    setup_logging()  # connecting this signal stops Celery from setting up its own


@worker_init.connect
def _prepare(**_):
    processing.prepare_checkpoints()  # before the first message, which must not wait for it


@worker_ready.connect
def _first_sweep(**_):
    jobs.publish("nexus.sweep", "")  # report healthy without waiting for the schedule


@worker_process_init.connect
def _fresh_connections(**_):
    syncdb.dispose()


app.task(name=jobs.PROCESS)(processing.process_item)
app.task(name=jobs.RESUME)(processing.resume_review)
app.task(name=jobs.DELIVER)(outbox.deliver)
app.task(name=jobs.ACT)(actions.run_action)


@app.task(name="nexus.sweep")
def sweep_task(*_):
    result = sweep()
    try:
        client = redis.Redis.from_url(get_settings().redis_url, socket_timeout=2)
        with client:
            client.set(jobs.alive_key(), 1, ex=jobs.alive_seconds())
    except redis.RedisError:
        logger.warning("[SWEEP] Could not record that the worker is alive", exc_info=True)
    return result


@app.task(name="nexus.poll_gmail")
def poll_gmail():
    from src.routers.gmail import _load_gmail_state
    from src.services.gmail_service import poll_and_process

    business_id = os.getenv("WEBHOOK_DEFAULT_BUSINESS_ID", "")
    if os.getenv("GMAIL_USER") and business_id:
        poll_and_process(business_id, _load_gmail_state()["auto_reply"])
