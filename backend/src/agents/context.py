"""
Context Agent
RAG retrieval over the business FAISS knowledge base.
No LLM call — pure retrieval. Fast.
"""
from __future__ import annotations
import logging
import os
import time
from pathlib import Path

from src.agents.state import AgentState

logger = logging.getLogger(__name__)

# KB base path — one folder per business
KB_BASE = Path(os.getenv("KB_BASE_PATH", "/app/data/kb"))

# Lazy-loaded embedding model
_embedding_model = None


def _get_embedding_model():
    global _embedding_model
    if _embedding_model is None:
        from sentence_transformers import SentenceTransformer
        logger.info("[CONTEXT] Loading embedding model...")
        _embedding_model = SentenceTransformer("all-MiniLM-L6-v2")
        logger.info("[CONTEXT] Embedding model loaded")
    return _embedding_model


def _get_vectorstore(business_id: str):
    """Load FAISS vectorstore for a business. Returns None if no KB exists yet."""
    kb_path = KB_BASE / business_id
    if not kb_path.exists():
        logger.warning(f"[CONTEXT] No KB found for business {business_id}")
        return None

    try:
        from langchain_community.vectorstores import FAISS
        from langchain_community.embeddings import HuggingFaceEmbeddings

        embeddings = HuggingFaceEmbeddings(
            model_name="all-MiniLM-L6-v2",
            model_kwargs={"device": "cpu"},
        )
        vs = FAISS.load_local(
            str(kb_path),
            embeddings,
            allow_dangerous_deserialization=True,
        )
        return vs
    except Exception as e:
        logger.error(f"[CONTEXT] Failed to load KB for {business_id}: {e}")
        return None


def context_agent(state: AgentState) -> AgentState:
    t0 = time.time()
    logger.info(f"[CONTEXT] item_id={state['item_id']}")

    state["current_agent"] = "context"
    state["kb_passages"]   = []

    try:
        vs = _get_vectorstore(state["business_id"])

        if vs is None:
            logger.info("[CONTEXT] No KB available — skipping retrieval")
            return state

        # Build search query from original text (first 500 chars)
        query = state["original_text"][:500]

        # Add category hint if triage already ran
        if state.get("category") and state["category"] != "unknown":
            query = f"[{state['category']}] {query}"

        docs_and_scores = vs.similarity_search_with_score(query, k=5)

        passages = []
        for doc, score in docs_and_scores:
            # FAISS returns L2 distance — convert to similarity (lower = better)
            similarity = float(1.0 / (1.0 + score))
            passages.append({
                "text":       doc.page_content[:800],
                "score":      round(similarity, 3),
                "source":     doc.metadata.get("source", "unknown"),
                "source_type": doc.metadata.get("source_type", "upload"),
            })

        # Sort by score descending
        passages.sort(key=lambda x: x["score"], reverse=True)
        state["kb_passages"] = passages

        logger.info(
            f"[CONTEXT] found {len(passages)} passages, "
            f"top score={passages[0]['score']:.3f} "
            f"elapsed={time.time()-t0:.2f}s"
        )

    except Exception as e:
        logger.error(f"[CONTEXT] error: {e}")
        state["error"] = f"context: {e}"

    return state
