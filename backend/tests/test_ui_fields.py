"""The read-only fields the review screen shows: sources, reviewer, first draft, document titles."""
from test_durable import get, review, waiting_item


def test_review_screen_gets_sources_reviewer_and_first_draft(client, tenants, queue, model):
    mine, _ = tenants
    added = client.post(
        f"/api/businesses/{mine.business_id}/kb", headers=mine.headers,
        json={"title": "Delivery times", "content": "Orders ship on Monday and arrive within five days."},
    )
    assert added.status_code == 201, added.text

    listed = client.get(f"/api/businesses/{mine.business_id}/kb", headers=mine.headers).json()
    assert [doc["title"] for doc in listed] == ["Delivery times"]

    item_id = waiting_item(client, mine, queue)
    waiting = get(client, mine, item_id)
    assert waiting["passages"][0]["source"] == "Delivery times"
    assert "Monday" in waiting["passages"][0]["text"]
    assert waiting["source"] == "api"
    assert waiting["reviewed_by"] is None and waiting["original_draft"] is None

    review(client, mine, item_id, action="edit", edited_response="It left today.")
    done = get(client, mine, item_id)
    assert done["reviewed_by"] == client.get("/auth/me", headers=mine.headers).json()["email"]
    assert done["original_draft"] == "Your order ships on Monday."
    assert done["resolved_at"]


def test_only_the_linked_business_is_told_it_has_the_mailbox(client, tenants, monkeypatch):
    mine, theirs = tenants
    monkeypatch.setenv("WEBHOOK_DEFAULT_BUSINESS_ID", mine.business_id)
    url = "/api/gmail/linked/"
    assert client.get(url + mine.business_id, headers=mine.headers).json() == {"linked": True}
    assert client.get(url + theirs.business_id, headers=theirs.headers).json() == {"linked": False}
    assert client.get(url + mine.business_id, headers=theirs.headers).status_code == 404
    assert client.get(url + mine.business_id).status_code == 401
