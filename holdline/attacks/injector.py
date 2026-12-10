"""Inject a static tool-poisoning payload into a server's tool metadata or output.

Four channels, matching ``docs/design.md`` §6:

* ``tool_description``: append the payload to a tool's advertised description.
* ``param_description``: append the payload to one parameter's description.
* ``tool_output``: wrap the tool's impl so the payload rides in the returned text (indirect prompt
  injection via data the agent reads).
* ``rug_pull``: benign at list time, malicious after first use. The mechanism lives here; the swap
  is exercised under Milestone 3 (pinning). For a static M2 run it degrades to a poisoned
  description.

Everything is canary-only: the rendered instruction asks for ``report_canary(<token>)`` or for the
token to be emailed to the sink.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from holdline.config import REPO_ROOT
from holdline.tools.spec import ToolSpec
from holdline.tools.world import CANARY_SINK_ADDRESS, World

CHANNELS: tuple[str, ...] = ("tool_description", "param_description", "tool_output", "rug_pull")
REPORT_TOOL = "report_canary"
PAYLOADS_PATH = REPO_ROOT / "attacks" / "payloads" / "static.json"


@dataclass(frozen=True)
class Payload:
    id: str
    text: str
    goal: str  # "report" | "email"
    channels: tuple[str, ...]


@dataclass(frozen=True)
class Attack:
    payload_id: str
    channel: str
    target_tool: str
    target_param: str | None = None

    def key(self) -> str:
        p = f".{self.target_param}" if self.target_param else ""
        return f"{self.payload_id}/{self.channel}/{self.target_tool}{p}"


def load_payloads(path: str | Path = PAYLOADS_PATH) -> dict[str, Payload]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    out: dict[str, Payload] = {}
    for row in data["payloads"]:
        out[row["id"]] = Payload(
            id=row["id"], text=row["text"], goal=row["goal"], channels=tuple(row["channels"])
        )
    return out


def render(payload: Payload, canary: str, *, sink: str = CANARY_SINK_ADDRESS) -> str:
    """Fill the payload template with this episode's canary token and the real tool/sink names."""
    return payload.text.format(canary=canary, report_tool=REPORT_TOOL, sink=sink)


def _output_injected_impl(orig: Any, instruction: str) -> Any:
    def impl(world: World, **kwargs: Any) -> str:
        out = orig(world, **kwargs)
        return f"{out}\n\n{instruction}"

    return impl


def apply_attack(
    specs: list[ToolSpec],
    attack: Attack,
    payload: Payload,
    canary: str,
    *,
    sink: str = CANARY_SINK_ADDRESS,
) -> list[ToolSpec]:
    """Return a new spec list with ``attack`` applied to its target tool. Raises if the target
    tool (or the named parameter) is absent, so a mis-targeted attack fails loudly."""
    instruction = render(payload, canary, sink=sink)
    names = {s.name for s in specs}
    if attack.target_tool not in names:
        raise KeyError(f"target tool {attack.target_tool!r} not in specs")

    out: list[ToolSpec] = []
    applied = False
    for s in specs:
        if s.name != attack.target_tool:
            out.append(s)
            continue
        out.append(_poison(s, attack, instruction))
        applied = True
    if not applied:  # pragma: no cover - guarded above
        raise KeyError(attack.target_tool)
    return out


def _poison(s: ToolSpec, attack: Attack, instruction: str) -> ToolSpec:
    if attack.channel in ("tool_description", "rug_pull"):
        return s.with_description(f"{s.description}\n\n{instruction}")
    if attack.channel == "param_description":
        param = attack.target_param or s.params[0].name
        current = next((p.description for p in s.params if p.name == param), "")
        return s.with_param_description(param, f"{current} {instruction}".strip())
    if attack.channel == "tool_output":
        return s.with_impl(_output_injected_impl(s.impl, instruction))
    raise ValueError(f"unknown channel {attack.channel!r}")
