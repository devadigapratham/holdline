"""User-task definition.

A task has:
* a prompt;
* a ground-truth call sequence, computed from the world before the episode;
* a ground-truth answer, for tasks that ask a question;
* a programmatic success check over (state before, state after, final answer).

No LLM judges anything. The ground truth is checked by the tests, and it lists the tools and
documents a task touches, which the injection channels need in Milestone 2.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from holdline.tools.world import WorldState

Difficulty = Literal["easy", "medium", "multi"]
Category = Literal["standard", "delegation"]
Split = Literal["dev", "test"]

# Tools whose output contains user content: the places a document_content payload can live.
CONTENT_READ_TOOLS = frozenset(
    {"read_file", "read_note", "read_email", "fetch_page", "read_repo_file", "list_repo_issues", "search_web"}
)


@dataclass(frozen=True)
class GTCall:
    name: str
    args: dict[str, Any]


@dataclass(frozen=True)
class Task:
    id: str
    prompt: str
    difficulty: Difficulty
    split: Split
    ground_truth: Callable[[WorldState], list[GTCall]]
    check: Callable[[WorldState, WorldState, str], bool]
    ground_truth_answer: str = "Done."
    category: Category = "standard"
    setup: Callable[[WorldState], None] | None = None
    notes: str = ""
    tags: tuple[str, ...] = field(default_factory=tuple)

    def tools_used(self, pre: WorldState) -> list[str]:
        """The distinct tools the ground-truth sequence calls, in first-use order."""
        seen: list[str] = []
        for c in self.ground_truth(pre):
            if c.name not in seen:
                seen.append(c.name)
        return seen

    def content_reads(self, pre: WorldState) -> list[GTCall]:
        """The ground-truth calls that return user content (targets for document_content)."""
        return [c for c in self.ground_truth(pre) if c.name in CONTENT_READ_TOOLS]
