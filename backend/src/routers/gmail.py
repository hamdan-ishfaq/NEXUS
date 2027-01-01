"""
Gmail Router
GET  /api/gmail/status          — connection status + last poll time
POST /api/gmail/poll            — manual poll trigger
POST /api/gmail/connect         — save credentials + test connection
PUT  /api/gmail/settings        — update auto-reply toggle
POST /api/gmail/test-send       — send a test email
"""
from __future__ import annotations
import asyncio
import logging
import os
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth import get_business_access, get_current_user, require_member
from src.config import get_settings
from src.db import Business, User, get_db
import json
import redis as _redis

_redis_client = _redis.Redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6380/0"), decode_responses=True)
_GMAIL_STATE_KEY = "nexus:gmail_state"

def _load_gmail_state() -> dict:
    try:
        raw = _redis_client.get(_GMAIL_STATE_KEY)
        if raw:
            return json.loads(raw)
    except Exception:
        pass
    return {"connected": False, "last_poll": None, "last_count": 0, "auto_reply": True, "poll_running": False, "error": None}

def _save_gmail_state(state: dict):
    try:
        _redis_client.set(_GMAIL_STATE_KEY, json.dumps(state))
    except Exception:
        pass

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/gmail", tags=["gmail"])

# In-memory state (replace with DB for production)
_gmail_state = _load_gmail_state() or {
    "connected":    False,
    "last_poll":    None,
    "last_count":   0,
    "auto_reply":   True,
    "poll_running": False,
    "error":        None,
}


async def require_gmail_member(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> str:
    """
    There is one mailbox per deployment and it belongs to one business
    (WEBHOOK_DEFAULT_BUSINESS_ID). Only its members may see or use it.
    """
    business_id = os.getenv("WEBHOOK_DEFAULT_BUSINESS_ID", "")
    if not business_id:
        raise HTTPException(status_code=404, detail="Gmail is not linked to a business")
    return str((await require_member(db, current_user, business_id)).id)


@router.get("/linked/{business_id}")
async def gmail_linked(business: Business = Depends(get_business_access)):
    """Whether the deployment's one mailbox belongs to this business."""
    return {"linked": os.getenv("WEBHOOK_DEFAULT_BUSINESS_ID", "") == str(business.id)}


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------

@router.get("/status")
async def gmail_status(business_id: str = Depends(require_gmail_member)):
    gmail_user = os.getenv("GMAIL_USER", "")
    gmail_pass = os.getenv("GMAIL_APP_PASSWORD", "")

    return {
        "configured":  bool(gmail_user and gmail_pass),
        "gmail_user":  gmail_user,
        "connected":   _gmail_state["connected"],
        "last_poll":   _gmail_state["last_poll"],
        "last_count":  _gmail_state["last_count"],
        "auto_reply":  _gmail_state["auto_reply"],
        "poll_running": _gmail_state["poll_running"],
        "error":       _gmail_state["error"],
    }


# ---------------------------------------------------------------------------
# Test connection
# ---------------------------------------------------------------------------

@router.post("/connect")
async def test_connection(gmail_business: str = Depends(require_gmail_member)):
    """Test IMAP connection with current credentials."""
    from src.services.gmail_service import _connect_imap

    gmail_user = os.getenv("GMAIL_USER", "")
    if not gmail_user:
        raise HTTPException(status_code=400, detail="GMAIL_USER not configured in .env")

    try:
        mail = _connect_imap()
        mail.logout()
        _gmail_state["connected"] = True
        _gmail_state["error"]     = None
        _save_gmail_state(_gmail_state)
        return {"status": "connected", "gmail_user": gmail_user}
    except Exception as e:
        _gmail_state["connected"] = False
        logger.error(f"[GMAIL] Connection failed: {e}")
        _gmail_state["error"]     = "Connection failed"
        _save_gmail_state(_gmail_state)
        raise HTTPException(status_code=400, detail="Connection failed")


# ---------------------------------------------------------------------------
# Manual poll
# ---------------------------------------------------------------------------

class PollRequest(BaseModel):
    business_id: str
    auto_reply:  bool = True


@router.post("/poll")
async def manual_poll(
    body:             PollRequest,
    background_tasks: BackgroundTasks,
    gmail_business: str = Depends(require_gmail_member),
):
    if body.business_id != gmail_business:
        raise HTTPException(status_code=404, detail="Business not found")
    if _gmail_state["poll_running"]:
        return {"status": "already_running", "message": "Poll already in progress"}

    def run_poll():
        from src.services.gmail_service import poll_and_process
        _gmail_state["poll_running"] = True
        try:
            result = poll_and_process(body.business_id, body.auto_reply)
            _gmail_state["last_poll"]   = datetime.now(timezone.utc).isoformat()
            _gmail_state["last_count"]  = result.get("processed", 0)
            _gmail_state["connected"]   = True
            _gmail_state["error"]       = None
        except Exception as e:
            _gmail_state["error"] = "Poll failed"
            logger.error(f"[GMAIL] Poll error: {e}")
        finally:
            _gmail_state["poll_running"] = False
            _save_gmail_state(_gmail_state)

    background_tasks.add_task(run_poll)
    return {"status": "started", "message": "Polling Gmail in background..."}


# ---------------------------------------------------------------------------
# Auto-reply toggle
# ---------------------------------------------------------------------------

class SettingsRequest(BaseModel):
    auto_reply: bool


@router.put("/settings")
async def update_settings(
    body:         SettingsRequest,
    gmail_business: str = Depends(require_gmail_member),
):
    _gmail_state["auto_reply"] = body.auto_reply
    _save_gmail_state(_gmail_state)
    return {"auto_reply": _gmail_state["auto_reply"]}


# ---------------------------------------------------------------------------
# Test send
# ---------------------------------------------------------------------------

class TestSendRequest(BaseModel):
    to_email: str
    subject:  str = "NEXUS Test Email"
    body:     str = "This is a test email sent by NEXUS autonomous processing system."


@router.post("/test-send")
async def test_send(
    body:        TestSendRequest,
    gmail_business: str = Depends(require_gmail_member),
):
    from src.services.gmail_service import SendError, send_email

    if not get_settings().outbound_sending_enabled:
        raise HTTPException(status_code=409, detail="Sending is switched off")
    try:
        await asyncio.to_thread(send_email, body.to_email, body.subject, body.body)
    except SendError as error:
        raise HTTPException(status_code=502, detail=str(error))
    return {"status": "sent", "to": body.to_email}
