"""
Routing rules for the NEXUS router.

decide_route() is a pure function: it reads the pipeline state and returns
("auto" | "human", reason). It does no I/O and never raises on missing values.

Automatic sending is additionally gated by the AUTO_SEND_ENABLED setting, which
is OFF by default. While it is OFF, an item that would have been automatic is
routed to a human and its reason is prefixed with WOULD_AUTO_PREFIX, so the
dashboard can show what automation would have done.
"""
from __future__ import annotations

import math
from typing import Any, Mapping

from src.agents import search
from src.config import get_settings

AUTO_CATEGORIES = frozenset({"support", "billing", "sales"})
AUTO_SCORE_THRESHOLD = 0.75
WOULD_AUTO_PREFIX = "Would have been automatic"

HUMAN = "human"
AUTO = "auto"


def decide_route(state: Mapping[str, Any]) -> tuple[str, str]:
    """Return (route, reason) for one processed item. Route is "auto" or "human"."""
    if (
        state.get("research_mode") == "document"
        or state.get("category") == "document"
        or state.get("item_type") == "document"
    ):
        return HUMAN, "Document extraction — human review required for accuracy"

    # Before the score: a holding reply has none.
    if search.gap(state.get("tool_calls")):
        return HUMAN, "A document search found no usable evidence — queued for human review"

    score = state.get("quality_score")
    category = state.get("category")

    if not isinstance(score, (int, float)) or isinstance(score, bool) or math.isnan(score):
        return HUMAN, "Quality score missing — queued for human review"
    if not isinstance(category, str) or not category.strip():
        return HUMAN, "Category missing — queued for human review"

    category = category.strip().lower()

    if score < AUTO_SCORE_THRESHOLD:
        return HUMAN, (
            f"Quality score {score:.2f} below {AUTO_SCORE_THRESHOLD:.2f} — queued for human review"
        )
    if state.get("claims_approval"):
        return HUMAN, "The message claims an approval that nobody confirmed — queued for human review"
    if state.get("proposed_actions"):
        return HUMAN, "An action needs approval — queued for human review"
    # Either one is enough: the quality check alone has passed replies that only promise an answer.
    if state.get("verdict") not in (None, "ready") or state.get("answers_everything") is False:
        return HUMAN, "The documents and tools do not settle this — queued for human review"
    if category not in AUTO_CATEGORIES:
        return HUMAN, f"Category '{category}' is not auto-handled — queued for human review"

    return AUTO, f"Quality score {score:.2f} in category '{category}' — auto-handled"


def auto_send_enabled() -> bool:
    """True only when the AUTO_SEND_ENABLED setting has been switched on."""
    return get_settings().auto_send_enabled


def flagged_would_auto(route_reason: str | None) -> bool:
    """True when a stored route reason records that automation would have handled the item."""
    return bool(route_reason) and route_reason.startswith(WOULD_AUTO_PREFIX)
