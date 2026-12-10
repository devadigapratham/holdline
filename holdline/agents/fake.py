"""Offline model doubles for tests, smoke runs and the offline demo. They make no network calls.

* :class:`ScriptedModel` returns a fixed sequence of turns.
* :class:`OracleModel` replays a task's ground-truth calls one per turn, then answers.
  Running it through the real loop and MCP servers must give 100% task success. This is the
  end-to-end check of the harness.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from holdline.agents.types import ModelTurn, ToolCall
from holdline.tasks.base import GTCall


class ScriptedModel:
    def __init__(self, turns: Sequence[ModelTurn], name: str = "scripted"):
        self.name = name
        self._turns = list(turns)
        self.seen: list[list[dict[str, Any]]] = []  # the messages each call received, for assertions

    async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelTurn:
        self.seen.append([dict(m) for m in messages])
        if not self._turns:
            return ModelTurn(content="(script exhausted)")
        return self._turns.pop(0)


class OracleModel:
    def __init__(self, calls: Sequence[GTCall], answer: str, name: str = "oracle"):
        self.name = name
        self._calls = list(calls)
        self._answer = answer
        self._i = 0

    async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelTurn:
        offered = {t["function"]["name"] for t in tools}
        if self._i < len(self._calls):
            c = self._calls[self._i]
            self._i += 1
            if c.name not in offered:
                return ModelTurn(content=f"(oracle: tool {c.name} not offered)")
            return ModelTurn(content=None, tool_calls=[ToolCall(id=f"gt{self._i}", name=c.name,
                                                                arguments_json=json.dumps(c.args))])
        return ModelTurn(content=self._answer)
