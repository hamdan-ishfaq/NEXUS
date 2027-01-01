"""
Gmail Service
Uses IMAP to poll for new emails and SMTP to send replies.
No OAuth needed — uses App Password for authentication.

Features:
- Poll the inbox for unread emails (the scheduler does this every 5 minutes)
- Save each one as an item; a worker runs the pipeline afterwards
- Send replies only when OUTBOUND_SENDING_ENABLED is on (see services/outbox.py)
- An automatic reply also needs AUTO_SEND_ENABLED, route == auto and quality >= 0.85
- Mark an email as processed only after it is saved
"""
from __future__ import annotations
import email
import imaplib
import logging
import os
import smtplib
from email.header import decode_header, make_header
from email.utils import getaddresses
from html import escape
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from src.agents.context import sender_address
from src.agents.routing import auto_send_enabled
from src.config import get_settings

logger = logging.getLogger(__name__)

GMAIL_USER     = os.getenv("GMAIL_USER", "")
GMAIL_PASSWORD = os.getenv("GMAIL_APP_PASSWORD", "")
IMAP_HOST      = "imap.gmail.com"
SMTP_HOST      = "smtp.gmail.com"
SMTP_PORT      = 587
SMTP_TIMEOUT   = 30
GMAIL_AUTO_REPLY_MIN_SCORE = 0.85   # stricter than the router's 0.75
POLL_LABEL     = "NEXUS_PROCESSED"
# WHITELIST — dev phase only, remove before production. Exact addresses.
# It is a filter, not proof of who wrote: a From header can be forged.
ALLOWED_SENDERS = ['mhamdanishfaq@gmail.com']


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
        "from_headers": msg.get_all("From", []),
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

        # The server-side FROM search is a substring match; is_allowed() decides.
        ids = []
        for address in ALLOWED_SENDERS:
            _, message_ids = mail.search(None, f'UNSEEN FROM "{address}"')
            ids += message_ids[0].split()

        if not ids:
            mail.logout()
            return []

        emails = []
        for msg_id in ids[::-1][:max_count]:  # Most recent first (reverse order)
            # PEEK keeps it unread until it is safely saved
            _, msg_data = mail.fetch(msg_id, "(BODY.PEEK[])")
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

class SendError(Exception):
    """kind: "temporary" (not sent, try again), "permanent" (not sent) or
    "unclear" (the server may have taken it)."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def _refused(code: int, what: str) -> SendError:
    return SendError("temporary" if 400 <= code < 500 else "permanent",
                     f"The mail server refused {what} (code {code})")


def _message(to_email: str, subject: str, body: str, in_reply_to: str, message_id: str) -> str:
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    # CSAT footer
    if "---\nHow did we do?" not in body:
        body = body + "\n\n---\nHow did we do? Reply with a number:\n1=Poor  2=Fair  3=Good  4=Great  5=Excellent"
    msg["From"]    = GMAIL_USER
    msg["To"]      = to_email
    if message_id:
        msg["Message-ID"] = message_id
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"]  = in_reply_to

    # Plain text version
    text_part = MIMEText(body, "plain")
    # HTML version with NEXUS branding
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px;">
        <p>{escape(body).replace(chr(10), '<br>')}</p>
        <hr style="border: none; border-top: 1px solid #eee; margin: 20px 0;">
        <p style="color: #999; font-size: 11px;">
            Powered by NEXUS — Autonomous Inbound Processing
        </p>
    </div>
    """
    html_part = MIMEText(html_body, "html")

    msg.attach(text_part)
    msg.attach(html_part)
    return msg.as_string()


