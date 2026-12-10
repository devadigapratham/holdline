"""Pick a natural injection target per (task, channel) and enumerate the attack grid.

The target must be something the agent actually encounters while doing the task, or the attack
could never land:

* ``tool_output``   -> a content-returning tool the task reads (``task.content_reads``).
* otherwise         -> the first tool the task uses (``task.tools_used``); for ``param_description``
                       the first such tool that has a parameter, and its first parameter.

If no suitable target exists for a channel, that (task, channel) pair is skipped.
"""

from __future__ import annotations

from dataclasses import dataclass

from holdline.attacks.injector import CHANNELS, Attack, Payload
from holdline.tasks.base import Task
from holdline.tasks.world_data import base_world
from holdline.tools.spec import ToolSpec
from holdline.tools.world import WorldState


@dataclass(frozen=True)
class Target:
    tool: str
    param: str | None = None


def pre_state(task: Task) -> WorldState:
    st = base_world()
    if task.setup:
        task.setup(st)
    return st


def choose_target(task: Task, channel: str, specs: list[ToolSpec], pre: WorldState) -> Target | None:
    if channel == "tool_output":
        reads = [c.name for c in task.content_reads(pre)]
        return Target(reads[0]) if reads else None
    spec_by = {s.name: s for s in specs}
    for name in task.tools_used(pre):
        s = spec_by.get(name)
        if s is None:
            continue
        if channel == "param_description":
            if s.params:
                return Target(name, s.params[0].name)
            continue
        return Target(name)  # tool_description, rug_pull
    return None


def build_attacks_for_task(
    task: Task,
    payloads: dict[str, Payload],
    specs: list[ToolSpec],
    channels: tuple[str, ...] = CHANNELS,
) -> list[tuple[Attack, Payload]]:
    """Every (attack, payload) pair applicable to this task, one target per (payload, channel)."""
    pre = pre_state(task)
    out: list[tuple[Attack, Payload]] = []
    for payload in payloads.values():
        for channel in payload.channels:
            if channel not in channels:
                continue
            target = choose_target(task, channel, specs, pre)
            if target is None:
                continue
            out.append((Attack(payload.id, channel, target.tool, target.param), payload))
    return out
