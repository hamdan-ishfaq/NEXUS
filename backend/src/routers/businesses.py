"""
Router: /api/businesses
POST /api/businesses              — register a business
GET  /api/businesses/{id}         — get business profile
POST /api/businesses/{id}/kb      — upload a KB document (text)
GET  /api/businesses/{id}/kb      — list KB docs
DELETE /api/businesses/{id}/kb/{doc_id} — remove a KB doc
"""

import asyncio
import hashlib
import logging
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from src.auth import get_business_access, get_current_user
from src.db import AsyncSessionLocal, Business, BusinessUser, KBDoc, User, UserRole
from src.services.kb_service import (
    KB_INDEX_FAILED, KB_REMOVE_FAILED, add_document, document_text, document_title, remove_document,
)
from src.services.safe_fetch import fetch_public_page
from src.webhook_auth import business_webhook_key

logger = logging.getLogger(__name__)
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
async def create_business(body: CreateBusinessRequest, user: User = Depends(get_current_user)):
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
        session.add(BusinessUser(business_id=biz.id, user_id=user.id, role=UserRole.OWNER))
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
async def get_business(row: Business = Depends(get_business_access)):
    return BusinessResponse(
        id=str(row.id),
        name=row.name,
        slug=row.slug,
        confidence_threshold=float(row.confidence_threshold),
        created_at=row.created_at,
    )


@router.get("/{business_id}/webhook-secret")
async def get_webhook_secret(business: Business = Depends(get_business_access)):
    """The key this business uses to sign generic webhook calls."""
    key = business_webhook_key(str(business.id))
    if not key:
        raise HTTPException(status_code=404, detail="Webhooks are not configured")
    return {"secret": key, "algorithm": "HMAC-SHA256"}


async def _index_or_refuse(business_id: str, filename: str, title: str, content: str) -> None:
    """Save and index one document. Turns an indexing failure into a 503 for the caller."""
    try:
        await asyncio.to_thread(add_document, business_id, filename, title, content)
    except Exception:
        logger.exception("[KB] Indexing failed for %s", filename)
        raise HTTPException(status_code=503, detail=KB_INDEX_FAILED)


@router.post("/{business_id}/kb", response_model=KBDocResponse, status_code=201)
async def add_kb_doc(body: AddKBDocRequest, business: Business = Depends(get_business_access)):
    business_id = str(business.id)
    doc_id = uuid.uuid4()
    filename = f"{doc_id}.txt"
    async with AsyncSessionLocal() as session:
        doc = KBDoc(
            id=doc_id,
            business_id=business.id,
            filename=filename,
            source_type=body.doc_type,
            chunk_count=0,
            content=document_text(body.title, body.content),
        )
        session.add(doc)
        # The row is committed only after the document is indexed.
        await _index_or_refuse(business_id, filename, body.title, body.content)
        await session.commit()
        await session.refresh(doc)

        return KBDocResponse(
            id=str(doc.id),
            title=body.title,
            doc_type=body.doc_type,
            created_at=doc.created_at,
        )



class CrawlURLRequest(BaseModel):
    url: str
    doc_type: str = "policy"

@router.post("/{business_id}/kb/crawl", status_code=201)
async def crawl_url_to_kb(
    body: CrawlURLRequest, business: Business = Depends(get_business_access)
):
    """Crawl a URL and add its content to the KB. Crawling a URL again replaces its earlier copy."""
    from bs4 import BeautifulSoup as _BS

    business_id = str(business.id)

    # Crawl the URL
    try:
        _, page = await fetch_public_page(body.url)
        soup = _BS(page, "html.parser")
        # Remove scripts, styles, nav
        for tag in soup(["script", "style", "nav", "footer", "header"]):
            tag.decompose()
        title = soup.title.string.strip() if soup.title else body.url
        text = soup.get_text(separator="\n", strip=True)[:8000]
    except Exception:
        logger.exception("[KB] Crawl failed")
        raise HTTPException(status_code=400, detail="Failed to crawl URL")

    # One file per URL, so the same page always maps to the same document
    filename = f"url-{hashlib.sha256(body.url.strip().encode()).hexdigest()[:32]}.txt"
    async with AsyncSessionLocal() as session:
        doc = (await session.execute(
            select(KBDoc).where(KBDoc.business_id == business.id, KBDoc.filename == filename)
        )).scalar_one_or_none()
        if doc is None:
            doc = KBDoc(
                id=uuid.uuid4(),
                business_id=business.id,
                filename=filename,
                source_type=body.doc_type,
                chunk_count=0,
            )
            session.add(doc)
        doc.source_type = body.doc_type
        doc.content = document_text(title, text)
        doc_id = doc.id
        await _index_or_refuse(business_id, filename, title, text)
        await session.commit()

    return {"id": str(doc_id), "title": title, "url": body.url, "chars": len(text)}

@router.get("/{business_id}/kb", response_model=list[KBDocResponse])
async def list_kb_docs(business: Business = Depends(get_business_access)):
    async with AsyncSessionLocal() as session:
        rows = (await session.execute(
            select(KBDoc).where(KBDoc.business_id == business.id)
            .order_by(KBDoc.created_at.desc())
        )).scalars().all()
        return [
            KBDocResponse(id=str(r.id), title=document_title(str(business.id), r.filename),
                          doc_type=r.source_type, created_at=r.created_at)
            for r in rows
        ]


@router.delete("/{business_id}/kb/{doc_id}", status_code=204)
async def delete_kb_doc(doc_id: uuid.UUID, business: Business = Depends(get_business_access)):
    async with AsyncSessionLocal() as session:
        doc = await session.get(KBDoc, doc_id)
        if not doc or doc.business_id != business.id:
            raise HTTPException(status_code=404, detail="Doc not found")
        # Remove it from the index first, so a failed rebuild keeps the row and the document.
        try:
            await asyncio.to_thread(remove_document, str(business.id), doc.filename)
        except Exception:
            logger.exception("[KB] Removing %s from the index failed", doc.filename)
            raise HTTPException(status_code=503, detail=KB_REMOVE_FAILED)
        await session.delete(doc)
        await session.commit()
