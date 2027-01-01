"""
Carries out an action a person approved, at most once. Like the outbox: when nobody can
tell whether it happened, it is marked "unclear" and a person decides, it is never repeated
automatically.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import update

from src import syncdb
from src.config import get_settings
from src.db import Item, ItemAction
from src.services import tool_servers

logger = logging.getLogger(__name__)

UNCLEAR_NOTE = "No clear answer came back. Check in the other system whether it was done."


def _finish(action_id, status: str, result: str) -> str:
    with syncdb.session() as session:
        # "unclear" too: the sweep may have given up on a slow call that then answered.
        session.execute(
            update(ItemAction)
            .where(ItemAction.id == action_id, ItemAction.status.in_(("running", "unclear")))
            .values(status=status, result=result, lease_expires_at=None,
                    finished_at=datetime.now(timezone.utc)))
        session.commit()
    return status


def run_action(action_id: str) -> str:
    """Returns what happened: skipped, done, failed or unclear."""
    expires = datetime.now(timezone.utc) + timedelta(seconds=get_settings().lease_seconds)
    with syncdb.session() as session:
        action = session.execute(
            update(ItemAction)
            .where(ItemAction.id == uuid.UUID(action_id), ItemAction.status == "approved")
            .values(status="running", lease_expires_at=expires).returning(ItemAction)
        ).scalar_one_or_none()
        business_id = session.get(Item, action.item_id).business_id if action else None
        session.commit()
    if action is None:
        return "skipped"

    server = next((s for s in tool_servers.servers_for(business_id)
                   if s.name == action.server and action.tool in s.act), None)
    if server is None:
        return _finish(action.id, "failed", "This tool is no longer available. Nothing was done.")
    try:
        answer = tool_servers.call(server, action.tool, action.arguments, reference=str(action.id))
    except tool_servers.NotReached:
        logger.warning("[ACTION] %s could not be reached", server.name, exc_info=True)
        return _finish(action.id, "failed", f"{server.name} could not be reached. Nothing was done.")
    except Exception:
        logger.exception("[ACTION] %s: no clear answer", action.id)
        return _finish(action.id, "unclear", UNCLEAR_NOTE)
    return _finish(action.id, "failed" if answer.is_error else "done", answer.text)
