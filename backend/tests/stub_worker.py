"""A real Celery worker with only the model stubbed: celery -A stub_worker worker."""
import stub_model

stub_model.install()

from src.worker import app  # noqa: E402,F401  (after the model is stubbed)
