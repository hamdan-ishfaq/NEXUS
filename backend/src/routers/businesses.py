"""
Router: /api/businesses
POST /api/businesses              — register a business
GET  /api/businesses/{id}         — get business profile
POST /api/businesses/{id}/kb      — upload a KB document (text)
GET  /api/businesses/{id}/kb      — list KB docs
DELETE /api/businesses/{id}/kb/{doc_id} — remove a KB doc
"""

import logging
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from src.auth import get_business_access, get_current_user
from src.db import AsyncSessionLocal, Business, BusinessUser, KBDoc, User, UserRole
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


@router.post("/{business_id}/kb", response_model=KBDocResponse, status_code=201)
async def add_kb_doc(body: AddKBDocRequest, business: Business = Depends(get_business_access)):
    business_id = str(business.id)
    async with AsyncSessionLocal() as session:
        import asyncio
        import os
        from pathlib import Path
        from src.services.kb_service import build_index

        doc_id = uuid.uuid4()
        # Save content to disk
        raw_dir = Path(os.getenv("KB_BASE_PATH", "/app/data/kb")) / business_id / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        filename = f"{doc_id}.txt"
        (raw_dir / filename).write_text(f"{body.title}\n\n{body.content}")

        doc = KBDoc(
            id=doc_id,
            business_id=uuid.UUID(business_id),
            filename=filename,
            source_type=body.doc_type,
            chunk_count=0,
        )
        session.add(doc)
        await session.commit()
        await session.refresh(doc)

        # Rebuild FAISS index with all raw files for this business
        all_files = list(raw_dir.glob("*.txt"))
        docs_for_index = []
        for f in all_files:
            text = f.read_text()
            parts = text.split("\n\n", 1)
            docs_for_index.append({
                "title":    parts[0] if len(parts) > 1 else f.stem,
                "content":  parts[1] if len(parts) > 1 else text,
                "doc_type": body.doc_type,
            })
        await asyncio.get_event_loop().run_in_executor(None, build_index, business_id, docs_for_index)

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
    """Crawl a URL and add its content to the KB."""
    import httpx as _httpx
    from bs4 import BeautifulSoup as _BS
    from pathlib import Path

    business_id = str(business.id)

    # Crawl the URL
    try:
        async with _httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
            resp = await client.get(body.url, headers={"User-Agent": "NEXUS-Bot/1.0"})
            resp.raise_for_status()
        soup = _BS(resp.text, "html.parser")
        # Remove scripts, styles, nav
        for tag in soup(["script", "style", "nav", "footer", "header"]):
            tag.decompose()
        title = soup.title.string.strip() if soup.title else body.url
        text = soup.get_text(separator="\n", strip=True)[:8000]
    except Exception:
        logger.exception("[KB] Crawl failed")
        raise HTTPException(status_code=400, detail="Failed to crawl URL")

    # Save to KB
    async with AsyncSessionLocal() as session:
        import os
        doc_id = uuid.uuid4()
        kb_base = os.getenv("KB_BASE_PATH", "/app/data/kb")
        raw_dir = Path(kb_base) / business_id / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        filename = f"{doc_id}.txt"
        (raw_dir / filename).write_text(title + "\n\n" + text)

        doc = KBDoc(
            id=doc_id,
            business_id=uuid.UUID(business_id),
            filename=filename,
            source_type=body.doc_type,
            chunk_count=0,
        )
        session.add(doc)
        await session.commit()

    # Rebuild index
    import asyncio
    from src.services.kb_service import build_index
    kb_dir = str(Path(os.getenv("KB_BASE_PATH", "/app/data/kb")) / business_id)
    asyncio.create_task(asyncio.to_thread(build_index, business_id, kb_dir))

    return {"id": str(doc_id), "title": title, "url": body.url, "chars": len(text)}

@router.get("/{business_id}/kb", response_model=list[KBDocResponse])
async def list_kb_docs(business: Business = Depends(get_business_access)):
    async with AsyncSessionLocal() as session:
        rows = (await session.execute(
            select(KBDoc).where(KBDoc.business_id == business.id)
            .order_by(KBDoc.created_at.desc())
        )).scalars().all()
        return [KBDocResponse(id=str(r.id), title=r.filename, doc_type=r.source_type, created_at=r.created_at) for r in rows]


@router.delete("/{business_id}/kb/{doc_id}", status_code=204)
async def delete_kb_doc(doc_id: uuid.UUID, business: Business = Depends(get_business_access)):
    async with AsyncSessionLocal() as session:
        doc = await session.get(KBDoc, doc_id)
        if not doc or doc.business_id != business.id:
            raise HTTPException(status_code=404, detail="Doc not found")
        await session.delete(doc)
        await session.commit()
