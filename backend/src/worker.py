"""
Celery tasks and the schedule.

  celery -A src.worker worker    processes items and sends replies
  celery -A src.worker beat      sweeps for stuck work and polls Gmail
"""
from __future__ import annotations

import os

from dotenv import load_dotenv

load_dotenv()

from celery.signals import worker_process_init  # noqa: E402  (must follow load_dotenv)

from src import jobs, syncdb  # noqa: E402  (must follow load_dotenv)
from src.config import get_settings  # noqa: E402  (must follow load_dotenv)
from src.services import outbox, processing  # noqa: E402  (must follow load_dotenv)
from src.services.sweep import sweep  # noqa: E402  (must follow load_dotenv)

get_settings().check_startup()

app = jobs.app
app.conf.beat_schedule = {
    "sweep": {"task": "nexus.sweep", "schedule": 30.0},
    "gmail": {"task": "nexus.poll_gmail", "schedule": 300.0},
}


@worker_process_init.connect
def _fresh_connections(**_):
    syncdb.dispose()


app.task(name=jobs.PROCESS)(processing.process_item)
app.task(name=jobs.RESUME)(processing.resume_review)
app.task(name=jobs.DELIVER)(outbox.deliver)
app.task(name="nexus.sweep")(sweep)


@app.task(name="nexus.poll_gmail")
def poll_gmail():
    from src.routers.gmail import _load_gmail_state
    from src.services.gmail_service import poll_and_process

    business_id = os.getenv("WEBHOOK_DEFAULT_BUSINESS_ID", "")
    if os.getenv("GMAIL_USER") and business_id:
        poll_and_process(business_id, _load_gmail_state()["auto_reply"])
