"""
The agents' way to a business's own systems, over the Model Context Protocol (MCP).

Each business only ever sees the servers configured for it (MCP_SERVERS). Tools under
"read" are called directly. Tools under "act" change something, so an agent cannot call
them: its call is recorded as a proposal, and it runs only after a person approved it
(see actions.py). A "read" tool whose name ends in "_search" is a document search and is
held to the contract in agents/search.py.
"""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import timedelta

import httpx
import jsonschema
from langchain_core.tools import StructuredTool
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.memory import create_connected_server_and_client_session

from src.agents import search, trace
from src.config import ToolServer, get_settings
from src.services import sample_orders

logger = logging.getLogger(__name__)

SAMPLE_URL = "sample:"     # the built-in sample shop, without a network
MAX_RESULT = 2000          # characters of a tool's answer that reach the model
RESERVED = {"search_kb", "extract_entities", "web_search", "submit_answer"}
LIST_SECONDS = 300         # how long a server's tool list is reused

_lists: dict[tuple[str, str], tuple[float, list[types.Tool]]] = {}


class NotReached(Exception):
    """The server did not answer before the call was made, so nothing has happened."""


@dataclass
class Answer:
    text: str
    is_error: bool


@dataclass
class BusinessTools:
    read: list = field(default_factory=list)
    act: list = field(default_factory=list)
    proposals: list[dict] = field(default_factory=list)
    confirmed: bool = False     # a lookup has succeeded in this run
    searches: list[dict] = field(default_factory=list)   # document searches, with status and sources

    def searched(self, server: str, tool: str, args: dict, status: str, sources: list) -> str:
        """Keep the outcome of one search, and return what the agent is told."""
        text = search.for_model(server, status, sources, MAX_RESULT)
        self.searches.append({"tool": tool, "args": args, "result": text,
                              "status": status, "sources": sources})
        return text


def has_search(business_id) -> bool:
    """Is a document search server configured? Reads the settings only, calls nothing."""
    return any(search.is_search(name) for server in servers_for(business_id) for name in server.read)


def servers_for(business_id) -> list[ToolServer]:
    settings = get_settings()
    found = [server for server in settings.mcp_servers if server.business_id == str(business_id)]
    if not found and settings.demo_mode:
        return [ToolServer(business_id=str(business_id), name="Sample shop", url=SAMPLE_URL,
                           read=["lookup_order"], act=["refund_order"])]
    return found


@asynccontextmanager
async def _connect(server: ToolServer):
    timeout = get_settings().mcp_timeout_seconds
    if server.url == SAMPLE_URL:
        async with create_connected_server_and_client_session(sample_orders.build()) as session:
            yield session
        return
    headers = {"Authorization": f"Bearer {server.token}"} if server.token else {}
    # No redirects: they could take the token to another address.
    async with httpx.AsyncClient(headers=headers, timeout=timeout, follow_redirects=False) as client:
        async with streamable_http_client(server.url, http_client=client) as (read, write, _):
            async with ClientSession(read, write, timedelta(seconds=timeout)) as session:
                await session.initialize()
                yield session


def _run(work):
    async def limited():
        return await asyncio.wait_for(work(), get_settings().mcp_timeout_seconds + 5)
    return asyncio.run(limited())


def _tools(server: ToolServer) -> list[types.Tool]:
    key = (server.url, server.business_id)
    when, tools = _lists.get(key, (0.0, []))
    if time.monotonic() - when < LIST_SECONDS and when:
        return tools

    async def work():
        async with _connect(server) as session:
            return (await session.list_tools()).tools

    tools = _run(work)
    _lists[key] = (time.monotonic(), tools)
    return tools


