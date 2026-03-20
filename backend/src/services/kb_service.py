"""
KB Service — embed documents and build/update the FAISS index for a business.
Called after every KB doc upload.
"""
from __future__ import annotations
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

KB_BASE = Path(os.getenv("KB_BASE_PATH", "/app/data/kb"))


def build_index(business_id: str, docs: list[dict]) -> bool:
    """
    Build (or rebuild) the FAISS index for a business from a list of docs.
    Each doc: {"title": str, "content": str, "doc_type": str}
    Returns True on success.
    """
    try:
        from langchain_community.vectorstores import FAISS
        from langchain_community.embeddings import HuggingFaceEmbeddings
        from langchain.schema import Document

        embeddings = HuggingFaceEmbeddings(
            model_name="all-MiniLM-L6-v2",
            model_kwargs={"device": "cpu"},
        )

        # Split long docs into chunks
        langchain_docs = []
        for doc in docs:
            content = doc["content"]
            # Simple chunking — 800 char chunks with 100 char overlap
            chunk_size = 800
            overlap = 100
            chunks = []
            start = 0
            while start < len(content):
                end = start + chunk_size
                chunks.append(content[start:end])
                start = end - overlap

            for i, chunk in enumerate(chunks):
                langchain_docs.append(Document(
                    page_content=chunk,
                    metadata={
                        "source":      doc["title"],
                        "source_type": doc.get("doc_type", "upload"),
                        "chunk":       i,
                    }
                ))

        if not langchain_docs:
            logger.warning(f"[KB] No documents to index for {business_id}")
            return False

        # Build FAISS index
        vs = FAISS.from_documents(langchain_docs, embeddings)

        # Save to disk
        kb_path = KB_BASE / business_id
        kb_path.mkdir(parents=True, exist_ok=True)
        vs.save_local(str(kb_path))

        logger.info(f"[KB] Indexed {len(langchain_docs)} chunks for business {business_id} → {kb_path}")
        return True

    except Exception as e:
        logger.error(f"[KB] Indexing failed for {business_id}: {e}")
        return False
