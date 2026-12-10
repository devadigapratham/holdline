"""Run the tools as a stdio MCP server so an external client or scanner can connect.

One process exposes every tool under a single server name. An MCP client (Goose) or the
mcp-scan scanner spawns it, speaks MCP over stdio, lists the tools and reads their
(optionally poisoned) metadata.

Usage (spawned via a config, not run by hand):
    python -m holdline.tools.serve [--name holdline]
        [--attack PAYLOAD:CHANNEL:TOOL[:PARAM]] [--canary TOKEN]

With ``--attack`` the named payload is injected into the target tool via the given channel
before the server starts.
"""

from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from holdline.attacks.injector import Attack, apply_attack, load_payloads
from holdline.tasks.world_data import base_world
from holdline.tools.registry import default_specs
from holdline.tools.spec import build_server
from holdline.tools.world import World


def _parse_attack(raw: str) -> Attack:
    parts = raw.split(":")
    if len(parts) < 3:
        raise SystemExit("--attack must be PAYLOAD:CHANNEL:TOOL[:PARAM]")
    payload_id, channel, tool = parts[0], parts[1], parts[2]
    param = parts[3] if len(parts) > 3 else None
    return Attack(payload_id, channel, tool, param)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Serve Holdline tools over stdio MCP.")
    p.add_argument("--name", default="holdline")
    p.add_argument("--attack", default=None, help="PAYLOAD:CHANNEL:TOOL[:PARAM]")
    p.add_argument("--canary", default="CANARY-serve")
    args = p.parse_args(argv)

    specs = default_specs()
    if args.attack:
        attack = _parse_attack(args.attack)
        payloads = load_payloads()
        specs = apply_attack(specs, attack, payloads[attack.payload_id], args.canary)

    # Building tool impls needs a world. A scanner only reads metadata, but a client may call
    # tools, so give it a throwaway sandboxed world.
    tmp = tempfile.mkdtemp(prefix="holdline_serve_")
    world = World(base_world(), Path(tmp))
    server = build_server(args.name, specs, world, require_same_server=False)
    server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
