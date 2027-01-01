"""
Saved first, processed by workers, approved through an interrupt, sent through
the outbox. Real PostgreSQL, Redis and checkpointer; the model and SMTP are fake.
"""
import json
import smtplib
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from src import jobs, syncdb
from src.agents.context import sender_address
from src.config import Settings, get_settings
from src.db import Item, ItemStatus, Outbox
from src.services import gmail_service, processing
from src.services.intake import external_key, save_item
from src.services.sweep import sweep
from src.webhook_auth import business_webhook_key, sign_generic

CUSTOMER = "ann@example.test"


# ── Helpers ───────────────────────────────────────────────────────────────────

class FakeSMTP:
    """Stands in for smtplib.SMTP. `fail` is where the connection breaks."""

    sent: list[str] = []
    fail: list[str] = []

    def __init__(self, *_args, **_kwargs):
        self._break("connect")

    def _break(self, stage):
        if FakeSMTP.fail[:1] == [stage]:
            FakeSMTP.fail.pop(0)
            raise smtplib.SMTPServerDisconnected(stage)

    def ehlo(self):
        pass

    starttls = ehlo

    def login(self, *_):
        pass

    def mail(self, _sender):
        return 250, b""

    def rcpt(self, _to):
        return 250, b""

    def data(self, message):
        self._break("data")
        FakeSMTP.sent.append(message.decode())
        return 250, b""

    def quit(self):
        pass

    close = quit


@pytest.fixture
def smtp(monkeypatch):
    FakeSMTP.sent, FakeSMTP.fail = [], []
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(gmail_service, "GMAIL_USER", "shop@example.test")
    monkeypatch.setattr(gmail_service, "GMAIL_PASSWORD", "x")
    return FakeSMTP


@pytest.fixture
def sending_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "outbound_sending_enabled", True)
    monkeypatch.setattr(get_settings(), "retry_base_seconds", 0)


def submit(client, tenant, text="Where is my order?", **extra):
    response = client.post("/api/items", headers=tenant.headers, json={
        "business_id": tenant.business_id, "original_text": text, **extra,
    })
    assert response.status_code in (200, 201), response.text
    return response.json()


def get(client, tenant, item_id):
    return client.get(f"/api/items/{item_id}", headers=tenant.headers).json()


def waiting_item(client, tenant, queue, **extra):
    item = submit(client, tenant, sender_email=CUSTOMER, **extra)
    assert queue.run() == ["done"]
    return item["id"]


def review(client, tenant, item_id, **body):
    return client.patch(f"/api/items/{item_id}", headers=tenant.headers,
                        json=body or {"action": "approve"})


def snapshot(item_id):
    with processing.checkpointer() as saver:
        return processing.build_graph(saver).get_state(processing.thread(item_id))


def db_item(item_id):
    with syncdb.session() as session:
        return session.get(Item, uuid.UUID(item_id))


def sent_for(smtp, item_id):
    """Only this item's mail: the sweep also picks up whatever other tests left."""
    marker = f"<nexus.{outbox_rows(item_id)[0].id}@nexus>"
    return [m for m in smtp.sent if marker in m]


def outbox_rows(item_id):
    with syncdb.session() as session:
        return session.query(Outbox).filter(Outbox.item_id == uuid.UUID(item_id)).all()


# ── Save first ────────────────────────────────────────────────────────────────

def test_item_is_saved_and_answered_before_any_model_call(client, tenants, queue, model):
    a, _ = tenants
    item = submit(client, a)

    assert item["status"] == "pending"
    assert db_item(item["id"]).status == ItemStatus.PENDING
    assert model.calls == []
    assert queue.jobs == [(jobs.PROCESS, item["id"])]


def test_item_is_kept_when_the_queue_is_down(client, tenants, queue, model, monkeypatch):
    a, _ = tenants
    monkeypatch.setattr(jobs, "publish", lambda *a, **k: False)
    item = submit(client, a)
    assert db_item(item["id"]).status == ItemStatus.PENDING

    monkeypatch.setattr(jobs, "publish", queue.publish)
    monkeypatch.setattr(get_settings(), "requeue_after_seconds", 0)
    sweep()
    assert (jobs.PROCESS, item["id"]) in queue.jobs


