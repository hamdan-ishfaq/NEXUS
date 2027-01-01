"""
Context Agent v2 — Hybrid RAG
BM25 keyword search + FAISS semantic search → Cohere reranking.
No LLM call needed — pure retrieval. Fast.

Pipeline:
  1. BM25 search (keyword exact match) → top 20
  2. FAISS search (semantic similarity) → top 20  
  3. Reciprocal Rank Fusion → merge both ranked lists
  4. Cohere Rerank → top 5 final passages
  5. Store in state["kb_passages"] with page/source metadata
"""
from __future__ import annotations
import logging
import os
import time
from email.utils import parseaddr
from pathlib import Path

import psycopg2

from src.agents.errors import raise_if_temporary
from src.agents.state import AgentState

def sender_address(value: str) -> str:
    """The bare, lower-case address from a From header, or "" if there is none."""
    address = parseaddr(value or "")[1].strip().lower()
    return address if "@" in address else ""


def get_sender_history(sender_email: str, business_id: str, limit: int = 5,
                       exclude_item_id: str | None = None) -> str:
    """Fetch previous items from same sender for conversation memory."""
    address = sender_address(sender_email)
    if not address:
        return ""
    try:
        db_url = os.getenv("DATABASE_URL", "").replace("postgresql+asyncpg://", "postgresql://")
        conn = psycopg2.connect(db_url)
        cur = conn.cursor()
        cur.execute("""
            SELECT original_text,
                   CASE WHEN status::text IN ('APPROVED', 'AUTO_HANDLED')
                        THEN draft_response END,
                   category, quality_score, created_at
            FROM items
            WHERE business_id = %s AND lower(sender_email) = %s
              AND id::text <> %s
            ORDER BY created_at DESC
            LIMIT %s
        """, (business_id, address, str(exclude_item_id or ""), limit))
        rows = cur.fetchall()
        cur.close()
        conn.close()
        if not rows:
            return ""
        history = "=== CUSTOMER HISTORY (previous interactions) ===\n"
        for i, (orig, draft, cat, score, ts) in enumerate(rows, 1):
            history += f"[{i}] {str(ts)[:10]} | {cat} | quality={score or 0:.0%}\n"
            history += f"  Customer: {str(orig)[:150]}...\n"
            if draft:
                history += f"  Our approved reply: {str(draft)[:200]}...\n\n"
            else:
                history += "  (no reply was approved)\n\n"
        history += "=== END CUSTOMER HISTORY ===\n"
        return history
    except Exception:
        logger.warning("[CONTEXT] Could not load the sender history", exc_info=True)
        return ""


logger = logging.getLogger(__name__)


