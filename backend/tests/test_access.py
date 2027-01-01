"""Every route needs a login and membership, unless it is listed as public."""
import io
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.routing import APIRoute, iter_route_contexts
from jose import jwt

from src import jobs
from src.auth import get_current_user

# Public on purpose. Webhooks must also appear in SIGNED with their check.
PUBLIC = {
    ("GET", "/health"),
    ("GET", "/health/live"),
    ("GET", "/health/ready"),   # only "ready" or "not ready" without HEALTH_TOKEN
    ("POST", "/auth/register"),
    ("POST", "/auth/login"),
    ("GET", "/auth/demo"),
    ("POST", "/auth/demo"),     # 404 unless DEMO_MODE, see test_demo.py
    ("GET", "/api/share/view/{token}"),
    # API docs, only mounted in development and test
    ("GET", "/docs"),
    ("GET", "/docs/oauth2-redirect"),
    ("GET", "/redoc"),
    ("GET", "/openapi.json"),
}
SIGNED = {
    ("POST", "/webhook/generic/{business_id}"): "verify_generic",
    ("POST", "/webhook/generic/{business_id}/status"): "verify_generic",
    ("POST", "/webhook/mailgun/{business_id}"): "verify_mailgun",
    ("POST", "/webhook/sendgrid/{business_id}"): "verify_sendgrid",
}
# Not a normal route: its own API key check, see test_mcp.py.
OWN_KEY = {("WEBSOCKET", "/mcp")}
# Logged in, but about the caller only, so there is no other business to try.
OWN_ACCOUNT = {("GET", "/auth/me"), ("POST", "/api/businesses")}

# Every other route: how business A attacks business B.
# {biz} / {item} / {doc} / {share} are B's.
PDF = {"file": ("a.pdf", io.BytesIO(b"%PDF-1.4"), "application/pdf")}
CROSS = {
    ("GET", "/api/items"): {"params": {"business_id": "{biz}"}},
    ("POST", "/api/items"): {"json": {"business_id": "{biz}", "original_text": "x"}},
    ("GET", "/api/items/{item_id}"): {},
    ("GET", "/api/items/{item_id}/trace"): {},
    ("PATCH", "/api/items/{item_id}"): {"json": {"action": "approve"}},
    ("POST", "/api/items/{item_id}/retry"): {},
    ("POST", "/api/items/{item_id}/delivery"): {"json": {"action": "send"}},
    ("POST", "/api/items/{item_id}/actions/{action_id}"): {"json": {"action": "run"}},
    ("GET", "/api/stream/{item_id}"): {},
    ("GET", "/api/businesses/{business_id}"): {},
    ("GET", "/api/businesses/{business_id}/webhook-secret"): {},
    ("GET", "/api/businesses/{business_id}/keys"): {},
    ("POST", "/api/businesses/{business_id}/keys"): {"json": {"name": "k"}},
    ("DELETE", "/api/businesses/{business_id}/keys/{key_id}"): {},
    ("GET", "/api/businesses/{business_id}/kb"): {},
    ("POST", "/api/businesses/{business_id}/kb"): {"json": {"title": "t", "content": "c"}},
    ("POST", "/api/businesses/{business_id}/kb/crawl"): {"json": {"url": "http://x.test"}},
    ("DELETE", "/api/businesses/{business_id}/kb/{doc_id}"): {},
    ("POST", "/api/stream/process"): {"json": {"business_id": "{biz}", "original_text": "x"}},
    ("POST", "/api/documents/upload"): {"data": {"business_id": "{biz}"}, "files": PDF},
    ("GET", "/api/analytics/{business_id}"): {},
    ("POST", "/api/share/{business_id}"): {"json": {}},
    ("GET", "/api/share/{business_id}/list"): {},
    ("DELETE", "/api/share/revoke/{token}"): {},
    ("POST", "/webhook/test/{business_id}"): {},
    ("GET", "/api/gmail/linked/{business_id}"): {},
    ("GET", "/api/gmail/status"): {},
    ("POST", "/api/gmail/connect"): {},
    ("POST", "/api/gmail/poll"): {"json": {"business_id": "{biz}"}},
    ("PUT", "/api/gmail/settings"): {"json": {"auto_reply": False}},
    ("POST", "/api/gmail/test-send"): {"json": {"to_email": "x@example.test"}},
}


def _dependency_calls(dependant):
    for sub in dependant.dependencies:
        yield sub.call
        yield from _dependency_calls(sub)


