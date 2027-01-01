"""Needs the model files: set EMBEDDING_MODEL_DIR. CI also runs this check in the image."""
import os

import pytest
from check_reference_vectors import check


@pytest.mark.skipif(not os.getenv("EMBEDDING_MODEL_DIR"), reason="EMBEDDING_MODEL_DIR not set")
def test_onnx_vectors_match_the_model_that_built_existing_indexes():
    check()
