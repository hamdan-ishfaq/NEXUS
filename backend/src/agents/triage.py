"""
Triage Agent v2 — Real Tool-Calling
Uses LangChain bind_tools so the LLM autonomously calls:
  - extract_entities  → finds order numbers, emails, amounts
  - classify_urgency  → deterministic urgency scoring
  - analyze_sentiment → calibrates tone for downstream agents
  - search_kb         → checks if category can be auto-resolved

The LLM decides which tools to call and in what order.
We just collect the final classification.
"""
from __future__ import annotations
import logging
import time

from src.agents.errors import raise_if_temporary
from src.agents.state import AgentState
from src.agents.agent_base import run_agent_loop, parse_json_response
from src.agents.tools import extract_entities, classify_urgency, analyze_sentiment, make_search_kb

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a triage specialist for a business inbox automation system.

Your job is to classify inbound messages accurately. You have tools available:
- extract_entities: Find order numbers, dates, amounts mentioned
- classify_urgency: Get urgency score based on linguistic signals  
- analyze_sentiment: Understand customer's emotional state
- search_kb: Check if the knowledge base can resolve this (pass business_id from context)

WORKFLOW:
1. Call extract_entities to find key references (order numbers etc.)
2. Call classify_urgency to get urgency level
3. Call analyze_sentiment to understand tone
4. Optionally call search_kb if you need to confirm category

After using tools, respond with ONLY this JSON (no markdown, no explanation):
{
  "category": "<support|billing|sales|complaint|partnership|document|unknown>",
  "urgency": <1-5>,
  "confidence": <0.0-1.0>,
  "reasoning": "<one sentence>",
  "entities": {"order_numbers": [], "amounts": [], "key_refs": []},
  "sentiment": "<positive|neutral|negative|angry>",
  "can_auto_resolve": <true|false>
}

Categories:
- support: customer needs help with product/service
- billing: payment, invoice, refund, subscription issue
- sales: new customer, pricing, partnership
- complaint: expressing dissatisfaction
- document: contract, invoice, form uploaded for review
- unknown: cannot be determined"""


def triage_agent(state: AgentState) -> AgentState:
    t0 = time.time()
    logger.info(f"[TRIAGE] item_id={state['item_id']}")
    state["current_agent"] = "triage"

    # Inject business_id into user message so search_kb tool can use it
    user_message = (
        f"Business ID: {state['business_id']}\n\n"
        f"Classify this inbound item:\n\n{state['original_text'][:2000]}"
    )

    try:
        final_text, tool_calls = run_agent_loop(
            system_prompt=SYSTEM_PROMPT,
            user_message=user_message,
            tools=[extract_entities, classify_urgency, analyze_sentiment, make_search_kb(state['business_id'])],
            max_iterations=5,
            agent_name="TRIAGE",
        )

        result = parse_json_response(final_text, "TRIAGE")

        state["category"]           = result.get("category", "unknown")
        state["urgency"]            = int(result.get("urgency", 3))
        state["triage_confidence"]  = float(result.get("confidence", 0.5))
        state["triage_reasoning"]   = result.get("reasoning", "")

        # Store entities for downstream agents
        if "entities" in result:
            state["extracted_fields"] = state.get("extracted_fields") or {}
            state["extracted_fields"].update(result["entities"])

        logger.info(
            f"[TRIAGE] category={state['category']} urgency={state['urgency']} "
            f"confidence={state['triage_confidence']:.2f} "
            f"tools_called={len(tool_calls)} elapsed={time.time()-t0:.2f}s"
        )

    except Exception as e:
        raise_if_temporary(e)
        logger.error(f"[TRIAGE] error: {e}")
        # Graceful fallback — don't kill the pipeline
        state["category"]           = "unknown"
        state["urgency"]            = 3
        state["triage_confidence"]  = 0.0
        state["error"]              = f"triage: {e}"

    return state
