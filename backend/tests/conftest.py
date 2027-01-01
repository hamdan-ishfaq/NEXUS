"""
API tests run against a real PostgreSQL and Redis (DATABASE_URL, REDIS_URL).
They only add rows with random names; they never drop or truncate anything.
"""
import os
import re
import subprocess
import sys
import tempfile
import uuid
import zlib
from pathlib import Path

os.environ.setdefault(
    "DATABASE_URL", "postgresql+asyncpg://nexus:nexus_password@localhost:5433/nexus_db"
)
os.environ.setdefault("REDIS_URL", "redis://localhost:6380/0")
os.environ["ENVIRONMENT"] = "test"
os.environ["SECRET_KEY"] = "test-only-secret-key-0123456789abcdef"
os.environ["WEBHOOK_SECRET"] = "test-only-webhook-secret-0123456789abcdef"
os.environ["ALLOWED_ORIGINS"] = "http://localhost:5173"
os.environ["GMAIL_USER"] = ""
os.environ["GMAIL_APP_PASSWORD"] = ""
os.environ["SLACK_WEBHOOK_URL"] = ""
os.environ["KB_BASE_PATH"] = tempfile.mkdtemp(prefix="nexus-kb-")
os.environ["GROQ_API_KEY"] = ""  # tests never reach a real model
os.environ["AUTO_SEND_ENABLED"] = "false"
os.environ["OUTBOUND_SENDING_ENABLED"] = "false"

import pytest  # noqa: E402
from langchain_core.embeddings import Embeddings  # noqa: E402
import redis  # noqa: E402
import stub_model  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from src import jobs  # noqa: E402

BACKEND = Path(__file__).resolve().parents[1]


# Module scope: test_item_review.py rebuilds the schema and re-initialises the engine.
@pytest.fixture(scope="module")
def client():
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True
    )
    from src.main import app

    with TestClient(app) as test_client:
        yield test_client


class FakeEmbeddings(Embeddings):
    """Stands in for the embedding model: hashed word counts, no model download."""

    DIM = 64

    def __init__(self, *args, **kwargs):
        pass

    def _vector(self, text):
        vector = [0.0] * self.DIM
        for word in re.findall(r"\w+", text.lower()):
            vector[zlib.crc32(word.encode()) % self.DIM] += 1.0
        return vector

    def embed_documents(self, texts):
        return [self._vector(text) for text in texts]

    def embed_query(self, text):
        return self._vector(text)


@pytest.fixture(autouse=True)
def _stub_embeddings(monkeypatch):
    """Tests never load the embedding model, and never call Cohere."""
    from src.services import embeddings

    monkeypatch.setattr(embeddings, "get_embeddings", FakeEmbeddings)
    monkeypatch.delenv("COHERE_API_KEY", raising=False)


@pytest.fixture(autouse=True)
def _clear_rate_limits():
    connection = redis.Redis.from_url(os.environ["REDIS_URL"])
    try:
        for key in connection.scan_iter("nexus:rl:*"):
            connection.delete(key)
    except redis.ConnectionError:
        pass  # pure unit tests run without Redis
    finally:
        connection.close()


class Queue:
    """Collects the jobs instead of sending them to Redis; run() plays the worker."""

    def __init__(self):
        self.jobs: list[tuple[str, str]] = []
        self.publish_to_redis = jobs.publish

    def publish(self, task, object_id, countdown=0):
        self.jobs.append((task, str(object_id)))
        return True

    def run(self):
        from src.services import actions, outbox, processing

        handlers = {jobs.PROCESS: processing.process_item,
                    jobs.RESUME: processing.resume_review, jobs.DELIVER: outbox.deliver,
                    jobs.ACT: actions.run_action}
        results = []
        while self.jobs:
            task, object_id = self.jobs.pop(0)
            results.append(handlers[task](object_id))
        return results


@pytest.fixture(autouse=True)
def queue(monkeypatch):
    fake = Queue()
    monkeypatch.setattr(jobs, "publish", fake.publish)
    return fake


@pytest.fixture
def model(monkeypatch):
    stub_model.reset()
    stub_model.install(monkeypatch.setattr)
    return stub_model


class Tenant:
    def __init__(self, client):
        unique = uuid.uuid4().hex[:12]
        self.email = f"owner-{unique}@example.test"
        self.password = "a-long-test-password"
        response = client.post("/auth/register", json={
            "email": self.email,
            "password": self.password,
            "business_name": f"Business {unique}",
            "business_slug": f"biz-{unique}",
        })
        assert response.status_code == 201, response.text
        self.business_id = response.json()["business_id"]
        self.headers = {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def tenants(client):
    return Tenant(client), Tenant(client)
