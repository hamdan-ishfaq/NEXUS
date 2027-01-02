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
    needs_lookup: bool = Field(True, description=(
        "True if the reply needs facts from the business's systems about one order, account or payment, or the "
        "customer wants something done such as a refund. False for a question about general rules, prices or "
        "delivery times, even when the customer mentions their own case."))
    entities: Entities = Entities()


class ResearchAnswer(BaseModel):
    summary: str = Field(description="2-3 sentences on what was found, only facts from the message and the tools")
    key_facts: list[str] = []
    recommended_action: str = ""
    extracted_fields: Optional[dict[str, Any]] = Field(
        None, description="Documents only: parties, effective_date, payment_terms, termination_clause, "
                          "key_obligations, unusual_clauses, risk_flags")


class DraftAnswer(BaseModel):
    response: str = Field(description="The full reply, ready to send")
    answers_everything: bool = Field(description=(
        "False if the reply leaves any question or request open, says something is not known, or says that "
        "a colleague will reply, check or follow up"))
    sources_used: list[str] = []
    confidence: float = Field(description="0.0 to 1.0")


class QualityAnswer(BaseModel):
    score: float = Field(description="0.0 to 1.0")
    leaves_open: bool = Field(description=(
        "True if the draft leaves any question or request of the customer without an answer, says something is "
        "not known, or says that a colleague will reply, check or follow up. Judge the text, not its tone."))
    verdict: Literal["ready", "rewrite", "needs_evidence", "needs_person"]
    critique: str = Field("", description="What to fix, if it is not ready")
    missing: str = Field("", description="Only for needs_evidence: the missing fact or action")


class ClaimAnswer(BaseModel):
    words: str = Field(description="The words of the message that decide it, copied. Empty if there are none")
    unproven: bool = Field(description="True if at least one of the four points applies")
