"""
Gmail Service
Uses IMAP to poll for new emails and SMTP to send replies.
No OAuth needed — uses App Password for authentication.

Features:
- Poll inbox every 60 seconds for unread emails
- Run each email through the NEXUS pipeline
- Auto-reply if quality >= 0.85 and route == auto
- Mark processed emails with a label
"""
from __future__ import annotations
import email
import imaplib
import logging
import os
import re
import smtplib
import time
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

logger = logging.getLogger(__name__)

GMAIL_USER     = os.getenv("GMAIL_USER", "")
GMAIL_PASSWORD = os.getenv("GMAIL_APP_PASSWORD", "")
IMAP_HOST      = "imap.gmail.com"
SMTP_HOST      = "smtp.gmail.com"
SMTP_PORT      = 587
POLL_LABEL     = "NEXUS_PROCESSED"


# ---------------------------------------------------------------------------
# IMAP helpers
# ---------------------------------------------------------------------------

def _connect_imap() -> imaplib.IMAP4_SSL:
    """Connect and authenticate to Gmail IMAP."""
    mail = imaplib.IMAP4_SSL(IMAP_HOST)
    mail.login(GMAIL_USER, GMAIL_PASSWORD)
    return mail


def _ensure_label(mail: imaplib.IMAP4_SSL):
    """Create NEXUS_PROCESSED label if it doesn't exist."""
    try:
        mail.create(POLL_LABEL)
    except Exception:
        pass  # Already exists


def _parse_email(raw_email: bytes) -> dict:
    """Parse raw email bytes into a dict."""
    msg = email.message_from_bytes(raw_email)

    # Extract body
    body = ""
    if msg.is_multipart():
        for part in msg.walk():
            ct = part.get_content_type()
            cd = str(part.get("Content-Disposition", ""))
            if ct == "text/plain" and "attachment" not in cd:
                try:
                    body = part.get_payload(decode=True).decode("utf-8", errors="replace")
                    break
                except Exception:
                    pass
    else:
        try:
            body = msg.get_payload(decode=True).decode("utf-8", errors="replace")
        except Exception:
            body = str(msg.get_payload())

    return {
        "message_id": msg.get("Message-ID", ""),
        "from":       msg.get("From", ""),
        "to":         msg.get("To", ""),
        "subject":    msg.get("Subject", "(no subject)"),
        "body":       body.strip()[:4000],
        "date":       msg.get("Date", ""),
    }


def fetch_unread_emails(max_count: int = 10) -> list[dict]:
    """
    Fetch unread emails from inbox that haven't been processed yet.
    Returns list of parsed email dicts.
    """
    if not GMAIL_USER or not GMAIL_PASSWORD:
        logger.warning("[GMAIL] Credentials not configured")
        return []

    try:
        mail = _connect_imap()
        _ensure_label(mail)
        mail.select("INBOX")

        # Search for unread emails not yet labeled
        _, message_ids = mail.search(None, "UNSEEN")
        ids = message_ids[0].split()

        if not ids:
            mail.logout()
            return []

        emails = []
        for msg_id in ids[::-1][:max_count]:  # Most recent first (reverse order)
            _, msg_data = mail.fetch(msg_id, "(RFC822)")
            raw = msg_data[0][1]
            parsed = _parse_email(raw)
            parsed["imap_id"] = msg_id.decode()
            emails.append(parsed)

        mail.logout()
        logger.info(f"[GMAIL] Fetched {len(emails)} unread emails")
        return emails

    except Exception as e:
        logger.error(f"[GMAIL] IMAP fetch failed: {e}")
        return []


def mark_as_processed(imap_id: str):
    """Mark an email as read and move to NEXUS_PROCESSED label."""
    try:
        mail = _connect_imap()
        mail.select("INBOX")
        # Mark as seen
        mail.store(imap_id.encode(), "+FLAGS", "\\Seen")
        # Copy to processed label
        try:
            mail.copy(imap_id.encode(), POLL_LABEL)
        except Exception:
            pass
        mail.logout()
    except Exception as e:
        logger.error(f"[GMAIL] Failed to mark email {imap_id}: {e}")


# ---------------------------------------------------------------------------
# SMTP helpers
# ---------------------------------------------------------------------------

