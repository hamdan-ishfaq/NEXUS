"""
Router: /api/items
POST  /api/items          — save an item and queue it for a worker
GET   /api/items          — list items for a business
GET   /api/items/{id}     — get single item with trace
PATCH /api/items/{id}     — approve / edit / reject (human review queue)
POST  /api/items/{id}/retry    — queue a failed item again
POST  /api/items/{id}/delivery — send a held/failed/unclear reply, or mark it sent
"""

import asyncio
import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src import jobs
from src.agents.context import sender_address
from src.agents.routing import flagged_would_auto
from src.auth import get_current_user, require_item_access, require_member
from src.config import get_settings
from src.db import (
    AgentTrace, AsyncSessionLocal, Item, ItemAction, ItemEvent, ItemStatus, ItemType, Outbox,
    ReviewAction, User, get_db,
)
from src.services.intake import external_key, save_item
from src.services.kb_service import add_document
from src.services.outbox import outgoing_message

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/items", tags=["items"])


# ── Request / Response schemas ────────────────────────────────────────────────

class SubmitItemRequest(BaseModel):
    business_id: str
    original_text: str
    item_type: ItemType = ItemType.EMAIL
    source_ref: Optional[str] = None  # external ID e.g. email message-id
    sender_email: Optional[str] = None  # where an approved reply goes


class ActionResponse(BaseModel):
    id: str
    server: str
    tool: str
    arguments: dict
    status: str                          # see db.ItemAction
    result: Optional[str] = None


class ItemResponse(BaseModel):
    id: str
    business_id: str
    item_type: str
    original_text: str
    status: str
    route: Optional[str]                 # the stored route reason (human-readable)
    would_have_been_automatic: bool = False
    category: Optional[str]
    urgency: Optional[int]
    draft_response: Optional[str]
    quality_score: Optional[float]
    created_at: datetime
    updated_at: datetime
    steps: list[str] = []                # pipeline steps that have finished
    processing_error: Optional[str] = None
    sender_email: Optional[str] = None
    delivery: Optional[dict] = None      # the outgoing reply, once decided
    sending_enabled: bool = False
    notice: Optional[str] = None         # something the reviewer should know; the action itself succeeded
    source: Optional[str] = None         # where it came from: api, stream, gmail, upload ...
    subject: Optional[str] = None
    passages: list[dict] = []            # the knowledge base passages the writer was given
    critique: Optional[str] = None       # what the quality check objected to
    original_draft: Optional[str] = None  # the draft before a person reviewed it
    resolved_at: Optional[datetime] = None
    reviewed_by: Optional[str] = None    # the reviewer's e-mail address
    tool_calls: list[dict] = []          # what the agents looked up: tool, args, result
    actions: list[ActionResponse] = []   # what they proposed to do


class ActionDecision(BaseModel):
    action: str          # "run" | "mark_done"


class DeliveryRequest(BaseModel):
    action: str          # "send" | "mark_sent"


MAX_DRAFT_CHARS = 20000


class ApproveRequest(BaseModel):
    action: str          # "approve" | "reject" | "edit"
    edited_response: Optional[str] = Field(default=None, max_length=MAX_DRAFT_CHARS)
    approved_actions: list[uuid.UUID] = []  # proposed actions to carry out; all others are declined


class TraceStep(BaseModel):
    step: str
    status: str                 # done | error
    duration_ms: int
    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    models: list[str] = []
    tools: list[dict] = []      # tool, ms, ok
    error: Optional[str] = None


# ── Helpers ───────────────────────────────────────────────────────────────────

def _row_to_response(row: Item) -> ItemResponse:
    return ItemResponse(
        id=str(row.id),
        business_id=str(row.business_id),
        item_type=row.item_type.value if hasattr(row.item_type, "value") else str(row.item_type),
        original_text=row.original_text,
        status=row.status.value if hasattr(row.status, "value") else str(row.status),
        route=row.route_reason,
        would_have_been_automatic=flagged_would_auto(row.route_reason),
        category=row.category.value if row.category else None,
        urgency=row.urgency,
        draft_response=row.draft_response,
        quality_score=float(row.quality_score) if row.quality_score else None,
        created_at=row.created_at,
        updated_at=row.created_at,
        processing_error=row.processing_error,
        sender_email=row.sender_email,
        sending_enabled=get_settings().outbound_sending_enabled,
        source=row.source,
        subject=row.subject,
        passages=[{"source": p.get("source") or "Document", "text": p.get("text") or ""}
                  for p in row.kb_passages or []],
        critique=row.quality_critique or None,
        original_draft=row.original_draft_response,
        resolved_at=row.resolved_at,
        tool_calls=row.tool_calls or [],
    )


