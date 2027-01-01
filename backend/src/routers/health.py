"""
GET /health/live   — the process answers. Nothing else is checked.
GET /health/ready  — database, Redis and background worker. 503 if one fails.

Anyone sees only "ready" or "not ready". With the header
X-Health-Token: $HEALTH_TOKEN the answer also names each part and the commit.

The worker counts as alive while the scheduled sweep keeps completing, so this
also notices a stopped scheduler or a queue that no longer moves.
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import time

from fastapi import APIRouter, Header
from fastapi.responses import JSONResponse
from sqlalchemy import text

from src import db, jobs
from src.config import get_settings
from src.ratelimit import _redis

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/health", tags=["health"])

CACHE_SECONDS = 5  # a public address must not become a way to spend database or Redis quota
_cached: tuple[float, dict] | None = None


async def _database() -> bool:
    async with db.AsyncSessionLocal() as session:
        await session.execute(text("SELECT 1"))
    return True


async def _redis_up() -> bool:
    return bool(await _redis().ping())


async def _worker() -> bool:
    return bool(await _redis().exists(jobs.alive_key()))


async def _check(name: str, probe) -> bool:
    try:
        return await asyncio.wait_for(probe(), timeout=5)
    except Exception:
        logger.warning("[HEALTH] %s check failed", name, exc_info=True)
        return False


async def _checks() -> dict:
    global _cached
    if _cached and time.monotonic() - _cached[0] < CACHE_SECONDS:
        return _cached[1]
    names = ("database", "redis", "worker")
    results = await asyncio.gather(*(
        _check(name, probe) for name, probe in zip(names, (_database, _redis_up, _worker))
    ))
    checks = dict(zip(names, results))
    _cached = (time.monotonic(), checks)
    return checks


@router.get("/live")
async def live():
    return {"status": "ok"}


@router.get("/ready")
async def ready(x_health_token: str = Header(default="")):
    checks = await _checks()
    ok = all(checks.values())
    body: dict = {"status": "ready" if ok else "not ready"}
    settings = get_settings()
    if settings.health_token and hmac.compare_digest(
        x_health_token.encode(), settings.health_token.encode()
    ):
        body["checks"] = checks
        body["commit"] = settings.render_git_commit
    return JSONResponse(body, status_code=200 if ok else 503,
                        headers={"Cache-Control": "no-store"})