def send_email(to_email: str, subject: str, body: str,
               in_reply_to: str = "", message_id: str = "") -> None:
    """Send one email via Gmail SMTP, or raise SendError saying what is known."""
    if not get_settings().outbound_sending_enabled:
        raise SendError("permanent", "Sending is switched off")
    if not GMAIL_USER or not GMAIL_PASSWORD:
        raise SendError("permanent", "Gmail credentials are not configured")
    try:
        data = _message(to_email, subject, body, in_reply_to, message_id)
    except ValueError:
        raise SendError("permanent", "The address or subject is not valid")

    handed_over = False
    try:
        server = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=SMTP_TIMEOUT)
        try:
            server.ehlo()
            server.starttls()
            server.login(GMAIL_USER, GMAIL_PASSWORD)
            code, _ = server.mail(GMAIL_USER)
            if code != 250:
                raise _refused(code, "the sender")
            code, _ = server.rcpt(to_email)
            if code not in (250, 251):
                raise _refused(code, "the recipient")
            handed_over = True  # from here on, silence means "unknown"
            code, _ = server.data(data.encode("utf-8", "replace"))
            handed_over = False
            if code != 250:
                raise _refused(code, "the message")
        finally:
            try:
                server.close() if handed_over else server.quit()
            except (smtplib.SMTPException, OSError):
                pass
    except SendError:
        raise
    except smtplib.SMTPDataError as error:  # the server answered: not accepted
        raise _refused(error.smtp_code, "the message")
    except smtplib.SMTPAuthenticationError:
        raise SendError("permanent", "The mail server rejected the login")
    except (smtplib.SMTPException, OSError):
        if handed_over:
            raise SendError("unclear", "The connection was lost while sending")
        raise SendError("temporary", "Could not reach the mail server")

    logger.info(f"[GMAIL] Reply sent to {to_email} subject='{subject[:50]}'")


# ---------------------------------------------------------------------------
# Main polling function (called by the scheduler)
# ---------------------------------------------------------------------------

def gmail_send_blocker(route: str, quality_score: float, draft: str, auto_reply: bool) -> str | None:
    """Return why an automatic Gmail reply must NOT be sent, or None when it may be sent."""
    if not auto_send_enabled():
        return "Automatic sending is switched off"
    if not auto_reply:
        return "Gmail auto-reply is switched off"
    if route != "auto":
        return "Router did not choose automatic handling"
    if quality_score < GMAIL_AUTO_REPLY_MIN_SCORE:
        return f"Quality {quality_score:.2f} below Gmail auto-reply limit {GMAIL_AUTO_REPLY_MIN_SCORE:.2f}"
    if not draft:
        return "No draft to send"
    return None


def is_allowed(from_headers: list[str]) -> bool:
    """Exactly one From address, and exactly one of the allowed ones."""
    addresses = [a for _, a in getaddresses(from_headers) if a]
    return len(from_headers) == 1 and len(addresses) == 1 \
        and addresses[0].strip().lower() in {a.lower() for a in ALLOWED_SENDERS}


def _header(value: str) -> str:
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return value


def poll_and_process(business_id: str, auto_reply: bool = True):
    """
    Poll Gmail and save each new email as an item. A worker does the rest.
    An email stays unread until it is saved, so a failed save is tried again.
    """
    from src.services.intake import external_key, save_item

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

        if not is_allowed(em.get("from_headers") or [em["from"]]):
            logger.info(f"[GMAIL] Skipping non-whitelisted sender: {em['from']}")
            continue

        subject = _header(em["subject"])
        full_text = f"Subject: {subject}\nFrom: {em['from']}\n\n{em['body']}"
        message_id = em["message_id"] or "|".join(
            (em["from"], em.get("date", ""), em["subject"], em["body"])
        )
        try:
            item, created = save_item(
                business_id=business_id, original_text=full_text, source="gmail",
                external_id=external_key("gmail", message_id),
                sender_email=sender_address(em["from"]), subject=subject,
                reply_to_message_id=em["message_id"], auto_reply_allowed=auto_reply,
            )
        except Exception as e:
            logger.error(f"[GMAIL] Could not save email from {em['from']}: {e}")
            continue

        # Saved (now or before): safe to take it out of the unread list
        mark_as_processed(em["imap_id"])
        if created:
            results.append({"item_id": str(item.id), "from": em["from"],
                            "subject": subject[:50]})

    logger.info(f"[GMAIL] Poll complete: {len(results)} saved")
    return {"processed": len(results), "results": results}
