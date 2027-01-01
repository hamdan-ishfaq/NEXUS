"""
Router: /api/items
POST  /api/items          — submit an item, run the pipeline, return result
GET   /api/items          — list items for a business
GET   /api/items/{id}     — get single item with trace
PATCH /api/items/{id}     — approve / reject (human review queue)
"""

import asyncio
import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth import get_current_user, require_item_access, require_member
from src.db import AsyncSessionLocal, Item, ItemStatus, ReviewAction, User, get_db
from src.agents.graph import run_pipeline
from src.agents.routing import flagged_would_auto
from src.config import get_settings
from src.services.kb_service import add_document

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/items", tags=["items"])


# ── Request / Response schemas ────────────────────────────────────────────────

class SubmitItemRequest(BaseModel):
    business_id: str
    original_text: str
    item_type: str = "email"          # email | ticket | document | chat
    source_ref: Optional[str] = None  # external ID e.g. email message-id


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
    notice: Optional[str] = None         # something the reviewer should know; the action itself succeeded


MAX_DRAFT_CHARS = 20000


class ApproveRequest(BaseModel):
    action: str          # "approve" | "reject" | "edit"
    edited_response: Optional[str] = Field(default=None, max_length=MAX_DRAFT_CHARS)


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
    )


# ── Routes ────────────────────────────────────────────────────────────────────

@router.post("", response_model=ItemResponse, status_code=201)
async def submit_item(
    body: SubmitItemRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Submit an item and run the full LangGraph pipeline synchronously."""
    business = await require_member(db, user, body.business_id)
    item_id = str(uuid.uuid4())

    # Run pipeline (blocking — we'll add SSE streaming in next commit)
    result = run_pipeline(
        item_id=item_id,
        business_id=str(business.id),
        original_text=body.original_text,
        item_type=body.item_type,
    )

    # Determine DB status from pipeline route
    route = result.get("route", "human")
    status = "auto_handled" if route == "auto" else "pending_human"

    async with AsyncSessionLocal() as session:
        item = Item(
            id=uuid.UUID(item_id),
            business_id=business.id,
            item_type=body.item_type,
            original_text=body.original_text,
            status=status,
            category=result.get("category"),
            urgency=result.get("urgency"),
            draft_response=result.get("draft_response"),
            quality_score=result.get("quality_score"),
            route_reason=result.get("route_reason"),
        )
        session.add(item)

        await session.commit()
        await session.refresh(item)
        return _row_to_response(item)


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
        return [_row_to_response(r) for r in rows]


@router.get("/{item_id}", response_model=ItemResponse,
            dependencies=[Depends(require_item_access)])
async def get_item(item_id: uuid.UUID):
    async with AsyncSessionLocal() as session:
        row = await session.get(Item, item_id)
        if not row:
            raise HTTPException(status_code=404, detail="Item not found")
        return _row_to_response(row)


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
        await session.commit()
    response = _row_to_response(row)
    if body.action in ("approve", "edit"):
        response.notice = await _learn_approved_answer(row)
    return response
