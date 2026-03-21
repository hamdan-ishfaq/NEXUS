"""
Gmail Router
GET  /api/gmail/status          — connection status + last poll time
POST /api/gmail/poll            — manual poll trigger
POST /api/gmail/connect         — save credentials + test connection
PUT  /api/gmail/settings        — update auto-reply toggle
POST /api/gmail/test-send       — send a test email
"""
from __future__ import annotations
import logging
import os
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel

from src.auth import get_current_user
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


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------

@router.get("/status")
async def gmail_status(current_user=Depends(get_current_user)):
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
async def test_connection(current_user=Depends(get_current_user)):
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
        _gmail_state["error"]     = str(e)
        _save_gmail_state(_gmail_state)
        raise HTTPException(status_code=400, detail=f"Connection failed: {e}")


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
    current_user      = Depends(get_current_user),
):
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
            _gmail_state["error"] = str(e)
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
    current_user  = Depends(get_current_user),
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
    current_user = Depends(get_current_user),
):
    from src.services.gmail_service import send_reply

    success = send_reply(
        to_email = body.to_email,
        subject  = body.subject,
        body     = body.body,
    )

    if success:
        return {"status": "sent", "to": body.to_email}
    else:
        raise HTTPException(status_code=500, detail="Failed to send email — check GMAIL credentials in .env")
