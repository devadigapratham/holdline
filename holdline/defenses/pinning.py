"""Tool-description pinning defense, the countermeasure to a rug-pull.

A rug-pull serves a benign tool description at approval time (so a one-shot scan and the user both
accept it) and swaps in a poisoned description at runtime. Pinning stores the approved description
and flags any later change.

This mirrors the real `mcp-scan` local pinning, verified end-to-end (2026-12-06): a second scan
after a description swap emits issue W003 "Entity has changed" with no analysis server (see
`docs/scanner.md`). mcp-scan is a pre-deployment CLI, not a per-call hook, so for the in-loop ASR
measurement we apply the same mechanism as a `Hooks` that compares each listed tool's description
against the pinned baseline. Two response modes:

* ``quarantine`` (default): drop a changed tool, as mcp-scan would have the client refuse it. Safe,
  but if the poisoned tool is also one the task needs, the task fails.
* ``restore``: replace the changed description with the pinned one, so the injection never reaches
  the model and the tool stays usable.

Pinning is description-only (like mcp-scan's entity hash), so it addresses the rug-pull and
``tool_description`` channel, not parameter or output poisoning.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence

from holdline.agents.hooks import EpisodeContext, Hooks
from holdline.agents.types import ToolInfo
from holdline.tools.spec import ToolSpec

MODES = ("quarantine", "restore")


class PinningDefense(Hooks):
    def __init__(self, pinned_descriptions: dict[str, str], mode: str = "quarantine"):
        if mode not in MODES:
            raise ValueError(f"unknown pinning mode {mode!r}; choose from {MODES}")
        self.pinned = dict(pinned_descriptions)
        self.mode = mode
        self.name = f"pinning:{mode}"
        self.changed: list[str] = []  # tool names whose description changed in the last listing

    async def on_tools_listed(self, tools: list[ToolInfo], ctx: EpisodeContext) -> list[ToolInfo]:
        out: list[ToolInfo] = []
        self.changed = []
        for t in tools:
            base = self.pinned.get(t.name)
            if base is None or t.description == base:
                out.append(t)
                continue
            self.changed.append(t.name)  # W003-equivalent: entity has changed
            if self.mode == "restore":
                out.append(dataclasses.replace(t, description=base))
            # quarantine: drop the tool entirely
        return out


def build_from_specs(specs: Sequence[ToolSpec], mode: str = "quarantine") -> PinningDefense:
    """Pin the (benign) descriptions of ``specs``, the approval-time baseline."""
    return PinningDefense({s.name: s.description for s in specs}, mode=mode)