def send_reply(
    to_email:    str,
    subject:     str,
    body:        str,
    in_reply_to: str = "",
) -> bool:
    """
    Send an email reply via Gmail SMTP.
    Returns True if successful.
    """
    if not GMAIL_USER or not GMAIL_PASSWORD:
        logger.warning("[GMAIL] Credentials not configured — skipping send")
        return False

    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = f"Re: {subject}" if not subject.startswith("Re:") else subject
        msg["From"]    = GMAIL_USER
        msg["To"]      = to_email
        if in_reply_to:
            msg["In-Reply-To"] = in_reply_to
            msg["References"]  = in_reply_to

        # Plain text version
        text_part = MIMEText(body, "plain")
        # HTML version with NEXUS branding
        html_body = f"""
        <div style="font-family: Arial, sans-serif; max-width: 600px;">
            <p>{body.replace(chr(10), '<br>')}</p>
            <hr style="border: none; border-top: 1px solid #eee; margin: 20px 0;">
            <p style="color: #999; font-size: 11px;">
                Powered by NEXUS — Autonomous Inbound Processing
            </p>
        </div>
        """
        html_part = MIMEText(html_body, "html")

        msg.attach(text_part)
        msg.attach(html_part)

        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.ehlo()
            server.starttls()
            server.login(GMAIL_USER, GMAIL_PASSWORD)
            server.sendmail(GMAIL_USER, to_email, msg.as_string())

        logger.info(f"[GMAIL] Reply sent to {to_email} subject='{subject[:50]}'")
        return True

    except Exception as e:
        logger.error(f"[GMAIL] SMTP send failed: {e}")
        return False


# ---------------------------------------------------------------------------
# Main polling function (called by the scheduler)
# ---------------------------------------------------------------------------

def poll_and_process(business_id: str, auto_reply: bool = True):
    """
    Poll Gmail, run pipeline on each new email, optionally auto-reply.
    Called by the background scheduler every 60 seconds.
    """
    from src.agents.graph import run_pipeline
    import uuid

    emails = fetch_unread_emails(max_count=5)

    if not emails:
        return {"processed": 0}

    results = []
    SKIP_SENDERS = ['noreply', 'no-reply', 'mailer-daemon', 'notifications@', 
                    'security@', 'accounts@', 'support@google', 'info@instagram',
                    'postmaster', 'donotreply', 'do-not-reply', 'alert@', 'bounce@', 'automated@', 'robot@', 'system@', 'team@', 'newsletter', 'unsubscribe']
    
    for em in emails:
        if not em["body"]:
            continue
        sender_lower = em["from"].lower()
        if any(s in sender_lower for s in SKIP_SENDERS):
            mark_as_processed(em["imap_id"])
            logger.info(f"[GMAIL] Skipping automated email from {em['from']}")
            continue

        item_id = str(uuid.uuid4())
        full_text = f"Subject: {em['subject']}\nFrom: {em['from']}\n\n{em['body']}"

        logger.info(f"[GMAIL] Processing email from={em['from']} subject='{em['subject'][:50]}'")

        try:
            result = run_pipeline(
                item_id       = item_id,
                business_id   = business_id,
                original_text = full_text,
                item_type     = "email",
            )

            route         = result.get("route", "human")
            quality_score = result.get("quality_score", 0)
            draft         = result.get("draft_response", "")

            # Auto-reply if quality is high enough
            # Save to DB
            try:
                import asyncio
                from src.db import AsyncSessionLocal, Item, ItemType, ItemStatus
                import uuid as _uuid
                async def _save():
                    async with AsyncSessionLocal() as session:
                        item = Item(
                            id=_uuid.UUID(item_id),
                            business_id=_uuid.UUID(business_id),
                            item_type=ItemType.EMAIL,
                            status=ItemStatus.AUTO_HANDLED if route == "auto" else ItemStatus.PENDING_HUMAN,
                            original_text=full_text[:2000],
                            category=result.get("category"),
                            urgency=result.get("urgency"),
                            draft_response=result.get("draft_response"),
                            quality_score=result.get("quality_score"),
                            research_summary=result.get("research_summary"),
                            route_reason=f"gmail:{em['from'][:50]}",
                        )
                        session.add(item)
                        await session.commit()
                asyncio.run(_save())
            except Exception as db_err:
                logger.error(f"[GMAIL] DB save failed: {db_err}")

            replied = False
            if auto_reply and route == "auto" and quality_score >= 0.85 and draft:
                sender_email = re.search(r'<(.+?)>', em["from"])
                to_addr = sender_email.group(1) if sender_email else em["from"]

                replied = send_reply(
                    to_email    = to_addr,
                    subject     = em["subject"],
                    body        = draft,
                    in_reply_to = em["message_id"],
                )

            # Mark as processed
            mark_as_processed(em["imap_id"])

            results.append({
                "item_id":  item_id,
                "from":     em["from"],
                "subject":  em["subject"][:50],
                "route":    route,
                "quality":  quality_score,
                "replied":  replied,
            })

        except Exception as e:
            logger.error(f"[GMAIL] Pipeline failed for email from {em['from']}: {e}")

    logger.info(f"[GMAIL] Poll complete: {len(results)} processed")
    return {"processed": len(results), "results": results}
