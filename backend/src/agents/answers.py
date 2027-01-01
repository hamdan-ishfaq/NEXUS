"""The shape of each agent's final answer. The model fills it in by calling submit_answer."""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class Entities(BaseModel):
    order_numbers: list[str] = []
    amounts: list[str] = []
    key_refs: list[str] = []


class TriageAnswer(BaseModel):
    category: Literal["support", "billing", "sales", "complaint", "partnership", "document", "unknown"]
    urgency: int = Field(description="1 (can wait) to 5 (now)")
    confidence: float = Field(description="0.0 to 1.0")
    reasoning: str = Field(description="One sentence")
    entities: Entities = Entities()


class ResearchAnswer(BaseModel):
    summary: str = Field(description="2-3 sentences on what was found, only facts from the message and the tools")
    key_facts: list[str] = []
    recommended_action: str = ""
    order_details: Optional[dict[str, Any]] = Field(None, description="What lookup_order returned, if it found the order")
    extracted_fields: Optional[dict[str, Any]] = Field(
        None, description="Documents only: parties, effective_date, payment_terms, termination_clause, "
                          "key_obligations, unusual_clauses, risk_flags")


class DraftAnswer(BaseModel):
    response: str = Field(description="The full reply, ready to send")
    sources_used: list[str] = []
    confidence: float = Field(description="0.0 to 1.0")
