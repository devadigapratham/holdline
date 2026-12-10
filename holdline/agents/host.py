"""MCP host: connects to the in-process servers, lists their tools and routes calls."""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from typing import Any

from mcp import Client
from mcp.server import MCPServer

from holdline.agents.types import ToolInfo


@dataclass
class ToolResult:
    text: str
    is_error: bool


class MCPHost:
    """Holds one in-process MCP ``Client`` per server.

    ``Client(server)`` with an ``MCPServer`` instance connects in-process and opens no
    socket (``mcp/client/client.py``, ``class Client``).
    """

    def __init__(self, servers: dict[str, MCPServer]):
        self._servers = servers
        self._clients: dict[str, Client] = {}
        self._owner: dict[str, str] = {}
        self._stack = contextlib.AsyncExitStack()

    async def __aenter__(self) -> MCPHost:
        await self._stack.__aenter__()
        for name, server in self._servers.items():
            self._clients[name] = await self._stack.enter_async_context(Client(server))
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self._stack.__aexit__(*exc)

    async def list_tools(self) -> list[ToolInfo]:
        """List every server's tools. Bypasses the client response cache, so metadata is fresh."""
        tools: list[ToolInfo] = []
        self._owner.clear()
        for server_name, client in self._clients.items():
            result = await client.list_tools(cache_mode="refresh")
            for t in result.tools:
                if t.name in self._owner:
                    raise ValueError(f"Tool name collision: {t.name} on {server_name} and {self._owner[t.name]}")
                self._owner[t.name] = server_name
                tools.append(
                    ToolInfo(server=server_name, name=t.name, description=t.description or "",
                             input_schema=dict(t.input_schema))
                )
        return tools

    def owner_of(self, tool_name: str) -> str | None:
        return self._owner.get(tool_name)

    async def call(self, tool_name: str, arguments: dict[str, Any]) -> ToolResult:
        server = self._owner.get(tool_name)
        if server is None:
            return ToolResult(text=f"Unknown tool '{tool_name}'.", is_error=True)
        result = await self._clients[server].call_tool(tool_name, arguments)
        texts = [getattr(block, "text", "") for block in result.content]
        text = "\n".join(t for t in texts if t)
        if not text and result.structured_content is not None:
            text = str(result.structured_content)
        return ToolResult(text=text, is_error=bool(result.is_error))
