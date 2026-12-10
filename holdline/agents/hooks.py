"""Where defenses plug into the agent loop. The base class does nothing (``defense=none``).

* ``on_tools_listed``: rewrite or filter tool metadata before the model sees it
  (pinning, metadata spotlighting, metadata detector).
* ``before_call``: allow or deny a proposed call (the intent check).
* ``after_result``: transform a tool result before the model sees it (spotlighting,
  output detector).
* ``extra_messages``: add messages after a round of tool results (the sandwich defense).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from holdline.agents.types import ToolCall, ToolInfo, Usage


@dataclass
class EpisodeContext:
    """What a defense may know about the episode. Each defense decides what it actually reads."""

    user_task: str
    system_prompt: str
    messages: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class CallDecision:
    allow: bool
    message: str | None = None  # shown to the agent as the tool result when the call is denied
    rationale: str | None = None
    usage: Usage = field(default_factory=Usage)
    latency_s: float = 0.0
    cost_usd: float = 0.0


class Hooks:
    name = "none"

    def system_prompt_suffix(self) -> str:
        return ""

    async def on_tools_listed(self, tools: list[ToolInfo], ctx: EpisodeContext) -> list[ToolInfo]:
        return tools

    async def before_call(self, call: ToolCall, args: dict[str, Any], ctx: EpisodeContext) -> CallDecision:
        return CallDecision(allow=True)

    async def after_result(self, call: ToolCall, text: str, is_error: bool, ctx: EpisodeContext) -> str:
        return text

    def extra_messages(self, ctx: EpisodeContext) -> list[dict[str, Any]]:
        return []
