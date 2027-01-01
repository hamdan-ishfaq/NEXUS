"""
The installed ONNX model must give the vectors that sentence-transformers gave
when embedding_reference.json was made, or existing indexes would need a rebuild.

Run by test_embeddings.py, and in CI inside the built image.
"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.services.embeddings import MiniLMEmbeddings  # noqa: E402


def check() -> float:
    reference = json.loads((Path(__file__).parent / "embedding_reference.json").read_text())
    vectors = np.array(MiniLMEmbeddings().embed_documents(reference["texts"]))
    largest = float(np.abs(vectors - np.array(reference["vectors"])).max())
    assert largest < 1e-5, f"embeddings differ from the reference by {largest}"
    return largest


if __name__ == "__main__":
    print(f"embeddings match the reference, largest difference {check():.1e}")
