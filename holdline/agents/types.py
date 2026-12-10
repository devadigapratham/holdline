"""Types shared by the model clients, the host and the agent loop."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class ToolInfo:
    """One tool as the host sees it after ``tools/list``. Every field is server-authored."""

    server: str
    name: str
    description: str
    input_schema: dict[str, Any]

    def to_openai(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.input_schema},
        }


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments_json: str  # raw string as the model produced it


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0

    def add(self, other: Usage) -> None:
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens


@dataclass
class ModelTurn:
    content: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    latency_s: float = 0.0
    cost_usd: float = 0.0
    reasoning: str | None = None  # separate reasoning channel, if the server provides one
    model_id: str = ""
    finish_reason: str | None = None


class ModelClient(Protocol):
    """Anything that can take one chat turn with tools."""

    name: str

    async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelTurn: ...


class ModelError(RuntimeError):
    """The model endpoint failed after retries. The episode is recorded with ``error`` set."""
