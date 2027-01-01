"""A real Celery worker with stub models: celery -A demo_worker worker (see demo_stub.py)."""
import demo_stub

demo_stub.install()

from src.worker import app  # noqa: E402,F401  (after the stubs are in place)
