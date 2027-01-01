"""
KB Service v2 — Hybrid Indexing
Builds both FAISS (semantic) and BM25 (keyword) indexes simultaneously.
Context agent uses both for hybrid retrieval with Reciprocal Rank Fusion.

Layout under KB_BASE_PATH, per business:
  raw/<filename>      source documents, first line is the title
  faiss_index/        FAISS index (read by the context agent and search_kb tool)
  bm25_index.pkl      BM25 index (read by the context agent)

The raw files are the source of truth. Every change (add, replace, delete)
holds a per-business file lock, rebuilds the index from the raw files into a
staging area, and only then swaps it in. A failed build leaves the old index
in place and the raw files unchanged.

Chunking strategy:
- Recursive character splitting with overlap
- Metadata per chunk: source, page, chunk_index
"""
from __future__ import annotations
import fcntl
import logging
import os
import pickle
import shutil
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Iterator, List, Optional

logger = logging.getLogger(__name__)

KB_INDEX_FAILED = (
    "The document could not be added to the knowledge base, so nothing was saved. "
    "Try again, or contact support if it keeps failing."
)

KB_REMOVE_FAILED = "The document could not be removed from the knowledge base. Nothing was changed. Try again."

# Chunking config
CHUNK_SIZE    = 400   # characters per chunk
CHUNK_OVERLAP = 80    # overlap between chunks


def kb_base_path() -> Path:
    return Path(os.getenv("KB_BASE_PATH", "/app/data/kb"))


def _business_dir(business_id: str) -> Path:
    path = kb_base_path() / business_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def _raw_dir(business_id: str) -> Path:
    path = _business_dir(business_id) / "raw"
    path.mkdir(parents=True, exist_ok=True)
    return path


@contextmanager
def _business_lock(business_id: str) -> Iterator[None]:
    """Exclusive lock per business. flock also works between processes."""
    with open(_business_dir(business_id) / ".index.lock", "w") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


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


def document_title(business_id: str, filename: str) -> str:
    """The title a document was saved with, or its file name when there is no saved copy."""
    path = kb_base_path() / business_id / "raw" / filename
    try:
        with path.open(encoding="utf-8") as handle:
            return handle.readline().strip() or filename
    except OSError:
        return filename


def _read_raw_documents(business_id: str, skip: Optional[str] = None) -> List[Dict]:
    """Every saved document of the business as {title, content}, except `skip`."""
    docs = []
    for path in sorted(_raw_dir(business_id).glob("*.txt")):
        if path.name == skip:
            continue
        text = path.read_text(encoding="utf-8")
        if "\n\n" in text:
            title, content = text.split("\n\n", 1)
        else:
            title, content = path.stem, text
        docs.append({"title": title, "content": content})
    return docs


def _write_file_atomic(path: Path, text: str) -> None:
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as tmp:
        tmp.write(text)
    os.replace(tmp_name, path)


def _replace_dir(new_dir: Path, target: Path) -> None:
    """Put new_dir in place of target. The old directory is kept until the swap worked."""
    old_dir = None
    if target.exists():
        old_dir = target.with_name(f".{target.name}.old-{uuid.uuid4().hex}")
        os.replace(target, old_dir)
    try:
        os.replace(new_dir, target)
    except BaseException:
        if old_dir is not None:
            os.replace(old_dir, target)
        raise
    if old_dir is not None:
        shutil.rmtree(old_dir, ignore_errors=True)


def _write_index(business_id: str, docs: List[Dict]) -> None:
    """Build FAISS + BM25 from docs into a staging area, then swap both in.
    Raises if any step fails; the previous index is then still in place."""
    logger.info(f"[KB] Building hybrid index for business {business_id}")
    base = _business_dir(business_id)
    faiss_target = base / "faiss_index"
    bm25_target = base / "bm25_index.pkl"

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
        # Nothing left to search: remove the old index instead of keeping stale passages.
        logger.warning("[KB] No chunks to index")
        shutil.rmtree(faiss_target, ignore_errors=True)
        bm25_target.unlink(missing_ok=True)
        return

    staging = Path(tempfile.mkdtemp(prefix=".staging-", dir=base))
    try:
        _build_faiss(all_chunks, staging / "faiss_index")
        _build_bm25(all_chunks, staging / "bm25_index.pkl")
        _replace_dir(staging / "faiss_index", faiss_target)
        os.replace(staging / "bm25_index.pkl", bm25_target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    logger.info(f"[KB] Hybrid index complete for {business_id}: {len(all_chunks)} chunks")


def _build_faiss(all_chunks: List[Dict], index_dir: Path) -> None:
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


def _build_bm25(all_chunks: List[Dict], pickle_path: Path) -> None:
    from rank_bm25 import BM25Okapi

    tokenized_corpus = [c["text"].lower().split() for c in all_chunks]
    bm25_data = {"bm25": BM25Okapi(tokenized_corpus), "corpus": all_chunks}
    with open(pickle_path, "wb") as f:
        pickle.dump(bm25_data, f)
    logger.info(f"[KB] BM25 index built: {len(all_chunks)} documents")


def build_index(business_id: str) -> None:
    """Rebuild the business index from all of its saved documents."""
    with _business_lock(business_id):
        _write_index(business_id, _read_raw_documents(business_id))


def add_document(business_id: str, filename: str, title: str, content: str) -> None:
    """Save a document under `filename` and index it with the business's other documents.

    A document saved earlier under the same filename is replaced. Raises if
    indexing fails; then neither the file nor the index has changed.
    """
    with _business_lock(business_id):
        docs = _read_raw_documents(business_id, skip=filename)
        docs.append({"title": title, "content": content})
        _write_index(business_id, docs)
        _write_file_atomic(_raw_dir(business_id) / filename, f"{title}\n\n{content}")


def remove_document(business_id: str, filename: str) -> None:
    """Delete a saved document and rebuild the index without it. Raises if indexing fails."""
    with _business_lock(business_id):
        _write_index(business_id, _read_raw_documents(business_id, skip=filename))
        (_raw_dir(business_id) / filename).unlink(missing_ok=True)
