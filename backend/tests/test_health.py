"""Liveness and readiness tell the truth, and say no more than that to strangers."""
import pytest

from src.config import get_settings
from src.routers import health
from src.worker import sweep_task

TOKEN = "test-health-token-0123456789"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(health, "CACHE_SECONDS", 0)
    monkeypatch.setattr(get_settings(), "health_token", TOKEN)


def _ready(client, token=None):
    return client.get("/health/ready", headers={"X-Health-Token": token} if token else {})


def test_live_needs_nothing(client):
    assert client.get("/health/live").json() == {"status": "ok"}


def test_ready_after_a_completed_sweep_and_not_without_one(client):
    import redis

    from src import jobs

    redis.Redis.from_url(get_settings().redis_url).delete(jobs.alive_key())
    down = _ready(client)
    assert down.status_code == 503
    assert down.json() == {"status": "not ready"}

    sweep_task()

    up = _ready(client)
    assert up.status_code == 200
    assert up.json() == {"status": "ready"}


@pytest.mark.parametrize("part", ["_database", "_redis_up", "_worker"])
def test_a_failing_part_is_named_only_to_the_token_holder(client, monkeypatch, part):
    async def broken():
        raise RuntimeError("postgresql://user:secret@host is unreachable")

    sweep_task()
    monkeypatch.setattr(health, part, broken)

    public = _ready(client)
    wrong = _ready(client, "not-the-token")
    own = _ready(client, TOKEN)

    assert public.status_code == wrong.status_code == own.status_code == 503
    assert public.json() == wrong.json() == {"status": "not ready"}
    assert sorted(own.json()["checks"].values()) == [False, True, True]
    assert "secret" not in own.text
