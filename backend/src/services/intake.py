"""
Save first. Every way in (API, webhooks, Gmail, stream, PDF upload) stores the
item in PostgreSQL before any AI work, then queues it for a worker.
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from src import jobs, syncdb
from src.db import Item, ItemStatus, ItemType
from src.services.demo import check_message_limit

MAX_EXTERNAL_ID = 512


def _clean(value: str | None, limit: int | None = None) -> str | None:
    if value is None:
        return None
    value = value.replace("\x00", "")  # PostgreSQL text cannot hold NUL
    return value[:limit] if limit else value


def external_key(kind: str, value: str | None) -> str | None:
    """A provider's message ID or token as a stable, bounded key."""
    value = (value or "").strip().replace("\x00", "")
    if not value:
        return None
    key = f"{kind}:{value}"
    if len(key) > MAX_EXTERNAL_ID:
        key = f"{kind}:sha256:{hashlib.sha256(value.encode()).hexdigest()}"
    return key


def save_item(*, business_id, original_text: str, source: str, item_type: str = "email",
              external_id: str | None = None, sender_email: str | None = None,
              subject: str | None = None, reply_to_message_id: str | None = None,
              auto_reply_allowed: bool = True) -> tuple[Item, bool]:
    """
    Store one inbound item and queue it. Returns (item, created).
    created is False when this external_id was stored before: nothing new happens.
    Raises if the database write fails, so the caller can tell the provider.
    """
    business_id = uuid.UUID(str(business_id))
    values = {
        "id": uuid.uuid4(), "business_id": business_id, "item_type": ItemType(item_type),
        "status": ItemStatus.PENDING, "original_text": _clean(original_text),
        "source": source, "external_id": external_id,
        "sender_email": _clean(sender_email, 320) or None, "subject": _clean(subject, 500),
        "reply_to_message_id": _clean(reply_to_message_id, 500),
        "auto_reply_allowed": auto_reply_allowed, "retry_count": 0,
        "queued_at": datetime.now(timezone.utc),
    }
    statement = insert(Item).values(**values).on_conflict_do_nothing(
        index_elements=["business_id", "external_id"],
        index_where=text("external_id IS NOT NULL"),
    ).returning(Item.id)

    with syncdb.session() as session:
        check_message_limit(session, business_id)
        created = session.execute(statement).scalar_one_or_none() is not None
        session.commit()
        if created:
            item = session.get(Item, values["id"])
        else:
            item = session.execute(select(Item).where(
                Item.business_id == business_id, Item.external_id == external_id
            )).scalar_one()

    if created:
        jobs.publish(jobs.PROCESS, item.id)
    return item, created
