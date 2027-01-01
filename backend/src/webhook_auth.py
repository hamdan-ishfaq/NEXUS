"""
Signature checks and replay protection for inbound webhooks.
A webhook whose key is not configured answers 503: never accepted unsigned.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import time
import uuid

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import get_settings
from src.db import Business, get_db
from src.ratelimit import claim_once, was_claimed

TOLERANCE = 300  # seconds a signed timestamp may differ from our clock


def business_webhook_key(business_id: str) -> str:
    """Per-business key, so one customer's key cannot post to another business."""
    master = get_settings().webhook_secret
    if not master:
        return ""
    return hmac.new(master.encode(), business_id.encode(), hashlib.sha256).hexdigest()


def sign_generic(key: str, timestamp: str, business_id: str, body: bytes) -> str:
    message = f"{timestamp}.{business_id}.".encode() + body
    return hmac.new(key.encode(), message, hashlib.sha256).hexdigest()


def _equal(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def _bad_signature() -> HTTPException:
    return HTTPException(status_code=401, detail="Invalid webhook signature")


def _check_age(timestamp: str) -> None:
    try:
        age = abs(time.time() - int(timestamp))
    except ValueError:
        raise _bad_signature()
    if age > TOLERANCE:
        raise HTTPException(status_code=401, detail="Webhook timestamp is too old")


async def _refuse_replay(request: Request, key: bytes) -> None:
    digest = hashlib.sha256(key).hexdigest()
    if await was_claimed(digest):
        raise HTTPException(status_code=409, detail="Webhook already received")
    request.state.replay_key = digest


async def mark_received(request: Request) -> None:
    """
    Call after the message is safely stored, not before: if saving fails, the
    provider's retry must get through. Two copies that arrive at the same moment
    both pass the check above and become one item (unique external ID).
    """
    # Kept for twice the tolerance, so a timestamp can never outlive its record.
    try:
        await claim_once(request.state.replay_key, TOLERANCE * 2)
    except HTTPException:
        pass  # stored already; the database still stops a duplicate


def _disabled() -> HTTPException:
    return HTTPException(status_code=503, detail="This webhook is not configured")


async def verify_generic(business_id: str, request: Request) -> None:
    key = business_webhook_key(business_id)
    if not key:
        raise _disabled()
    timestamp = request.headers.get("x-webhook-timestamp", "")
    signature = request.headers.get("x-webhook-signature", "")
    body = await request.body()
    if not _equal(signature, sign_generic(key, timestamp, business_id, body)):
        raise _bad_signature()
    _check_age(timestamp)
    await _refuse_replay(request, b"generic:" + signature.encode())


async def verify_mailgun(request: Request) -> None:
    """Mailgun signs timestamp + token with the account's signing key."""
    key = get_settings().mailgun_signing_key
    if not key:
        raise _disabled()
    form = await request.form()
    timestamp = str(form.get("timestamp", ""))
    token = str(form.get("token", ""))
    expected = hmac.new(key.encode(), (timestamp + token).encode(), hashlib.sha256).hexdigest()
    if not token or not _equal(str(form.get("signature", "")), expected):
        raise _bad_signature()
    _check_age(timestamp)
    await _refuse_replay(request, b"mailgun:" + token.encode())


async def verify_sendgrid(request: Request) -> None:
    """SendGrid signs timestamp + raw body with ECDSA (Inbound Parse security policy)."""
    public_key = get_settings().sendgrid_webhook_public_key
    if not public_key:
        raise _disabled()
    timestamp = request.headers.get("x-twilio-email-event-webhook-timestamp", "")
    signature = request.headers.get("x-twilio-email-event-webhook-signature", "")
    message = timestamp.encode() + await request.body()
    try:
        key = serialization.load_der_public_key(base64.b64decode(public_key))
        key.verify(base64.b64decode(signature), message, ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError):
        raise _bad_signature()
    _check_age(timestamp)
    # Keyed on the signed content: an ECDSA signature can be re-encoded.
    await _refuse_replay(request, b"sendgrid:" + message)


async def require_business(business_id: str, db: AsyncSession = Depends(get_db)) -> str:
    """The business named in a signed webhook URL must exist."""
    try:
        business = await db.get(Business, uuid.UUID(business_id))
    except ValueError:
        business = None
    if not business:
        raise HTTPException(status_code=404, detail="Business not found")
    return str(business.id)
