"""
Quality Check Agent
Scores the draft response. If score < threshold AND retries remain,
sends back to Draft with critique. After MAX_RETRIES, forces to human.
"""
from __future__ import annotations
import json
import logging
import time

from src.agents.errors import raise_if_temporary
from src.agents.state import AgentState
from src.agents.llm_client import llm_call

logger = logging.getLogger(__name__)

QUALITY_THRESHOLD = 0.75
MAX_RETRIES       = 2

SYSTEM_PROMPT = """You are a quality assurance specialist for business communications.
Evaluate whether a drafted response actually addresses what was asked.

Scoring criteria:
- Relevance: Does it answer the specific question/issue raised?
- Completeness: Are all key points addressed?
- Accuracy: Is it consistent with the knowledge base passages?
- Tone: Is the tone appropriate for the context?

Score 0.75+ means the response is ready to send. Be strict.

Respond with JSON only — no markdown, no explanation outside the JSON:
{
  "score": <0.0-1.0>,
  "passes": <true|false>,
  "critique": "<specific actionable feedback if score < 0.75, else empty string>"
}"""

USER_TEMPLATE = """Evaluate this draft response.

ORIGINAL INBOUND ITEM:
{original}

DRAFT RESPONSE:
{draft}

KNOWLEDGE BASE PASSAGES AVAILABLE:
{kb_context}

Score the draft:"""


def _format_kb_context(passages: list[dict]) -> str:
    if not passages:
        return "None"
    return "\n".join(
        f"[KB-{i}] {p['text'][:300]}"
        for i, p in enumerate(passages[:3], 1)
    )


def quality_agent(state: AgentState) -> AgentState:
    t0 = time.time()
    retry = state.get("retry_count", 0)
    logger.info(f"[QUALITY] item_id={state['item_id']} retry={retry}")

    state["current_agent"] = "quality"

    if not state.get("draft_response"):
        logger.warning("[QUALITY] No draft to evaluate — forcing to human")
        state["quality_score"]    = 0.0
        state["quality_critique"] = "No draft response was generated."
        # CRITICAL: increment retry_count so the conditional edge
        # eventually exits the loop even if draft keeps failing
        state["retry_count"] = retry + 1
        return state

    try:
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user",   "content": USER_TEMPLATE.format(
                original=state["original_text"][:1000],
                draft=state["draft_response"][:1500],
                kb_context=_format_kb_context(state.get("kb_passages") or []),
            )},
        ]

        raw = llm_call(messages, model_tier="heavy")

        raw_clean = raw.strip()
        if raw_clean.startswith("```"):
            raw_clean = raw_clean.split("```")[1]
            if raw_clean.startswith("json"):
                raw_clean = raw_clean[4:]
        raw_clean = raw_clean.strip()

        result = json.loads(raw_clean)

        state["quality_score"]    = float(result.get("score", 0.5))
        state["quality_critique"] = result.get("critique", "")

        passes = state["quality_score"] >= QUALITY_THRESHOLD

        logger.info(
            f"[QUALITY] score={state['quality_score']:.2f} "
            f"passes={passes} retry={retry} "
            f"elapsed={time.time()-t0:.2f}s"
        )

        if not passes:
            state["retry_count"] = retry + 1

    except Exception as e:
        raise_if_temporary(e)
        logger.error(f"[QUALITY] error: {e}")
        state["quality_score"]    = 0.0
        state["quality_critique"] = f"Quality check error: {e}"
        state["retry_count"]      = retry + 1
        state["error"]            = f"quality: {e}"

    return state


def should_retry(state: AgentState) -> str:
    """
    Conditional edge for LangGraph.
    Returns 'retry' to loop back to Draft, or 'route' to proceed to Router.
    """
    score   = state.get("quality_score", 0.0)
    retries = state.get("retry_count", 0)
    passes  = score >= QUALITY_THRESHOLD

    # Pass → go to router
    if passes:
        return "route"

    # Still have retries left → loop back to draft
    if retries <= MAX_RETRIES:
        return "retry"

    # Exhausted retries → force to router (will route to human)
    return "route"