def _hybrid_search(query: str, business_id: str, k: int = 5) -> list[dict]:
    """
    Hybrid BM25 + FAISS with Reciprocal Rank Fusion and optional Cohere reranking.
    Returns list of {text, score, source, page} dicts.
    """
    kb_base = os.getenv("KB_BASE_PATH", "/app/data/kb")
    index_path = Path(kb_base) / business_id / "faiss_index"
    bm25_path  = Path(kb_base) / business_id / "bm25_index.pkl"

    if not index_path.exists():
        return []

    # --- FAISS semantic search ---
    try:
        from langchain_community.vectorstores import FAISS
        from langchain_community.embeddings import HuggingFaceEmbeddings

        embeddings = HuggingFaceEmbeddings(
            model_name="all-MiniLM-L6-v2",
            model_kwargs={"device": "cpu"},
        )
        vs = FAISS.load_local(
            str(index_path), embeddings, allow_dangerous_deserialization=True
        )
        semantic_docs = vs.similarity_search_with_score(query, k=20)
        semantic_results = [
            {
                "text":   doc.page_content,
                "score":  1 / (1 + score),  # L2 → similarity
                "source": doc.metadata.get("source", "KB"),
                "page":   doc.metadata.get("page", None),
                "rank":   i,
            }
            for i, (doc, score) in enumerate(semantic_docs)
        ]
    except Exception as e:
        logger.warning(f"[CONTEXT] FAISS search failed: {e}")
        semantic_results = []

    # --- BM25 keyword search ---
    bm25_results = []
    if bm25_path.exists():
        try:
            import pickle
            from rank_bm25 import BM25Okapi  # noqa: F401  # fails fast when rank_bm25 is missing

            with open(bm25_path, "rb") as f:
                bm25_data = pickle.load(f)

            bm25 = bm25_data["bm25"]
            corpus = bm25_data["corpus"]  # list of {text, source, page}

            tokenized_query = query.lower().split()
            scores = bm25.get_scores(tokenized_query)

            # Get top 20 by BM25 score
            top_indices = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:20]
            bm25_results = [
                {
                    "text":   corpus[i]["text"],
                    "score":  float(scores[i]),
                    "source": corpus[i].get("source", "KB"),
                    "page":   corpus[i].get("page", None),
                    "rank":   rank,
                }
                for rank, i in enumerate(top_indices)
                if scores[i] > 0
            ]
        except Exception as e:
            logger.warning(f"[CONTEXT] BM25 search failed: {e}")

    # --- Reciprocal Rank Fusion ---
    # Merge semantic and BM25 results, deduplicate by text snippet
    rrf_scores: dict[str, dict] = {}

    for result in semantic_results:
        key = result["text"][:100]  # dedupe key
        rrf_scores[key] = result.copy()
        rrf_scores[key]["rrf"] = 1 / (60 + result["rank"])

    for result in bm25_results:
        key = result["text"][:100]
        if key in rrf_scores:
            rrf_scores[key]["rrf"] += 1 / (60 + result["rank"])
        else:
            rrf_scores[key] = result.copy()
            rrf_scores[key]["rrf"] = 1 / (60 + result["rank"])

    merged = sorted(rrf_scores.values(), key=lambda x: x["rrf"], reverse=True)[:20]

    if not merged:
        return []

    # --- Cohere Reranking (free tier: 1000 calls/month) ---
    cohere_key = os.getenv("COHERE_API_KEY")
    if cohere_key and len(merged) > 3:
        try:
            import cohere
            co = cohere.Client(cohere_key)
            docs = [m["text"][:512] for m in merged]
            rerank_response = co.rerank(
                model="rerank-english-v3.0",
                query=query,
                documents=docs,
                top_n=min(k, len(docs)),
            )
            reranked = []
            for hit in rerank_response.results:
                doc = merged[hit.index].copy()
                doc["score"]    = float(hit.relevance_score)
                doc["reranked"] = True
                reranked.append(doc)
            logger.info(f"[CONTEXT] Cohere reranking applied, top score: {reranked[0]['score']:.3f}")
            return reranked[:k]
        except Exception as e:
            logger.warning(f"[CONTEXT] Cohere reranking failed (using RRF): {e}")

    # Return top k from RRF without reranking
    return [
        {
            "text":   m["text"],
            "score":  m.get("rrf", m["score"]),
            "source": m["source"],
            "page":   m.get("page"),
        }
        for m in merged[:k]
    ]


def context_agent(state: AgentState) -> AgentState:
    t0 = time.time()
    logger.info(f"[CONTEXT] item_id={state['item_id']} business={state['business_id']}")
    state["current_agent"] = "context"

    # Earlier messages from the same address, within this business only.
    state["sender_history"] = get_sender_history(
        state.get("sender_email") or "", state["business_id"], exclude_item_id=state["item_id"]
    )

    try:
        # Build search query from original text + triage category
        query_parts = [state["original_text"][:500]]
        if state.get("category"):
            query_parts.append(state["category"])
        query = " ".join(query_parts)

        passages = _hybrid_search(query, state["business_id"], k=5)

        if passages:
            # plain floats: the search returns NumPy numbers, which cannot be checkpointed
            state["kb_passages"] = [{**p, "score": float(p["score"])} for p in passages]
            logger.info(
                f"[CONTEXT] Found {len(passages)} passages, "
                f"top score={passages[0]['score']:.3f} "
                f"elapsed={time.time()-t0:.2f}s"
            )
        else:
            state["kb_passages"] = []
            logger.info(f"[CONTEXT] No KB found for business {state['business_id']}")

    except Exception as e:
        raise_if_temporary(e)
        logger.error(f"[CONTEXT] error: {e}")
        state["kb_passages"] = []
        state["error"] = f"context: {e}"

    return state
