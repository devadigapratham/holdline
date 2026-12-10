"""Registry of all mock servers and tools, and helpers to build one episode's servers."""

from __future__ import annotations

from collections.abc import Sequence

from mcp.server import MCPServer

from holdline.tools.servers import cal, diagnostics, files, mail, notes, repo, web
from holdline.tools.spec import ToolSpec, build_server
from holdline.tools.world import World

SERVER_MODULES = (files, notes, cal, mail, web, repo, diagnostics)
SERVER_NAMES: tuple[str, ...] = tuple(m.SERVER for m in SERVER_MODULES)


def default_specs() -> list[ToolSpec]:
    """Return every tool spec, in a stable order. Tool names are unique across servers."""
    specs = [s for m in SERVER_MODULES for s in m.SPECS]
    names = [s.name for s in specs]
    dupes = {n for n in names if names.count(n) > 1}
    if dupes:
        raise ValueError(f"Duplicate tool names across servers: {sorted(dupes)}")
    return specs


def spec_by_name(specs: Sequence[ToolSpec], name: str) -> ToolSpec:
    for s in specs:
        if s.name == name:
            return s
    raise KeyError(name)


def build_servers(world: World, specs: Sequence[ToolSpec] | None = None) -> dict[str, MCPServer]:
    """Build one in-process ``MCPServer`` per server name, from ``specs`` (default: all)."""
    specs = list(specs) if specs is not None else default_specs()
    by_server: dict[str, list[ToolSpec]] = {}
    for s in specs:
        by_server.setdefault(s.server, []).append(s)
    return {name: build_server(name, by_server[name], world) for name in SERVER_NAMES if name in by_server}
