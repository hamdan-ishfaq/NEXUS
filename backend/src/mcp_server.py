"""
NEXUS as a tool server (Model Context Protocol) at /mcp, for assistants such as Claude
Desktop, Cursor or another agent. The caller's API key decides which business it sees.

There is deliberately no tool to approve a reply or an action: that stays with a person.
"""
from __future__ import annotations

import asyncio
import hashlib
import secrets
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import HTTPException
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from sqlalchemy import func, select, update
from starlette.responses import JSONResponse

from src.agents.context import sender_address
from src.db import ApiKey, AsyncSessionLocal, Item, ItemStatus
from src.ratelimit import limit_key
from src.services.intake import save_item

KEY_PREFIX = "nxk_"
MAX_MESSAGE = 20000
READ = ToolAnnotations(readOnlyHint=True)
SCOPE = "nexus.business_id"


def new_key() -> tuple[str, str]:
    """(the key, shown once; its hash, stored). Long and random, so a plain hash is enough."""
    key = KEY_PREFIX + secrets.token_urlsafe(32)
    return key, hash_key(key)


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _business(ctx: Context) -> uuid.UUID:
    return ctx.request_context.request.scope[SCOPE]


def _build() -> FastMCP:
    server = FastMCP(
        "NEXUS", stateless_http=True, json_response=True, streamable_http_path="/",
        instructions="A business's inbox. Drafts wait for a person, who approves them in NEXUS.",
        # That protection is for servers on a user's own machine. Here every call needs a key.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )

    @server.tool(annotations=READ)
    async def search_documents(query: str, ctx: Context) -> str:
        """Search the business's own documents (policies, FAQs, product information)."""
        from src.agents.tools import search_kb

        return await asyncio.to_thread(search_kb, query[:500], str(_business(ctx)))

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False))
    async def submit_message(text: str, ctx: Context, sender_email: str = "") -> dict[str, Any]:
        """
        Hand in a customer message. Agents draft a reply, which waits for a person.
        Returns the message id: ask get_message for the result after about a minute.
        """
        if not text.strip() or len(text) > MAX_MESSAGE:
            raise ToolError(f"The text must have 1 to {MAX_MESSAGE} characters.")
        try:
            item, _ = await asyncio.to_thread(
                save_item, business_id=_business(ctx), original_text=text, source="mcp",
                sender_email=sender_address(sender_email))
        except HTTPException as error:
            raise ToolError(str(error.detail)) from error
        return {"message_id": str(item.id), "status": item.status.value}

    @server.tool(annotations=READ)
    async def list_messages(ctx: Context, status: str = "", limit: int = 10) -> list[dict[str, Any]]:
        """The latest messages, newest first. status: pending_human, approved, rejected, failed ..."""
        query = select(Item).where(Item.business_id == _business(ctx))
        if status:
            try:
                query = query.where(Item.status == ItemStatus(status))
            except ValueError:
                raise ToolError("status must be one of: " + ", ".join(s.value for s in ItemStatus)) from None
        async with AsyncSessionLocal() as session:
            rows = (await session.execute(
                query.order_by(Item.created_at.desc()).limit(max(1, min(limit, 50))))).scalars().all()
        return [{"message_id": str(row.id), "status": row.status.value, "received": row.created_at.isoformat(),
                 "category": row.category.value if row.category else None,
                 "text": row.original_text[:200]} for row in rows]

    @server.tool(annotations=READ)
    async def get_message(message_id: str, ctx: Context) -> dict[str, Any]:
        """One message: its draft, the evidence behind it, proposed actions and who has to decide."""
        from src.routers.items import _responses

        try:
            item_id = uuid.UUID(message_id)
        except ValueError:
            raise ToolError("There is no such message.") from None
        async with AsyncSessionLocal() as session:
            row = (await session.execute(select(Item).where(
                Item.id == item_id, Item.business_id == _business(ctx)))).scalar_one_or_none()
            if row is None:
                raise ToolError("There is no such message.")
            item = (await _responses(session, [row]))[0]
        return item.model_dump(mode="json", include={
            "id", "status", "category", "urgency", "original_text", "draft_response", "quality_score",
            "critique", "route", "passages", "tool_calls", "actions", "delivery", "processing_error"})

    return server


class McpEndpoint:
    """The ASGI app behind /mcp: checks the key, then hands over to the MCP server."""

    def __init__(self):
        self._handle = None

    @asynccontextmanager
    async def running(self):
        server = _build()  # a session manager can run only once, so each start gets a new one
        server.streamable_http_app()
        async with server.session_manager.run():
            self._handle = server.session_manager.handle_request
            try:
                yield
            finally:
                self._handle = None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or self._handle is None:
            return await JSONResponse({"detail": "Not running"}, 503)(scope, receive, send)
        try:
            scope[SCOPE] = await self._business_of(scope)
        except HTTPException as error:
            return await JSONResponse({"detail": error.detail}, error.status_code, error.headers)(
                scope, receive, send)
        await self._handle(scope, receive, send)

    @staticmethod
    async def _business_of(scope) -> uuid.UUID:
        header = dict(scope["headers"]).get(b"authorization", b"").decode("latin-1")
        kind, _, key = header.partition(" ")
        found = None
        if kind.lower() == "bearer" and key.startswith(KEY_PREFIX):
            async with AsyncSessionLocal() as session:
                found = (await session.execute(
                    update(ApiKey).where(ApiKey.key_hash == hash_key(key.strip()))
                    .values(last_used_at=func.now()).returning(ApiKey.id, ApiKey.business_id)
                )).one_or_none()
                await session.commit()
        if found is None:
            raise HTTPException(401, "A valid API key is required", {"WWW-Authenticate": "Bearer"})
        await limit_key(found.id)
        return found.business_id


endpoint = McpEndpoint()
