"""API keys for assistants that use NEXUS through /mcp (see src/mcp_server.py)."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth import get_business_access, get_current_user
from src.db import ApiKey, Business, User, get_db
from src.mcp_server import new_key

router = APIRouter(prefix="/api/businesses/{business_id}/keys", tags=["keys"])
MAX_KEYS = 10


class NewKey(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class KeyInfo(BaseModel):
    id: uuid.UUID
    name: str
    created_at: datetime
    last_used_at: Optional[datetime]
    key: Optional[str] = None   # only in the answer that creates it


def _info(row: ApiKey, key: str | None = None) -> KeyInfo:
    return KeyInfo(id=row.id, name=row.name, created_at=row.created_at,
                   last_used_at=row.last_used_at, key=key)


@router.post("", response_model=KeyInfo, status_code=201)
async def create_key(body: NewKey, business: Business = Depends(get_business_access),
                     user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    count = (await db.execute(
        select(func.count()).select_from(ApiKey).where(ApiKey.business_id == business.id))).scalar_one()
    if count >= MAX_KEYS:
        raise HTTPException(status_code=409, detail=f"At most {MAX_KEYS} keys. Delete one first.")
    key, key_hash = new_key()
    row = ApiKey(business_id=business.id, created_by=user.id, name=body.name.strip() or "Key", key_hash=key_hash)
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _info(row, key)


@router.get("", response_model=list[KeyInfo])
async def list_keys(business: Business = Depends(get_business_access), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(
        select(ApiKey).where(ApiKey.business_id == business.id).order_by(ApiKey.created_at.desc()))).scalars()
    return [_info(row) for row in rows]


@router.delete("/{key_id}", status_code=204)
async def delete_key(key_id: uuid.UUID, business: Business = Depends(get_business_access),
                     db: AsyncSession = Depends(get_db)):
    """The key stops working at once."""
    found = (await db.execute(
        delete(ApiKey).where(ApiKey.id == key_id, ApiKey.business_id == business.id))).rowcount
    await db.commit()
    if not found:
        raise HTTPException(status_code=404, detail="Key not found")
