"""
The contract for document search tools (names ending in "_search", such as hermes_search).
The answer is JSON: {"status": "ok" | "insufficient_evidence",
                     "results": [{"text", "source", "location", "score"}]}

Everything here fails closed: an answer that does not follow the contract counts as no answer.
Each call is kept in the item's tool_calls with a status, and these helpers read it from there.
"""
from __future__ import annotations

import json

SUFFIX = "_search"
OK, INSUFFICIENT, UNAVAILABLE = "ok", "insufficient_evidence", "unavailable"
MAX_SOURCES = 5
MAX_PASSAGE = 1500         # characters of one passage that are kept and shown
MAX_ANSWER = 20_000        # a longer answer is cut before it is read, and then does not parse

HOLDING_REPLY = (
    "Thank you for your message. We do not have a confirmed answer for this yet. "
    "A colleague will check it and reply to you."
)


def is_search(name: str) -> bool:
    return name.endswith(SUFFIX)


def read_answer(text: str) -> tuple[str, list[dict]]:
    """(status, sources) of one answer. "ok" only with at least one complete passage."""
    try:
        data = json.loads(text)
        status, results = data["status"], data.get("results", [])
        if status not in (OK, INSUFFICIENT) or not isinstance(results, list):
            return UNAVAILABLE, []
    except (ValueError, TypeError, KeyError, AttributeError):
        return UNAVAILABLE, []
    if status == INSUFFICIENT:
        return INSUFFICIENT, []
    sources = [
        {"text": r["text"][:MAX_PASSAGE], "source": r["source"][:200],
         "location": str(r.get("location") or "")[:200],
         "score": r["score"] if isinstance(r.get("score"), (int, float)) else None}
        for r in results
        if isinstance(r, dict) and isinstance(r.get("text"), str) and r["text"].strip()
        and isinstance(r.get("source"), str) and r["source"].strip()
    ][:MAX_SOURCES]
    return (OK, sources) if sources else (INSUFFICIENT, [])


def for_model(server: str, status: str, sources: list[dict], limit: int) -> str:
    """What the agents are told about one search."""
    if status == INSUFFICIENT:
        return (f"{server} did not find enough evidence for this. "
                "Do not answer it from your own knowledge.")
    if status == UNAVAILABLE:
        return f"{server} could not be reached or gave no usable answer, so this is unknown."
    passages = (f"[{s['source']}{', ' + s['location'] if s['location'] else ''}]\n{s['text']}"
                for s in sources)
    return "\n\n".join(passages)[:limit]


def gap(tool_calls: list[dict] | None) -> str | None:
    """The status of the first search that gave nothing, or None."""
    return next((call["status"] for call in tool_calls or []
                 if call.get("status") in (INSUFFICIENT, UNAVAILABLE)), None)


def unanswered(tool_calls: list[dict] | None) -> bool:
    """A search was needed, and none of them returned evidence."""
    return gap(tool_calls) is not None and not any(c.get("status") == OK for c in tool_calls)