async def _responses(session: AsyncSession, rows) -> list[ItemResponse]:
    """Items with their finished steps and delivery status."""
    items = {row.id: _row_to_response(row) for row in rows}
    reviewers = {row.id: row.reviewed_by for row in rows if row.reviewed_by}
    if reviewers:
        emails = dict((await session.execute(
            select(User.id, User.email).where(User.id.in_(set(reviewers.values())))
        )).all())
        for item_id, user_id in reviewers.items():
            items[item_id].reviewed_by = emails.get(user_id)
    if items:
        events = await session.execute(
            select(ItemEvent.item_id, ItemEvent.data)
            .where(ItemEvent.item_id.in_(items), ItemEvent.event == "agent_complete")
            .order_by(ItemEvent.id)
        )
        for item_id, data in events:
            if data["agent"] not in items[item_id].steps:
                items[item_id].steps.append(data["agent"])
        proposed = await session.execute(
            select(ItemAction).where(ItemAction.item_id.in_(items)).order_by(ItemAction.created_at, ItemAction.id)
            .execution_options(populate_existing=True)
        )
        for action in proposed.scalars():
            items[action.item_id].actions.append(ActionResponse(
                id=str(action.id), server=action.server, tool=action.tool,
                arguments=action.arguments, status=action.status, result=action.result))
        messages = await session.execute(
            select(Outbox).where(Outbox.item_id.in_(items))
            .execution_options(populate_existing=True)
        )
        for message in messages.scalars():
            items[message.item_id].delivery = {
                "status": message.status, "to": message.to_address,
                "error": message.last_error, "sent_at": message.sent_at,
            }
    return list(items.values())


# ── Routes ────────────────────────────────────────────────────────────────────

