"""
Runs the LangGraph pipeline for one saved item, inside a Celery worker.

- One checkpoint thread per item (thread_id = item ID), stored in PostgreSQL.
  A run that stopped continues at the step that did not finish.
- A worker claims an item with a lease in the database and renews it while it
  works. Only the holder of the lease may write the result.
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from psycopg.rows import dict_row
from sqlalchemy import func, or_, update

from src import jobs, syncdb
from src.agents.errors import is_temporary, retry_after
from src.agents.graph import build_graph, initial_state
from src.agents.routing import AUTO, flagged_would_auto
from src.config import get_settings
from src.db import AgentTrace, Item, ItemCategory, ItemAction, ItemEvent, ItemStatus
from src.services.outbox import outgoing_message

logger = logging.getLogger(__name__)

MAX_WAIT = 3600   # seconds; a provider may ask for a day
ACTIVE = (ItemStatus.PENDING, ItemStatus.TRIAGING)
_SETUP_LOCK = 7_301_933  # any number; serialises the checkpointer's own migrations


class LeaseLost(Exception):
    """Another worker took this item over; stop without writing."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _tables_ready(connection) -> bool:
    """Asked each time: the database may have been rebuilt while this process ran."""
    if connection.execute("SELECT to_regclass('checkpoint_migrations') AS t").fetchone()["t"] is None:
        return False
    latest = connection.execute("SELECT max(v) AS v FROM checkpoint_migrations").fetchone()["v"]
    return latest is not None and latest >= len(PostgresSaver.MIGRATIONS) - 1


def prepare_checkpoints() -> None:
    """Create the checkpoint tables. Called at startup, so no message has to wait for it."""
    with checkpointer():
        pass


@contextmanager
def checkpointer():
    url = syncdb.database_url("")
    with psycopg.connect(url, autocommit=True, prepare_threshold=0,
                         row_factory=dict_row) as connection:
        saver = PostgresSaver(connection)
        if not _tables_ready(connection):
            # try-lock and poll: a blocked lock would stall CREATE INDEX CONCURRENTLY
            while not connection.execute(
                "SELECT pg_try_advisory_lock(%s) AS ok", (_SETUP_LOCK,)
            ).fetchone()["ok"]:
                time.sleep(0.1)
            try:
                saver.setup()
            finally:
                connection.execute("SELECT pg_advisory_unlock(%s)", (_SETUP_LOCK,))
        yield saver


def thread(item_id) -> dict:
    return {"configurable": {"thread_id": str(item_id)}}


def add_event(session, item_id, event: str, data: dict) -> None:
    session.add(ItemEvent(item_id=item_id, event=event, data={"item_id": str(item_id), **data}))


# ── Lease ─────────────────────────────────────────────────────────────────────

def _claim(item_id: uuid.UUID) -> Item | None:
    settings = get_settings()
    token = uuid.uuid4()
    statement = (
        update(Item)
        .where(
            Item.id == item_id, Item.status.in_(ACTIVE),
            Item.attempts < settings.max_attempts,
            or_(Item.lease_token.is_(None), Item.lease_expires_at < func.now()),
            or_(Item.next_attempt_at.is_(None), Item.next_attempt_at <= func.now()),
        )
        .values(status=ItemStatus.TRIAGING, lease_token=token, attempts=Item.attempts + 1,
                lease_expires_at=_now() + timedelta(seconds=settings.lease_seconds),
                next_attempt_at=None, processing_error=None)
        .returning(Item)
    )
    with syncdb.session() as session:
        item = session.execute(statement).scalar_one_or_none()
        session.commit()
        return item


def _renew(item_id, token) -> bool:
    expires = _now() + timedelta(seconds=get_settings().lease_seconds)
    with syncdb.session() as session:
        found = session.execute(
            update(Item).where(Item.id == item_id, Item.lease_token == token)
            .values(lease_expires_at=expires)
        ).rowcount
        session.commit()
    return bool(found)


