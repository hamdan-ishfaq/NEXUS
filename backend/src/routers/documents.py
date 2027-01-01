"""
Router: /api/documents
POST /api/documents/upload  — upload PDF, extract text, save and queue it (document mode)
"""

import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth import get_current_user, require_member
from src.db import User, get_db
from src.routers.stream import follow_response
from src.services.intake import save_item

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/documents", tags=["documents"])


def _extract_pdf_text(file_bytes: bytes) -> str:
    """Extract text from PDF bytes using pdfplumber."""
    import pdfplumber
    import io
    text_parts = []
    with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
        for page in pdf.pages:
            t = page.extract_text()
            if t:
                text_parts.append(t)
    return "\n\n".join(text_parts)


@router.post("/upload")
async def upload_document(
    business_id: str = Form(...),
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    business_id = str((await require_member(db, user, business_id)).id)
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files supported")

    file_bytes = await file.read()
    if len(file_bytes) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large (max 10MB)")

    try:
        text = _extract_pdf_text(file_bytes)
    except Exception:
        logger.exception("[DOCS] PDF extraction failed")
        raise HTTPException(status_code=422, detail="PDF extraction failed")

    if len(text.strip()) < 50:
        raise HTTPException(status_code=422, detail="PDF appears to be empty or scanned (no extractable text)")

    # Saved first; a worker runs the pipeline and this response follows it.
    item, _ = await asyncio.to_thread(
        save_item, business_id=business_id, original_text=text[:4000],
        item_type="document", source="upload", subject=file.filename,
    )
    return follow_response(item.id, user.id)
