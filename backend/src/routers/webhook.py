"""
Webhook Router
Accepts inbound email from:
  - SendGrid Inbound Parse  (multipart/form-data)
  - Mailgun Inbound         (multipart/form-data)
  - Generic JSON webhook    (application/json)

All routes feed into the same pipeline as manual submissions.
SendGrid, Mailgun and generic calls must be signed (src/webhook_auth.py).
The test route needs a logged-in member of the business.
"""
from __future__ import annotations
import logging
import os
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Request, BackgroundTasks
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from src.auth import get_business_access
from src.db import AsyncSessionLocal, Business, Item, ItemType, ItemStatus
from src.webhook_auth import (
    require_business, verify_generic, verify_mailgun, verify_sendgrid,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhook", tags=["webhook"])

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _clean_email_text(text: str, html: str) -> str:
    """Prefer plain text, fall back to stripping HTML."""
    if text and text.strip():
        return text.strip()[:4000]
    if html:
        # Simple HTML strip
        import re
        clean = re.sub(r'<[^>]+>', ' ', html)
        clean = re.sub(r'\s+', ' ', clean).strip()
        return clean[:4000]
    return ""


def _extract_business_id(to_email: str) -> str | None:
    """
    Maps inbound email address → business_id.
    Convention: {slug}@inbound.yourdomain.com
    We look up the business by slug from the local part before @.
    Falls back to WEBHOOK_DEFAULT_BUSINESS_ID env var.
    """
    default = os.getenv("WEBHOOK_DEFAULT_BUSINESS_ID", "")

    if not to_email:
        return default or None

    local = to_email.split("@")[0].strip().lower()

    # Direct UUID check
    try:
        uuid.UUID(local)
        return local
    except ValueError:
        pass

    return default or None


async def _persist_and_run(
    business_id: str,
    original_text: str,
    item_type: str,
    source_ref: str,
    subject: str = "",
):
    """
    Background task: save item to DB, run pipeline, update item.
    Mirrors what items.py does synchronously but runs async in background.
    """
    from src.agents.graph import run_pipeline

    item_id = str(uuid.uuid4())

    # Save initial record
    async with AsyncSessionLocal() as session:
        item = Item(
            id            = uuid.UUID(item_id),
            business_id   = uuid.UUID(business_id),
            item_type     = ItemType(item_type),
            status        = ItemStatus.TRIAGING,
            original_text = original_text,
            route_reason  = f"webhook:{source_ref}",
        )
        session.add(item)
        await session.commit()
        logger.info(f"[WEBHOOK] Created item {item_id} for business {business_id}")

    # Run pipeline
    try:
        result = run_pipeline(
            item_id       = item_id,
            business_id   = business_id,
            original_text = original_text,
            item_type     = item_type,
        )

        route  = result.get("route", "human")
        status = ItemStatus.AUTO_HANDLED if route == "auto" else ItemStatus.PENDING_HUMAN

        async with AsyncSessionLocal() as session:
            item = await session.get(Item, uuid.UUID(item_id))
            if item:
                item.status           = status
                item.category         = result.get("category")
                item.urgency          = result.get("urgency")
                item.draft_response   = result.get("draft_response")
                item.quality_score    = result.get("quality_score")
                item.research_summary = result.get("research_summary")
                item.extracted_fields = result.get("extracted_fields")
                item.route_reason     = result.get("route_reason", "")
                item.resolved_at      = datetime.utcnow() if route == "auto" else None
                await session.commit()
                logger.info(f"[WEBHOOK] Pipeline done: item={item_id} route={route} quality={result.get('quality_score')}")

    except Exception as e:
        logger.error(f"[WEBHOOK] Pipeline failed for item {item_id}: {e}")
        async with AsyncSessionLocal() as session:
            item = await session.get(Item, uuid.UUID(item_id))
            if item:
                item.status = ItemStatus.PENDING_HUMAN
                item.route_reason = "pipeline_error"
                await session.commit()


# ---------------------------------------------------------------------------
# SendGrid Inbound Parse
# POST /webhook/sendgrid/{business_id}
# ---------------------------------------------------------------------------

@router.post("/sendgrid/{business_id}", dependencies=[Depends(verify_sendgrid)])
async def sendgrid_webhook(
    background_tasks: BackgroundTasks,
    request:        Request,
    business_id:    str = Depends(require_business),
):
    """
    Endpoint for SendGrid Inbound Parse webhook.
    Set your SendGrid inbound parse URL to:
    https://YOUR_HOST/webhook/sendgrid/{business_id}
    and attach a security policy with signature verification.
    """
    # Read the form here, after the signature was checked on the raw body.
    form = await request.form()
    text, html = str(form.get("text", "")), str(form.get("html", ""))
    subject, sender = str(form.get("subject", "")), str(form.get("sender", ""))
    original_text = _clean_email_text(text, html)

    if not original_text:
        logger.warning("[WEBHOOK:sendgrid] Empty email body received")
        return JSONResponse({"status": "ignored", "reason": "empty body"})

    logger.info(
        f"[WEBHOOK:sendgrid] Received email from={sender} "
        f"subject='{subject[:50]}' business={business_id} "
        f"chars={len(original_text)}"
    )

    background_tasks.add_task(
        _persist_and_run,
        business_id   = business_id,
        original_text = f"Subject: {subject}\nFrom: {sender}\n\n{original_text}",
        item_type     = "email",
        source_ref    = f"sendgrid:{sender}",
        subject       = subject,
    )

    # SendGrid expects a 200 response immediately
    return JSONResponse({"status": "accepted", "business_id": business_id})


# ---------------------------------------------------------------------------
# Mailgun Inbound
# POST /webhook/mailgun/{business_id}
# ---------------------------------------------------------------------------

@router.post("/mailgun/{business_id}", dependencies=[Depends(verify_mailgun)])
async def mailgun_webhook(
    background_tasks: BackgroundTasks,
    request:        Request,
    business_id:    str = Depends(require_business),
):
    """
    Endpoint for Mailgun inbound routes.
    Set your Mailgun route action to:
    forward("https://YOUR_HOST/webhook/mailgun/{business_id}")
    """
    form = await request.form()
    body_plain, body_html = str(form.get("body-plain", "")), str(form.get("body-html", ""))
    subject, sender = str(form.get("subject", "")), str(form.get("sender", ""))
    original_text = _clean_email_text(body_plain, body_html)

    if not original_text:
        return JSONResponse({"status": "ignored", "reason": "empty body"})

    logger.info(f"[WEBHOOK:mailgun] from={sender} subject='{subject[:50]}' business={business_id}")

    background_tasks.add_task(
        _persist_and_run,
        business_id   = business_id,
        original_text = f"Subject: {subject}\nFrom: {sender}\n\n{original_text}",
        item_type     = "email",
        source_ref    = f"mailgun:{sender}",
    )

    return JSONResponse({"status": "accepted"})


# ---------------------------------------------------------------------------
# Generic JSON webhook (Zapier, Make, custom integrations)
# POST /webhook/generic/{business_id}
# ---------------------------------------------------------------------------

class GenericWebhookPayload(BaseModel):
    text:       str
    item_type:  str = "email"
    source_ref: str = "generic"
    subject:    str = ""


@router.post("/generic/{business_id}", dependencies=[Depends(verify_generic)])
async def generic_webhook(
    body:             GenericWebhookPayload,
    background_tasks: BackgroundTasks,
    business_id:      str = Depends(require_business),
):
    """
    Generic JSON webhook — works with Zapier, Make, n8n, or any HTTP tool
    that can compute an HMAC.

    Headers:
      X-Webhook-Timestamp: unix time in seconds
      X-Webhook-Signature: hex HMAC-SHA256 of "<timestamp>.<business_id>." + raw body,
                           keyed with GET /api/businesses/{id}/webhook-secret

    Example payload:
    {
      "text": "Customer message here",
      "item_type": "email",
      "source_ref": "zapier:gmail",
      "subject": "Optional subject"
    }
    """
    if not body.text.strip():
        return JSONResponse({"status": "ignored", "reason": "empty text"})

    logger.info(
        f"[WEBHOOK:generic] business={business_id} "
        f"type={body.item_type} source={body.source_ref}"
    )

    full_text = body.text
    if body.subject:
        full_text = f"Subject: {body.subject}\n\n{body.text}"

    background_tasks.add_task(
        _persist_and_run,
        business_id   = business_id,
        original_text = full_text,
        item_type     = body.item_type,
        source_ref    = body.source_ref,
    )

    return JSONResponse({"status": "accepted", "message": "Pipeline started in background"})


# ---------------------------------------------------------------------------
# Test endpoint — fire a test item without any external service
# POST /webhook/test/{business_id}
# ---------------------------------------------------------------------------

@router.post("/test/{business_id}")
async def test_webhook(
    background_tasks: BackgroundTasks,
    business:         Business = Depends(get_business_access),
):
    """
    Fires a test item through the pipeline. Needs a logged-in member.
    """
    business_id = str(business.id)
    test_messages = [
        "Hi, I was charged twice for Order #4521 this month. Can you help?",
        "Your API has been returning 500 errors since this morning. This is urgent.",
        "I'd like to cancel my subscription immediately.",
        "What are your enterprise pricing tiers for 50+ seats?",
        "I've been waiting 3 weeks for my refund. This is completely unacceptable.",
    ]
    import random
    text = random.choice(test_messages)

    background_tasks.add_task(
        _persist_and_run,
        business_id   = business_id,
        original_text = text,
        item_type     = "email",
        source_ref    = "test:webhook",
    )

    return JSONResponse({
        "status":      "accepted",
        "message":     "Test item queued",
        "preview":     text[:100],
        "business_id": business_id,
    })
