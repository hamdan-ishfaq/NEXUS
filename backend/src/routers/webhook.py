"""
Webhook Router
Accepts inbound email from:
  - SendGrid Inbound Parse  (multipart/form-data)
  - Mailgun Inbound         (multipart/form-data)
  - Generic JSON webhook    (application/json)

All routes save the message first, then queue it for a worker, like every intake.
SendGrid, Mailgun and generic calls must be signed (src/webhook_auth.py).
The test route needs a logged-in member of the business.
"""
from __future__ import annotations
import asyncio
import logging
import os
import uuid
from email.parser import HeaderParser

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.agents.context import sender_address
from src.auth import get_business_access
from src.db import Business, Item, ItemAction, ItemType, Outbox, get_db
from src.services.intake import external_key, save_item
from src.webhook_auth import (
    mark_received, require_business, verify_generic, verify_mailgun, verify_sendgrid,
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


async def _save(request: Request | None, business_id: str, original_text: str, source: str,
                message_id: str = "", sender: str = "", subject: str = "",
                item_type: str = "email") -> dict:
    """
    Store the message, queue it, then remember the webhook. Nothing slow runs
    here. A failed save raises, so the provider retries and gets through.
    """
    token = request.state.replay_key if request else None
    item, created = await asyncio.to_thread(
        save_item, business_id=business_id, original_text=original_text, source=source,
        item_type=item_type,
        external_id=external_key(source, message_id) or external_key(source, token),
        sender_email=sender_address(sender), subject=subject,
        reply_to_message_id=message_id,
    )
    if request:
        await mark_received(request)
    return {"status": "accepted", "item_id": str(item.id), "duplicate": not created,
            "business_id": business_id}


# ---------------------------------------------------------------------------
# SendGrid Inbound Parse
# POST /webhook/sendgrid/{business_id}
# ---------------------------------------------------------------------------

@router.post("/sendgrid/{business_id}", dependencies=[Depends(verify_sendgrid)])
async def sendgrid_webhook(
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
    subject = str(form.get("subject", ""))
    sender = str(form.get("from", "")) or str(form.get("sender", ""))
    original_text = _clean_email_text(text, html)

    if not original_text:
        logger.warning("[WEBHOOK:sendgrid] Empty email body received")
        return JSONResponse({"status": "ignored", "reason": "empty body"})

    logger.info(
        f"[WEBHOOK:sendgrid] Received email business={business_id} chars={len(original_text)}"
    )

    headers = HeaderParser().parsestr(str(form.get("headers", "")))
    # SendGrid expects a 200 response immediately
    return await _save(
        request, business_id,
        original_text=f"Subject: {subject}\nFrom: {sender}\n\n{original_text}",
        source="sendgrid", message_id=str(headers.get("Message-ID", "")),
        sender=sender, subject=subject,
    )


# ---------------------------------------------------------------------------
# Mailgun Inbound
# POST /webhook/mailgun/{business_id}
# ---------------------------------------------------------------------------

@router.post("/mailgun/{business_id}", dependencies=[Depends(verify_mailgun)])
async def mailgun_webhook(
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

    logger.info(f"[WEBHOOK:mailgun] Received email business={business_id}")

    return await _save(
        request, business_id,
        original_text=f"Subject: {subject}\nFrom: {sender}\n\n{original_text}",
        source="mailgun", message_id=str(form.get("Message-Id", "")),
        sender=str(form.get("from", "")) or sender, subject=subject,
    )


# ---------------------------------------------------------------------------
# Generic JSON webhook (Zapier, Make, custom integrations)
# POST /webhook/generic/{business_id}
# ---------------------------------------------------------------------------

class GenericWebhookPayload(BaseModel):
    text:       str
    item_type:  ItemType = ItemType.EMAIL
    source_ref: str = "generic"   # a label for the sending system, used in logs
    subject:    str = ""
    message_id: str = ""          # the provider's message ID: duplicates make one item
    sender:     str = ""          # where an approved reply goes


@router.post("/generic/{business_id}", dependencies=[Depends(verify_generic)])
async def generic_webhook(
    body:             GenericWebhookPayload,
    request:          Request,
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
      "subject": "Optional subject",
      "message_id": "Optional, e.g. the e-mail Message-ID",
      "sender": "Optional, e.g. customer@example.com"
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

    return await _save(
        request, business_id, original_text=full_text, source="generic",
        message_id=body.message_id, sender=body.sender, subject=body.subject,
        item_type=body.item_type,
    )


# ---------------------------------------------------------------------------
# Where an item stands, for the system that sent it
# POST /webhook/generic/{business_id}/status
# ---------------------------------------------------------------------------

class StatusRequest(BaseModel):
    item_id: uuid.UUID


@router.post("/generic/{business_id}/status", dependencies=[Depends(verify_generic)])
async def generic_status(
    body:             StatusRequest,
    business_id:      str = Depends(require_business),
    db:               AsyncSession = Depends(get_db),
):
    """
    Read only, signed like the generic webhook. It lets an automation wait for the result
    without a login, which could also approve. No message text, draft or address is returned.
    """
    item = (await db.execute(select(Item).where(
        Item.id == body.item_id, Item.business_id == uuid.UUID(business_id)
    ))).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    actions = (await db.execute(
        select(ItemAction.tool, ItemAction.status).where(ItemAction.item_id == item.id)
        .order_by(ItemAction.created_at, ItemAction.id)
    )).all()
    delivery = (await db.execute(
        select(Outbox.status).where(Outbox.item_id == item.id)
    )).scalar_one_or_none()
    return {
        "item_id": str(item.id),
        "status": item.status.value,
        "category": item.category.value if item.category else None,
        "urgency": item.urgency,
        "route_reason": item.route_reason,
        "delivery": delivery,
        "actions": [{"tool": tool, "status": status} for tool, status in actions],
        "processing_error": item.processing_error,
    }


# ---------------------------------------------------------------------------
# Test endpoint — fire a test item without any external service
# POST /webhook/test/{business_id}
# ---------------------------------------------------------------------------

@router.post("/test/{business_id}")
async def test_webhook(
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

    saved = await _save(None, business_id, original_text=text, source="test")
    return {**saved, "message": "Test item queued", "preview": text[:100]}
