"""
NEXUS LangGraph Pipeline
Wires all agents into a state machine with conditional routing.

Flow:
  triage → context → research → draft → quality → [retry loop] → router → END
"""
from __future__ import annotations
import logging

from langgraph.graph import StateGraph, END

from src.agents.state   import AgentState
from src.agents.triage  import triage_agent
from src.agents.context import context_agent
from src.agents.research import research_agent
from src.agents.draft   import draft_agent
from src.agents.quality import quality_agent, should_retry

logger = logging.getLogger(__name__)


def router_node(state: AgentState) -> AgentState:
    """
    Final routing decision.
    AUTO-HANDLE: quality passed + category is templatable
    HUMAN REVIEW: everything else
    """
    state["current_agent"] = "router"

    score      = state.get("quality_score", 0.0)
    retries    = state.get("retry_count", 0)
    category   = state.get("category", "unknown")
    max_retries = 2

    # Force human if quality never passed after max retries
    if retries >= max_retries and score < 0.75:
        state["route"]        = "human"
        state["route_reason"] = f"Quality score {score:.2f} after {retries} retries — escalating to human review"
    try:
        from src.services.slack_service import notify_human_review
        notify_human_review(
            item_id=state.get("item_id", "unknown"),
            category=state.get("category", "unknown"),
            quality_score=state.get("quality_score", 0),
            original_text=state.get("original_text", ""),
            route_reason=state.get("route_reason", ""),
        )
    except Exception:
        pass
    return state

    # Document mode always goes to human (needs human sign-off)
    if state.get("research_mode") == "document":
        state["route"]        = "human"
        state["route_reason"] = "Document extraction — human review required for accuracy"
    try:
        from src.services.slack_service import notify_human_review
        notify_human_review(
            item_id=state.get("item_id", "unknown"),
            category=state.get("category", "unknown"),
            quality_score=state.get("quality_score", 0),
            original_text=state.get("original_text", ""),
            route_reason=state.get("route_reason", ""),
        )
    except Exception:
        pass
    return state

    # High confidence + known category → auto-handle
    auto_categories = {"support", "billing", "sales"}
    if score >= 0.75 and category in auto_categories:
        state["route"]        = "auto"
        state["route_reason"] = f"Quality score {score:.2f} — auto-handled"
        return state

    # Everything else → human
    state["route"]        = "human"
    state["route_reason"] = f"Category '{category}' or score {score:.2f} below threshold — queued for human review"
    # Slack notification for human review
    try:
        from src.services.slack_service import notify_human_review
        notify_human_review(
            item_id=state.get("item_id", "unknown"),
            category=state.get("category", "unknown"),
            quality_score=state.get("quality_score", 0),
            original_text=state.get("original_text", ""),
            route_reason=state.get("route_reason", ""),
        )
    except Exception as _se:
        pass
    return state


def build_graph() -> StateGraph:
    graph = StateGraph(AgentState)

    # Register nodes
    graph.add_node("triage",   triage_agent)
    graph.add_node("context",  context_agent)
    graph.add_node("research", research_agent)
    graph.add_node("draft",    draft_agent)
    graph.add_node("quality",  quality_agent)
    graph.add_node("router",   router_node)

    # Linear edges
    graph.set_entry_point("triage")
    graph.add_edge("triage",   "context")
    graph.add_edge("context",  "research")
    graph.add_edge("research", "draft")
    graph.add_edge("draft",    "quality")

    # Conditional edge after quality check
    graph.add_conditional_edges(
        "quality",
        should_retry,
        {
            "retry": "draft",    # loop back to draft with critique
            "route": "router",   # proceed to routing decision
        },
    )

    graph.add_edge("router", END)

    return graph.compile()


# Module-level compiled graph — built once, reused
_graph = None


def get_graph():
    global _graph
    if _graph is None:
        logger.info("[GRAPH] Compiling LangGraph pipeline...")
        _graph = build_graph()
        logger.info("[GRAPH] Pipeline ready")
    return _graph


def run_pipeline(
    item_id:       str,
    business_id:   str,
    original_text: str,
    item_type:     str = "email",
) -> AgentState:
    """
    Run the full pipeline for one inbound item.
    Returns the final AgentState with all agent outputs.
    """
    initial_state: AgentState = {
        "item_id":         item_id,
        "business_id":     business_id,
        "original_text":   original_text,
        "sender_email":    "",
        "sender_history":  "",
        "item_type":       item_type,
        "category":        None,
        "urgency":         None,
        "triage_confidence": None,
        "triage_reasoning": None,
        "kb_passages":     None,
        "historical_items": None,
        "research_summary": None,
        "extracted_fields": None,
        "research_mode":   None,
        "draft_response":  None,
        "draft_sources":   None,
        "draft_confidence": None,
        "quality_score":   None,
        "quality_critique": None,
        "retry_count":     0,
        "route":           None,
        "route_reason":    None,
        "error":           None,
        "current_agent":   None,
    }

    graph = get_graph()
    final_state = graph.invoke(initial_state)

    logger.info(
        f"[PIPELINE] item_id={item_id} "
        f"route={final_state.get('route')} "
        f"quality={final_state.get('quality_score', 0):.2f}"
    )

    return final_state
def stream_pipeline(
    item_id:       str,
    business_id:   str,
    original_text: str,
    item_type:     str = "email",
):
    """
    Stream the pipeline node-by-node.
    Yields (agent_name, partial_state) after each node completes.
    Use this for SSE endpoints.
    """
    initial_state: AgentState = {
        "item_id":          item_id,
        "business_id":      business_id,
        "original_text":    original_text,
        "sender_email":     "",
        "sender_history":   "",
        "item_type":        item_type,
        "category":         None,
        "urgency":          None,
        "triage_confidence": None,
        "triage_reasoning": None,
        "kb_passages":      None,
        "historical_items": None,
        "research_summary": None,
        "extracted_fields": None,
        "research_mode":    None,
        "draft_response":   None,
        "draft_sources":    None,
        "draft_confidence": None,
        "quality_score":    None,
        "quality_critique": None,
        "retry_count":      0,
        "route":            None,
        "route_reason":     None,
        "error":            None,
        "current_agent":    None,
    }

    graph = get_graph()

    # graph.stream() yields {node_name: state_after_node} for each step
    for chunk in graph.stream(initial_state):
        for node_name, state in chunk.items():
            yield node_name, state