def _routes(app):
    for route in iter_route_contexts(app.routes):
        for method in getattr(route, "methods", None) or {"WEBSOCKET"}:
            if method != "HEAD":
                yield (method, route.path), route.original_route


def test_every_route_is_protected_or_listed_public(client):
    for key, route in _routes(client.app):
        if key in PUBLIC | OWN_KEY:
            continue
        assert isinstance(route, APIRoute), f"{key} is not an API route and not listed"
        calls = set(_dependency_calls(route.dependant))
        if key in SIGNED:
            assert SIGNED[key] in {c.__name__ for c in calls}, f"{key} lost its signature check"
        else:
            assert get_current_user in calls, f"{key} has no login check"


def test_every_protected_route_has_a_cross_business_case(client):
    protected = {key for key, _ in _routes(client.app)} - PUBLIC - OWN_KEY - set(SIGNED) - OWN_ACCOUNT
    assert protected == set(CROSS)


def _fill(value, ids):
    if isinstance(value, str):
        return value.format(**ids)
    if isinstance(value, dict):
        return {k: _fill(v, ids) for k, v in value.items()}
    return value


PLACEHOLDERS = {"biz": str(uuid.uuid4()), "item": str(uuid.uuid4()),
                "doc": str(uuid.uuid4()), "share": "nope"}


def _call(client, key, ids, headers=None):
    method, path = key
    path = (path.replace("{business_id}", ids["biz"]).replace("{item_id}", ids["item"])
                .replace("{doc_id}", ids["doc"]).replace("{token}", ids["share"])
                .replace("{action_id}", str(uuid.uuid4())).replace("{key_id}", str(uuid.uuid4())))
    kwargs = {k: v if k == "files" else _fill(v, ids) for k, v in CROSS.get(key, {}).items()}
    if "files" in kwargs:
        kwargs["files"] = {"file": ("a.pdf", b"%PDF-1.4", "application/pdf")}
    return client.request(method, path, headers=headers, **kwargs)


