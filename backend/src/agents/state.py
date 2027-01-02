from __future__ import annotations
from typing import Optional
from typing_extensions import TypedDict


class AgentState(TypedDict):
    """
    Shared state passed between every agent in the graph.
    Each agent reads what it needs and writes its outputs back.
    """
    # ── Input ─────────────────────────────────────────────────────────────
    item_id:       str
    business_id:   str
    original_text: str
    sender_email: str
    sender_history: str
    item_type:     str          # email | document | ticket | form

    # ── Triage output ─────────────────────────────────────────────────────
    category:           Optional[str]   # support | billing | sales | complaint | ...
    urgency:            Optional[int]   # 1-5
    triage_confidence:  Optional[float]
    triage_reasoning:   Optional[str]
    needs_lookup:       Optional[bool]  # the reply needs facts the documents cannot hold

    claims_approval:    Optional[bool]  # the message says something was approved; nobody here confirmed it

    # ── Context output ─────────────────────────────────────────────────────
    kb_passages:        Optional[list[dict]]  # [{text, score, source}]
    historical_items:   Optional[list[dict]]  # past resolved similar items

    # ── Research output ────────────────────────────────────────────────────
    research_summary:   Optional[str]
    extracted_fields:   Optional[dict]        # document mode only
    research_mode:      Optional[str]         # email | document
    research_runs:      Optional[int]
    tool_calls:         Optional[list[dict]]  # [{tool, args, result}]
    action_tools:       Optional[list[str]]   # the actions that could be proposed
    proposed_actions:   Optional[list[dict]]  # [{server, tool, arguments}], a person decides

    # ── Draft output ───────────────────────────────────────────────────────
    draft_response:     Optional[str]
    draft_sources:      Optional[list[str]]
    draft_confidence:   Optional[float]
    answers_everything: Optional[bool]  # both the writer and the check say so; if not, a person decides

    # ── Quality check output ───────────────────────────────────────────────
    quality_score:      Optional[float]
    quality_critique:   Optional[str]
    verdict:            Optional[str]   # ready | rewrite | needs_evidence | needs_person
    missing:            Optional[str]   # what the next research round should look for
    retry_count:        int

    # ── Routing decision ───────────────────────────────────────────────────
    route:              Optional[str]   # auto | human
    route_reason:       Optional[str]

    # ── Send gate and human review ──────────────────────────────────────────
    source:             Optional[str]   # where the item came from
    auto_reply_allowed: bool            # the mailbox's own auto-reply toggle
    review:             Optional[dict]  # the reviewer's decision, set on resume

    # ── Error tracking ─────────────────────────────────────────────────────
    error:              Optional[str]
    current_agent:      Optional[str]
