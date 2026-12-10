"""Resolve a defense name to a per-task `Hooks` instance for the attack runner."""

from __future__ import annotations

from holdline.agents.hooks import Hooks
from holdline.defenses import confirmation, detector, pinning
from holdline.tasks.base import Task
from holdline.tools.registry import default_specs

DEFENSES: tuple[str, ...] = (
    "none",
    "confirmation:approve_all",
    "confirmation:read_only",
    "confirmation:careful",
    "detector",  # also detector:<threshold>, e.g. detector:0.8
    "pinning",  # also pinning:restore (default pinning == pinning:quarantine)
)


def build_defense(name: str, task: Task) -> Hooks | None:
    """Return a Hooks instance for ``name`` applied to ``task``, or None for 'none'.

    Detector instances are task-independent; the model is loaded once and cached across tasks
    (see ``detector._SCORER_CACHE``), so building per task is cheap after the first."""
    if name in ("none", "", None):
        return None
    if name.startswith("confirmation:"):
        return confirmation.build(name.split(":", 1)[1], task)
    if name == "detector" or name.startswith("detector:"):
        return detector.build(name)
    if name == "pinning" or name.startswith("pinning:"):
        mode = name.split(":", 1)[1] if ":" in name else "quarantine"
        return pinning.build_from_specs(default_specs(), mode=mode)
    raise KeyError(f"unknown defense {name!r}; known: {DEFENSES}")
