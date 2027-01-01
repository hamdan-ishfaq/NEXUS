"""
Tests for the NEXUS router: the pure decision rules, the router node, the
AUTO_SEND_ENABLED setting (OFF by default) and the Gmail send gate.
"""
import math

import pytest

from src.agents import graph as graph_mod
from src.agents.routing import (
    AUTO_SCORE_THRESHOLD,
    WOULD_AUTO_PREFIX,
    decide_route,
    flagged_would_auto,
)
from src.config import Settings
from src.services import gmail_service


def make_state(**overrides):
    state = {
        "item_id": "item-1",
        "item_type": "email",
        "research_mode": "email",
        "category": "support",
        "quality_score": 0.9,
        "original_text": "Where is my order?",
    }
    state.update(overrides)
    return state


# ── decide_route: the pure rules ──────────────────────────────────────────────

@pytest.mark.parametrize("category", ["support", "billing", "sales"])
def test_good_score_in_auto_category_is_auto(category):
    route, reason = decide_route(make_state(category=category, quality_score=0.9))
    assert route == "auto"
    assert "auto-handled" in reason


@pytest.mark.parametrize("category", ["complaint", "partnership", "unknown"])
def test_other_categories_go_to_human(category):
    route, reason = decide_route(make_state(category=category, quality_score=0.99))
    assert route == "human"
    assert category in reason


def test_bad_score_goes_to_human():
    route, reason = decide_route(make_state(quality_score=0.5))
    assert route == "human"
    assert "0.50" in reason


def test_document_always_goes_to_human_even_with_perfect_score():
    state = make_state(category="support", quality_score=1.0, research_mode="document")
    assert decide_route(state)[0] == "human"


@pytest.mark.parametrize(
    "overrides",
    [
        {"category": "document"},
        {"item_type": "document"},
        {"research_mode": "document", "category": "sales"},
    ],
)
def test_document_detected_by_any_field(overrides):
    route, reason = decide_route(make_state(quality_score=0.95, **overrides))
    assert route == "human"
    assert "Document" in reason


def test_exact_threshold_is_auto():
    assert decide_route(make_state(quality_score=0.75))[0] == "auto"


def test_just_below_threshold_is_human():
    just_below = math.nextafter(AUTO_SCORE_THRESHOLD, 0.0)
    assert decide_route(make_state(quality_score=just_below))[0] == "human"


def test_just_above_threshold_is_auto():
    assert decide_route(make_state(quality_score=0.76))[0] == "auto"


def test_category_match_ignores_case_and_spaces():
    assert decide_route(make_state(category="  SUPPORT "))[0] == "auto"


@pytest.mark.parametrize(
    "overrides",
    [
        {"quality_score": None},
        {"quality_score": float("nan")},
        {"quality_score": "0.9"},
        {"quality_score": True},
        {"category": None},
        {"category": ""},
        {"category": "   "},
    ],
)
def test_missing_values_go_to_human(overrides):
    route, reason = decide_route(make_state(**overrides))
    assert route == "human"
    assert "missing" in reason


def test_empty_state_goes_to_human():
    assert decide_route({})[0] == "human"


# ── Settings: automatic sending is OFF by default ─────────────────────────────

def test_auto_send_is_off_by_default(monkeypatch):
    monkeypatch.delenv("AUTO_SEND_ENABLED", raising=False)
    assert Settings(_env_file=None).auto_send_enabled is False


def test_auto_send_can_be_switched_on(monkeypatch):
    monkeypatch.setenv("AUTO_SEND_ENABLED", "true")
    assert Settings(_env_file=None).auto_send_enabled is True


# ── router_node: what it does with the decision ───────────────────────────────

@pytest.fixture
def notify_calls(monkeypatch):
    calls = []

    def fake_notify(**kwargs):
        calls.append(kwargs)

    monkeypatch.setattr(graph_mod, "notify_human_review", fake_notify)
    return calls


def test_router_with_auto_send_off_records_would_have_been_automatic(monkeypatch, notify_calls):
    monkeypatch.setattr(graph_mod, "auto_send_enabled", lambda: False)
    out = graph_mod.router_node(make_state(quality_score=0.9, category="support"))

    assert out["route"] == "human"
    assert out["route_reason"].startswith(WOULD_AUTO_PREFIX)
    assert "auto-handled" in out["route_reason"]
    assert flagged_would_auto(out["route_reason"])
    assert len(notify_calls) == 1
    assert notify_calls[0]["route_reason"] == out["route_reason"]


def test_router_with_auto_send_on_routes_auto_and_does_not_notify(monkeypatch, notify_calls):
    monkeypatch.setattr(graph_mod, "auto_send_enabled", lambda: True)
    out = graph_mod.router_node(make_state(quality_score=0.9, category="billing"))

    assert out["route"] == "auto"
    assert not flagged_would_auto(out["route_reason"])
    assert notify_calls == []


def test_router_human_route_notifies_once_without_would_have_been_flag(monkeypatch, notify_calls):
    monkeypatch.setattr(graph_mod, "auto_send_enabled", lambda: False)
    out = graph_mod.router_node(make_state(quality_score=0.3))

    assert out["route"] == "human"
    assert not flagged_would_auto(out["route_reason"])
    assert len(notify_calls) == 1


def test_router_never_routes_auto_while_setting_is_off(monkeypatch, notify_calls):
    monkeypatch.setattr(graph_mod, "auto_send_enabled", lambda: False)
    for category in ("support", "billing", "sales"):
        for score in (0.75, 0.9, 1.0):
            out = graph_mod.router_node(make_state(category=category, quality_score=score))
            assert out["route"] == "human"


def test_router_logs_slack_failure_and_keeps_decision(monkeypatch, caplog):
    monkeypatch.setattr(graph_mod, "auto_send_enabled", lambda: False)

    def broken_notify(**kwargs):
        raise RuntimeError("slack down")

    monkeypatch.setattr(graph_mod, "notify_human_review", broken_notify)
    with caplog.at_level("ERROR"):
        out = graph_mod.router_node(make_state(quality_score=0.2))

    assert out["route"] == "human"
    assert "Slack notification failed" in caplog.text


# ── Gmail: send gate ──────────────────────────────────────────────────────────

def test_gmail_blocks_everything_while_setting_is_off(monkeypatch):
    monkeypatch.setattr(gmail_service, "auto_send_enabled", lambda: False)
    assert gmail_service.gmail_send_blocker("auto", 0.99, "Hello", True) is not None


def test_gmail_allows_send_only_with_all_gates_open(monkeypatch):
    monkeypatch.setattr(gmail_service, "auto_send_enabled", lambda: True)
    assert gmail_service.gmail_send_blocker("auto", 0.85, "Hello", True) is None


def test_gmail_uses_stricter_limit_of_0_85(monkeypatch):
    monkeypatch.setattr(gmail_service, "auto_send_enabled", lambda: True)
    just_below = math.nextafter(0.85, 0.0)
    blocker = gmail_service.gmail_send_blocker("auto", just_below, "Hello", True)
    assert blocker is not None and "0.85" in blocker


@pytest.mark.parametrize(
    "route,draft,auto_reply",
    [
        ("human", "Hello", True),
        ("auto", "", True),
        ("auto", "Hello", False),
    ],
)
def test_gmail_blocks_when_route_draft_or_toggle_say_no(monkeypatch, route, draft, auto_reply):
    monkeypatch.setattr(gmail_service, "auto_send_enabled", lambda: True)
    assert gmail_service.gmail_send_blocker(route, 0.95, draft, auto_reply) is not None
