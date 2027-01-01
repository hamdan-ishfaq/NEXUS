"""
One-process demo mode (RUN_JOBS_IN_API=true): the API also does the worker's and
the scheduler's job, in background threads, without the Redis queue.

For a free host that gives one small web service and no background workers. The
database stays the truth: a job lost in a restart is found again by the sweep,
after REQUEUE_AFTER_SECONDS at the latest. One job runs at a time.
"""
from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor

from src import jobs, worker
from src.config import get_settings
from src.services import actions, outbox, processing

logger = logging.getLogger(__name__)
GMAIL_SECONDS = 300


def _run(handler, *args) -> None:
    try:
        handler(*args)
    except Exception:
        logger.exception("[INLINE] Job failed; the sweep will find the work again")


def start():
    """Take over jobs.publish and start the schedule. Returns the function that stops both."""
    handlers = {
        jobs.PROCESS: processing.process_item, jobs.RESUME: processing.resume_review,
        jobs.DELIVER: outbox.deliver, jobs.ACT: actions.run_action,
    }
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="nexus-job")
    stopped = threading.Event()
    published = jobs.publish

    def publish(task: str, object_id, countdown: int = 0) -> bool:
        if stopped.is_set():
            return False
        if countdown:
            timer = threading.Timer(countdown, publish, args=(task, object_id))
            timer.daemon = True
            timer.start()
        else:
            pool.submit(_run, handlers[task], str(object_id))
        return True

    pool.submit(_run, processing.prepare_checkpoints)  # before the first message

    def schedule():
        since_gmail = 0
        while True:
            # On the job thread, so that a stuck job also stops the "alive" mark.
            pool.submit(_run, worker.sweep_task)
            if since_gmail >= GMAIL_SECONDS:
                since_gmail = 0
                pool.submit(_run, worker.poll_gmail)
            wait = get_settings().sweep_seconds
            if stopped.wait(wait):
                return
            since_gmail += wait

    jobs.publish = publish
    thread = threading.Thread(target=schedule, name="nexus-schedule", daemon=True)
    thread.start()
    logger.info("[INLINE] The API runs the background jobs itself")

    def stop():
        stopped.set()
        jobs.publish = published
        thread.join(timeout=5)
        pool.shutdown(wait=False, cancel_futures=True)

    return stop
