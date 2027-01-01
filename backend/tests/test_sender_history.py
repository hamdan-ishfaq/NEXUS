"""Gmail items keep the sender, and one customer's history never reaches another."""
import os
import uuid

import psycopg2
import pytest

from src.agents.context import get_sender_history, sender_address
from src.services import gmail_service


def test_sender_address_is_the_real_address_in_lower_case():
    assert sender_address("Ann Lee <Ann.Lee@Example.Test>") == "ann.lee@example.test"
    assert sender_address('"boss@example.test" <eve@evil.test>') == "eve@evil.test"
    assert sender_address("not an address") == ""


@pytest.fixture
def poll(monkeypatch):
    """Run the real Gmail poll and save, with the mailbox and the pipeline stubbed."""
    marked = []

    def run(business_id, sender, body):
        monkeypatch.setattr(gmail_service, "ALLOWED_SENDERS", ["example.test"])
        monkeypatch.setattr(gmail_service, "fetch_unread_emails", lambda max_count=5: [{
            "from": sender, "subject": "Order", "body": body,
            "imap_id": "1", "message_id": "<1@example.test>", "to": "", "date": "",
        }])
        monkeypatch.setattr(gmail_service, "mark_as_processed", marked.append)
        monkeypatch.setattr(gmail_service, "send_reply", lambda **_: False)
        monkeypatch.setattr("src.agents.graph.run_pipeline", lambda **_: {
            "route": "human", "category": "support", "draft_response": f"Re: {body}",
            "quality_score": 0.5,
        })
        result = gmail_service.poll_and_process(business_id)
        assert result["processed"] == 1
        return result["results"][0]["item_id"]

    return run


def _query(sql, *args):
    connection = psycopg2.connect(os.environ["DATABASE_URL"].replace("+asyncpg", ""))
    try:
        with connection, connection.cursor() as cursor:
            cursor.execute(sql, args)
            return cursor.fetchall()
    finally:
        connection.close()


def test_gmail_save_stores_the_bare_address(client, tenants, poll):
    a, _ = tenants
    item_id = poll(a.business_id, "Ann <ANN@Example.Test>", "where is it")

    assert _query("SELECT sender_email, status::text FROM items WHERE id = %s", item_id) \
        == [("ann@example.test", "PENDING_HUMAN")]
    listed = client.get("/api/items", headers=a.headers,
                        params={"business_id": a.business_id}).json()
    assert [i["id"] for i in listed] == [item_id]


def test_history_is_exact_and_stays_inside_the_business(tenants, poll):
    a, b = tenants
    user = f"ann_{uuid.uuid4().hex[:8]}"
    poll(a.business_id, f"{user}@example.test", "mine")
    poll(a.business_id, f"jo{user}@example.test", "longer address")
    poll(a.business_id, f"{user.replace('_', 'x')}@example.test", "underscore look-alike")
    poll(b.business_id, f"{user}@example.test", "other business")

    history = get_sender_history(f"Ann <{user.upper()}@EXAMPLE.TEST>", a.business_id)

    assert "Customer: Subject: Order" in history and "mine" in history
    for other in ("longer address", "look-alike", "other business"):
        assert other not in history
    for pattern in ("%@example.test", "%", f"{user}@example.tes", "@example.test", ""):
        assert get_sender_history(pattern, a.business_id) == "", pattern


def test_there_is_an_index_for_the_lookup(client):
    rows = _query("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_items_business_sender'")
    assert "lower((sender_email)::text)" in rows[0][0]
