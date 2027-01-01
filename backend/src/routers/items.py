"""
Router: /api/items
POST  /api/items          — submit an item, run the pipeline, return result
GET   /api/items          — list items for a business
GET   /api/items/{id}     — get single item with trace
PATCH /api/items/{id}     — approve / reject (human review queue)
"""

import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update

from src.auth import bearer_scheme, get_current_user
from src.db import AsyncSessionLocal, BusinessUser, Item, ItemStatus, ReviewAction, User, get_db
from src.agents.graph import run_pipeline
from src.agents.routing import flagged_would_auto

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
async def submit_item(body: SubmitItemRequest):
    """Submit an item and run the full LangGraph pipeline synchronously."""
    item_id = str(uuid.uuid4())

    # Run pipeline (blocking — we'll add SSE streaming in next commit)
    result = run_pipeline(
        item_id=item_id,
        business_id=body.business_id,
        original_text=body.original_text,
        item_type=body.item_type,
    )

    # Determine DB status from pipeline route
    route = result.get("route", "human")
    status = "auto_handled" if route == "auto" else "pending_human"

    async with AsyncSessionLocal() as session:
        item = Item(
            id=uuid.UUID(item_id),
            business_id=uuid.UUID(body.business_id) if _is_uuid(body.business_id) else uuid.uuid5(uuid.NAMESPACE_DNS, body.business_id),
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
):
    """List items for a business, optionally filtered by status."""
    async with AsyncSessionLocal() as session:
        stmt = select(Item).where(
            Item.business_id == (uuid.UUID(business_id) if _is_uuid(business_id) else uuid.uuid5(uuid.NAMESPACE_DNS, business_id))
        )
        if status:
            stmt = stmt.where(Item.status == status)
        stmt = stmt.order_by(Item.created_at.desc()).limit(limit).offset(offset)
        rows = (await session.execute(stmt)).scalars().all()
        return [_row_to_response(r) for r in rows]


@router.get("/{item_id}", response_model=ItemResponse)
async def get_item(item_id: str):
    async with AsyncSessionLocal() as session:
        row = await session.get(Item, uuid.UUID(item_id))
        if not row:
            raise HTTPException(status_code=404, detail="Item not found")
        return _row_to_response(row)


async def _optional_reviewer(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db=Depends(get_db),
) -> User | None:
    """The logged-in reviewer when a valid token is sent, else None (login is not enforced yet)."""
    if not credentials:
        return None
    try:
        return await get_current_user(credentials, db)
    except HTTPException:
        return None


async def _conflict(session, item_id: uuid.UUID, viewer: User | None) -> HTTPException:
    """Explain why a review could not be applied: who decided first and when.

    The reviewer's identity is shown only to a logged-in member of the item's business.
    """
    row = await session.get(Item, item_id)
    if row is None:
        return HTTPException(status_code=404, detail="Item not found")
    status = row.status.value if hasattr(row.status, "value") else str(row.status)
    if row.resolved_at is None:
        return HTTPException(status_code=409, detail=f"Item status is '{status}', it cannot be reviewed. Nothing was changed.")
    who = "another reviewer"
    if row.reviewed_by and viewer:
        member = await session.execute(
            select(BusinessUser.id).where(
                BusinessUser.business_id == row.business_id,
                BusinessUser.user_id == viewer.id,
            )
        )
        if member.first() is not None:
            reviewer = await session.get(User, row.reviewed_by)
            if reviewer:
                who = reviewer.email
    when = row.resolved_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return HTTPException(status_code=409, detail=f"Already {status} by {who} at {when}. Nothing was changed.")


@router.patch("/{item_id}", response_model=ItemResponse)
async def review_item(item_id: str, body: ApproveRequest, reviewer: User | None = Depends(_optional_reviewer)):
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
        "reviewed_by": reviewer.id if reviewer else None,
        "resolved_at": datetime.now(timezone.utc),
        # keep the AI draft the first time; later reads use draft_response
        "original_draft_response": func.coalesce(Item.original_draft_response, Item.draft_response),
    }
    if body.action == "edit":
        values["draft_response"] = text
    stmt = (
        update(Item)
        .where(Item.id == uuid.UUID(item_id), Item.status == ItemStatus.PENDING_HUMAN)
        .values(**values)
        .returning(Item)
        .execution_options(synchronize_session=False)
    )

    async with AsyncSessionLocal() as session:
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None:
            raise await _conflict(session, uuid.UUID(item_id), reviewer)
        if body.action == "approve":
            # Auto-learn: save approved draft to KB
            try:
                import os
                from src.services.kb_service import build_index
                kb_base = os.getenv("KB_BASE_PATH", "/home/mhamd/nexus/data/kb")
                kb_dir = os.path.join(kb_base, str(row.business_id))
                os.makedirs(kb_dir, exist_ok=True)
                learn_path = os.path.join(kb_dir, f"approved_{row.id}.txt")
                with open(learn_path, "w") as f:
                    f.write(f"Q: {row.original_text[:500]}\nA: {row.draft_response}\n")
                import asyncio
                import logging
                loop = asyncio.get_event_loop()
                loop.run_in_executor(None, build_index, str(row.business_id), kb_dir)
                logging.getLogger(__name__).info(f"[AUTOLEARN] Saved approved item {row.id} to KB")
            except Exception as learn_err:
                import logging
                logging.getLogger(__name__).error(f"[AUTOLEARN] Failed: {learn_err}")
        await session.commit()
        return _row_to_response(row)


def _is_uuid(s: str) -> bool:
    try:
        uuid.UUID(s)
        return True
    except ValueError:
        return False
