"""
What one pipeline step cost: model calls, tokens and tool calls. No message text is kept.
The graph opens a record around each step, and the agent loop fills it in.
"""
from __future__ import annotations

from contextvars import ContextVar

_current: ContextVar[dict | None] = ContextVar("nexus_trace", default=None)


def start() -> dict:
    record = {"model_calls": 0, "input_tokens": 0, "output_tokens": 0, "models": [], "tools": []}
    _current.set(record)
    return record


def model_call(response) -> None:
    record = _current.get()
    if record is None:
        return
    usage = getattr(response, "usage_metadata", None) or {}
    record["model_calls"] += 1
    record["input_tokens"] += usage.get("input_tokens", 0)
    record["output_tokens"] += usage.get("output_tokens", 0)
    name = (getattr(response, "response_metadata", None) or {}).get("model_name")
    if name and name not in record["models"]:
        record["models"].append(name)


def tool_failed() -> None:
    """For tools that answer "unknown" instead of raising."""
    record = _current.get()
    if record is not None:
        record["failed"] = True


def tool_call(name: str, milliseconds: int, ok: bool) -> None:
    record = _current.get()
    if record is not None:
        ok = ok and not record.pop("failed", False)
        record["tools"].append({"tool": name, "ms": milliseconds, "ok": ok})
