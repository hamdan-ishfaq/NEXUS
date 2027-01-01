"""
NEXUS LangGraph Pipeline
Wires all agents into a state machine with conditional routing.

Flow:
  triage → context → research → draft → quality → router
                  └─ skipped when the documents are enough
                        quality → draft      (rewrite)
                        quality → research   (a fact is missing)
    → send_gate → END                      (may be sent without a person)
    → send_gate → review → END             (pauses until a person decides)
"""
from __future__ import annotations
import logging
import time

from langgraph.graph import StateGraph, END
from langgraph.types import interrupt

from src.agents         import trace
from src.agents.state   import AgentState
from src.agents.triage  import triage_agent
from src.agents.context import context_agent
from src.agents.research import research_agent
from src.agents.draft   import draft_agent
from src.agents.quality import after_quality, quality_agent
from src.agents.routing import (
    AUTO, HUMAN, WOULD_AUTO_PREFIX, auto_send_enabled, decide_route,
)
from src.config import get_settings
from src.services.slack_service import notify_human_review
from src.services.tool_servers import has_search

logger = logging.getLogger(__name__)


def router_node(state: AgentState) -> AgentState:
    """
    Final routing decision (rules live in src.agents.routing.decide_route).
    AUTO: only when automatic sending is enabled and the rules allow it.
    HUMAN: everything else. Slack is notified for human review only.
    """
    state["current_agent"] = "router"

    route, reason = decide_route(state)

    if route == AUTO and not auto_send_enabled():
        route = HUMAN
        reason = f"{WOULD_AUTO_PREFIX}: {reason}"

    state["route"]        = route
    state["route_reason"] = reason

    if route == HUMAN:
        _notify(state, reason)

    return state


def _notify(state: AgentState, reason: str) -> None:
    try:
        notify_human_review(
            item_id=state.get("item_id", "unknown"),
            category=state.get("category") or "unknown",
            quality_score=state.get("quality_score") or 0,
            original_text=state.get("original_text", ""),
            route_reason=reason,
        )
    except Exception:
        logger.exception("[ROUTER] Slack notification failed for item_id=%s", state.get("item_id"))


def send_blocker(state: AgentState) -> str | None:
    """Why an automatic reply may not be sent for this item, or None."""
    from src.services.gmail_service import gmail_send_blocker

    if not get_settings().outbound_sending_enabled:
        return "Sending is switched off"
    if not state.get("sender_email"):
        return "No reply address"
    if not state.get("draft_response"):
        return "No draft to send"
    if state.get("source") == "gmail":
        return gmail_send_blocker(
            state.get("route"), state.get("quality_score") or 0,
            state.get("draft_response"), state.get("auto_reply_allowed", True),
        )
    return None


def send_gate_node(state: AgentState) -> AgentState:
    """An item counts as automatic only when its reply can really be queued."""
    if state.get("route") == AUTO:
        blocker = send_blocker(state)
        if blocker:
            state["route"] = HUMAN
            state["route_reason"] = (
                f"{WOULD_AUTO_PREFIX}: sending is switched off"
                if not get_settings().outbound_sending_enabled
                else f"{blocker} — queued for human review"
            )
            _notify(state, state["route_reason"])
    return state


def review_node(state: AgentState) -> dict:
    """
    Pause until a person decides. The decision itself is taken and stored by
    PATCH /api/items/{id}; the worker resumes this thread with it.
    Nothing here has side effects, because a resumed node runs from its start.
    """
    decision = interrupt({"item_id": state["item_id"], "draft": state.get("draft_response")})
    result = {"review": decision}
    if decision.get("action") == "edit":
        result["draft_response"] = decision.get("text")
    return result


def after_context(state: AgentState) -> str:
    """Research costs the most, so it runs only when the passages cannot be enough."""
    is_document = "document" in (state.get("item_type"), state.get("category"))
    # A connected document search may hold what the local passages do not.
    if not is_document and has_search(state["business_id"]):
        return "research"
    if is_document or state.get("needs_lookup") is not False or not state.get("kb_passages"):
        return "research"
    return "draft"


NODES = {
    "triage":   triage_agent,
    "context":  context_agent,
    "research": research_agent,
    "draft":    draft_agent,
    "quality":  quality_agent,
    "router":   router_node,
}




def build_graph(checkpointer=None, on_step=None, on_trace=None):
    """
    on_step(name, state_or_None) is called when a step starts (None) and when it
    ends (its result). It drives the live progress and the lease check.
    on_trace(name, milliseconds, record, error) gets what each step cost.
    """
    graph = StateGraph(AgentState)

    def observed(name, node):
        def run(state: AgentState):
            if on_step:
                on_step(name, None)
            record, started, error = trace.start(), time.monotonic(), None
            try:
                result = node(state)
            except Exception as failed:
                error = failed
                raise
            finally:
                if on_trace:
                    on_trace(name, round((time.monotonic() - started) * 1000), record, error)
            if on_step:
                on_step(name, result)
            return result
        return run

    for name, node in NODES.items():
        graph.add_node(name, observed(name, node))
    graph.add_node("send_gate", send_gate_node)
    graph.add_node("decide", review_node)  # "review" is taken by the state key

    graph.set_entry_point("triage")
    graph.add_edge("triage",   "context")
    graph.add_conditional_edges("context", after_context, ["research", "draft"])
    graph.add_edge("research", "draft")
    graph.add_edge("draft",    "quality")

    graph.add_conditional_edges("quality", after_quality, ["draft", "research", "router"])

    graph.add_edge("router", "send_gate")
    graph.add_conditional_edges(
        "send_gate",
        lambda state: "auto" if state.get("route") == AUTO else "human",
        {"auto": END, "human": "decide"},
    )
    graph.add_edge("decide", END)

    return graph.compile(checkpointer=checkpointer)


def initial_state(**values) -> AgentState:
    state: AgentState = {key: None for key in AgentState.__annotations__}
    state.update(sender_email="", sender_history="", retry_count=0, auto_reply_allowed=True)
    state.update(values)
    return state
