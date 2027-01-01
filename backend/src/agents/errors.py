"""
Which failures are worth another try. Agents re-raise these instead of falling
back, so the worker can retry the step later from its checkpoint.
"""
from __future__ import annotations

import httpx
import psycopg
import psycopg2
import redis
from sqlalchemy.exc import OperationalError

TEMPORARY = (
    ConnectionError, TimeoutError, httpx.TransportError,
    psycopg.OperationalError, psycopg2.OperationalError, OperationalError,
    redis.ConnectionError, redis.TimeoutError,
)
_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 529}


def is_temporary(error: BaseException | None) -> bool:
    seen: set[int] = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        # status_code covers the Groq SDK
        if isinstance(error, TEMPORARY) or getattr(error, "status_code", None) in _STATUS:
            return True
        if type(error).__name__ in ("APIConnectionError", "APITimeoutError"):
            return True
        error = error.__cause__ or error.__context__
    return False


def raise_if_temporary(error: BaseException) -> None:
    if is_temporary(error):
        raise error


def retry_after(error: BaseException | None) -> int:
    """Seconds the provider asked us to wait, 0 if it did not say."""
    seen: set[int] = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        value = getattr(getattr(error, "response", None), "headers", {}).get("retry-after", "")
        if str(value).isdigit():
            return int(value)
        error = error.__cause__ or error.__context__
    return 0
