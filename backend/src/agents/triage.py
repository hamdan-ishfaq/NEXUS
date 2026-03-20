"""
Triage Agent
Classifies the inbound item: category, urgency, confidence.
Uses grok-3-mini (fast tier) — cheap, one call per item.
"""
from __future__ import annotations
import json
import logging
import time

from src.agents.state import AgentState
from src.agents.llm_client import llm_call

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a triage specialist. Classify inbound business items accurately and quickly.

Categories:
- support: customer needs help with a product or service
- billing: payment, invoice, refund, or subscription issue  
- sales: potential new customer, pricing inquiry, partnership interest
- complaint: customer expressing dissatisfaction or filing a complaint
- partnership: business collaboration or partnership inquiry
- document: a contract, invoice, form, or legal document uploaded for review
- unknown: cannot be determined

Urgency scale (1=lowest, 5=highest):
1 - General question, no time pressure
2 - Would like a response within a few days
3 - Needs response within 24 hours
4 - Urgent, response needed today
5 - Critical, immediate action required

Always respond with valid JSON only. No explanation outside the JSON."""

USER_TEMPLATE = """Classify this inbound item:

---
{text}
---

Respond with this exact JSON structure:
{{
  "category": "<one of the categories above>",
  "urgency": <1-5>,
  "confidence": <0.0-1.0>,
  "reasoning": "<one sentence explaining your classification>"
}}"""


def triage_agent(state: AgentState) -> AgentState:
    t0 = time.time()
    logger.info(f"[TRIAGE] item_id={state['item_id']}")

    state["current_agent"] = "triage"

    try:
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user",   "content": USER_TEMPLATE.format(text=state["original_text"][:2000])},
        ]

        raw = llm_call(messages, model_tier="fast")

        # Parse JSON — strip markdown fences if model adds them
        raw_clean = raw.strip()
        if raw_clean.startswith("```"):
            raw_clean = raw_clean.split("```")[1]
            if raw_clean.startswith("json"):
                raw_clean = raw_clean[4:]
        raw_clean = raw_clean.strip()

        result = json.loads(raw_clean)

        state["category"]          = result.get("category", "unknown")
        state["urgency"]           = int(result.get("urgency", 3))
        state["triage_confidence"] = float(result.get("confidence", 0.5))
        state["triage_reasoning"]  = result.get("reasoning", "")

        logger.info(
            f"[TRIAGE] done: category={state['category']} "
            f"urgency={state['urgency']} confidence={state['triage_confidence']:.2f} "
            f"elapsed={time.time()-t0:.2f}s"
        )

    except Exception as e:
        logger.error(f"[TRIAGE] error: {e}")
        state["category"]          = "unknown"
        state["urgency"]           = 3
        state["triage_confidence"] = 0.0
        state["error"]             = f"triage: {e}"

    return state
