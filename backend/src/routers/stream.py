"""
Router: /api/stream
POST /api/stream/process — submit item, stream pipeline events via SSE
"""

import asyncio
import json
import logging
import uuid
from typing import AsyncGenerator

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from src.agents.graph import stream_pipeline
from src.agents.routing import flagged_would_auto
from src.auth import get_current_user, require_member
from src.db import AsyncSessionLocal, Item, User, get_db

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/stream", tags=["stream"])


class StreamRequest(BaseModel):
    business_id: str
    original_text: str
    item_type: str = "email"


def _sse(event: str, data: dict) -> str:
    """Format a Server-Sent Event string."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


async def _run_and_stream(
    item_id: str,
    business_id: str,
    original_text: str,
    item_type: str,
) -> AsyncGenerator[str, None]:
    """
    Run the LangGraph pipeline in a thread (it's sync),
    streaming SSE events as each agent completes.
    """
    # Send initial event
    yield _sse("start", {
        "item_id": item_id,
        "status": "processing",
        "message": "Pipeline started",
    })

    final_state = None
    loop = asyncio.get_event_loop()

    # Collect events from the sync generator in a thread
    def collect_events():
        events = []
        for node_name, state in stream_pipeline(item_id, business_id, original_text, item_type):
            events.append((node_name, dict(state)))
        return events

    try:
        events = await loop.run_in_executor(None, collect_events)
    except Exception:
        logger.exception("[STREAM] Pipeline failed for item %s", item_id)
        yield _sse("error", {"item_id": item_id, "error": "Processing failed"})
        return

    # Stream events one by one with a small delay for visual effect
    for node_name, state in events:
        payload = {
            "item_id":    item_id,
            "agent":      node_name,
            "category":   state.get("category"),
            "urgency":    state.get("urgency"),
            "quality_score": state.get("quality_score"),
            "route":      state.get("route"),
            "route_reason": state.get("route_reason"),
            "has_draft":  bool(state.get("draft_response")),
        }
        yield _sse("agent_complete", payload)
        await asyncio.sleep(0.05)   # tiny gap so browser renders each event
        final_state = state

    if not final_state:
        yield _sse("error", {"item_id": item_id, "error": "Pipeline produced no output"})
        return

    # Persist to DB
    route = final_state.get("route", "human")
    status = "auto_handled" if route == "auto" else "pending_human"

    try:
        async with AsyncSessionLocal() as session:
            item = Item(
                id=uuid.UUID(item_id),
                business_id=uuid.UUID(business_id),
                item_type=item_type,
                original_text=original_text,
                status=status,
                category=final_state.get("category"),
                urgency=final_state.get("urgency"),
                draft_response=final_state.get("draft_response"),
                quality_score=final_state.get("quality_score"),
                route_reason=final_state.get("route_reason"),
            )
            session.add(item)
            await session.commit()
    except Exception:
        logger.exception("[STREAM] Save failed for item %s", item_id)
        yield _sse("error", {"item_id": item_id, "error": "Could not save the result"})
        return

    # Final complete event
    yield _sse("complete", {
        "item_id":       item_id,
        "route":         final_state.get("route"),
        "route_reason":  final_state.get("route_reason"),
        "would_have_been_automatic": flagged_would_auto(final_state.get("route_reason")),
        "category":      final_state.get("category"),
        "urgency":       final_state.get("urgency"),
        "quality_score": final_state.get("quality_score"),
        "draft_response": final_state.get("draft_response"),
        "status":        status,
    })


@router.post("/process")
async def stream_process(
    body: StreamRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Stream pipeline execution as Server-Sent Events.

    POST with a JSON body and an Authorization header; read the response as a
    stream (EventSource cannot send headers).

    Events emitted:
      start          — pipeline started
      agent_complete — one agent finished (triage/context/research/draft/quality/router)
      complete       — full pipeline done, item saved to DB
      error          — something failed
    """
    business = await require_member(db, user, body.business_id)
    item_id = str(uuid.uuid4())

    return StreamingResponse(
        _run_and_stream(item_id, str(business.id), body.original_text, body.item_type),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",   # disable nginx buffering
            "Connection": "keep-alive",
        },
    )
