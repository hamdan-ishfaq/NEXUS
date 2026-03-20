"""
Research Agent
Two modes:
- Email/ticket mode: extracts intent, urgency cues, key entities
- Document mode: structured field extraction + anomaly detection
Uses grok-3-mini (fast tier).
"""
from __future__ import annotations
import json
import logging
import time

from src.agents.state import AgentState
from src.agents.llm_client import llm_call

logger = logging.getLogger(__name__)

SYSTEM_EMAIL = """You are a business analyst. Summarise inbound items concisely for downstream agents.

Extract:
- What the customer/sender actually needs (not just what they said)
- Key entities: names, order numbers, dates, amounts
- Any emotional signals (frustrated, urgent, confused)
- Whether this matches a known issue pattern

Respond with JSON only:
{
  "summary": "<3 bullet points max, each under 20 words>",
  "key_entities": {"names": [], "references": [], "amounts": [], "dates": []},
  "emotional_signal": "<neutral|frustrated|urgent|confused|positive>",
  "pattern_match": "<describe if this matches a common issue, else null>"
}"""

SYSTEM_DOCUMENT = """You are a contract and document analyst.
Extract structured information from business documents.

For each field: extract exactly what is written. Use null if not found.
Flag unusual clauses — anything that deviates from standard business practice.

Respond with JSON only:
{
  "summary": "<2-3 sentence plain English summary>",
  "document_type": "<contract|invoice|form|agreement|other>",
  "key_entities": {"parties": [], "dates": [], "amounts": []},
  "extracted_fields": {
    "effective_date": null,
    "payment_terms": null,
    "termination_clause": null,
    "governing_law": null,
    "key_obligations": []
  },
  "unusual_clauses": ["<description of unusual clause if any>"],
  "risk_flags": ["<potential risk or concern if any>"]
}"""

USER_EMAIL = """Analyse this {category} inbound item:

---
{text}
---"""

USER_DOCUMENT = """Analyse this document:

---
{text}
---"""


def research_agent(state: AgentState) -> AgentState:
    t0 = time.time()
    logger.info(f"[RESEARCH] item_id={state['item_id']}")

    state["current_agent"] = "research"
    is_document = (
        state.get("item_type") == "document"
        or state.get("category") == "document"
    )
    state["research_mode"] = "document" if is_document else "email"

    try:
        if is_document:
            messages = [
                {"role": "system", "content": SYSTEM_DOCUMENT},
                {"role": "user",   "content": USER_DOCUMENT.format(
                    text=state["original_text"][:3000]
                )},
            ]
        else:
            messages = [
                {"role": "system", "content": SYSTEM_EMAIL},
                {"role": "user",   "content": USER_EMAIL.format(
                    category=state.get("category", "general"),
                    text=state["original_text"][:2000],
                )},
            ]

        raw = llm_call(messages, model_tier="fast")

        raw_clean = raw.strip()
        if raw_clean.startswith("```"):
            raw_clean = raw_clean.split("```")[1]
            if raw_clean.startswith("json"):
                raw_clean = raw_clean[4:]
        raw_clean = raw_clean.strip()

        result = json.loads(raw_clean)

        state["research_summary"] = result.get("summary", "")

        if is_document:
            state["extracted_fields"] = {
                "document_type":   result.get("document_type"),
                "key_entities":    result.get("key_entities", {}),
                "extracted_fields": result.get("extracted_fields", {}),
                "unusual_clauses": result.get("unusual_clauses", []),
                "risk_flags":      result.get("risk_flags", []),
            }
        else:
            # Store entity info in extracted_fields for audit trail
            state["extracted_fields"] = {
                "key_entities":    result.get("key_entities", {}),
                "emotional_signal": result.get("emotional_signal", "neutral"),
                "pattern_match":   result.get("pattern_match"),
            }

        logger.info(
            f"[RESEARCH] mode={state['research_mode']} "
            f"summary_len={len(state.get('research_summary',''))} "
            f"elapsed={time.time()-t0:.2f}s"
        )

    except Exception as e:
        logger.error(f"[RESEARCH] error: {e}")
        state["research_summary"] = ""
        state["error"] = f"research: {e}"

    return state