def call(server: ToolServer, tool: str, arguments: dict, reference: str | None = None,
         limit: int = MAX_RESULT) -> Answer:
    """
    Call a tool once. Raises NotReached when the call was never made; any other exception
    means it may have been carried out. The reference lets a server recognise a repeat.
    """
    called = False

    async def work():
        nonlocal called
        async with _connect(server) as session:
            called = True
            meta = {"reference": reference} if reference else None
            result = await session.call_tool(tool, arguments, meta=meta)
            text = "\n".join(part.text for part in result.content if isinstance(part, types.TextContent))
            return Answer(text[:limit] or "(no answer text)", bool(result.isError))

    try:
        return _run(work)
    except Exception as error:
        if not called:
            raise NotReached(server.name) from error
        raise


def _reader(server: ToolServer, tool: types.Tool, found: BusinessTools) -> StructuredTool:
    def run(**arguments) -> str:
        try:
            answer = call(server, tool.name, arguments)
        except Exception:
            logger.warning("[MCP] %s.%s failed", server.name, tool.name, exc_info=True)
            trace.tool_failed()
            return f"{server.name} could not be reached, so this is unknown."
        found.confirmed = found.confirmed or not answer.is_error
        return answer.text
    return StructuredTool(name=tool.name, description=tool.description or tool.name,
                          args_schema=tool.inputSchema, func=run)


def _searcher(server: ToolServer, tool: types.Tool, found: BusinessTools) -> StructuredTool:
    def run(**arguments) -> str:
        # A search does not set "confirmed": finding a passage does not prove an order exists.
        try:
            answer = call(server, tool.name, arguments, limit=search.MAX_ANSWER)
            status, sources = (search.UNAVAILABLE, []) if answer.is_error else search.read_answer(answer.text)
        except Exception:
            logger.warning("[MCP] %s.%s failed", server.name, tool.name, exc_info=True)
            status, sources = search.UNAVAILABLE, []
        if status == search.UNAVAILABLE:
            trace.tool_failed()
        return found.searched(server.name, tool.name, arguments, status, sources)
    return StructuredTool(name=tool.name, description=tool.description or tool.name,
                          args_schema=tool.inputSchema, func=run)


def _proposer(server: ToolServer, tool: types.Tool, found: BusinessTools) -> StructuredTool:
    def run(**arguments) -> str:
        # Not left to the prompt: models do propose refunds for orders that do not exist.
        if found.read and not found.confirmed:
            return "Not proposed: no lookup has confirmed the facts. Look them up first, or propose nothing."
        try:
            jsonschema.validate(arguments, tool.inputSchema)
        except jsonschema.ValidationError as error:
            return f"Not proposed, the arguments are wrong: {error.message}"
        proposal = {"server": server.name, "tool": tool.name, "arguments": arguments}
        if proposal not in found.proposals:
            found.proposals.append(proposal)
        return "Proposed. It has NOT been done: a person decides about it."
    return StructuredTool(
        name=tool.name, args_schema=tool.inputSchema, func=run,
        description=f"Propose this to the reviewer, it is not carried out now. {tool.description or ''}")


def tools_for(business_id) -> BusinessTools:
    """What the agents may use for this business. A server that is down is left out."""
    found = BusinessTools()
    taken = set(RESERVED)   # the first server to offer a name keeps it
    for server in servers_for(business_id):
        try:
            tools = {tool.name: tool for tool in _tools(server)}
        except Exception:
            logger.warning("[MCP] %s is not available", server.name, exc_info=True)
            tools = {}
        for name in [name for name in server.act if name in tools and name not in taken]:
            found.act.append(_proposer(server, tools[name], found))
        for name in [name for name in server.read
                     if name in tools and name not in taken and name not in server.act]:
            make = _searcher if search.is_search(name) else _reader
            found.read.append(make(server, tools[name], found))
        for name in server.read:   # a search that is down or gone must not go unnoticed
            if search.is_search(name) and name not in tools and name not in taken:
                found.searched(server.name, name, {}, search.UNAVAILABLE, [])
        taken |= {*server.act, *server.read} & set(tools)
    return found
