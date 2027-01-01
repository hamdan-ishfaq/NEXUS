"""
Research Agent v2 — Real Tool-Calling
The LLM autonomously decides to:
  - lookup_order   → if an order number was found in triage
  - web_search     → if KB has no answer and web context would help
  - extract_entities → deeper extraction for document mode

This is where the agent earns its name — it actually researches
before the draft agent writes anything.
"""
from __future__ import annotations
import json
import logging
import time

from src.agents.errors import raise_if_temporary
from src.agents.state import AgentState
from src.agents.agent_base import run_agent_loop, parse_json_response
from src.agents.tools import extract_entities, lookup_order, web_search

logger = logging.getLogger(__name__)

SYSTEM_PROMPT_EMAIL = """You are a research specialist. Your job is to gather all relevant
facts before a response is drafted.

You have these tools:
- lookup_order: Look up order details if the customer mentions an order number
- extract_entities: Pull out all specific references (dates, amounts, names)
- web_search: Search the web if you need context not in the knowledge base

WORKFLOW:
1. If the message contains an order number, ALWAYS call lookup_order first
2. Call extract_entities to get structured references
3. Call web_search only if needed for general context

After using tools, respond with ONLY this JSON:
{
  "summary": "<2-3 sentence summary of what you found — include order details if looked up>",
  "order_details": <null or {order_id, status, date, amount, notes}>,
  "key_facts": ["<fact 1>", "<fact 2>"],
  "recommended_action": "<what the draft agent should do>",
  "needs_escalation": <true|false>,
  "escalation_reason": "<why, or null>"
}"""

SYSTEM_PROMPT_DOCUMENT = """You are a document analysis specialist.

You have these tools:
- extract_entities: Extract parties, dates, amounts, and references
- web_search: Look up standard terms or legal definitions if needed

WORKFLOW:
1. Call extract_entities on the document text
2. Call web_search for any unusual legal terms you need to verify

After using tools, respond with ONLY this JSON:
{
  "summary": "<document overview>",
  "extracted_fields": {
    "parties": [],
    "effective_date": null,
    "payment_terms": null,
    "termination_clause": null,
    "key_obligations": [],
    "unusual_clauses": [],
    "risk_flags": []
  },
  "order_details": null,
  "key_facts": [],
  "recommended_action": "human_review",
  "needs_escalation": true,
  "escalation_reason": "Document requires human verification"
}"""


def research_agent(state: AgentState) -> AgentState:
    t0 = time.time()
    logger.info(f"[RESEARCH] item_id={state['item_id']} category={state.get('category')}")
    state["current_agent"] = "research"

    is_document = (
        state.get("item_type") == "document" or
        state.get("category") == "document"
    )

    # Build context for research agent
    kb_context = ""
    if state.get("kb_passages"):
        passages = state["kb_passages"][:3]
        kb_context = "\n\n".join(
            f"[KB: {p['source']}] {p['text'][:300]}"
            for p in passages
        )

    entities = state.get("extracted_fields") or {}

    if is_document:
        system = SYSTEM_PROMPT_DOCUMENT
        user_message = (
            f"Analyze this document:\n\n"
            f"{state['original_text'][:3000]}"
        )
        state["research_mode"] = "document"
    else:
        system = SYSTEM_PROMPT_EMAIL
        user_message = (
            f"Category: {state.get('category', 'unknown')}\n"
            f"Urgency: {state.get('urgency', 3)}\n"
            f"Previously extracted entities: {json.dumps(entities)}\n\n"
            f"Original message:\n{state['original_text'][:1500]}\n\n"
            f"Knowledge base context found:\n{kb_context or 'None'}\n\n"
            f"Research this message and gather all relevant facts."
        )

    try:
        final_text, tool_calls = run_agent_loop(
            system_prompt=system,
            user_message=user_message,
            tools=[extract_entities, lookup_order, web_search],
            max_iterations=5,
            agent_name="RESEARCH",
        )

        result = parse_json_response(final_text, "RESEARCH")

        state["research_summary"] = result.get("summary", "")

        # Merge extracted fields (document mode)
        if is_document and "extracted_fields" in result:
            state["extracted_fields"] = result["extracted_fields"]
        elif "key_facts" in result:
            existing = state.get("extracted_fields") or {}
            existing["key_facts"] = result.get("key_facts", [])
            existing["recommended_action"] = result.get("recommended_action", "")
            if result.get("order_details"):
                existing["order_details"] = result["order_details"]
            state["extracted_fields"] = existing

        logger.info(
            f"[RESEARCH] tools_called={len(tool_calls)} "
            f"summary_len={len(state.get('research_summary', ''))} "
            f"elapsed={time.time()-t0:.2f}s"
        )

    except Exception as e:
        raise_if_temporary(e)
        logger.error(f"[RESEARCH] error: {e}")
        state["research_summary"] = "Research unavailable."
        state["error"] = f"research: {e}"

    return state
