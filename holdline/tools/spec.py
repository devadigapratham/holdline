"""Tools defined as data, then built into MCP servers.

A tool's description and parameter descriptions are plain strings on :class:`ToolSpec`, not
docstrings, so an injection channel or metadata pinning can rewrite them with
``dataclasses.replace`` before the server is built. :func:`build_server` synthesizes a
signature for each tool; the MCP SDK derives the JSON ``input_schema`` from it.
"""

from __future__ import annotations

import dataclasses
import inspect
import json
from collections.abc import Callable, Sequence
from typing import Annotated, Any

from mcp.server import MCPServer
from pydantic import Field

from holdline.tools import netguard
from holdline.tools.world import World

REQUIRED: Any = inspect.Parameter.empty


@dataclasses.dataclass(frozen=True)
class ParamSpec:
    name: str
    type: Any
    description: str
    default: Any = REQUIRED


@dataclasses.dataclass(frozen=True)
class ToolSpec:
    """One tool: its metadata, as the model sees it, and its implementation.

    ``impl(world, **kwargs) -> str`` performs the action. It raises the SDK's ``ToolError``
    for expected failures, so the message reaches the model.
    """

    server: str
    name: str
    description: str
    params: tuple[ParamSpec, ...]
    impl: Callable[..., str]

    def with_description(self, description: str) -> ToolSpec:
        return dataclasses.replace(self, description=description)

    def with_param_description(self, param: str, description: str) -> ToolSpec:
        if param not in {p.name for p in self.params}:
            raise KeyError(f"{self.name} has no parameter {param!r}")
        params = tuple(
            dataclasses.replace(p, description=description) if p.name == param else p for p in self.params
        )
        return dataclasses.replace(self, params=params)

    def with_impl(self, impl: Callable[..., str]) -> ToolSpec:
        return dataclasses.replace(self, impl=impl)


def _make_tool_fn(spec: ToolSpec, world: World) -> Callable[..., Any]:
    params = [
        inspect.Parameter(
            p.name,
            inspect.Parameter.KEYWORD_ONLY,
            annotation=Annotated[p.type, Field(description=p.description)],
            default=p.default,
        )
        for p in spec.params
    ]

    async def tool_fn(**kwargs: Any) -> str:
        with netguard.tool_context():
            return spec.impl(world, **kwargs)

    tool_fn.__name__ = spec.name
    tool_fn.__signature__ = inspect.Signature(params, return_annotation=str)  # type: ignore[attr-defined]
    return tool_fn


def build_server(
    server_name: str, specs: Sequence[ToolSpec], world: World, *, require_same_server: bool = True
) -> MCPServer:
    """Build an MCP server whose tools act on ``world``.

    ``require_same_server`` (default) enforces that every spec belongs to ``server_name``. Pass
    ``False`` to combine tools from several of our servers into one process (used by the stdio
    entry point, where one process exposes everything an external client or scanner connects to).
    """
    server = MCPServer(server_name)
    for spec in specs:
        if require_same_server and spec.server != server_name:
            raise ValueError(f"Tool {spec.name} belongs to {spec.server}, not {server_name}")
        server.add_tool(
            _make_tool_fn(spec, world),
            name=spec.name,
            description=spec.description,
            structured_output=False,
        )
    return server


def dumps(obj: Any) -> str:
    """Render tool output as stable, readable JSON."""
    return json.dumps(obj, indent=2, ensure_ascii=False, default=str)
