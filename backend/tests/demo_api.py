"""The real API with stub embeddings: uvicorn demo_api:app (see demo_stub.py)."""
import demo_stub

demo_stub.install()

from src.main import app  # noqa: E402,F401  (after the stubs are in place)
