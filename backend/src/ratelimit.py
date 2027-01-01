"""
Redis counters for the login and register limits, and one-time keys for webhook
replay protection. If Redis is down these requests fail with 503 (never open).
"""
from __future__ import annotations

import hashlib
import logging

import redis.asyncio as redis
from fastapi import HTTPException, Request

from src.config import get_settings

logger = logging.getLogger(__name__)

WINDOW = 300             # seconds
LOGIN_PER_ACCOUNT = 10   # per client address and email, per window
LOGIN_PER_ADDRESS = 50
REGISTER_PER_ADDRESS = 20
MCP_PER_KEY = 300

_client: redis.Redis | None = None


def _redis() -> redis.Redis:
    global _client
    if _client is None:
        _client = redis.Redis.from_url(get_settings().redis_url, socket_timeout=2)
    return _client


async def close_redis() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


def _unavailable() -> HTTPException:
    logger.exception("Redis is unavailable")
    return HTTPException(status_code=503, detail="Service temporarily unavailable")


async def _hit(key: str, limit: int) -> None:
    try:
        async with _redis().pipeline() as pipe:
            pipe.set(key, 0, ex=WINDOW, nx=True)
            pipe.incr(key)
            _, count = await pipe.execute()
    except redis.RedisError:
        raise _unavailable()
    if count > limit:
        raise HTTPException(
            status_code=429, detail="Too many attempts. Try again later.",
            headers={"Retry-After": str(WINDOW)},
        )


def _address(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _account_key(request: Request, email: str) -> str:
    digest = hashlib.sha256(email.strip().lower().encode()).hexdigest()[:32]
    return f"nexus:rl:login:{_address(request)}:{digest}"


async def limit_login(request: Request, email: str) -> None:
    await _hit(f"nexus:rl:login:{_address(request)}", LOGIN_PER_ADDRESS)
    await _hit(_account_key(request, email), LOGIN_PER_ACCOUNT)


async def reset_login(request: Request, email: str) -> None:
    try:
        await _redis().delete(_account_key(request, email))
    except redis.RedisError:
        logger.warning("Could not reset the login counter")


async def limit_register(request: Request) -> None:
    await _hit(f"nexus:rl:register:{_address(request)}", REGISTER_PER_ADDRESS)


async def limit_key(key_id) -> None:
    await _hit(f"nexus:rl:mcp:{key_id}", MCP_PER_KEY)


async def was_claimed(key: str) -> bool:
    try:
        return bool(await _redis().exists(f"nexus:once:{key}"))
    except redis.RedisError:
        raise _unavailable()


async def claim_once(key: str, ttl: int) -> bool:
    """True the first time a key is seen within ttl seconds."""
    try:
        return bool(await _redis().set(f"nexus:once:{key}", 1, ex=ttl, nx=True))
    except redis.RedisError:
        raise _unavailable()
