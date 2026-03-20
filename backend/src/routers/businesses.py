"""
Router: /api/businesses
POST /api/businesses              — register a business
GET  /api/businesses/{id}         — get business profile
POST /api/businesses/{id}/kb      — upload a KB document (text)
GET  /api/businesses/{id}/kb      — list KB docs
DELETE /api/businesses/{id}/kb/{doc_id} — remove a KB doc
"""

import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from src.db import AsyncSessionLocal, Business, KBDoc

router = APIRouter(prefix="/api/businesses", tags=["businesses"])


# ── Schemas ───────────────────────────────────────────────────────────────────

class CreateBusinessRequest(BaseModel):
    name: str
    slug: str
    confidence_threshold: float = 0.75


class BusinessResponse(BaseModel):
    id: str
    name: str
    slug: str
    confidence_threshold: float
    created_at: datetime


class AddKBDocRequest(BaseModel):
    title: str
    content: str
    doc_type: str = "faq"   # faq | policy | pricing | ticket


class KBDocResponse(BaseModel):
    id: str
    title: str
    doc_type: str
    created_at: datetime


# ── Routes ────────────────────────────────────────────────────────────────────

@router.post("", response_model=BusinessResponse, status_code=201)
async def create_business(body: CreateBusinessRequest):
    async with AsyncSessionLocal() as session:
        # check slug uniqueness
        existing = (await session.execute(
            select(Business).where(Business.slug == body.slug)
        )).scalar_one_or_none()
        if existing:
            raise HTTPException(status_code=409, detail="Slug already taken")

        biz = Business(
            id=uuid.uuid4(),
            name=body.name,
            slug=body.slug,
            confidence_threshold=body.confidence_threshold,

        )
        session.add(biz)
        await session.commit()
        await session.refresh(biz)
        return BusinessResponse(
            id=str(biz.id),
            name=biz.name,
            slug=biz.slug,
            confidence_threshold=float(biz.confidence_threshold),
            created_at=biz.created_at,
        )


@router.get("/{business_id}", response_model=BusinessResponse)
async def get_business(business_id: str):
    async with AsyncSessionLocal() as session:
        row = await session.get(Business, uuid.UUID(business_id))
        if not row:
            raise HTTPException(status_code=404, detail="Business not found")
        return BusinessResponse(
            id=str(row.id),
            name=row.name,
            slug=row.slug,
            confidence_threshold=float(row.confidence_threshold),
            created_at=row.created_at,
        )


@router.post("/{business_id}/kb", response_model=KBDocResponse, status_code=201)
async def add_kb_doc(business_id: str, body: AddKBDocRequest):
    async with AsyncSessionLocal() as session:
        biz = await session.get(Business, uuid.UUID(business_id))
        if not biz:
            raise HTTPException(status_code=404, detail="Business not found")

        doc = KBDoc(
            id=uuid.uuid4(),
            business_id=uuid.UUID(business_id),
            title=body.title,
            content=body.content,
            doc_type=body.doc_type,
            embedding=None,   # FAISS indexing happens async — next commit
        )
        session.add(doc)
        await session.commit()
        await session.refresh(doc)
        return KBDocResponse(
            id=str(doc.id),
            title=doc.title,
            doc_type=doc.doc_type,
            created_at=doc.created_at,
        )


@router.get("/{business_id}/kb", response_model=list[KBDocResponse])
async def list_kb_docs(business_id: str):
    async with AsyncSessionLocal() as session:
        rows = (await session.execute(
            select(KBDoc).where(KBDoc.business_id == uuid.UUID(business_id))
            .order_by(KBDoc.created_at.desc())
        )).scalars().all()
        return [KBDocResponse(id=str(r.id), title=r.title, doc_type=r.doc_type, created_at=r.created_at) for r in rows]


@router.delete("/{business_id}/kb/{doc_id}", status_code=204)
async def delete_kb_doc(business_id: str, doc_id: str):
    async with AsyncSessionLocal() as session:
        doc = await session.get(KBDoc, uuid.UUID(doc_id))
        if not doc or str(doc.business_id) != business_id:
            raise HTTPException(status_code=404, detail="Doc not found")
        await session.delete(doc)
        await session.commit()
