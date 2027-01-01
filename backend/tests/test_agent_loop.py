"""The loop around the real model, with the provider's answers scripted."""
import json

import httpx
import pytest
from groq import BadRequestError, RateLimitError
from langchain_core.messages import AIMessage
from langchain_core.tools import tool

from src.agents import agent_base
from src.agents.answers import DraftAnswer
from src.agents.errors import is_temporary, retry_after
from src.agents.tools import make_search_kb, web_tools
from src.config import get_settings
from src.services.tool_servers import tools_for

GOOD = {"response": "We refund it.", "confidence": 0.9, "answers_everything": True}


def _call(name, args=None, call_id="1"):
    return {"name": name, "args": args or {}, "id": call_id}


def _refused():
    request = httpx.Request("POST", "https://api.groq.test")
    return BadRequestError("Tool call validation failed", response=httpx.Response(400, request=request), body=None)


class Model:
    """Gives the scripted answers in order and records which tools it was offered."""

    def __init__(self, *script):
        self.script, self.offered = list(script), []

    def bind_tools(self, tools, tool_choice):
        self.offered.append((sorted(t.name for t in tools), tool_choice))
        return self

    def invoke(self, messages):
        self.messages = list(messages)
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return AIMessage(content="", tool_calls=step)


@tool
def shout(text: str) -> str:
    """Upper case."""
    return text.upper()


def _run(monkeypatch, *script, rounds=4):
    model = Model(*script)
    monkeypatch.setattr(agent_base, "get_groq_llm", lambda fast=False, backup=False: model)
    text, log = agent_base.run_agent_loop("s", "u", [shout], answer=DraftAnswer, max_iterations=rounds)
    return model, json.loads(text), log


def test_uses_a_tool_then_submits(monkeypatch):
    model, answer, log = _run(monkeypatch, [_call("shout", {"text": "hi"})], [_call("submit_answer", GOOD)])
    assert answer["response"] == "We refund it." and log[0]["result"] == "HI"
    assert model.messages[-1].content == "HI"
    assert model.offered[0] == (["shout", "submit_answer"], "required")


def test_an_answer_given_together_with_a_tool_call_waits_for_the_result(monkeypatch):
    early = {"response": "Guess", "confidence": 0.9}
    _, answer, log = _run(monkeypatch, [_call("shout", {"text": "a"}), _call("submit_answer", early, "2")],
                          [_call("submit_answer", GOOD)])
    assert answer["response"] == "We refund it." and len(log) == 1


def test_a_refused_tool_call_still_ends_in_an_answer(monkeypatch):
    model, answer, _ = _run(monkeypatch, _refused(), _refused(), [_call("submit_answer", GOOD)])
    assert answer["confidence"] == 0.9
    assert model.offered[-1] == (["submit_answer"], "submit_answer")


def test_the_last_round_only_offers_the_answer(monkeypatch):
    model, _, log = _run(monkeypatch, [_call("shout", {"text": "a"})], [_call("submit_answer", GOOD)], rounds=2)
    assert len(log) == 1 and model.offered[-1][0] == ["submit_answer"]


def test_gives_up_after_repeated_refusals(monkeypatch):
    with pytest.raises(BadRequestError):
        _run(monkeypatch, *[_refused()] * 4)


def test_the_model_cannot_choose_whose_documents_to_read():
    search = make_search_kb("some-business")
    assert search.name == "search_kb" and list(search.args) == ["query"]


def test_invented_orders_and_web_search_are_off_by_default(monkeypatch):
    assert tools_for("any").read == [] and web_tools() == []
    monkeypatch.setattr(get_settings(), "demo_mode", True)
    assert [t.name for t in tools_for("any").read] == ["lookup_order"]


def _over_the_limit(seconds="864"):
    response = httpx.Response(429, headers={"retry-after": seconds}, request=httpx.Request("POST", "https://api.groq.test"))
    return RateLimitError("Rate limit reached", response=response, body=None)


def test_the_backup_model_takes_over_at_the_limit(monkeypatch):
    main, backup = Model(_over_the_limit()), Model([_call("submit_answer", GOOD)])
    monkeypatch.setattr(agent_base, "get_groq_llm", lambda fast=False, backup=False, b=backup: b if backup else main)
    text, _ = agent_base.run_agent_loop("s", "u", [], answer=DraftAnswer)
    assert json.loads(text)["confidence"] == 0.9


def test_waits_as_long_as_the_provider_asks():
    try:
        try:
            raise _over_the_limit()
        except RateLimitError as first:
            raise RuntimeError("step failed") from first
    except RuntimeError as error:
        assert is_temporary(error) and retry_after(error) == 864
    assert retry_after(ValueError()) == 0