@router.post("", response_model=ItemResponse, status_code=201)
async def submit_item(
    body: SubmitItemRequest,
    response: Response,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Save an item and queue it. Answers at once; a worker runs the pipeline.
    Sending the same source_ref again returns the first item (200).
    """
    business = await require_member(db, user, body.business_id)
    item, created = await asyncio.to_thread(
        save_item, business_id=business.id, original_text=body.original_text,
        item_type=body.item_type, source="api",
        external_id=external_key("api", body.source_ref),
        sender_email=sender_address(body.sender_email or ""),
    )
    if not created:
        response.status_code = 200
    async with AsyncSessionLocal() as session:
        return (await _responses(session, [await session.get(Item, item.id)]))[0]


@router.get("", response_model=list[ItemResponse])
async def list_items(
    business_id: str = Query(...),
    status: Optional[str] = Query(None),
    limit: int = Query(50, le=200),
    offset: int = Query(0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List items for a business, optionally filtered by status."""
    business = await require_member(db, user, business_id)
    async with AsyncSessionLocal() as session:
        stmt = select(Item).where(Item.business_id == business.id)
        if status:
            stmt = stmt.where(Item.status == status)
        stmt = stmt.order_by(Item.created_at.desc()).limit(limit).offset(offset)
        rows = (await session.execute(stmt)).scalars().all()
        return await _responses(session, rows)


@router.get("/{item_id}", response_model=ItemResponse,
            dependencies=[Depends(require_item_access)])
async def get_item(item_id: uuid.UUID):
    async with AsyncSessionLocal() as session:
        row = await session.get(Item, item_id)
        if not row:
            raise HTTPException(status_code=404, detail="Item not found")
        return (await _responses(session, [row]))[0]


@router.get("/{item_id}/trace", response_model=list[TraceStep],
            dependencies=[Depends(require_item_access)])
async def get_trace(item_id: uuid.UUID):
    """What each processing step cost, in order. Failed and repeated attempts are included."""
    async with AsyncSessionLocal() as session:
        rows = (await session.execute(
            select(AgentTrace).where(AgentTrace.item_id == item_id).order_by(AgentTrace.created_at)
        )).scalars()
        return [TraceStep(**{**(row.output_data or {}), "step": row.agent_name, "status": row.status,
                             "duration_ms": row.duration_ms or 0, "error": row.error}) for row in rows]


@router.post("/{item_id}/retry", response_model=ItemResponse,
             dependencies=[Depends(require_item_access)])
async def retry_item(item_id: uuid.UUID):
    """Queue a failed item again. It continues at the step that failed."""
    async with AsyncSessionLocal() as session:
        row = (await session.execute(
            update(Item)
            .where(Item.id == item_id, Item.status == ItemStatus.FAILED)
            .values(status=ItemStatus.PENDING, attempts=0, processing_error=None,
                    next_attempt_at=None, queued_at=datetime.now(timezone.utc))
            .returning(Item)
            .execution_options(synchronize_session=False)
        )).scalar_one_or_none()
        if row is None:
            raise HTTPException(status_code=409, detail="Only a failed item can be retried.")
        await session.commit()
        await asyncio.to_thread(jobs.publish, jobs.PROCESS, item_id)
        return (await _responses(session, [row]))[0]


# action -> (delivery states it is allowed from, new state)
DELIVERY_ACTIONS = {
    "send": (("held", "failed", "unclear"), "pending"),
    "mark_sent": (("unclear",), "sent"),
}


@router.post("/{item_id}/delivery", response_model=ItemResponse,
             dependencies=[Depends(require_item_access)])
async def resolve_delivery(
    item_id: uuid.UUID,
    body: DeliveryRequest,
    user: User = Depends(get_current_user),
):
    """A person decides about a reply that is held, failed or unclear."""
    if body.action not in DELIVERY_ACTIONS:
        raise HTTPException(status_code=400, detail="action must be send | mark_sent")
    if body.action == "send" and not get_settings().outbound_sending_enabled:
        raise HTTPException(status_code=409, detail="Sending is switched off")
    allowed, new_status = DELIVERY_ACTIONS[body.action]
    now = datetime.now(timezone.utc)
    values = {"status": new_status, "resolved_by": user.id, "last_error": None,
              "lease_token": None, "lease_expires_at": None}
    if new_status == "pending":
        values.update(attempts=0, next_attempt_at=func.now())
    else:
        values["sent_at"] = now
    async with AsyncSessionLocal() as session:
        message_id = (await session.execute(
            update(Outbox)
            .where(Outbox.item_id == item_id, Outbox.status.in_(allowed))
            .values(**values)
            .returning(Outbox.id)
            .execution_options(synchronize_session=False)
        )).scalar_one_or_none()
        if message_id is None:
            raise HTTPException(
                status_code=409, detail="The delivery status has changed. Nothing was done.")
        await session.commit()
        if new_status == "pending":
            await asyncio.to_thread(jobs.publish, jobs.DELIVER, message_id)
        return (await _responses(session, [await session.get(Item, item_id)]))[0]


# decision -> (states it is allowed from, new state)
ACTION_DECISIONS = {
    "run": (("failed", "unclear"), "approved"),
    "mark_done": (("unclear",), "done"),
}


@router.post("/{item_id}/actions/{action_id}", response_model=ItemResponse,
             dependencies=[Depends(require_item_access)])
async def resolve_action(
    item_id: uuid.UUID, action_id: uuid.UUID, body: ActionDecision,
    user: User = Depends(get_current_user),
):
    """A person decides about an approved action that failed or has no clear result."""
    if body.action not in ACTION_DECISIONS:
        raise HTTPException(status_code=400, detail="action must be run | mark_done")
    allowed, new_status = ACTION_DECISIONS[body.action]
    async with AsyncSessionLocal() as session:
        found = (await session.execute(
            update(ItemAction)
            .where(ItemAction.id == action_id, ItemAction.item_id == item_id, ItemAction.status.in_(allowed))
            .values(status=new_status, decided_by=user.id, queued_at=datetime.now(timezone.utc),
                    lease_expires_at=None, result=None if new_status == "approved" else "Marked as done by a person.")
        )).rowcount
        if not found:
            raise HTTPException(status_code=409, detail="The action's status has changed. Nothing was done.")
        await session.commit()
        if new_status == "approved":
            await asyncio.to_thread(jobs.publish, jobs.ACT, action_id)
        return (await _responses(session, [await session.get(Item, item_id)]))[0]


async def _conflict(session, item_id: uuid.UUID) -> HTTPException:
    """Explain why a review could not be applied: who decided first and when.

    Only called after require_item_access, so the caller belongs to the item's business.
    """
    row = await session.get(Item, item_id)
    if row is None:
        return HTTPException(status_code=404, detail="Item not found")
    status = row.status.value if hasattr(row.status, "value") else str(row.status)
    if row.resolved_at is None:
        return HTTPException(status_code=409, detail=f"Item status is '{status}', it cannot be reviewed. Nothing was changed.")
    who = "another reviewer"
    if row.reviewed_by:
        reviewer = await session.get(User, row.reviewed_by)
        if reviewer:
            who = reviewer.email
    when = row.resolved_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return HTTPException(status_code=409, detail=f"Already {status} by {who} at {when}. Nothing was changed.")


async def _learn_approved_answer(row: Item) -> Optional[str]:
    """Add the approved answer (the edited text, if it was edited) to the business's knowledge base.

    Runs after the approval is saved and never undoes it. Returns a notice when it fails.
    """
    if not get_settings().auto_learn_enabled or not (row.draft_response or "").strip():
        return None
    content = f"Q: {row.original_text[:500]}\nA: {row.draft_response}\n"
    try:
        await asyncio.to_thread(
            add_document, str(row.business_id), f"approved_{row.id}.txt", "Approved answer", content,
        )
    except Exception:
        logger.exception("[AUTOLEARN] Could not index approved item %s", row.id)
        return "Approved, but the answer could not be added to the knowledge base."
    return None


@router.patch("/{item_id}", response_model=ItemResponse,
              dependencies=[Depends(require_item_access)])
async def review_item(
    item_id: uuid.UUID,
    body: ApproveRequest,
    reviewer: User = Depends(get_current_user),
):
    """Human approves, rejects, or edits a draft in the review queue.

    One UPDATE ... WHERE status = 'pending_human': when two reviewers act at
    once, the database lets only one of them change the row; the other gets 409.
    """
    if body.action not in ("approve", "reject", "edit"):
        raise HTTPException(status_code=400, detail="action must be approve | reject | edit")
    text = (body.edited_response or "").strip()
    if body.action == "edit" and not text:
        raise HTTPException(status_code=400, detail="edited_response required for action=edit")

    new_status, review_action = {
        "approve": (ItemStatus.APPROVED, ReviewAction.APPROVE),
        "reject": (ItemStatus.REJECTED, ReviewAction.REJECT),
        "edit": (ItemStatus.APPROVED, ReviewAction.EDIT),
    }[body.action]
    values = {
        "status": new_status,
        "review_action": review_action,
        "reviewed_by": reviewer.id,
        "resolved_at": datetime.now(timezone.utc),
        # keep the AI draft the first time; later reads use draft_response
        "original_draft_response": func.coalesce(Item.original_draft_response, Item.draft_response),
    }
    # the worker closes the paused graph run afterwards
    values["resume_pending"] = True
    values["queued_at"] = datetime.now(timezone.utc)
    if body.action == "edit":
        values["draft_response"] = text
    stmt = (
        update(Item)
        .where(Item.id == item_id, Item.status == ItemStatus.PENDING_HUMAN)
        .values(**values)
        .returning(Item)
        .execution_options(synchronize_session=False)
    )

    async with AsyncSessionLocal() as session:
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None:
            raise await _conflict(session, item_id)
        # The decision, its actions and the outgoing reply are saved in one transaction.
        wanted = set(body.approved_actions) if new_status == ItemStatus.APPROVED else set()
        approved = []
        for action in (await session.execute(
            select(ItemAction).where(ItemAction.item_id == row.id, ItemAction.status == "proposed")
        )).scalars():
            action.status = "approved" if action.id in wanted else "declined"
            action.decided_by = reviewer.id
            action.queued_at = datetime.now(timezone.utc)
            if action.id in wanted:
                approved.append(action.id)
        if len(approved) != len(wanted):
            raise HTTPException(status_code=409, detail="The proposed actions have changed. Nothing was done.")
        message = None
        if new_status == ItemStatus.APPROVED and row.draft_response:
            message = outgoing_message(row, row.draft_response)
            session.add(message)
        await session.commit()
        response = (await _responses(session, [row]))[0]
    await asyncio.to_thread(jobs.publish, jobs.RESUME, row.id)
    for action_id in approved:
        await asyncio.to_thread(jobs.publish, jobs.ACT, action_id)
    if message is not None and message.status == "pending":
        await asyncio.to_thread(jobs.publish, jobs.DELIVER, message.id)
    # Learning runs after the commit and never undoes or blocks the approval.
    if body.action in ("approve", "edit"):
        response.notice = await _learn_approved_answer(row)
    return response
