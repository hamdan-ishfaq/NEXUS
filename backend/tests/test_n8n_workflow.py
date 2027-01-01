"""integrations/n8n: the exported workflow parses, holds no secrets and calls routes that exist."""
import json
import re
from pathlib import Path

from fastapi.routing import iter_route_contexts

from src.main import app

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
