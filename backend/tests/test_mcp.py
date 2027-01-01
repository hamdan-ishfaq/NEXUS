"""Tool servers (agents as the client), approved actions, and NEXUS as a server at /mcp."""
import socket
import threading
import time
import uuid

import pytest
import uvicorn

import stub_model
from src import jobs, syncdb
from src.agents import research
from src.config import ToolServer, get_settings
from src.db import ItemAction
from src.services import sample_orders, tool_servers
from src.services.sweep import sweep

REFUND = {"order_number": "4521", "amount": 49.99, "reason": "charged twice"}


@pytest.fixture(autouse=True)
def _fresh_tool_lists():
    tool_servers._lists.clear()


@pytest.fixture(scope="module")
def shop():
    """The sample shop as a real HTTP server that wants a token."""
    app = sample_orders.build().streamable_http_app()
    seen = []

    async def guarded(scope, receive, send):
        if scope["type"] == "http":
            seen.append(dict(scope["headers"]).get(b"authorization"))
        await app(scope, receive, send)

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(guarded, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/mcp", seen
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture
def connected(shop, tenants, monkeypatch):
    """The first tenant's business uses the shop; the second has no tool server."""
    monkeypatch.setattr(get_settings(), "mcp_servers", [ToolServer(
        business_id=tenants[0].business_id, name="Shop", url=shop[0], token="shop-token",
        read=["lookup_order"], act=["refund_order"])])
    return tenants[0]


# ── Agents as the client ─────────────────────────────────────────────────────

def test_an_agent_reads_over_http_but_can_only_propose_a_change(connected, shop):
    tools = tool_servers.tools_for(connected.business_id)
    assert "no lookup has confirmed" in tools.act[0].invoke(REFUND)
    assert "no order 9999" in tools.read[0].invoke({"order_number": "9999"})
    assert "no lookup has confirmed" in tools.act[0].invoke(REFUND) and tools.proposals == []
    assert "Charges: $49.99, $49.99" in tools.read[0].invoke({"order_number": "#4521"})
    assert shop[1][-1] == b"Bearer shop-token"
    assert "NOT been done" in tools.act[0].invoke(REFUND)
    tools.act[0].invoke(REFUND)
    assert tools.proposals == [{"server": "Shop", "tool": "refund_order", "arguments": REFUND}]
    assert "Not proposed" in tools.act[0].invoke({"order_number": "4521", "amount": "all"})
    assert len(tools.proposals) == 1


def test_another_business_has_no_access_to_these_tools(connected, tenants):
    tools = tool_servers.tools_for(tenants[1].business_id)
    assert tools.read == [] and tools.act == []


def test_tools_that_are_not_listed_are_left_out(connected, monkeypatch):
    monkeypatch.setattr(get_settings().mcp_servers[0], "act", [])
    assert tool_servers.tools_for(connected.business_id).act == []


def test_a_server_that_is_down_does_not_stop_the_message(connected, monkeypatch):
    monkeypatch.setattr(get_settings().mcp_servers[0], "url", "http://127.0.0.1:1/mcp")
    assert tool_servers.tools_for(connected.business_id).read == []


# ── Approval ─────────────────────────────────────────────────────────────────

def _message_with_refund(client, owner, queue, model, monkeypatch):
    def loop(system_prompt, user_message, tools, answer, **options):
        if options["agent_name"] == "RESEARCH":
            by_name = {tool.name: tool for tool in tools}
            by_name["lookup_order"].invoke({"order_number": "4521"})
            by_name["refund_order"].invoke(REFUND)
        return stub_model.run_agent_loop(system_prompt, user_message, tools, answer, **options)

    monkeypatch.setattr(research, "run_agent_loop", loop)
    item = client.post("/api/items", headers=owner.headers, json={
        "business_id": owner.business_id, "original_text": "I was charged twice for #4521"}).json()
    assert queue.run() == ["done"]
    return client.get(f"/api/items/{item['id']}", headers=owner.headers).json()


def _review(client, owner, item, **body):
    return client.patch(f"/api/items/{item['id']}", headers=owner.headers, json=body)


def _action(client, owner, item):
    return client.get(f"/api/items/{item['id']}", headers=owner.headers).json()["actions"][0]


def test_an_approved_action_is_carried_out_once(client, connected, queue, model, monkeypatch):
    item = _message_with_refund(client, connected, queue, model, monkeypatch)
    action = item["actions"][0]
    assert item["status"] == "pending_human" and action["status"] == "proposed"
    assert "action needs approval" in item["route"]

    assert _review(client, connected, item, action="approve", approved_actions=[action["id"]]).status_code == 200
    assert (jobs.ACT, action["id"]) in queue.jobs
    queue.run()
    done = _action(client, connected, item)
    assert done["status"] == "done" and "Refunded $49.99" in done["result"]

    from src.services.actions import run_action
    assert run_action(action["id"]) == "skipped"


def test_an_action_that_was_not_ticked_is_declined(client, connected, queue, model, monkeypatch):
    item = _message_with_refund(client, connected, queue, model, monkeypatch)
    _review(client, connected, item, action="approve")
    assert _action(client, connected, item)["status"] == "declined"
    assert not [job for job in queue.jobs if job[0] == jobs.ACT]


def test_rejecting_the_reply_declines_its_actions(client, connected, queue, model, monkeypatch):
    item = _message_with_refund(client, connected, queue, model, monkeypatch)
    _review(client, connected, item, action="reject", approved_actions=[item["actions"][0]["id"]])
    assert _action(client, connected, item)["status"] == "declined"


def test_an_unknown_action_stops_the_whole_decision(client, connected, queue, model, monkeypatch):
    item = _message_with_refund(client, connected, queue, model, monkeypatch)
    answer = _review(client, connected, item, action="approve", approved_actions=[str(uuid.uuid4())])
    assert answer.status_code == 409
    after = client.get(f"/api/items/{item['id']}", headers=connected.headers).json()
    assert after["status"] == "pending_human" and after["actions"][0]["status"] == "proposed"


def test_no_clear_answer_waits_for_a_person(client, connected, tenants, queue, model, monkeypatch):
    item = _message_with_refund(client, connected, queue, model, monkeypatch)
    action = item["actions"][0]
    _review(client, connected, item, action="approve", approved_actions=[action["id"]])

    def breaks(*_, **__):
        raise TimeoutError("connection lost after the call")

    with monkeypatch.context() as patch:
        patch.setattr(tool_servers, "call", breaks)
        queue.run()
    assert _action(client, connected, item)["status"] == "unclear"
    queue.run()  # nothing repeats it
    assert _action(client, connected, item)["status"] == "unclear"

    url = f"/api/items/{item['id']}/actions/{action['id']}"
    assert client.post(url, headers=tenants[1].headers, json={"action": "run"}).status_code == 404
    assert client.post(url, headers=connected.headers, json={"action": "mark_done"}).status_code == 200
    assert client.post(url, headers=connected.headers, json={"action": "run"}).status_code == 409


def test_a_server_that_is_down_fails_cleanly_and_can_be_tried_again(client, connected, queue, model, monkeypatch):
    item = _message_with_refund(client, connected, queue, model, monkeypatch)
    action = item["actions"][0]
    _review(client, connected, item, action="approve", approved_actions=[action["id"]])
    with monkeypatch.context() as patch:
        patch.setattr(get_settings().mcp_servers[0], "url", "http://127.0.0.1:1/mcp")
        queue.run()
    assert "Nothing was done" in _action(client, connected, item)["result"]
    client.post(f"/api/items/{item['id']}/actions/{action['id']}", headers=connected.headers, json={"action": "run"})
    queue.run()
    assert _action(client, connected, item)["status"] == "done"


def test_a_worker_that_dies_during_an_action_leaves_it_unclear(client, connected, queue, model, monkeypatch):
    item = _message_with_refund(client, connected, queue, model, monkeypatch)
    action_id = uuid.UUID(item["actions"][0]["id"])
    with syncdb.session() as session:
        row = session.get(ItemAction, action_id)
        row.status, row.lease_expires_at = "running", row.created_at.replace(year=2000)
        session.commit()
    sweep()
    assert _action(client, connected, item)["status"] == "unclear"


# ── NEXUS as the server ──────────────────────────────────────────────────────

def _key(client, owner) -> dict:
    return client.post(f"/api/businesses/{owner.business_id}/keys", headers=owner.headers,
                       json={"name": "Assistant"}).json()


def _rpc(client, key, method, **params):
    return client.post("/mcp/", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, headers={
        "Authorization": f"Bearer {key}", "Accept": "application/json, text/event-stream"})


def _tool(client, key, name, **arguments):
    return _rpc(client, key, "tools/call", name=name, arguments=arguments).json()["result"]


def test_an_assistant_hands_in_a_message_and_reads_the_draft(client, tenants, queue, model):
    key = _key(client, tenants[0])["key"]
    made = _tool(client, key, "submit_message", text="When does my order ship?")["structuredContent"]
    queue.run()
    message = _tool(client, key, "get_message", message_id=made["message_id"])["structuredContent"]
    assert message["status"] == "pending_human" and message["draft_response"]


def test_an_assistant_cannot_approve_anything(client, tenants):
    tools = _rpc(client, _key(client, tenants[0])["key"], "tools/list").json()["result"]["tools"]
    assert {tool["name"] for tool in tools} == {"search_documents", "submit_message", "list_messages", "get_message"}


def test_a_key_only_opens_its_own_business(client, tenants, queue, model):
    mine, theirs = (_key(client, tenant)["key"] for tenant in tenants[:2])
    made = _tool(client, mine, "submit_message", text="Private question")["structuredContent"]
    assert _tool(client, theirs, "get_message", message_id=made["message_id"])["isError"]
    listed = _tool(client, theirs, "list_messages")["structuredContent"]["result"]
    assert made["message_id"] not in [row["message_id"] for row in listed]


def test_keys_are_checked_stored_as_hashes_and_can_be_deleted(client, tenants):
    owner, other = tenants[:2]
    made = _key(client, owner)
    url = f"/api/businesses/{owner.business_id}/keys"
    assert _rpc(client, made["key"], "tools/list").status_code == 200
    for wrong in ("", "nxk_wrong", owner.headers["Authorization"].split()[1]):
        assert _rpc(client, wrong, "tools/list").status_code == 401
    listed = client.get(url, headers=owner.headers).json()
    assert listed[0]["last_used_at"] and made["key"] not in str(listed)
    assert client.delete(f"{url}/{made['id']}", headers=other.headers).status_code == 404
    assert client.delete(f"{url}/{made['id']}", headers=owner.headers).status_code == 204
    assert _rpc(client, made["key"], "tools/list").status_code == 401
