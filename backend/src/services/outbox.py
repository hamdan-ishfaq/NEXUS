"""
Transactional outbox for replies.

The decision (approval, or automatic handling) and the message are written in
one transaction. A worker sends it afterwards. SMTP cannot promise exactly once:
when it is not known whether the server took a message, it is marked "unclear"
and a person decides. It is never sent again by itself.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, update

from src import jobs, syncdb
from src.config import get_settings
from src.db import Item, Outbox

logger = logging.getLogger(__name__)

UNCLEAR_NOTE = ("The mail server did not confirm. The reply may or may not have arrived: "
                "check the mailbox before sending again.")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def outgoing_message(item: Item, body: str) -> Outbox:
    """The row to add in the same transaction as the decision."""
    subject = (item.subject or "your message").replace("\r", " ").replace("\n", " ")
    if not subject.lower().startswith("re:"):
        subject = f"Re: {subject}"
    if not item.sender_email:
        status = "no_address"
    elif get_settings().outbound_sending_enabled:
        status = "pending"
    else:
        status = "held"
    return Outbox(
        id=uuid.uuid4(), item_id=item.id, to_address=item.sender_email, subject=subject[:500],
        body=body, in_reply_to=item.reply_to_message_id, status=status,
    )


def deliver(message_id: str) -> str:
    """Send one pending message. Returns what happened."""
    from src.services.gmail_service import SendError, send_email

    settings = get_settings()
    message_id = uuid.UUID(message_id)
    token = uuid.uuid4()
    due = (Outbox.id == message_id, Outbox.status == "pending",
           Outbox.next_attempt_at <= func.now())
    with syncdb.session() as session:
        if not settings.outbound_sending_enabled:
            # Switched off after approval: hold it, so nothing leaves by surprise later.
            session.execute(update(Outbox).where(*due).values(status="held"))
            session.commit()
            return "held"
        message = session.execute(
            update(Outbox).where(*due).values(
                status="sending", lease_token=token, attempts=Outbox.attempts + 1,
                lease_expires_at=_now() + timedelta(seconds=settings.lease_seconds),
            ).returning(Outbox)
        ).scalar_one_or_none()
        session.commit()
    if message is None:
        return "skipped"

    delay = None
    try:
        send_email(
            to_email=message.to_address, subject=message.subject, body=message.body,
            in_reply_to=message.in_reply_to or "", message_id=f"<nexus.{message.id}@nexus>",
        )
        values = {"status": "sent", "sent_at": _now(), "last_error": None}
    except SendError as error:
        logger.error("[OUTBOX] %s: %s", message.id, error)
        if error.kind == "unclear":
            values = {"status": "unclear", "last_error": UNCLEAR_NOTE}
        elif error.kind == "temporary" and message.attempts < settings.send_max_attempts:
            delay = settings.retry_base_seconds * 2 ** (message.attempts - 1)
            values = {"status": "pending", "last_error": str(error),
                      "next_attempt_at": _now() + timedelta(seconds=delay)}
        else:
            values = {"status": "failed", "last_error": str(error)}
    except Exception:
        logger.exception("[OUTBOX] %s: unexpected error while sending", message.id)
        values = {"status": "unclear", "last_error": UNCLEAR_NOTE}

    with syncdb.session() as session:
        # "unclear" too: the sweep may have given up on a slow send that then answered.
        session.execute(
            update(Outbox)
            .where(Outbox.id == message.id, Outbox.lease_token == token,
                   Outbox.status.in_(("sending", "unclear")))
            .values(lease_expires_at=None, **values)
        )
        session.commit()
    if delay is not None:
        jobs.publish(jobs.DELIVER, message.id, countdown=delay)
    return values["status"]