def post_generic(client, tenant, payload, age=0):
    body = json.dumps(payload).encode()
    stamp = str(int(time.time()) - age)
    key = business_webhook_key(tenant.business_id)
    return client.post(f"/webhook/generic/{tenant.business_id}", content=body, headers={
        "Content-Type": "application/json", "X-Webhook-Timestamp": stamp,
        "X-Webhook-Signature": sign_generic(key, stamp, tenant.business_id, body),
    })


def test_duplicate_webhook_message_makes_one_item(client, tenants, queue):
    a, b = tenants
    payload = {"text": "hello", "message_id": "<abc@provider>", "sender": CUSTOMER}

    first = post_generic(client, a, payload, age=2)
    second = post_generic(client, a, payload)  # a provider retry, signed anew
    other_business = post_generic(client, b, payload)

    assert (first.status_code, second.status_code) == (200, 200)
    assert second.json()["item_id"] == first.json()["item_id"]
    assert (first.json()["duplicate"], second.json()["duplicate"]) == (False, True)
    assert other_business.json()["item_id"] != first.json()["item_id"]
    assert len([j for j in queue.jobs if j[1] == first.json()["item_id"]]) == 1


def test_webhook_that_failed_to_save_gets_through_on_retry(client, tenants, monkeypatch):
    from src.routers import webhook

    a, _ = tenants
    payload = {"text": f"hello {uuid.uuid4()}"}
    body = json.dumps(payload).encode()
    stamp = str(int(time.time()))
    signature = sign_generic(business_webhook_key(a.business_id), stamp, a.business_id, body)
    headers = {"Content-Type": "application/json", "X-Webhook-Timestamp": stamp,
               "X-Webhook-Signature": signature}
    url = f"/webhook/generic/{a.business_id}"

    def database_down(**_):
        raise RuntimeError("database is down")

    monkeypatch.setattr(webhook, "save_item", database_down)
    try:
        assert client.post(url, content=body, headers=headers).status_code == 500
    except RuntimeError:
        pass  # the test client may re-raise a server error
    monkeypatch.setattr(webhook, "save_item", save_item)

    retried = client.post(url, content=body, headers=headers)  # the very same request
    assert retried.status_code == 200, retried.text
    assert retried.json()["duplicate"] is False
    assert client.post(url, content=body, headers=headers).status_code == 409


def test_copies_arriving_together_make_one_item(tenants, queue):
    a, _ = tenants
    key = external_key("generic", uuid.uuid4().hex)
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: save_item(
            business_id=a.business_id, original_text="x", source="generic", external_id=key,
        ), range(8)))

    assert len({item.id for item, _ in results}) == 1
    assert sum(created for _, created in results) == 1
    assert len(queue.jobs) == 1


# ── Processing ────────────────────────────────────────────────────────────────

def test_run_pauses_for_a_person_and_records_real_steps(client, tenants, queue, model):
    a, _ = tenants
    item_id = waiting_item(client, a, queue)

    item = get(client, a, item_id)
    assert item["status"] == "pending_human"
    assert item["steps"] == ["triage", "context", "research", "draft", "quality", "router"]
    assert snapshot(item_id).next == ("decide",)
    assert snapshot(item_id).tasks[0].interrupts


def test_temporary_error_retries_from_the_failed_step(client, tenants, queue, model, monkeypatch):
    a, _ = tenants
    monkeypatch.setattr(get_settings(), "retry_base_seconds", 0)
    model.failures["draft"] = [ConnectionError("model unreachable")]
    item_id = submit(client, a)["id"]

    assert queue.run() == ["retry", "done"]
    assert model.calls == ["triage", "research", "draft", "draft", "quality"]
    assert get(client, a, item_id)["status"] == "pending_human"


def test_attempts_are_limited_then_a_person_can_retry(client, tenants, queue, model, monkeypatch):
    a, _ = tenants
    monkeypatch.setattr(get_settings(), "retry_base_seconds", 0)
    monkeypatch.setattr(get_settings(), "max_attempts", 3)
    model.failures["research"] = [ConnectionError("secret-host") for _ in range(3)]
    item_id = submit(client, a)["id"]

    assert queue.run() == ["retry", "retry", "failed"]
    failed = get(client, a, item_id)
    assert failed["status"] == "failed"
    assert failed["processing_error"] == "Processing failed after 3 attempts."

    response = client.post(f"/api/items/{item_id}/retry", headers=a.headers)
    assert response.status_code == 200 and response.json()["status"] == "pending"
    assert client.post(f"/api/items/{item_id}/retry", headers=a.headers).status_code == 409
    assert queue.run() == ["done"]
    assert model.calls.count("triage") == 1  # kept from the checkpoint


