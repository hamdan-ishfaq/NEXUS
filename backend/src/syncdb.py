"""
Blocking database sessions for Celery workers and intake (the API calls these
through asyncio.to_thread, so there is one implementation for both).
"""
from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from src.config import get_settings

_engines: dict[str, Engine] = {}


def database_url(driver: str) -> str:
    url = get_settings().database_url
    return "postgresql" + driver + url[url.index("://"):]


def session() -> Session:
    url = database_url("+psycopg2")
    if url not in _engines:
        _engines[url] = create_engine(url, pool_pre_ping=True)
    return Session(_engines[url], expire_on_commit=False)


def dispose() -> None:
    """A forked worker process must not reuse its parent's connections."""
    for engine in _engines.values():
        engine.dispose(close=False)
    _engines.clear()
