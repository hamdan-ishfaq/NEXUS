"""
A real Celery worker is killed with SIGKILL in the middle of a model step. A
second worker continues from the checkpoint without repeating finished steps.
"""
import os
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

from src import jobs, syncdb
from src.config import get_settings
from src.db import Item, ItemStatus
from src.services.intake import save_item
from src.services.sweep import sweep

BACKEND = Path(__file__).resolve().parents[1]
LEASE = 3


def wait_for(check, what, seconds=60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.2)
    raise AssertionError(f"timed out waiting for {what}")


@pytest.fixture
def workers(tmp_path, monkeypatch, queue):
    name = f"nexus-test-{uuid.uuid4().hex[:8]}"
    log = tmp_path / "model-calls"
    log.write_text("")
    monkeypatch.setattr(jobs, "publish", queue.publish_to_redis)
    monkeypatch.setattr(jobs.app.conf, "task_default_queue", name)
    processes = []

    def start(**extra):
        env = {**os.environ, "CELERY_QUEUE": name, "STUB_LOG": str(log),
               "LEASE_SECONDS": str(LEASE), "PYTHONPATH": f"{BACKEND}:{BACKEND / 'tests'}",
               **extra}
        output = (tmp_path / f"worker-{len(processes)}.log").open("w")
        processes.append(subprocess.Popen(
            [sys.executable, "-m", "celery", "-A", "stub_worker", "worker", "--pool=solo",
             "--loglevel=warning", "--without-gossip", "--without-mingle",
             "--without-heartbeat"],
            cwd=BACKEND, env=env, stdout=output, stderr=subprocess.STDOUT,
        ))
        return processes[-1]

    yield start, lambda: log.read_text().split()
    for process in processes:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=10)


def test_killed_worker_is_continued_at_the_unfinished_step(client, tenants, workers, monkeypatch):
    start, calls = workers
    a, _ = tenants
    first = start(STUB_HANG="draft")
    item, _ = save_item(business_id=a.business_id, original_text="Where is it?", source="api")

    def load():
        with syncdb.session() as session:
            return session.get(Item, item.id)

    wait_for(lambda: "draft" in calls(), "the draft step")
    first.send_signal(signal.SIGKILL)
    first.wait(timeout=10)
    assert load().status == ItemStatus.TRIAGING
    assert calls() == ["triage", "research", "draft"]

    start()
    monkeypatch.setattr(get_settings(), "requeue_after_seconds", 3600)

    def swept_and_done():
        sweep()  # what the scheduler does: requeues once the dead worker's lease ran out
        time.sleep(1)
        return load().status == ItemStatus.PENDING_HUMAN

    wait_for(swept_and_done, "the second worker to finish")
    assert calls() == ["triage", "research", "draft", "draft", "quality"]
    assert load().attempts == 2
    assert load().draft_response == "Your order ships on Monday."
