"""Settings a hosted deployment depends on, and the one-process demo mode."""
import os
import subprocess
import sys
import time
from pathlib import Path

from src.config import async_database_url

BACKEND = Path(__file__).resolve().parents[1]


def test_a_hosted_database_address_works_for_asyncpg():
    neon = "postgresql://u:p%40ss@ep-x.aws.neon.tech/db?sslmode=require&channel_binding=require"
    assert async_database_url(neon) == (
        "postgresql+asyncpg://u:p%40ss@ep-x.aws.neon.tech/db?ssl=require"
    )
    local = "postgresql+asyncpg://nexus:pw@db:5432/nexus_db"
    assert async_database_url(local) == local


def test_migrations_accept_the_libpq_form(client):
    url = os.environ["DATABASE_URL"].replace("postgresql+asyncpg", "postgresql")
    url += ("&" if "?" in url else "?") + "sslmode=disable&channel_binding=disable"
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND,
                   env={**os.environ, "DATABASE_URL": url}, check=True)


def test_a_tls_redis_address_checks_the_certificate():
    code = ("import ssl; from src.jobs import app; "
            "assert app.conf.broker_use_ssl == {'ssl_cert_reqs': ssl.CERT_REQUIRED}")
    subprocess.run([sys.executable, "-c", code], cwd=BACKEND, check=True,
                   env={**os.environ, "REDIS_URL": "rediss://default:x@host.invalid:6379"})


def test_demo_mode_processes_and_resumes_without_a_worker(client, tenants, model, monkeypatch):
    import redis

    from src import inline, jobs
    from src.config import get_settings

    a, _ = tenants
    monkeypatch.setattr(get_settings(), "sweep_seconds", 1)
    connection = redis.Redis.from_url(get_settings().redis_url)
    connection.delete(jobs.alive_key())
    stop = inline.start()
    try:
        item = client.post("/api/items", headers=a.headers, json={
            "business_id": a.business_id, "original_text": "When does my order ship?",
        }).json()

        def status():
            return client.get(f"/api/items/{item['id']}", headers=a.headers).json()["status"]

        _until(lambda: status() == "pending_human")
        assert connection.exists(jobs.alive_key())  # what /health/ready reads
        assert client.patch(f"/api/items/{item['id']}", headers=a.headers,
                            json={"action": "approve"}).status_code == 200
        _until(lambda: _resume_done(item["id"]))
    finally:
        stop()


def test_retired_models_can_be_replaced_by_a_setting(monkeypatch):
    from src.agents.agent_base import get_groq_llm
    from src.config import get_settings

    monkeypatch.setenv("GROQ_API_KEY", "dummy-key")
    assert get_groq_llm().model_name == "openai/gpt-oss-120b"
    monkeypatch.setattr(get_settings(), "groq_model", "some/other-model")
    assert get_groq_llm().model_name == "some/other-model"


def _resume_done(item_id) -> bool:
    import uuid

    from src import syncdb
    from src.db import Item

    with syncdb.session() as session:
        return not session.get(Item, uuid.UUID(item_id)).resume_pending


def _until(probe, seconds=60):
    end = time.monotonic() + seconds
    while not probe():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.2)
