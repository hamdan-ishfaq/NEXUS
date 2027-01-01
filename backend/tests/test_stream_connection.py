"""Watching a message must not hold a database transaction open (it once blocked the worker forever)."""
import pytest
from sqlalchemy import text

from src import syncdb
from src.routers import stream

IDLE = text("""
    SELECT count(*) FROM pg_stat_activity
    WHERE datname = current_database() AND state = 'idle in transaction'
      AND now() - state_change > interval '0.3 seconds'""")


@pytest.mark.parametrize("way_in", ["follow", "process"])
def test_no_transaction_stays_open_while_streaming(client, tenants, model, monkeypatch, queue, way_in):
    import asyncio

    async def watch(*_):
        await asyncio.sleep(0.5)
        with syncdb.session() as session:
            yield f"idle={session.execute(IDLE).scalar_one()}"

    monkeypatch.setattr(stream, "_follow", watch)
    owner = tenants[0]
    body = {"business_id": owner.business_id, "original_text": "Hello"}
    if way_in == "process":
        response = client.post("/api/stream/process", headers=owner.headers, json=body)
    else:
        item = client.post("/api/items", headers=owner.headers, json=body).json()["id"]
        response = client.get(f"/api/stream/{item}", headers=owner.headers)
    assert response.text == "idle=0"
