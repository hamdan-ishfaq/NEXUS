"""integrations/n8n: the exported workflow parses, holds no secrets and calls routes that exist."""
import json
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from fastapi.routing import iter_route_contexts

from src.main import app
from src.webhook_auth import business_webhook_key, sign_generic

FILE = Path(__file__).resolve().parents[2] / "integrations/n8n/nexus-inbox.workflow.json"
NEXUS_URL = "={{ $('Settings').first().json.nexusUrl }}"


def _workflow():
    return json.loads(FILE.read_text())


def _requests():
    return [n["parameters"] for n in _workflow()["nodes"] if n["type"].endswith(".httpRequest")]


def test_connections_join_existing_nodes():
    workflow = _workflow()
    names = {node["name"] for node in workflow["nodes"]}
    assert len(names) == len(workflow["nodes"])
    for source, outputs in workflow["connections"].items():
        assert source in names
        assert {link["node"] for output in outputs["main"] for link in output} <= names


def test_no_secrets_in_the_export():
    text = FILE.read_text()
    for pattern in (r"eyJ[\w-]{10,}\.", r"Bearer ", r"hooks\.slack\.com", r"\b[0-9a-fA-F]{32,}\b",
                    r"hmacSecret", r"(?i)password", r"gsk_|sk-|xox[bp]-"):
        assert not re.search(pattern, text), pattern
    workflow = _workflow()
    for node in workflow["nodes"]:
        for credential in node.get("credentials", {}).values():
            assert set(credential) == {"id", "name"}, node["name"]
    settings = next(n for n in workflow["nodes"] if n["name"] == "Settings")
    values = {a["name"]: a["value"] for a in settings["parameters"]["assignments"]["assignments"]}
    assert values["businessId"] == "REPLACE_WITH_BUSINESS_ID"
    assert values["notifyUrl"].startswith("https://example.invalid/")
    assert not workflow["pinData"]  # pinned test data could hold customer messages


def test_nexus_calls_are_existing_signed_routes():
    routes = {(method, re.sub(r"\{[^}]*\}", "{}", route.path))
              for route in iter_route_contexts(app.routes)
              for method in getattr(route, "methods", None) or ()}
    called = set()
    for request in _requests():
        if not request["url"].startswith(NEXUS_URL):
            assert request["url"] == "={{ $('Settings').first().json.notifyUrl }}"
            continue
        path = re.sub(r"\{\{.*?\}\}", "{}", request["url"][len(NEXUS_URL):])
        called.add((request["method"], path))
    assert called == {("POST", "/webhook/generic/{}"), ("POST", "/webhook/generic/{}/status")}
    assert called <= routes  # neither of these can approve, edit or run anything


# The workflow's own Code nodes, run in Node with n8n's two lookups stood in for.
RUNNER = """
const { code, json, nodes } = JSON.parse(require('fs').readFileSync(0, 'utf8'))
const $ = name => ({ first: () => ({ json: nodes[name] }), item: { json: nodes[name] } })
const out = new Function('$', '$json', code)($, json)
process.stdout.write(JSON.stringify(Array.isArray(out) ? out[0].json : out.json))
"""


def _code(node: str, json_in=None, **nodes) -> dict:
    source = next(n for n in _workflow()["nodes"] if n["name"] == node)["parameters"]["jsCode"]
    done = subprocess.run(
        ["node", "-e", RUNNER], input=json.dumps({"code": source, "json": json_in or {}, "nodes": nodes}),
        capture_output=True, text=True, check=True)
    return json.loads(done.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_workflow_signs_what_the_api_accepts(client, tenants, queue, model):
    """Not a run of n8n: its Code nodes build and sign the requests, the real API answers them.
    The HMAC nodes are plain HMAC-SHA256, hex, over signingString."""
    business = tenants[0].business_id
    settings = {"businessId": business, "maxAttempts": 8, "maxPolls": 60, "pollSeconds": 5}

    def post(path, signed):
        key = business_webhook_key(business)
        head = f"{signed['timestamp']}.{business}."
        assert signed["signingString"] == head + signed["body"]
        return client.post(path, content=signed["body"].encode(), headers={
            "Content-Type": "application/json", "X-Webhook-Timestamp": signed["timestamp"],
            "X-Webhook-Signature": sign_generic(key, signed["timestamp"], business,
                                                signed["body"].encode())})

    message = {"message_id": f"<{uuid.uuid4().hex}@mail>", "subject": "Gr\u00fc\u00dfe",
               "sender": "customer@example.com", "text": "Where is my order?"}
    state = _code("Check message", **{"New message": {"body": message}})
    signed = _code("Sign submit", state, Settings=settings)
    sent = post(f"/webhook/generic/{business}", signed)
    assert sent.status_code == 200, sent.text
    state = _code("Read submit answer", {"statusCode": 200, "body": sent.json()},
                  Settings=settings, **{"Sign submit": signed})
    assert state["next"] == "accepted"
    queue.run()
    signed = _code("Sign status", state, Settings=settings)
    status = post(f"/webhook/generic/{business}/status", signed)
    assert status.status_code == 200, status.text
    read = _code("Read status", {"statusCode": 200, "body": status.json()},
                 Settings=settings, **{"Sign status": signed})
    assert (read["next"], read["outcome"]) == ("done", "needs_person")
