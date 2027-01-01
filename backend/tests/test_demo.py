"""The public demo: off by default, private per visitor, limited, and removed after a day."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update

from src import syncdb
from src.config import get_settings
from src.db import AgentTrace, Business, Item, User
from src.services.demo import delete_expired


@pytest.fixture
def demo(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "demo_mode", True)
    monkeypatch.setattr(settings, "demo_messages_total", 10**9)
    return settings


@pytest.fixture(autouse=True)
def _no_limit_left_over():
    import redis

    redis.Redis.from_url(get_settings().redis_url).delete("nexus:rl:register:testclient")


def _open(client):
    response = client.post("/auth/demo")
    assert response.status_code == 201, response.text
    body = response.json()
    return body, {"Authorization": f"Bearer {body['access_token']}"}


def _send(client, body, headers):
    return client.post("/api/items", headers=headers,
                       json={"business_id": body["business_id"], "original_text": "Where is my parcel?"})


def test_off_by_default(client):
    assert client.get("/auth/demo").json() == {"enabled": False}
    assert client.post("/auth/demo").status_code == 404


def test_each_visitor_gets_a_separate_workspace(client, demo):
    (a, a_headers), (b, b_headers) = _open(client), _open(client)
    assert a["business_id"] != b["business_id"]
    params = {"business_id": b["business_id"]}
    assert client.get("/api/items", headers=b_headers, params=params).status_code == 200
    assert client.get("/api/items", headers=a_headers, params=params).status_code in (403, 404)


def test_nobody_can_register_as_a_demo_account(client):
    response = client.post("/auth/register", json={
        "email": "me@Demo.invalid ", "password": "a-long-test-password",
        "business_name": "x", "business_slug": f"x-{uuid.uuid4().hex}"})
    assert response.status_code == 422


def test_limits_per_workspace_and_in_total(client, demo, monkeypatch):
    monkeypatch.setattr(demo, "demo_messages_per_workspace", 2)
    body, headers = _open(client)
    assert [_send(client, body, headers).status_code for _ in range(3)] == [201, 201, 429]
    monkeypatch.setattr(demo, "demo_messages_total", 1)
    other, other_headers = _open(client)
    refused = _send(client, other, other_headers)
    assert refused.status_code == 429 and "tomorrow" in refused.json()["detail"]


def test_only_expired_demo_workspaces_are_removed(client, demo, tenants):
    (old, old_headers), (fresh, _) = _open(client), _open(client)
    item_id = _send(client, old, old_headers).json()["id"]
    long_ago = datetime.now(timezone.utc) - timedelta(days=2)
    with syncdb.session() as session:
        session.add(AgentTrace(item_id=uuid.UUID(item_id), business_id=uuid.UUID(old["business_id"]),
                               agent_name="triage", status="done"))
        real = session.execute(select(User).where(User.email == tenants[0].email)).scalar_one()
        session.execute(update(User).where(User.id.in_([uuid.UUID(old["user_id"]), real.id]))
                        .values(created_at=long_ago))
        session.commit()
    while delete_expired():
        pass
    with syncdb.session() as session:
        assert session.get(Business, uuid.UUID(old["business_id"])) is None
        assert session.get(User, uuid.UUID(old["user_id"])) is None
        assert session.get(Item, uuid.UUID(item_id)) is None
        assert session.get(Business, uuid.UUID(fresh["business_id"])) is not None
        assert session.get(Business, uuid.UUID(tenants[0].business_id)) is not None