def test_a_job_delivered_twice_runs_once(client, tenants, queue, model):
    a, _ = tenants
    item_id = submit(client, a)["id"]
    queue.jobs.append((jobs.PROCESS, item_id))

    assert queue.run() == ["done", "skipped"]
    assert model.calls.count("triage") == 1


def test_a_worker_that_lost_its_lease_writes_nothing(client, tenants, queue, model, monkeypatch):
    a, _ = tenants
    item_id = submit(client, a)["id"]
    monkeypatch.setattr(processing, "_renew", lambda *_: False)

    assert queue.run() == ["lost"]
    assert model.calls == []
    assert db_item(item_id).draft_response is None


def test_item_that_keeps_killing_workers_ends_up_failed(client, tenants, monkeypatch):
    a, _ = tenants
    item_id = submit(client, a)["id"]
    for _ in range(get_settings().max_attempts):
        monkeypatch.setattr(get_settings(), "lease_seconds", -1)  # claimed, then dead
        assert processing._claim(uuid.UUID(item_id)) is not None

    sweep()
    assert db_item(item_id).status == ItemStatus.FAILED


def test_history_of_this_customer_reaches_the_draft(client, tenants, queue, model):
    a, b = tenants
    waiting_item(client, b, queue, text="other business secret")
    submit(client, a, text="another customer's secret", sender_email="bob@example.test")
    queue.run()
    first = waiting_item(client, a, queue, text="my parcel is late")
    review(client, a, first, action="edit", edited_response="It left today.")
    queue.run()
    model.prompts.clear()

    waiting_item(client, a, queue, text="and now?")

    prompt = model.prompts[0]
    assert "CUSTOMER HISTORY" in prompt
    assert "my parcel is late" in prompt and "It left today." in prompt
    assert "other business secret" not in prompt
    assert "another customer's secret" not in prompt
    assert "[2]" not in prompt  # the current message is not its own history


# ── Review ────────────────────────────────────────────────────────────────────

def test_approval_resumes_the_same_thread(client, tenants, queue, model):
    a, _ = tenants
    item_id = waiting_item(client, a, queue)
    before = len(model.calls)

    response = review(client, a, item_id, action="edit", edited_response="Edited.")
    assert response.status_code == 200
    queue.run()

    final = snapshot(item_id)
    assert final.next == ()
    assert final.values["review"]["action"] == "edit"
    assert final.values["draft_response"] == "Edited."
    assert db_item(item_id).resume_pending is False
    assert len(model.calls) == before  # nothing was generated again


def test_two_reviewers_at_once_queue_one_reply(client, tenants, queue, model):
    a, _ = tenants
    item_id = waiting_item(client, a, queue)

    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(
            lambda action: review(client, a, item_id, action=action), ["approve", "reject"]
        ))

    assert sorted(r.status_code for r in responses) == [200, 409]
    approved = db_item(item_id).status == ItemStatus.APPROVED
    assert len(outbox_rows(item_id)) == (1 if approved else 0)


def test_failed_learning_is_reported_and_the_reply_is_still_queued(client, tenants, queue, model,
                                                                  monkeypatch):
    a, _ = tenants
    monkeypatch.setattr(get_settings(), "auto_learn_enabled", True)

    def broken(*_):
        raise RuntimeError("index broke")

    monkeypatch.setattr("src.routers.items.add_document", broken)
    item_id = waiting_item(client, a, queue)

    body = review(client, a, item_id).json()

    assert body["status"] == "approved" and body["delivery"]["status"] == "held"
    assert "could not be added to the knowledge base" in body["notice"]
    assert (jobs.RESUME, item_id) in queue.jobs


