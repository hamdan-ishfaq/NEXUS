"""
KB Service v2 — Hybrid Indexing
Builds both FAISS (semantic) and BM25 (keyword) indexes simultaneously.
Context agent uses both for hybrid retrieval with Reciprocal Rank Fusion.

Chunking strategy:
- Recursive character splitting with overlap
- Metadata per chunk: source, page, chunk_index
"""
from __future__ import annotations
import logging
import os
import pickle
import re
from pathlib import Path
from typing import List, Dict

logger = logging.getLogger(__name__)

KB_BASE_PATH = os.getenv("KB_BASE_PATH", "/app/data/kb")

# Chunking config
CHUNK_SIZE    = 400   # characters per chunk
CHUNK_OVERLAP = 80    # overlap between chunks


def _chunk_text(text: str, source: str, chunk_size: int = CHUNK_SIZE,
                overlap: int = CHUNK_OVERLAP) -> List[Dict]:
    """
    Recursive character splitting with overlap.
    Returns list of {text, source, chunk_index, page} dicts.
    """
    # Split on paragraph boundaries first, then sentences, then words
    separators = ["\n\n", "\n", ". ", " ", ""]
    chunks = []

    def split_recursive(text: str, separators: list) -> list:
        if not separators:
            return [text[i:i+chunk_size] for i in range(0, len(text), chunk_size - overlap)]

        sep = separators[0]
        parts = text.split(sep) if sep else list(text)

        current_chunk = ""
        result = []

        for part in parts:
            test = current_chunk + (sep if current_chunk else "") + part
            if len(test) <= chunk_size:
                current_chunk = test
            else:
                if current_chunk:
                    result.append(current_chunk.strip())
                if len(part) > chunk_size:
                    result.extend(split_recursive(part, separators[1:]))
                    current_chunk = ""
                else:
                    current_chunk = part

        if current_chunk:
            result.append(current_chunk.strip())

        return result

    raw_chunks = split_recursive(text, separators)

    for i, chunk_text in enumerate(raw_chunks):
        if len(chunk_text.strip()) < 30:  # skip tiny chunks
            continue
        chunks.append({
            "text":        chunk_text.strip(),
            "source":      source,
            "chunk_index": i,
            "page":        None,  # would be set for PDFs
        })

    return chunks


def build_index(business_id: str, docs: List[Dict]) -> None:
    """
    Build FAISS + BM25 indexes for a business.
    docs: list of {title, content, doc_type}
    """
    logger.info(f"[KB] Building hybrid index for business {business_id}")

    kb_base = Path(KB_BASE_PATH)
    index_dir = kb_base / business_id / "faiss_index"
    index_dir.mkdir(parents=True, exist_ok=True)

    # --- Chunk all documents ---
    all_chunks = []
    for doc in docs:
        source = doc.get("title", "KB Doc")
        content = doc.get("content", "")
        if not content.strip():
            continue
        chunks = _chunk_text(content, source)
        all_chunks.extend(chunks)
        logger.info(f"[KB] Chunked '{source}' → {len(chunks)} chunks")

    if not all_chunks:
        logger.warning("[KB] No chunks to index")
        return

    texts = [c["text"] for c in all_chunks]

    # --- Build FAISS semantic index ---
    try:
        from langchain_community.vectorstores import FAISS
        from langchain_community.embeddings import HuggingFaceEmbeddings
        from langchain_core.documents import Document

        embeddings = HuggingFaceEmbeddings(
            model_name="all-MiniLM-L6-v2",
            model_kwargs={"device": "cpu"},
        )

        lc_docs = [
            Document(
                page_content=c["text"],
                metadata={"source": c["source"], "page": c["page"],
                          "chunk_index": c["chunk_index"]},
            )
            for c in all_chunks
        ]

        vs = FAISS.from_documents(lc_docs, embeddings)
        vs.save_local(str(index_dir))
        logger.info(f"[KB] FAISS index built: {len(all_chunks)} chunks")

    except Exception as e:
        logger.error(f"[KB] FAISS indexing failed: {e}")
        raise

    # --- Build BM25 keyword index ---
    try:
        from rank_bm25 import BM25Okapi

        tokenized_corpus = [text.lower().split() for text in texts]
        bm25 = BM25Okapi(tokenized_corpus)

        bm25_data = {
            "bm25":   bm25,
            "corpus": all_chunks,
        }

        bm25_path = kb_base / business_id / "bm25_index.pkl"
        with open(bm25_path, "wb") as f:
            pickle.dump(bm25_data, f)

        logger.info(f"[KB] BM25 index built: {len(texts)} documents")

    except Exception as e:
        logger.error(f"[KB] BM25 indexing failed (will use FAISS only): {e}")
        # Non-fatal — FAISS still works alone

    logger.info(f"[KB] Hybrid index complete for {business_id}")
