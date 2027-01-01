"""
Runs on a timer: finds work that no job is looking after any more (a dead
worker, a lost or unpublished job) and queues it again.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, or_, select, update

from src import jobs, syncdb
from src.config import get_settings
from src.db import Item, ItemAction, ItemStatus, Outbox
from src.services.actions import UNCLEAR_NOTE as ACTION_UNCLEAR
from src.services.demo import delete_expired
from src.services.outbox import UNCLEAR_NOTE
from src.services.processing import ACTIVE, add_event

logger = logging.getLogger(__name__)
BATCH = 100


def sweep() -> dict:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    stale = now - timedelta(seconds=settings.requeue_after_seconds)
    expired = and_(Item.lease_token.isnot(None), Item.lease_expires_at < func.now())
    lost = and_(
        Item.lease_token.is_(None),
        or_(Item.next_attempt_at.is_(None), Item.next_attempt_at <= func.now()),
        or_(Item.queued_at.is_(None), Item.queued_at < stale),
    )

    with syncdb.session() as session:
        # A step that keeps killing its worker must end up visible, not looping.
        dead = session.execute(
            update(Item)
            .where(Item.status.in_(ACTIVE), Item.attempts >= settings.max_attempts,
                   or_(expired, Item.lease_token.is_(None)))
            .values(status=ItemStatus.FAILED, lease_token=None, lease_expires_at=None,
                    processing_error="Processing stopped unexpectedly too many times.")
            .returning(Item.id)
        ).scalars().all()
        for item_id in dead:
            add_event(session, item_id, "error",
                      {"error": "Processing stopped unexpectedly too many times."})

        items = session.execute(
            select(Item.id).where(Item.status.in_(ACTIVE), or_(expired, lost))
            .limit(BATCH).with_for_update(skip_locked=True)
        ).scalars().all()
        resumes = session.execute(
            select(Item.id).where(Item.resume_pending, or_(
                Item.queued_at.is_(None), Item.queued_at < stale))
            .limit(BATCH).with_for_update(skip_locked=True)
        ).scalars().all()
        if items or resumes:
            session.execute(update(Item).where(Item.id.in_([*items, *resumes]))
                            .values(queued_at=now))

        # A send that was interrupted may have reached the server: ask a person.
        unclear = session.execute(
            update(Outbox)
            .where(Outbox.status == "sending", Outbox.lease_expires_at < func.now())
            .values(status="unclear", last_error=UNCLEAR_NOTE)
        ).rowcount
        unclear += session.execute(
            update(ItemAction)
            .where(ItemAction.status == "running", ItemAction.lease_expires_at < func.now())
            .values(status="unclear", result=ACTION_UNCLEAR)
        ).rowcount
        actions = session.execute(
            update(ItemAction)
            .where(ItemAction.status == "approved", ItemAction.queued_at < stale)
            .values(queued_at=now).returning(ItemAction.id)
        ).scalars().all()
        messages = session.execute(
            select(Outbox.id).where(Outbox.status == "pending",
                                    Outbox.next_attempt_at <= func.now())
            .limit(BATCH)
        ).scalars().all()
        session.commit()

    for item_id in items:
        jobs.publish(jobs.PROCESS, item_id)
    for item_id in resumes:
        jobs.publish(jobs.RESUME, item_id)
    for action_id in actions:
        jobs.publish(jobs.ACT, action_id)
    for message_id in messages:
        jobs.publish(jobs.DELIVER, message_id)
    result = {"failed": len(dead), "items": len(items), "resumes": len(resumes),
              "unclear": unclear, "messages": len(messages), "actions": len(actions)}
    try:
        delete_expired()
    except Exception:
        logger.exception("[SWEEP] Could not remove expired demo workspaces")
    if any(result.values()):
        logger.info("[SWEEP] %s", result)
    return result
