"""Where the graph goes next: skip research, rewrite, look again, or hand over to a person."""
import json

import pytest

import stub_model
from src.agents import context, quality
from src.agents.graph import after_context, build_graph, initial_state
from src.agents.quality import after_quality
from src.agents.routing import decide_route

PASSAGE = [{"text": "Returns within 30 days.", "source": "Returns", "score": 0.5}]


@pytest.fixture
def run(model, monkeypatch):
    """Runs the real graph; the triage answer and the quality verdicts are scripted."""
    def go(verdicts, needs_lookup=False, passages=PASSAGE):
        answers = iter(verdicts)
        monkeypatch.setitem(stub_model.ANSWERS, "TRIAGE", {**stub_model.ANSWERS["TRIAGE"], "needs_lookup": needs_lookup})
        monkeypatch.setattr(context, "_hybrid_search", lambda *_, **__: list(passages))

        def judge(**_):
            stub_model.calls.append("quality")
            return json.dumps(next(answers)), []

        monkeypatch.setattr(quality, "run_agent_loop", judge)
        state = build_graph().invoke(initial_state(item_id="x", business_id="b", original_text="Hi", item_type="email"),
                                     interrupt_before=["decide"])
        return state, list(stub_model.calls)
    return go


READY = {"score": 0.9, "verdict": "ready"}


def test_documents_are_enough_so_research_is_skipped(run):
    assert run([READY])[1] == ["triage", "draft", "quality"]


@pytest.mark.parametrize("case", [{"needs_lookup": True}, {"passages": []}])
def test_research_runs_when_facts_are_missing(run, case):
    assert run([READY], **case)[1] == ["triage", "research", "draft", "quality"]


def test_missing_evidence_goes_back_to_research_once(run):
    missing = {"score": 0.5, "verdict": "needs_evidence", "missing": "the delivery date"}
    state, calls = run([missing, missing, missing, READY])
    assert calls.count("research") == 2 and calls.count("quality") == 3
    assert state["route"] == "human"


def test_an_honest_dont_know_goes_to_a_person_without_rewrites(run):
    state, calls = run([{"score": 0.9, "verdict": "needs_person"}])
    assert calls.count("draft") == 1
    assert state["route"] == "human" and "do not settle" in state["route_reason"]


def test_a_rewrite_does_not_repeat_the_research(run):
    _, calls = run([{"score": 0.4, "verdict": "rewrite"}, READY], needs_lookup=True)
    assert calls == ["triage", "research", "draft", "quality", "draft", "quality"]


@pytest.mark.parametrize("answer, verdict", [
    ({"score": 0.9}, "ready"), ({"score": 0.3}, "rewrite"),
    ({"score": 0.3, "verdict": "ready"}, "rewrite"), ({"score": 0.9, "verdict": "send it"}, "ready"),
])
def test_the_verdict_never_contradicts_the_score(monkeypatch, answer, verdict):
    monkeypatch.setattr(quality, "run_agent_loop", lambda **_: (json.dumps(answer), []))
    assert quality.quality_agent(initial_state(item_id="x", original_text="a", draft_response="b"))["verdict"] == verdict


def test_an_action_is_never_automatic():
    good = {"quality_score": 0.95, "category": "billing", "verdict": "ready"}
    assert decide_route(good)[0] == "auto"
    assert decide_route({**good, "proposed_actions": [{"tool": "refund"}]})[0] == "human"


def test_documents_always_get_research():
    assert after_context({"item_type": "document", "needs_lookup": False, "kb_passages": PASSAGE}) == "research"
    assert after_quality({"verdict": "rewrite", "retry_count": 3}) == "router"


def test_a_promise_to_follow_up_is_never_sent_alone(run, monkeypatch):
    """Found by the evaluation: the quality model called such a reply ready, with 0.90."""
    monkeypatch.setitem(stub_model.ANSWERS, "DRAFT", {
        "response": "We do not know if we ship to Brazil. A colleague will reply.", "confidence": 0.9,
        "answers_everything": False})
    state, _ = run([READY])
    assert state["route"] == "human"
    assert not state["route_reason"].startswith("Would have been automatic")
