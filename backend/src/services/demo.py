"""
The public demo (DEMO_MODE): throwaway workspaces that live for a day, and limits that
keep strangers from using up the model quota.
"""
from __future__ import annotations

import logging
import shutil
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import delete, func, select

from src import syncdb
from src.config import get_settings
from src.db import Business, BusinessUser, Item, User

logger = logging.getLogger(__name__)

# Nobody can register an address in this domain, so it marks demo accounts for cleanup.
DEMO_DOMAIN = "@demo.invalid"
LIFETIME = timedelta(hours=24)
BATCH = 20


def is_demo_email(email: str) -> bool:
    return email.strip().lower().endswith(DEMO_DOMAIN)


def check_message_limit(session, business_id: uuid.UUID) -> None:
    """Refuse a new message when the demo's daily limit is used up."""
    settings = get_settings()
    if not settings.demo_mode:
        return
    since = datetime.now(timezone.utc) - LIFETIME
    total, mine = session.execute(
        select(func.count(), func.count().filter(Item.business_id == business_id))
        .select_from(Item).where(Item.created_at >= since)
    ).one()
    if mine >= settings.demo_messages_per_workspace:
        raise HTTPException(status_code=429, detail="This demo workspace has used its messages for today.")
    if total >= settings.demo_messages_total:
        raise HTTPException(status_code=429, detail="The demo has used its messages for today. Try again tomorrow.")


def delete_expired() -> int:
    """Remove demo workspaces older than a day, with everything in them."""
    from src.services.kb_service import kb_base_path
    from src.services.processing import checkpointer

    with syncdb.session() as session:
        rows = session.execute(
            select(User.id, BusinessUser.business_id)
            .join(BusinessUser, BusinessUser.user_id == User.id)
            .where(User.email.like(f"%{DEMO_DOMAIN}"),
                   User.created_at < datetime.now(timezone.utc) - LIFETIME)
            .limit(BATCH)
        ).all()
        if not rows:
            return 0
        businesses = [row.business_id for row in rows]
        items = session.execute(select(Item.id).where(Item.business_id.in_(businesses))).scalars().all()
        with checkpointer() as saver:   # the saved steps hold message text too
            for item_id in items:
                saver.delete_thread(str(item_id))
        session.execute(delete(Business).where(Business.id.in_(businesses)))
        session.execute(delete(User).where(User.id.in_([row.id for row in rows])))
        session.commit()
    for business_id in businesses:
        shutil.rmtree(kb_base_path() / str(business_id), ignore_errors=True)
    logger.info("[DEMO] removed %d expired workspaces", len(rows))
    return len(rows)