@contextmanager
def _heartbeat(item_id, token):
    stop = threading.Event()

    def beat():
        while not stop.wait(get_settings().lease_seconds / 3):
            try:
                if not _renew(item_id, token):
                    return
            except Exception:
                logger.warning("[WORKER] Could not renew the lease of %s", item_id, exc_info=True)

    worker = threading.Thread(target=beat, daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join(timeout=5)


# ── One run ───────────────────────────────────────────────────────────────────

def process_item(item_id: str) -> str:
    """Returns what happened: skipped, done, retry, failed or lost."""
    item = _claim(uuid.UUID(item_id))
    if item is None:
        return "skipped"  # finished, being worked on, or not due yet
    token = item.lease_token

    def on_step(name, result):
        if not _renew(item.id, token):
            raise LeaseLost()
        with syncdb.session() as session:
            if result is None:
                add_event(session, item.id, "step_started", {"agent": name})
            else:
                add_event(session, item.id, "agent_complete", {
                    "agent": name,
                    "category": result.get("category"),
                    "urgency": result.get("urgency"),
                    "quality_score": result.get("quality_score"),
                    "route": result.get("route"),
                    "route_reason": result.get("route_reason"),
                    "has_draft": bool(result.get("draft_response")),
                })
            session.commit()

    def on_trace(name, milliseconds, record, error):
        try:
            with syncdb.session() as session:
                session.add(AgentTrace(
                    item_id=item.id, business_id=item.business_id, agent_name=name,
                    status="error" if error else "done", duration_ms=milliseconds,
                    output_data=record, error=type(error).__name__ if error else None))
                session.commit()
        except Exception:
            logger.warning("[WORKER] Could not store the trace of %s", item.id, exc_info=True)

    try:
        with _heartbeat(item.id, token), checkpointer() as saver:
            graph = build_graph(saver, on_step, on_trace)
            config = thread(item.id)
            snapshot = graph.get_state(config)
            if not snapshot.values:
                graph.invoke(initial_state(
                    item_id=str(item.id), business_id=str(item.business_id),
                    original_text=item.original_text, item_type=item.item_type.value,
                    sender_email=item.sender_email or "", source=item.source,
                    auto_reply_allowed=item.auto_reply_allowed,
                ), config, durability="sync")
            elif snapshot.next and not any(task.interrupts for task in snapshot.tasks):
                graph.invoke(None, config, durability="sync")  # continue where it stopped
            state = graph.get_state(config).values
        return _finish(item.id, token, state)
    except LeaseLost:
        logger.warning("[WORKER] Lost the lease of %s, leaving it to its new owner", item.id)
        return "lost"
    except Exception as error:
        logger.exception("[WORKER] Processing %s failed (attempt %s)", item.id, item.attempts)
        return _record_failure(item.id, token, item.attempts, is_temporary(error), retry_after(error))


def _category(value) -> ItemCategory | None:
    if not value:
        return None
    try:
        return ItemCategory(str(value).strip().lower())
    except ValueError:
        return ItemCategory.UNKNOWN


def _finish(item_id, token, state: dict) -> str:
    """Store the result. An automatic reply is queued in the same transaction."""
    automatic = state.get("route") == AUTO
    reason = state.get("route_reason")
    status = ItemStatus.AUTO_HANDLED if automatic else ItemStatus.PENDING_HUMAN
    message_id = None
    with syncdb.session() as session:
        item = session.execute(
            update(Item)
            .where(Item.id == item_id, Item.lease_token == token, Item.status.in_(ACTIVE))
            .values(
                status=status, category=_category(state.get("category")),
                urgency=state.get("urgency"),
                triage_confidence=state.get("triage_confidence"),
                kb_passages=state.get("kb_passages"),
                research_summary=state.get("research_summary"),
                extracted_fields=state.get("extracted_fields"),
                draft_response=state.get("draft_response"),
                draft_sources=state.get("draft_sources"),
                quality_score=state.get("quality_score"),
                quality_critique=state.get("quality_critique"),
                retry_count=state.get("retry_count") or 0,
                tool_calls=state.get("tool_calls"),
                route_reason=reason,
                resolved_at=_now() if automatic else None,
                lease_token=None, lease_expires_at=None,
            )
            .returning(Item)
        ).scalar_one_or_none()
        if item is None:
            return "lost"
        for action in state.get("proposed_actions") or []:
            session.add(ItemAction(item_id=item_id, status="proposed", **action))
        if automatic:
            message = outgoing_message(item, item.draft_response)
            session.add(message)
            session.flush()
            message_id = message.id
        add_event(session, item_id, "complete", {
            "status": status.value, "route": state.get("route"), "route_reason": reason,
            "would_have_been_automatic": flagged_would_auto(reason),
            "category": state.get("category"), "urgency": state.get("urgency"),
            "quality_score": state.get("quality_score"),
            "draft_response": state.get("draft_response"),
            "research_summary": state.get("research_summary"),
            "extracted_fields": state.get("extracted_fields"),
            "filename": item.subject if item.source == "upload" else None,
        })
        session.commit()
    if message_id:
        jobs.publish(jobs.DELIVER, message_id)
    return "done"


def _record_failure(item_id, token, attempts: int, temporary: bool, wait: int = 0) -> str:
    settings = get_settings()
    retry = temporary and attempts < settings.max_attempts
    delay = max(settings.retry_base_seconds * 2 ** (attempts - 1), min(wait, MAX_WAIT))
    if retry:
        message = ("The AI service's limit is used up for now. This continues by itself "
                   f"in about {round(delay / 60)} minutes." if delay >= 120
                   else "A temporary error occurred. Trying again.")
        values = {"next_attempt_at": _now() + timedelta(seconds=delay),
                  "queued_at": _now() + timedelta(seconds=delay)}
    else:
        message = (f"Processing failed after {attempts} attempts." if temporary
                   else "Processing failed.")
        values = {"status": ItemStatus.FAILED}
    with syncdb.session() as session:
        found = session.execute(
            update(Item).where(Item.id == item_id, Item.lease_token == token)
            .values(lease_token=None, lease_expires_at=None, processing_error=message, **values)
        ).rowcount
        if not found:
            return "lost"
        add_event(session, item_id, "retrying" if retry else "error",
                  {"error": message, "attempt": attempts})
        session.commit()
    if retry:
        jobs.publish(jobs.PROCESS, item_id, countdown=delay)
        return "retry"
    return "failed"


# ── After a review ────────────────────────────────────────────────────────────

def resume_review(item_id: str) -> str:
    """
    Continue the paused thread with the stored decision. The items row says who
    decided what; this only closes the graph run. Safe to run twice.
    """
    with syncdb.session() as session:
        item = session.get(Item, uuid.UUID(item_id))
    if item is None or not item.resume_pending:
        return "skipped"
    with checkpointer() as saver:
        graph = build_graph(saver)
        config = thread(item.id)
        if graph.get_state(config).next:
            graph.invoke(Command(resume={
                "action": item.review_action.value,
                "text": item.draft_response,
                "reviewer_id": str(item.reviewed_by),
            }), config, durability="sync")
    with syncdb.session() as session:
        session.execute(update(Item).where(Item.id == item.id).values(resume_pending=False))
        session.commit()
    return "done"