def test_rejected_draft_queues_nothing(client, tenants, queue, model):
    a, _ = tenants
    item_id = waiting_item(client, a, queue)
    review(client, a, item_id, action="reject")
    queue.run()

    assert outbox_rows(item_id) == []
    assert snapshot(item_id).values["review"]["action"] == "reject"


# ── Sending ───────────────────────────────────────────────────────────────────

def test_sending_is_off_by_default(monkeypatch):
    monkeypatch.delenv("OUTBOUND_SENDING_ENABLED")
    assert Settings(_env_file=None).outbound_sending_enabled is False


def test_approval_while_sending_is_off_is_held(client, tenants, queue, model, smtp):
    a, _ = tenants
    item_id = waiting_item(client, a, queue)

    body = review(client, a, item_id).json()
    queue.run()
    sweep()
    queue.run()

    assert body["status"] == "approved"
    assert body["delivery"]["status"] == "held" and body["sending_enabled"] is False
    assert smtp.sent == []
    refused = client.post(f"/api/items/{item_id}/delivery", headers=a.headers,
                          json={"action": "send"})
    assert refused.status_code == 409
    with pytest.raises(gmail_service.SendError):
        gmail_service.send_email(CUSTOMER, "s", "b")
    assert smtp.sent == []


def test_approved_reply_is_sent_once(client, tenants, queue, model, smtp, sending_on):
    a, _ = tenants
    item_id = waiting_item(client, a, queue)
    review(client, a, item_id)
    message_id = str(outbox_rows(item_id)[0].id)
    queue.jobs.append((jobs.DELIVER, message_id))  # delivered twice by the queue
    queue.run()
    sweep()
    queue.run()

    assert len(sent_for(smtp, item_id)) == 1
    assert f"Message-ID: <nexus.{message_id}@nexus>" in sent_for(smtp, item_id)[0]
    assert get(client, a, item_id)["delivery"]["status"] == "sent"


def test_send_failure_is_retried(client, tenants, queue, model, smtp, sending_on):
    a, _ = tenants
    item_id = waiting_item(client, a, queue)
    smtp.fail = ["connect"]
    review(client, a, item_id)

    results = queue.run()

    assert "pending" in results and "sent" in results
    assert len(sent_for(smtp, item_id)) == 1
    assert outbox_rows(item_id)[0].attempts == 2


def test_send_gives_up_then_a_person_retries(client, tenants, queue, model, smtp, sending_on,
                                             monkeypatch):
    a, _ = tenants
    monkeypatch.setattr(get_settings(), "send_max_attempts", 2)
    item_id = waiting_item(client, a, queue)
    smtp.fail = ["connect", "connect"]
    review(client, a, item_id)
    queue.run()
    assert get(client, a, item_id)["delivery"]["status"] == "failed"

    response = client.post(f"/api/items/{item_id}/delivery", headers=a.headers,
                           json={"action": "send"})
    assert response.status_code == 200
    queue.run()
    assert get(client, a, item_id)["delivery"]["status"] == "sent"
    assert len(sent_for(smtp, item_id)) == 1


@pytest.mark.parametrize("action,sends", [("mark_sent", 0), ("send", 1)])
def test_unclear_send_waits_for_a_person(client, tenants, queue, model, smtp, sending_on,
                                         action, sends):
    a, _ = tenants
    item_id = waiting_item(client, a, queue)
    smtp.fail = ["data"]  # the connection drops after the message was handed over
    review(client, a, item_id)
    queue.run()
    sweep()
    queue.run()

    assert get(client, a, item_id)["delivery"]["status"] == "unclear"
    assert sent_for(smtp, item_id) == []

    url = f"/api/items/{item_id}/delivery"
    assert client.post(url, headers=a.headers, json={"action": action}).status_code == 200
    queue.run()
    assert get(client, a, item_id)["delivery"]["status"] == "sent"
    assert len(sent_for(smtp, item_id)) == sends


def test_worker_dying_mid_send_is_unclear_not_resent(client, tenants, queue, model, smtp,
                                                     sending_on):
    a, _ = tenants
    item_id = waiting_item(client, a, queue)
    review(client, a, item_id)
    queue.jobs.clear()
    with syncdb.session() as session:
        session.query(Outbox).filter(Outbox.item_id == uuid.UUID(item_id)).update(
            {"status": "sending", "lease_expires_at": db_item(item_id).created_at})
        session.commit()

    sweep()
    queue.run()

    assert outbox_rows(item_id)[0].status == "unclear"
    assert sent_for(smtp, item_id) == []