@pytest.mark.parametrize("key", sorted(set(CROSS) | OWN_ACCOUNT))
def test_anonymous_and_bad_tokens_get_401(client, key):
    secret = "test-only-secret-key-0123456789abcdef"
    sub = str(uuid.uuid4())
    expired = jwt.encode(
        {"sub": sub, "exp": datetime.now(timezone.utc) - timedelta(minutes=1)}, secret
    )
    forged = jwt.encode(
        {"sub": sub, "exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
        "dev-secret-change-in-production",
    )
    for headers in (None, {"Authorization": f"Bearer {expired}"},
                    {"Authorization": f"Bearer {forged}"}):
        response = _call(client, key, PLACEHOLDERS, headers)
        assert response.status_code == 401, (key, response.text)


@pytest.fixture
def seeded(client, tenants, monkeypatch, queue, model):
    """Business B with one pending item, one KB document and one share link."""
    a, b = tenants
    monkeypatch.setattr("src.services.kb_service.build_index", lambda *_: None)
    item = client.post("/api/items", headers=b.headers, json={
        "business_id": b.business_id, "original_text": "Private text of B",
    })
    doc = client.post(f"/api/businesses/{b.business_id}/kb", headers=b.headers,
                      json={"title": "Refunds", "content": "B only"})
    share = client.post(f"/api/share/{b.business_id}", headers=b.headers, json={})
    assert (item.status_code, doc.status_code, share.status_code) == (201, 201, 201)
    assert queue.run() == ["done"]
    ids = {"biz": b.business_id, "item": item.json()["id"],
           "doc": doc.json()["id"], "share": share.json()["token"]}
    return a, b, ids


def test_other_business_gets_404_everywhere_and_changes_nothing(client, seeded, monkeypatch):
    a, b, ids = seeded
    # The Gmail mailbox belongs to business B.
    monkeypatch.setenv("WEBHOOK_DEFAULT_BUSINESS_ID", b.business_id)
    for key in CROSS:
        response = _call(client, key, ids, a.headers)
        assert response.status_code == 404, (key, response.status_code, response.text)

    assert client.get(f"/api/items/{ids['item']}", headers=b.headers).json()["status"] \
        == "pending_human"
    docs = client.get(f"/api/businesses/{b.business_id}/kb", headers=b.headers)
    assert [d["id"] for d in docs.json()] == [ids["doc"]]
    links = client.get(f"/api/share/{b.business_id}/list", headers=b.headers).json()
    assert [(link["token"], link["is_active"]) for link in links] == [(ids["share"], True)]
    assert len(client.get("/api/items", headers=b.headers,
                          params={"business_id": b.business_id}).json()) == 1


def test_owner_can_read_change_and_delete(client, seeded):
    _, b, ids = seeded
    base = f"/api/businesses/{b.business_id}"
    for path in (base, f"{base}/kb", f"{base}/webhook-secret",
                 f"/api/analytics/{b.business_id}", f"/api/items/{ids['item']}", "/auth/me"):
        assert client.get(path, headers=b.headers).status_code == 200, path
    approved = client.patch(f"/api/items/{ids['item']}", headers=b.headers,
                            json={"action": "reject"})
    assert approved.json()["status"] == "rejected"
    assert client.delete(f"{base}/kb/{ids['doc']}", headers=b.headers).status_code == 204


def test_kb_document_of_another_business_through_own_url_is_404(client, seeded):
    a, _, ids = seeded
    response = client.delete(
        f"/api/businesses/{a.business_id}/kb/{ids['doc']}", headers=a.headers
    )
    assert response.status_code == 404


def test_new_business_belongs_to_its_creator(client, tenants):
    a, b = tenants
    created = client.post("/api/businesses", headers=a.headers,
                          json={"name": "Second", "slug": uuid.uuid4().hex})
    assert created.status_code == 201
    path = f"/api/businesses/{created.json()['id']}"
    assert client.get(path, headers=a.headers).status_code == 200
    assert client.get(path, headers=b.headers).status_code == 404


def _work_in_background(monkeypatch, queue):
    """A worker that picks the job up while the stream is being read."""
    def publish(task, object_id, countdown=0):
        queue.publish(task, object_id)
        threading.Thread(target=queue.run).start()

    monkeypatch.setattr(jobs, "publish", publish)


def test_stream_works_for_owner_with_header(client, tenants, monkeypatch, queue, model):
    a, _ = tenants
    _work_in_background(monkeypatch, queue)
    response = client.post("/api/stream/process", headers=a.headers,
                           json={"business_id": a.business_id, "original_text": "hello"})
    assert response.status_code == 200
    assert "event: complete" in response.text
    assert len(client.get("/api/items", headers=a.headers,
                          params={"business_id": a.business_id}).json()) == 1


def test_stream_error_hides_internal_details(client, tenants, monkeypatch, queue, model):
    a, _ = tenants
    _work_in_background(monkeypatch, queue)

    def boom(*_):
        raise RuntimeError("secret-internal-detail")

    monkeypatch.setattr("src.services.processing.build_graph", boom)
    response = client.post("/api/stream/process", headers=a.headers,
                           json={"business_id": a.business_id, "original_text": "hello"})
    assert "Processing failed" in response.text
    assert "secret-internal-detail" not in response.text


def test_share_link_is_scoped_expires_and_can_be_revoked(client, seeded):
    _, b, ids = seeded
    view = client.get(f"/api/share/view/{ids['share']}")
    assert view.status_code == 200
    assert [i["id"] for i in view.json()["recent_items"]] == [ids["item"]]
    assert client.get("/api/share/view/guess").status_code == 404
    assert len(ids["share"]) >= 40
    for days in (0, 91):
        response = client.post(f"/api/share/{b.business_id}", headers=b.headers,
                               json={"expires_in_days": days})
        assert response.status_code == 422

    import os

    import psycopg2
    url = os.environ["DATABASE_URL"].replace("+asyncpg", "")
    for expiry in ("now() - interval '1 second'", "NULL"):
        connection = psycopg2.connect(url)
        with connection, connection.cursor() as cursor:
            cursor.execute(f"UPDATE share_tokens SET expires_at = {expiry} WHERE token = %s",
                           (ids["share"],))
        connection.close()
        assert client.get(f"/api/share/view/{ids['share']}").status_code == 410

    assert client.delete(f"/api/share/revoke/{ids['share']}",
                         headers=b.headers).status_code == 204
    assert client.get(f"/api/share/view/{ids['share']}").status_code == 410


def test_generic_webhook_signature_and_replay(client, tenants, monkeypatch):
    from src.webhook_auth import sign_generic

    a, b = tenants

    key = client.get(f"/api/businesses/{a.business_id}/webhook-secret",
                     headers=a.headers).json()["secret"]
    body = f'{{"text": "hi {uuid.uuid4()}"}}'.encode()

    def post(business_id, timestamp, signature, content=body):
        return client.post(f"/webhook/generic/{business_id}", content=content, headers={
            "Content-Type": "application/json",
            "X-Webhook-Timestamp": timestamp, "X-Webhook-Signature": signature,
        }).status_code

    now = str(int(time.time()))
    good = sign_generic(key, now, a.business_id, body)
    assert post(a.business_id, now, "") == 401
    assert post(a.business_id, now, good, content=b'{"text": "changed"}') == 401
    assert post(b.business_id, now, sign_generic(key, now, b.business_id, body)) == 401
    old = str(int(time.time()) - 3600)
    assert post(a.business_id, old, sign_generic(key, old, a.business_id, body)) == 401
    assert post(a.business_id, now, good) == 200
    assert post(a.business_id, now, good) == 409


def _texts(client, tenant):
    items = client.get("/api/items", headers=tenant.headers,
                       params={"business_id": tenant.business_id}).json()
    return [item["original_text"] for item in items]


def test_mailgun_webhook(client, tenants, monkeypatch):
    import hashlib
    import hmac

    from src.config import get_settings

    a, _ = tenants
    url = f"/webhook/mailgun/{a.business_id}"
    assert client.post(url, data={"body-plain": "hi"}).status_code == 503  # no key: closed

    monkeypatch.setattr(get_settings(), "mailgun_signing_key", "mg-key")
    timestamp, token = str(int(time.time())), uuid.uuid4().hex
    signature = hmac.new(b"mg-key", (timestamp + token).encode(), hashlib.sha256).hexdigest()
    form = {"body-plain": "hello", "timestamp": timestamp, "token": token,
            "signature": signature}
    assert client.post(url, data={**form, "signature": "0" * 64}).status_code == 401
    assert client.post(url, data=form).status_code == 200
    assert client.post(url, data=form).status_code == 409
    received = _texts(client, a)
    assert len(received) == 1 and "hello" in received[0]


def test_sendgrid_webhook(client, tenants, monkeypatch):
    import base64

    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    from src.config import get_settings

    a, _ = tenants
    private = ec.generate_private_key(ec.SECP256R1())
    public = private.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    monkeypatch.setattr(get_settings(), "sendgrid_webhook_public_key",
                        base64.b64encode(public).decode())
    url = f"/webhook/sendgrid/{a.business_id}"
    timestamp = str(int(time.time()))
    body = f"--x\r\nContent-Disposition: form-data; name=\"text\"\r\n\r\nhello {uuid.uuid4()}" \
           "\r\n--x--\r\n".encode()
    signature = base64.b64encode(
        private.sign(timestamp.encode() + body, ec.ECDSA(hashes.SHA256()))
    ).decode()
    headers = {
        "Content-Type": "multipart/form-data; boundary=x",
        "X-Twilio-Email-Event-Webhook-Timestamp": timestamp,
        "X-Twilio-Email-Event-Webhook-Signature": signature,
    }
    assert client.post(url, content=body + b"x", headers=headers).status_code == 401
    assert client.post(url, content=body, headers=headers).status_code == 200
    assert client.post(url, content=body, headers=headers).status_code == 409
    received = _texts(client, a)
    assert len(received) == 1 and "hello" in received[0]


def test_login_is_rate_limited(client, tenants):
    a, _ = tenants
    wrong = {"email": a.email, "password": "wrong"}
    codes = [client.post("/auth/login", json=wrong).status_code for _ in range(11)]
    assert codes == [401] * 10 + [429]


def test_cors_headers_errors_and_body_limit(client):
    ok = client.get("/health", headers={"Origin": "http://localhost:5173"})
    assert ok.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert ok.headers["x-content-type-options"] == "nosniff"
    assert ok.headers["x-request-id"]
    other = client.get("/health", headers={"Origin": "http://evil.test"})
    assert "access-control-allow-origin" not in other.headers

    big = client.post("/auth/login", content=b"x" * (1024 * 1024 + 1))
    assert big.status_code == 413

    invalid = client.post("/auth/login", json={"email": "a", "password": {"pw": "hunter2"}})
    assert invalid.status_code == 422
    assert "hunter2" not in invalid.text
    assert set(invalid.json()) == {"detail", "request_id"}


def test_unhandled_error_and_request_log_leak_nothing(client, tenants, monkeypatch, caplog):
    a, _ = tenants

    def boom(**_):
        raise RuntimeError("secret-internal-detail")

    monkeypatch.setattr("src.routers.items.save_item", boom)
    response = client.post("/api/items", headers=a.headers, json={
        "business_id": a.business_id, "original_text": "private-body-text",
    })
    assert response.status_code == 500
    assert response.json()["detail"] == "Internal server error"
    assert "secret-internal-detail" not in response.text
    assert "private-body-text" not in caplog.text
