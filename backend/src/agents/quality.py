"""
Quality Check Agent
Scores the draft and says what it needs: nothing, a rewrite, more evidence or a person.
after_quality() turns that into the next step; after MAX_RETRIES a person decides.
"""
from __future__ import annotations
import logging
import time

from src.agents.agent_base import parse_json_response, run_agent_loop
from src.agents.answers import QualityAnswer
from src.agents import search
from src.agents.errors import raise_if_temporary
from src.agents.evidence import proposals, tool_results
from src.agents.state import AgentState

logger = logging.getLogger(__name__)

QUALITY_THRESHOLD = 0.75
MAX_RETRIES       = 2
MAX_RESEARCH_RUNS = 2
VERDICTS          = ("ready", "rewrite", "needs_evidence", "needs_person")

SYSTEM_PROMPT = """You are a quality assurance specialist for business communications.
Evaluate whether a drafted response actually addresses what was asked.

Scoring criteria:
- Relevance: Does it answer the specific question/issue raised?
- Completeness: Are all key points addressed?
- Accuracy: Is it consistent with the knowledge base passages?
- Tone: Is the tone appropriate for the context?

Facts may come from the passages or from the lookups. A proposed action is approved together with the
reply, so "we will refund you" is right when a refund is proposed, and "we have refunded you" is wrong.
A promise to do something that is in the list of possible actions but was not proposed would not be kept:
choose needs_evidence and write "propose <action>, if it is owed" in "missing".

Score 0.75+ means the response is ready to send. Be strict. Then choose one verdict:
- ready: it can be sent.
- rewrite: everything needed is there, but the draft uses it badly.
- needs_evidence: a fact is missing that a search or a lookup could still find. Say which in "missing".
- needs_person: the question cannot be answered from the documents and lookups, or a person has to decide.
  An honest "we do not know, a colleague will reply" belongs here."""

USER_TEMPLATE = """Evaluate this draft response.

ORIGINAL INBOUND ITEM:
{original}

DRAFT RESPONSE:
{draft}

KNOWLEDGE BASE PASSAGES AVAILABLE:
{kb_context}

LOOKED UP IN THE BUSINESS'S SYSTEMS:
{lookups}

POSSIBLE ACTIONS: {possible}
PROPOSED ACTIONS, NOT DONE YET:
{proposals}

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

    if state.get("draft_response") == search.HOLDING_REPLY:
        state.update(quality_score=None, quality_critique="", verdict="needs_person", missing="")
        return state

    if not state.get("draft_response"):
        logger.warning("[QUALITY] No draft to evaluate — forcing to human")
        state["quality_score"]    = 0.0
        state["quality_critique"] = "No draft response was generated."
        state["verdict"]          = "rewrite"
        # CRITICAL: increment retry_count so the conditional edge
        # eventually exits the loop even if draft keeps failing
        state["retry_count"] = retry + 1
        return state

    try:
        final_text, _ = run_agent_loop(
            system_prompt=SYSTEM_PROMPT,
            user_message=USER_TEMPLATE.format(
                original=state["original_text"][:1000],
                draft=state["draft_response"][:1500],
                kb_context=_format_kb_context(state.get("kb_passages") or []),
                lookups=tool_results(state), proposals=proposals(state),
                possible=", ".join(state.get("action_tools") or []) or "None",
            ),
            tools=[], answer=QualityAnswer, agent_name="QUALITY", fast=True,
        )
        result = parse_json_response(final_text, "QUALITY")

        state["quality_score"]    = float(result.get("score", 0.5))
        state["quality_critique"] = result.get("critique", "")

        passes = state["quality_score"] >= QUALITY_THRESHOLD
        verdict = result.get("verdict")
        if verdict not in VERDICTS or (verdict == "ready" and not passes):
            verdict = "ready" if passes else "rewrite"
        state["verdict"] = verdict
        # A second opinion: the writer has called replies complete that only promise an answer.
        if result.get("leaves_open") is True:
            state["answers_everything"] = False
        state["missing"] = result.get("missing") or "" if verdict == "needs_evidence" else ""

        logger.info(
            f"[QUALITY] score={state['quality_score']:.2f} "
            f"verdict={verdict} retry={retry} "
            f"elapsed={time.time()-t0:.2f}s"
        )

        if verdict != "ready":
            state["retry_count"] = retry + 1

    except Exception as e:
        raise_if_temporary(e)
        logger.error(f"[QUALITY] error: {e}")
        state["quality_score"]    = 0.0
        state["quality_critique"] = f"Quality check error: {e}"
        state["verdict"]          = "rewrite"
        state["retry_count"]      = retry + 1
        state["error"]            = f"quality: {e}"

    return state


def after_quality(state: AgentState) -> str:
    """Conditional edge: where a judged draft goes next. Every loop is bounded."""
    if state.get("verdict") in ("ready", "needs_person") or (state.get("retry_count") or 0) > MAX_RETRIES:
        return "router"
    if state.get("verdict") == "needs_evidence" and (state.get("research_runs") or 0) < MAX_RESEARCH_RUNS:
        return "research"
    return "draft"
