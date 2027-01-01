"""
Share Router
POST /api/share/{business_id}  — generate a share token (auth required)
GET  /api/share/{token}        — get business data for a share token (no auth)
DELETE /api/share/{token}      — revoke a token (auth required)
GET  /api/share/{business_id}/list — list all tokens for a business (auth required)
"""
from __future__ import annotations
import secrets
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.db import get_db, AsyncSessionLocal, Business
from src.auth import get_business_access, get_current_user

router = APIRouter(prefix="/api/share", tags=["share"])


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class CreateShareTokenRequest(BaseModel):
    label:      str = "Client Demo Link"
    expires_in_days: int = Field(default=30, ge=1, le=90)


class ShareTokenResponse(BaseModel):
    token:      str
    label:      str
    share_url:  str
    created_at: datetime
    expires_at: datetime | None


class ShareDataResponse(BaseModel):
    business_name: str
    business_slug: str
    token_label:   str
    stats:         dict
    recent_items:  list[dict]


# ---------------------------------------------------------------------------
# Create share token (requires auth)
# ---------------------------------------------------------------------------

@router.post("/{business_id}", response_model=ShareTokenResponse, status_code=201)
async def create_share_token(
    body:        CreateShareTokenRequest,
    business:    Business = Depends(get_business_access),
):
    from datetime import timedelta

    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(days=body.expires_in_days)
    async with AsyncSessionLocal() as db:
        await db.execute(text("""
            INSERT INTO share_tokens (id, business_id, token, label, expires_at)
            VALUES (:id, :bid, :token, :label, :expires_at)
        """), {
            "id":         str(uuid.uuid4()),
            "bid":        str(business.id),
            "token":      token,
            "label":      body.label,
            "expires_at": expires_at,
        })
        await db.commit()

    return ShareTokenResponse(
        token      = token,
        label      = body.label,
        share_url  = f"/share/{token}",
        created_at = datetime.now(timezone.utc),
        expires_at = expires_at,
    )


# ---------------------------------------------------------------------------
# Get share data — NO AUTH, public endpoint
# ---------------------------------------------------------------------------

@router.get("/view/{token}", response_model=ShareDataResponse)
async def get_share_data(token: str):
    async with AsyncSessionLocal() as db:
        # Validate token
        result = await db.execute(text("""
            SELECT st.business_id, st.label, st.expires_at, st.is_active,
                   b.name as business_name, b.slug as business_slug
            FROM share_tokens st
            JOIN businesses b ON b.id = st.business_id
            WHERE st.token = :token
        """), {"token": token})

        row = result.fetchone()

        if not row:
            raise HTTPException(status_code=404, detail="Share link not found")

        if not row.is_active:
            raise HTTPException(status_code=410, detail="Share link has been revoked")

        if not row.expires_at or row.expires_at < datetime.now(timezone.utc):
            raise HTTPException(status_code=410, detail="Share link has expired")

        business_id = str(row.business_id)

        # Get stats
        stats_result = await db.execute(text("""
            SELECT
                COUNT(*)                                                    AS total,
                COUNT(*) FILTER (WHERE status::text = 'AUTO_HANDLED')      AS auto_handled,
                COUNT(*) FILTER (WHERE status::text = 'PENDING_HUMAN')     AS pending_human,
                ROUND(AVG(quality_score)::numeric, 2)                      AS avg_quality
            FROM items
            WHERE business_id = :bid
        """), {"bid": business_id})

        stats_row = stats_result.fetchone()

        # Get recent items (last 10, no sensitive data)
        items_result = await db.execute(text("""
            SELECT
                id, item_type, status::text, category::text,
                urgency, quality_score, route_reason,
                LEFT(original_text, 120) AS preview,
                draft_response,
                created_at
            FROM items
            WHERE business_id = :bid
            ORDER BY created_at DESC
            LIMIT 10
        """), {"bid": business_id})

        items = []
        for item in items_result.fetchall():
            items.append({
                "id":           str(item.id),
                "item_type":    item.item_type,
                "status":       item.status,
                "category":     item.category,
                "urgency":      item.urgency,
                "quality_score": float(item.quality_score) if item.quality_score else None,
                "route_reason": item.route_reason,
                "preview":      item.preview,
                "draft_response": item.draft_response,
                "created_at":   item.created_at.isoformat() if item.created_at else None,
            })

        return ShareDataResponse(
            business_name = row.business_name,
            business_slug = row.business_slug,
            token_label   = row.label,
            stats         = {
                "total":         stats_row.total or 0,
                "auto_handled":  stats_row.auto_handled or 0,
                "pending_human": stats_row.pending_human or 0,
                "avg_quality":   float(stats_row.avg_quality or 0),
            },
            recent_items = items,
        )


# ---------------------------------------------------------------------------
# List tokens for a business (auth required)
# ---------------------------------------------------------------------------

@router.get("/{business_id}/list")
async def list_share_tokens(
    business: Business = Depends(get_business_access),
):
    async with AsyncSessionLocal() as db:
     result = await db.execute(text("""
        SELECT token, label, created_at, expires_at, is_active
        FROM share_tokens
        WHERE business_id = :bid
        ORDER BY created_at DESC
    """), {"bid": str(business.id)})

    return [
        {
            "token":      r.token,
            "label":      r.label,
            "share_url":  f"/share/{r.token}",
            "created_at": r.created_at.isoformat(),
            "expires_at": r.expires_at.isoformat() if r.expires_at else None,
            "is_active":  r.is_active,
        }
        for r in result.fetchall()
    ]


# ---------------------------------------------------------------------------
# Revoke token (auth required)
# ---------------------------------------------------------------------------

@router.delete("/revoke/{token}", status_code=204)
async def revoke_share_token(
    token:       str,
    current_user = Depends(get_current_user),
    db:          AsyncSession = Depends(get_db),
):
    result = await db.execute(text("""
        UPDATE share_tokens SET is_active = FALSE
        WHERE token = :token
          AND business_id IN (
              SELECT business_id FROM business_users WHERE user_id = :uid
          )
        RETURNING id
    """), {"token": token, "uid": str(current_user.id)})
    if result.first() is None:
        raise HTTPException(status_code=404, detail="Share link not found")
    await db.commit()
