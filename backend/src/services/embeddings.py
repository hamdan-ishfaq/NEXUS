"""
all-MiniLM-L6-v2 on ONNX Runtime, CPU only.

The same weights and steps as the sentence-transformers pipeline that built the
existing indexes (newlines to spaces, 256 tokens, mean pooling, unit length), so
those indexes stay valid. scripts/check_embedding_parity.py measures the match.

The model files are read from EMBEDDING_MODEL_DIR (the Docker image has them).
Without it they are downloaded once into the Hugging Face cache.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

import numpy as np
from langchain_core.embeddings import Embeddings

MODEL_REPO = "sentence-transformers/all-MiniLM-L6-v2"
MODEL_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
MODEL_FILES = ("onnx/model.onnx", "tokenizer.json")
MAX_TOKENS = 256
BATCH = 4   # memory grows with the batch: about 40 MB at 4, 100 MB at 8


def _model_paths() -> list[str]:
    directory = os.getenv("EMBEDDING_MODEL_DIR")
    if directory:
        return [str(Path(directory) / name) for name in MODEL_FILES]
    from huggingface_hub import hf_hub_download

    return [hf_hub_download(MODEL_REPO, name, revision=MODEL_REVISION) for name in MODEL_FILES]


class MiniLMEmbeddings(Embeddings):
    def __init__(self):
        import onnxruntime
        from tokenizers import Tokenizer

        model, tokenizer = _model_paths()
        self.tokenizer = Tokenizer.from_file(tokenizer)
        self.tokenizer.enable_truncation(max_length=MAX_TOKENS)
        self.tokenizer.enable_padding()
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 1
        options.enable_cpu_mem_arena = False  # give memory back after each call
        options.add_session_config_entry("session.disable_prepacking", "1")  # 20 MB less
        self.session = onnxruntime.InferenceSession(
            model, options, providers=["CPUExecutionProvider"]
        )

    def _batch(self, texts: list[str]) -> np.ndarray:
        encoded = self.tokenizer.encode_batch([t.replace("\n", " ") for t in texts])
        ids = np.array([e.ids for e in encoded], dtype=np.int64)
        mask = np.array([e.attention_mask for e in encoded], dtype=np.int64)
        tokens = self.session.run(
            ["last_hidden_state"],
            {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)},
        )[0]
        weights = mask[:, :, None].astype(np.float32)
        pooled = (tokens * weights).sum(axis=1) / weights.sum(axis=1)
        return pooled / np.linalg.norm(pooled, axis=1, keepdims=True)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), BATCH):
            vectors.extend(self._batch(texts[start:start + BATCH]).tolist())
        return vectors

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


_model: MiniLMEmbeddings | None = None
_loading = threading.Lock()


def get_embeddings() -> Embeddings:
    """One model per process. Two threads asking at once must not load two."""
    global _model
    with _loading:
        if _model is None:
            _model = MiniLMEmbeddings()
        return _model
