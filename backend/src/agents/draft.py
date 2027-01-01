"""
Draft Agent v2 — Tool-Calling + Grounded Responses
Uses search_kb and lookup_order so the draft is grounded in
real data, not hallucinations.

The key improvement: draft now CITES sources with page numbers
and USES actual order data when writing responses.
"""
from __future__ import annotations
import json
import logging
import time

from src.agents.errors import raise_if_temporary
from src.agents.state import AgentState
from src.agents.agent_base import run_agent_loop, parse_json_response
from src.agents.tools import lookup_order, make_search_kb

logger = logging.getLogger(__name__)

SYSTEM_EMAIL = """You are a professional business communication specialist.

You have tools:
- search_kb: Search for relevant policies, FAQs, or product info
- lookup_order: Get real order details if the customer mentions an order number

RULES:
- ALWAYS call search_kb first with the customer's core issue
- If they mention an order number, call lookup_order BEFORE writing
- Write based on ACTUAL data from tools, not assumptions
- Cite KB sources inline like: "As per our Refund Policy (KB-1)..."
- If order data shows a specific issue (e.g. duplicate charge confirmed), acknowledge it explicitly
- Never say "I'll look into this" if you already have the data — just tell them what you found
- Tone: professional, warm, specific
- Length: 3-5 sentences for simple, up to 3 paragraphs for complex

After using tools, respond with ONLY this JSON:
{
  "response": "<your full drafted response>",
  "sources_used": ["<KB source name>", ...],
  "confidence": <0.0-1.0>,
  "citations": [{"source": "<name>", "page": <null or int>, "relevance": "<why cited>"}]
}"""

SYSTEM_DOCUMENT = """You are a document analysis and communication specialist.

Write a clear summary response for a business document that has been analyzed.

RULES:
- Reference the research summary and extracted fields
- Highlight unusual clauses or risk flags prominently
- Keep the summary 2-3 sentences, then bullet the key concerns
- Use professional, precise language

Respond with ONLY this JSON:
{
  "response": "<document summary and key points>",
  "sources_used": [],
  "confidence": <0.0-1.0>,
  "citations": []
}"""


def _format_kb_context(passages: list[dict]) -> str:
    if not passages:
        return "No KB passages retrieved yet (use search_kb tool)."
    lines = []
    for i, p in enumerate(passages[:5], 1):
        page_info = f", p.{p['page']}" if p.get("page") else ""
        lines.append(f"[KB-{i}] Source: {p['source']}{page_info} | Score: {p['score']:.2f}")
        lines.append(p["text"][:400])
        lines.append("")
    return "\n".join(lines)


def draft_agent(state: AgentState) -> AgentState:
    t0 = time.time()
    retry = state.get("retry_count", 0)
    logger.info(f"[DRAFT] item_id={state['item_id']} retry={retry}")
    state["current_agent"] = "draft"

    is_document = (
        state.get("item_type") == "document" or
        state.get("category") == "document"
    )

    critique_section = ""
    if state.get("quality_critique"):
        critique_section = (
            f"\n\nPREVIOUS DRAFT REJECTED. CRITIQUE:\n{state['quality_critique']}\n"
            "Fix ALL issues in this new draft."
        )

    try:
        if is_document:
            system = SYSTEM_DOCUMENT
            extracted = state.get("extracted_fields") or {}
            user_message = (
                f"Document content:\n{state['original_text'][:2000]}\n\n"
                f"Research summary: {state.get('research_summary', 'None')}\n\n"
                f"Extracted fields: {json.dumps(extracted, indent=2)}\n\n"
                f"Write the document analysis response.{critique_section}"
            )
        else:
            system = SYSTEM_EMAIL
            extracted = state.get("extracted_fields") or {}
            order_hint = ""
            if extracted.get("order_numbers"):
                order_hint = f"\nOrder numbers found: {extracted['order_numbers']} — look these up!"

            user_message = (
                f"Business ID: {state['business_id']}\n"
                f"Category: {state.get('category', 'unknown')}\n"
                f"Urgency: {state.get('urgency', 3)}\n"
                f"{order_hint}\n\n"
                f"{state.get('sender_history', '')}\n"
                f"Customer message:\n{state['original_text'][:1500]}\n\n"
                f"Research summary: {state.get('research_summary', 'None')}\n\n"
                f"KB passages already retrieved:\n{_format_kb_context(state.get('kb_passages') or [])}\n\n"
                f"Draft a response. Use search_kb and lookup_order as needed.{critique_section}"
            )

        final_text, tool_calls = run_agent_loop(
            system_prompt=system,
            user_message=user_message,
            tools=[make_search_kb(state['business_id']), lookup_order] if not is_document else [],
            max_iterations=5,
            agent_name="DRAFT",
        )

        result = parse_json_response(final_text, "DRAFT")

        state["draft_response"]   = result.get("response", "")
        state["draft_sources"]    = result.get("sources_used", [])
        state["draft_confidence"] = float(result.get("confidence", 0.5))

        # Store citations for frontend display
        if "citations" in result and result["citations"]:
            existing = state.get("extracted_fields") or {}
            existing["citations"] = result["citations"]
            state["extracted_fields"] = existing

        if is_document and state.get("research_mode") == "document":
            # Keep extracted_fields from research agent
            pass

        logger.info(
            f"[DRAFT] confidence={state['draft_confidence']:.2f} "
            f"length={len(state['draft_response'])} "
            f"tools_called={len(tool_calls)} "
            f"elapsed={time.time()-t0:.2f}s"
        )

    except json.JSONDecodeError as e:
        logger.error(f"[DRAFT] JSON parse error: {e}")
        # Use raw text as fallback so pipeline doesn't die
        state["draft_response"]   = final_text[:1000] if 'final_text' in dir() else "Draft generation failed."
        state["draft_confidence"] = 0.3
        state["error"]            = f"draft json: {e}"

    except Exception as e:
        raise_if_temporary(e)
        logger.error(f"[DRAFT] error: {e}")
        state["draft_response"]   = ""
        state["draft_confidence"] = 0.0
        state["error"]            = f"draft: {e}"

    return state
