"""
NEXUS Agent Tools
Real tool implementations using LangChain @tool decorator.
Each agent picks which tools to call — LLM decides, not us.
"""
from __future__ import annotations
import logging
import os
import re

from langchain_core.tools import tool

from src.config import get_settings

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# KB search. Not a tool itself: a model must never choose whose documents it reads,
# so agents get make_search_kb(business_id) below.
# ---------------------------------------------------------------------------

def search_kb(query: str, business_id: str) -> str:
    """
    Search the business knowledge base for relevant passages.
    Use this when you need to find policies, FAQs, or product information
    relevant to the customer's issue.
    Returns top matching passages with scores.
    """
    try:
        from pathlib import Path

        from src.services.kb_service import sync_from_database

        sync_from_database(business_id)
        kb_base = os.getenv("KB_BASE_PATH", "/app/data/kb")
        index_path = Path(kb_base) / business_id / "faiss_index"

        if not index_path.exists():
            return "No knowledge base found for this business."

        # Load FAISS index
        from langchain_community.vectorstores import FAISS
        from src.services.embeddings import get_embeddings

        embeddings = get_embeddings()
        vs = FAISS.load_local(
            str(index_path), embeddings, allow_dangerous_deserialization=True
        )
        docs = vs.similarity_search_with_score(query, k=4)

        if not docs:
            return "No relevant passages found in knowledge base."

        results = []
        for doc, score in docs:
            similarity = 1 / (1 + score)  # L2 → similarity
            if similarity > 0.3:
                source = doc.metadata.get("source", "KB")
                results.append(f"[{source}] (relevance: {similarity:.2f})\n{doc.page_content[:400]}")

        return "\n\n---\n\n".join(results) if results else "No sufficiently relevant passages found."

    except Exception as e:
        logger.error(f"[TOOL:search_kb] {e}")
        return f"KB search failed: {e}"


# ---------------------------------------------------------------------------
# Tool 2 — Web Search (DuckDuckGo, no API key)
# ---------------------------------------------------------------------------

@tool
def web_search(query: str) -> str:
    """
    Search the web for current information not in the knowledge base.
    Use for general questions, product comparisons, or when KB has no answer.
    Returns top 3 search results with snippets.
    """
    try:
        from ddgs import DDGS
        with DDGS() as ddgs:
            results = list(ddgs.text(query, max_results=3))
        if not results:
            return "No web results found."
        output = []
        for r in results:
            output.append(f"**{r.get('title', '')}**\n{r.get('body', '')}\nSource: {r.get('href', '')}")
        return "\n\n".join(output)
    except Exception as e:
        logger.error(f"[TOOL:web_search] {e}")
        return f"Web search unavailable: {e}"


# ---------------------------------------------------------------------------
# Tool 3 — Entity extraction (patterns)
# ---------------------------------------------------------------------------

@tool
def extract_entities(text: str) -> str:
    """
    Find the order numbers, e-mail addresses, money amounts and dates in a text.
    """
    patterns = {
        "order_numbers": r"(?:order|#)\s*#?(\d{3,})",
        "emails": r"\b[\w.+-]+@[\w-]+\.\w+\b",
        "amounts": r"[$€£]\s?\d[\d,]*(?:\.\d{2})?",
        "dates": r"\b(?:\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}-\d{2}-\d{2})\b",
    }
    found = {name: list(dict.fromkeys(re.findall(pattern, text, re.IGNORECASE)))
             for name, pattern in patterns.items()}
    found = {name: values for name, values in found.items() if values}
    return str(found) if found else "No order numbers, e-mail addresses, amounts or dates."


# ---------------------------------------------------------------------------
# Tool 4 — Classify Urgency (structured, deterministic)
# ---------------------------------------------------------------------------

def classify_urgency(text: str) -> str:
    """
    Classify the urgency level of a message based on linguistic signals.
    Returns urgency score 1-5 with explanation.
    1=low, 3=normal, 5=critical/immediate.
    """
    text_lower = text.lower()

    critical_signals = ['urgent', 'immediately', 'asap', 'emergency', 'critical',
                        'broken', 'down', 'outage', 'can\'t access', 'not working']
    high_signals = ['today', 'as soon as', 'important', 'need help', 'problem',
                    'issue', 'error', 'wrong charge', 'charged twice']
    low_signals = ['question', 'curious', 'wondering', 'when you get a chance',
                   'no rush', 'whenever']

    critical_count = sum(1 for s in critical_signals if s in text_lower)
    high_count = sum(1 for s in high_signals if s in text_lower)
    low_count = sum(1 for s in low_signals if s in text_lower)

    if critical_count >= 2:
        return "Urgency: 5 (CRITICAL) — multiple critical signals detected: " + \
               ', '.join(s for s in critical_signals if s in text_lower)
    elif critical_count == 1:
        return "Urgency: 4 (HIGH) — critical signal detected"
    elif high_count >= 2:
        return "Urgency: 4 (HIGH) — multiple high-priority signals"
    elif high_count == 1:
        return "Urgency: 3 (MEDIUM) — some urgency indicated"
    elif low_count >= 1:
        return "Urgency: 1 (LOW) — low urgency signals"
    else:
        return "Urgency: 2 (LOW-MEDIUM) — no strong urgency signals"


# ---------------------------------------------------------------------------
# Tool 5 — Check Sentiment
# ---------------------------------------------------------------------------

def analyze_sentiment(text: str) -> str:
    """
    Analyze the emotional tone of a customer message.
    Returns sentiment (positive/neutral/negative/angry) and key signals.
    Use to calibrate response tone.
    """
    text_lower = text.lower()

    angry = ['unacceptable', 'ridiculous', 'terrible', 'worst', 'furious',
             'angry', 'disgusted', 'outraged', 'lawsuit', 'scam', 'fraud']
    negative = ['disappointed', 'frustrated', 'upset', 'unhappy', 'bad',
                'problem', 'issue', 'wrong', 'failed', 'broken']
    positive = ['great', 'excellent', 'love', 'amazing', 'perfect', 'thank',
                'appreciate', 'good', 'happy', 'satisfied']

    angry_count = sum(1 for s in angry if s in text_lower)
    neg_count = sum(1 for s in negative if s in text_lower)
    pos_count = sum(1 for s in positive if s in text_lower)

    if angry_count >= 1:
        signals = [s for s in angry if s in text_lower]
        return f"ANGRY — signals: {', '.join(signals)}. Use empathetic, apologetic tone. Escalate if unresolved."
    elif neg_count > pos_count:
        return "NEGATIVE — customer is frustrated. Use empathetic tone, acknowledge the issue first."
    elif pos_count > neg_count:
        return "POSITIVE — customer is satisfied or enthusiastic. Match their energy."
    else:
        return "NEUTRAL — standard professional tone appropriate."


# ---------------------------------------------------------------------------
# Exports
# ---------------------------------------------------------------------------

def web_tools() -> list:
    """Web search sends words from the customer's message to a search engine, so it is opt-in."""
    return [web_search] if get_settings().web_search_enabled else []


def make_search_kb(business_id: str):
    """
    Returns a search_kb tool with business_id baked in.
    LLM only needs to pass query — eliminates the 2-param confusion.
    """
    from langchain_core.tools import tool as _tool

    @_tool("search_kb")
    def search_kb_for_business(query: str) -> str:
        """Search the business knowledge base for relevant policies, FAQs, or product info.
        Use when you need to find information to answer the customer's question."""
        return search_kb(query, business_id)

    return search_kb_for_business
