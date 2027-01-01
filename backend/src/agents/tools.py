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
# Tool 3 — Order lookup. No shop system is connected: these are invented orders, offered
# only in demo mode (see order_tools), so a real customer is never told about them.
# ---------------------------------------------------------------------------

_SAMPLE_ORDERS = {
    "4521": {"order_id": "4521", "status": "delivered", "date": "2026-03-10",
             "amount": 49.99, "product": "Pro Subscription", "charges": 2,
             "note": "Duplicate charge detected on 2026-03-10 and 2026-03-11"},
    "7823": {"order_id": "7823", "status": "refund_pending", "date": "2026-03-01",
             "amount": 99.00, "product": "Enterprise Plan",
             "note": "Refund initiated 2026-03-05, processing delayed"},
    "1234": {"order_id": "1234", "status": "active", "date": "2026-02-15",
             "amount": 19.99, "product": "Basic Subscription", "note": ""},
}

@tool
def lookup_order(order_id: str) -> str:
    """
    Look up order details by order ID.
    Use when the customer references a specific order number.
    Returns order status, date, amount, and any relevant notes.
    """
    # Strip common prefixes like #4521 → 4521
    clean_id = re.sub(r'[^0-9a-zA-Z]', '', order_id)

    order = _SAMPLE_ORDERS.get(clean_id)
    if not order:
        return f"Order #{clean_id} not found in system. Customer may need to verify the order number."

    return (
        f"Order #{order['order_id']}\n"
        f"Product: {order['product']}\n"
        f"Status: {order['status']}\n"
        f"Date: {order['date']}\n"
        f"Amount: ${order['amount']}\n"
        f"Notes: {order['note'] or 'None'}"
    )


# ---------------------------------------------------------------------------
# Tool 4 — Entity Extraction (spaCy NER)
# ---------------------------------------------------------------------------

_nlp = None

def _get_nlp():
    global _nlp
    if _nlp is None:
        try:
            import spacy
            _nlp = spacy.load("en_core_web_sm")
        except Exception as e:
            logger.warning(f"[TOOL:extract_entities] spaCy load failed: {e}")
            _nlp = False
    return _nlp


@tool
def extract_entities(text: str) -> str:
    """
    Extract named entities from text: people, organizations, dates,
    money amounts, order numbers, and other key information.
    Use to identify what the customer is specifically referencing.
    """
    try:
        nlp = _get_nlp()
        if not nlp:
            # Fallback: regex extraction
            entities = {}
            orders = re.findall(r'(?:order|#)\s*#?(\d{3,})', text, re.IGNORECASE)
            emails = re.findall(r'\b[\w.+-]+@[\w-]+\.\w+\b', text)
            amounts = re.findall(r'\$[\d,]+(?:\.\d{2})?', text)
            dates = re.findall(r'\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b', text)
            if orders:
                entities['order_numbers'] = orders
            if emails:
                entities['emails'] = emails
            if amounts:
                entities['amounts'] = amounts
            if dates:
                entities['dates'] = dates
            return str(entities) if entities else "No specific entities detected."

        doc = nlp(text[:1000])
        entities = {}
        for ent in doc.ents:
            label = ent.label_
            if label not in entities:
                entities[label] = []
            if ent.text not in entities[label]:
                entities[label].append(ent.text)

        # Also extract order numbers via regex
        orders = re.findall(r'(?:order|#)\s*#?(\d{3,})', text, re.IGNORECASE)
        if orders:
            entities['ORDER_NUMBERS'] = orders

        if not entities:
            return "No named entities found."

        lines = []
        for label, values in entities.items():
            lines.append(f"{label}: {', '.join(str(v) for v in values)}")
        return "\n".join(lines)

    except Exception as e:
        logger.error(f"[TOOL:extract_entities] {e}")
        return f"Entity extraction failed: {e}"


# ---------------------------------------------------------------------------
# Tool 5 — Classify Urgency (structured, deterministic)
# ---------------------------------------------------------------------------

@tool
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
# Tool 6 — Check Sentiment
# ---------------------------------------------------------------------------

@tool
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

def order_tools() -> list:
    """The order lookup, only where its invented orders cannot mislead anyone."""
    return [lookup_order] if get_settings().demo_mode else []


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
