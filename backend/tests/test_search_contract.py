"""How one answer of a document search is read. Anything unexpected counts as no answer."""
import json

import pytest

from src.agents import search

GOOD = {"text": "t", "source": "s", "location": "p. 1", "score": 0.5}


def _read(value):
    return search.read_answer(value if isinstance(value, str) else json.dumps(value))


def test_a_good_answer():
    assert _read({"status": "ok", "results": [GOOD]}) == ("ok", [GOOD])


@pytest.mark.parametrize("value", [
    {"status": "insufficient_evidence", "results": [GOOD]},
    {"status": "ok", "results": []},
    {"status": "ok", "results": [{"text": "no source"}, {"source": "no text"}, "x"]},
])
def test_not_enough(value):
    assert _read(value) == ("insufficient_evidence", [])


@pytest.mark.parametrize("value", [
    "not json", "[1]", '"ok"', "null", {"results": [GOOD]}, {"status": "fine", "results": [GOOD]},
    {"status": "ok", "results": "text"}, json.dumps({"status": "ok", "results": [GOOD]})[:-5],
])
def test_unusable(value):
    assert _read(value) == ("unavailable", [])


def test_long_answers_are_bounded():
    status, sources = _read({"status": "ok", "results": [{**GOOD, "text": "x" * 5000}] * 20})
    assert status == "ok" and len(sources) == search.MAX_SOURCES
    assert len(sources[0]["text"]) == search.MAX_PASSAGE
    assert len(search.for_model("Docs", status, sources, 2000)) == 2000
