"""
The start page repeats the routing rules in frontend/src/lib/routing.js. Both
sides are checked against the same fixture file, so they cannot drift apart.
"""
import json
from pathlib import Path

import pytest

from src.agents import routing

FIXTURES = json.loads(
    (Path(__file__).parent / "fixtures" / "routing_cases.json").read_text(encoding="utf-8")
)


def test_constants_match():
    assert sorted(routing.AUTO_CATEGORIES) == FIXTURES["auto_categories"]
    assert routing.AUTO_SCORE_THRESHOLD == FIXTURES["auto_score_threshold"]
    assert routing.WOULD_AUTO_PREFIX == FIXTURES["would_auto_prefix"]


@pytest.mark.parametrize("case", FIXTURES["cases"], ids=lambda case: case["name"])
def test_case(case):
    assert routing.decide_route(case["state"]) == (case["route"], case["reason"])
