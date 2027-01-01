"""
Slack Service — notify when items need human review.
"""
import logging
import os
import httpx

from src.config import get_settings

logger = logging.getLogger(__name__)

def notify_human_review(item_id: str, category: str, quality_score: float,
                         original_text: str, route_reason: str):
    """Send Slack notification when item is routed to human review."""
    webhook_url = os.getenv("SLACK_WEBHOOK_URL", "")
    if not webhook_url:
        return

    preview = original_text[:200].replace('\n', ' ')
    emoji = {"BILLING": "💳", "SUPPORT": "🛠️", "COMPLAINT": "😡",
             "SALES": "💰", "DOCUMENT": "📄"}.get(category.upper(), "📨")

    payload = {
        "blocks": [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": f"{emoji} NEXUS — Human Review Required"}
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Category:*\n{category}"},
                    {"type": "mrkdwn", "text": f"*Quality Score:*\n{quality_score:.0%}"},
                    {"type": "mrkdwn", "text": f"*Item ID:*\n`{item_id[:8]}...`"},
                    {"type": "mrkdwn", "text": f"*Reason:*\n{route_reason[:100]}"},
                ]
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Message Preview:*\n>{preview}"}
            },
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Review in NEXUS"},
                        "url": get_settings().origins_list[0],
                        "style": "primary"
                    }
                ]
            }
        ]
    }

    try:
        r = httpx.post(webhook_url, json=payload, timeout=5)
        if r.status_code == 200:
            logger.info(f"[SLACK] Notified human review for item {item_id[:8]}")
        else:
            logger.error(f"[SLACK] Failed: {r.status_code} {r.text}")
    except Exception as e:
        logger.error(f"[SLACK] Error: {e}")
