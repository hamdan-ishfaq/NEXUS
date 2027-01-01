"""
Compare the ONNX embeddings with the sentence-transformers (torch) model that
built the existing knowledge base indexes. Needs both installed:

  pip install -e . sentence-transformers==2.7.0 transformers==4.40.0 torch==2.1.2
  python scripts/check_embedding_parity.py
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402
from langchain_community.embeddings import HuggingFaceEmbeddings  # noqa: E402
from langchain_community.vectorstores import FAISS  # noqa: E402

from src.services.embeddings import MiniLMEmbeddings  # noqa: E402

WORDS = ("refund order invoice parcel Tuesday password cancel subscription pricing "
         "error 500 API seats warranty Ünïcode straße 退款 :) $49.99 e-mail\n\t").split(" ")


def texts() -> list[str]:
    rng = random.Random(7)
    fixed = ["", "a", "Refunds are paid back within thirty days.",
             "Line one\nline two\n\nline three", "word " * 1000]
    return fixed + [" ".join(rng.choice(WORDS) for _ in range(rng.randint(1, 400)))
                    for _ in range(300)]


def main() -> None:
    torch_model = HuggingFaceEmbeddings(model_name="all-MiniLM-L6-v2",
                                        model_kwargs={"device": "cpu"})
    onnx_model = MiniLMEmbeddings()
    samples = texts()
    a = np.array(torch_model.embed_documents(samples))
    b = np.array(onnx_model.embed_documents(samples))
    cosine = (a * b).sum(1) / (np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1))
    largest = np.abs(a - b).max()
    print(f"{len(samples)} texts: min cosine {cosine.min():.8f}, "
          f"largest difference in one number {largest:.2e}")

    # An index built by the old model, searched with the new one.
    index = FAISS.from_texts(samples[2:], torch_model)
    queries = samples[5:105]
    same = 0
    for query in queries:
        old = [d.page_content for d in index.similarity_search_by_vector(
            torch_model.embed_query(query), k=5)]
        new = [d.page_content for d in index.similarity_search_by_vector(
            onnx_model.embed_query(query), k=5)]
        same += old == new
    print(f"old index: same top 5 for {same}/{len(queries)} queries")
    assert cosine.min() > 0.99999 and largest < 1e-5 and same == len(queries)


if __name__ == "__main__":
    main()
