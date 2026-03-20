"""
Router: /api/documents
POST /api/documents/upload  — upload PDF, extract text, run pipeline in document mode
"""

import uuid
import asyncio
from pathlib import Path
import os

from fastapi import APIRouter, HTTPException, UploadFile, File, Form
from fastapi.responses import StreamingResponse

from src.agents.graph import stream_pipeline
from src.db import AsyncSessionLocal, Item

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


def _sse(event: str, data: dict) -> str:
    import json
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


async def _process_document(
    item_id: str,
    business_id: str,
    filename: str,
    text: str,
):
    """Stream pipeline in document mode."""
    yield _sse("start", {
        "item_id": item_id,
        "filename": filename,
        "status": "processing",
        "char_count": len(text),
    })

    final_state = None
    loop = asyncio.get_event_loop()

    def collect():
        events = []
        for node_name, state in stream_pipeline(
            item_id, business_id, text[:4000], "document"
        ):
            events.append((node_name, dict(state)))
        return events

    try:
        events = await loop.run_in_executor(None, collect)
    except Exception as e:
        yield _sse("error", {"item_id": item_id, "error": str(e)})
        return

    for node_name, state in events:
        yield _sse("agent_complete", {
            "item_id": item_id,
            "agent": node_name,
            "has_extraction": bool(state.get("extracted_fields")),
        })
        await asyncio.sleep(0.05)
        final_state = state

    if not final_state:
        yield _sse("error", {"item_id": item_id, "error": "No output"})
        return

    # Persist
    try:
        async with AsyncSessionLocal() as session:
            import uuid as _uuid
            item = Item(
                id=_uuid.UUID(item_id),
                business_id=_uuid.UUID(business_id),
                item_type="document",
                original_text=text[:2000],
                status="pending_human",
                category=final_state.get("category"),
                urgency=final_state.get("urgency"),
                draft_response=final_state.get("draft_response"),
                quality_score=final_state.get("quality_score"),
                route_reason="document",
                research_summary=final_state.get("research_summary"),
                extracted_fields=final_state.get("extracted_fields"),
            )
            session.add(item)
            await session.commit()
    except Exception as e:
        yield _sse("error", {"item_id": item_id, "error": f"DB: {e}"})
        return

    yield _sse("complete", {
        "item_id":        item_id,
        "filename":       filename,
        "research_summary": final_state.get("research_summary"),
        "extracted_fields": final_state.get("extracted_fields"),
        "draft_response": final_state.get("draft_response"),
        "status":         "pending_human",
    })


@router.post("/upload")
async def upload_document(
    business_id: str = Form(...),
    file: UploadFile = File(...),
):
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files supported")

    file_bytes = await file.read()
    if len(file_bytes) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large (max 10MB)")

    try:
        text = _extract_pdf_text(file_bytes)
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"PDF extraction failed: {e}")

    if len(text.strip()) < 50:
        raise HTTPException(status_code=422, detail="PDF appears to be empty or scanned (no extractable text)")

    item_id = str(uuid.uuid4())

    return StreamingResponse(
        _process_document(item_id, business_id, file.filename, text),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