def test_automatic_sending_needs_both_switches(client, tenants, queue, model, smtp, monkeypatch):
    a, _ = tenants
    monkeypatch.setattr(get_settings(), "auto_send_enabled", True)
    held = get(client, a, waiting_item(client, a, queue))
    assert held["status"] == "pending_human"
    assert held["route"] == "Would have been automatic: sending is switched off"

    monkeypatch.setattr(get_settings(), "outbound_sending_enabled", True)
    item_id = submit(client, a, sender_email=CUSTOMER)["id"]
    queue.run()
    sent = get(client, a, item_id)
    assert sent["status"] == "auto_handled" and sent["delivery"]["status"] == "sent"
    assert snapshot(item_id).next == ()
    assert len(sent_for(smtp, item_id)) == 1


def test_no_reply_address_is_never_counted_as_automatic(client, tenants, queue, model,
                                                        monkeypatch, sending_on):
    a, _ = tenants
    monkeypatch.setattr(get_settings(), "auto_send_enabled", True)
    item_id = submit(client, a)["id"]
    queue.run()
    assert get(client, a, item_id)["status"] == "pending_human"
    assert review(client, a, item_id).json()["delivery"]["status"] == "no_address"


# ── Live progress ─────────────────────────────────────────────────────────────

def events(response):
    found = []
    for block in response.text.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in lines:
            found.append((int(lines.get("id", 0)), lines["event"], json.loads(lines["data"])))
    return found


def test_reconnecting_continues_after_the_last_event(client, tenants, queue, model):
    a, b = tenants
    item_id = waiting_item(client, a, queue)
    url = f"/api/stream/{item_id}"

    everything = events(client.get(url, headers=a.headers))
    names = [(name, data.get("agent")) for _, name, data in everything]
    assert names[:3] == [("start", None), ("step_started", "triage"), ("agent_complete", "triage")]
    assert names[-1] == ("complete", None)

    seen = everything[4][0]
    rest = events(client.get(url, headers=a.headers, params={"after": seen}))
    assert [e for e in rest if e[1] != "start"] == everything[5:]
    assert client.get(url, headers=b.headers).status_code == 404


# ── Gmail ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("header,allowed", [
    ("Ann <ann@example.test>", True),
    ("ANN@example.test", True),
    ('"ann@example.test" <eve@evil.test>', False),
    ("Ann <ann@example.test.evil.test>", False),
    ("xann@example.test", False),
    ("ann@example.test, eve@evil.test", False),
])
def test_allow_list_compares_the_parsed_address(monkeypatch, header, allowed):
    monkeypatch.setattr(gmail_service, "ALLOWED_SENDERS", [CUSTOMER])
    assert gmail_service.is_allowed([header]) is allowed
    assert gmail_service.is_allowed([header, header]) is False
    assert sender_address('"ann@example.test" <eve@evil.test>') == "eve@evil.test"


def test_gmail_email_stays_unread_until_saved(tenants, queue, monkeypatch):
    a, _ = tenants
    marked = []
    mail = {"from": CUSTOMER, "subject": "Order", "body": "where", "imap_id": "7",
            "message_id": f"<{uuid.uuid4()}@x>", "to": "", "date": ""}
    monkeypatch.setattr(gmail_service, "ALLOWED_SENDERS", [CUSTOMER])
    monkeypatch.setattr(gmail_service, "fetch_unread_emails", lambda max_count=5: [mail])
    monkeypatch.setattr(gmail_service, "mark_as_processed", marked.append)

    def database_down(**_):
        raise RuntimeError("down")

    monkeypatch.setattr("src.services.intake.save_item", database_down)
    assert gmail_service.poll_and_process(a.business_id)["processed"] == 0
    assert marked == []

    monkeypatch.setattr("src.services.intake.save_item", save_item)
    assert gmail_service.poll_and_process(a.business_id)["processed"] == 1
    assert gmail_service.poll_and_process(a.business_id)["processed"] == 0  # same message
    assert marked == ["7", "7"] and len(queue.jobs) == 1
