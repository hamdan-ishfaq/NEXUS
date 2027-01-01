"""The signed status route: what an automation (integrations/n8n) waits on."""
import json
import time
import uuid

from src.webhook_auth import business_webhook_key, sign_generic


def _post(client, business_id, path, payload, signed_for=None, timestamp=None):
    body = json.dumps(payload).encode()
    timestamp = timestamp or str(int(time.time()))
    signed_for = signed_for or business_id
    signature = sign_generic(business_webhook_key(signed_for), timestamp, signed_for, body)
    return client.post(path, content=body, headers={
        "Content-Type": "application/json",
        "X-Webhook-Timestamp": timestamp, "X-Webhook-Signature": signature,
    })


def _send(client, tenant, message_id, timestamp=None):
    return _post(client, tenant.business_id, f"/webhook/generic/{tenant.business_id}",
                 {"text": "private message text", "sender": "c@example.test",
                  "message_id": message_id}, timestamp=timestamp)


def _status(client, tenant, item_id, **kwargs):
    return _post(client, tenant.business_id, f"/webhook/generic/{tenant.business_id}/status",
                 {"item_id": item_id}, **kwargs)


def test_status_follows_an_item_and_returns_no_customer_text(client, tenants, queue, model):
    a, _ = tenants
    item_id = _send(client, a, uuid.uuid4().hex).json()["item_id"]
    assert _status(client, a, item_id).json()["status"] == "pending"

    queue.run()
    response = _status(client, a, item_id)
    assert response.status_code == 200
    assert response.json()["status"] == "pending_human"
    assert set(response.json()) == {"item_id", "status", "category", "urgency", "route_reason",
                                    "delivery", "actions", "processing_error"}
    assert "private message text" not in response.text
    assert "c@example.test" not in response.text
    # Asking again with the very same signed request is allowed: it changes nothing.
    assert _status(client, a, item_id).status_code == 200


def test_the_same_message_id_again_gives_the_same_item(client, tenants):
    a, _ = tenants
    message_id = uuid.uuid4().hex
    first = _send(client, a, message_id, timestamp=str(int(time.time()) - 5)).json()
    again = _send(client, a, message_id).json()
    assert (first["duplicate"], again["duplicate"]) == (False, True)
    assert first["item_id"] == again["item_id"]


def test_status_needs_the_right_key_and_business(client, tenants):
    a, b = tenants
    item_id = _send(client, b, uuid.uuid4().hex).json()["item_id"]
    path = f"/webhook/generic/{b.business_id}/status"
    assert client.post(path, json={"item_id": item_id}).status_code == 401
    assert _status(client, b, item_id, signed_for=a.business_id).status_code == 401
    old = str(int(time.time()) - 3600)
    assert _status(client, b, item_id, timestamp=old).status_code == 401
    # A's own key, A's own address, B's item: not found.
    assert _status(client, a, item_id).status_code == 404
