"""
Router: /api/stream
POST /api/stream/process    — save and queue an item, then follow its progress
GET  /api/stream/{item_id}  — follow an item again (?after=<last event id>)

The events are rows that the worker writes while the graph runs, so closing the
page loses nothing and a reconnect continues after the last event seen.
"""

import asyncio
import json
import time
import uuid
from typing import AsyncGenerator

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth import get_current_user, require_item_access, require_member
from src.db import AsyncSessionLocal, BusinessUser, Item, ItemEvent, ItemType, User, get_db
from src.services.intake import save_item
from src.services.processing import ACTIVE

router = APIRouter(prefix="/api/stream", tags=["stream"])

POLL_SECONDS = 0.3
KEEPALIVE_SECONDS = 15
MAX_SECONDS = 900  # then the client reconnects with ?after=


class StreamRequest(BaseModel):
    business_id: str
    original_text: str
    item_type: ItemType = ItemType.EMAIL


def _sse(event: str, data: dict, event_id: int | None = None) -> str:
    """Format a Server-Sent Event string."""
    head = f"id: {event_id}\n" if event_id else ""
    return f"{head}event: {event}\ndata: {json.dumps(data)}\n\n"


async def _follow(item_id: uuid.UUID, user_id: uuid.UUID, after: int = 0) -> AsyncGenerator[str, None]:
    """Yield stored events until the item is no longer being processed."""
    yield _sse("start", {"item_id": str(item_id), "status": "processing"})
    started = last_sent = time.monotonic()
    while time.monotonic() - started < MAX_SECONDS:
        async with AsyncSessionLocal() as session:
            # Membership is checked on every read, so removing a user ends the stream.
            status = (await session.execute(
                select(Item.status)
                .join(BusinessUser, BusinessUser.business_id == Item.business_id)
                .where(Item.id == item_id, BusinessUser.user_id == user_id)
                .limit(1)
            )).scalar_one_or_none()
            if status is None:
                return
            # Read after the status: a final event is committed together with it.
            events = (await session.execute(
                select(ItemEvent.id, ItemEvent.event, ItemEvent.data)
                .where(ItemEvent.item_id == item_id, ItemEvent.id > after)
                .order_by(ItemEvent.id)
            )).all()
        for event_id, event, data in events:
            after = event_id
            yield _sse(event, data, event_id)
        if events:
            last_sent = time.monotonic()
        elif status not in ACTIVE:
            return
        elif time.monotonic() - last_sent > KEEPALIVE_SECONDS:
            last_sent = time.monotonic()
            yield ": keep-alive\n\n"
        await asyncio.sleep(POLL_SECONDS)


def follow_response(item_id: uuid.UUID, user_id: uuid.UUID, after: int = 0) -> StreamingResponse:
    return StreamingResponse(
        _follow(item_id, user_id, after),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",   # disable nginx buffering
            "Connection": "keep-alive",
        },
    )


@router.post("/process")
async def stream_process(
    body: StreamRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Save the item, queue it, and stream its progress as Server-Sent Events.

    POST with a JSON body and an Authorization header; read the response as a
    stream (EventSource cannot send headers).

    Events emitted:
      start          — the item is saved (carries its ID)
      step_started   — a pipeline step began
      agent_complete — a pipeline step finished
      retrying       — a temporary error; the worker will try again
      complete       — done: waiting for review, or handled automatically
      error          — processing failed; it can be retried from the dashboard
    """
    business = await require_member(db, user, body.business_id)
    item, _ = await asyncio.to_thread(
        save_item, business_id=business.id, original_text=body.original_text,
        item_type=body.item_type, source="stream",
    )
    user_id = user.id
    await db.close()  # see stream_item
    return follow_response(item.id, user_id)


@router.get("/{item_id}", dependencies=[Depends(require_item_access)])
async def stream_item(
    item_id: uuid.UUID,
    after: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Follow an existing item, from the event after `after`."""
    user_id = user.id
    # The request's session would otherwise stay in a transaction until the stream ends. That
    # keeps a pool connection busy and blocks CREATE INDEX CONCURRENTLY, which the worker may need.
    await db.close()
    return follow_response(item_id, user_id, after)
