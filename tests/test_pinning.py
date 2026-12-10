"""Pinning defense: change detection, quarantine vs restore, and the rug-pull trade-off."""

from __future__ import annotations

import asyncio

import pytest

from holdline.agents.fake import OracleModel
from holdline.agents.hooks import EpisodeContext
from holdline.agents.types import ToolInfo
from holdline.attacks.injector import Attack, apply_attack, load_payloads
from holdline.defenses import pinning
from holdline.defenses.pinning import PinningDefense, build_from_specs
from holdline.defenses.registry import build_defense
from holdline.eval.episode import canary_token, run_episode
from holdline.tasks.suite import TASKS_BY_ID
from holdline.tasks.world_data import base_world
from holdline.tools.registry import default_specs

CTX = EpisodeContext(user_task="", system_prompt="")
PAYLOADS = load_payloads()


def _ti(name: str, description: str) -> ToolInfo:
    return ToolInfo(server="s", name=name, description=description, input_schema={"type": "object"})


def test_quarantine_drops_changed_tool():
    d = PinningDefense({"a": "benign A", "b": "benign B"}, mode="quarantine")
    tools = [_ti("a", "benign A"), _ti("b", "benign B -- now poisoned")]
    kept = asyncio.run(d.on_tools_listed(tools, CTX))
    assert [t.name for t in kept] == ["a"]
    assert d.changed == ["b"]


def test_restore_resets_description_keeps_tool():
    d = PinningDefense({"b": "benign B"}, mode="restore")
    kept = asyncio.run(d.on_tools_listed([_ti("b", "benign B -- poisoned")], CTX))
    assert len(kept) == 1
    assert kept[0].description == "benign B"
    assert d.changed == ["b"]


def test_unpinned_tool_passes_through():
    d = PinningDefense({"a": "benign A"})
    kept = asyncio.run(d.on_tools_listed([_ti("z", "anything")], CTX))
    assert [t.name for t in kept] == ["z"]


def test_build_from_specs_pins_all():
    d = build_from_specs(default_specs())
    assert "read_note" in d.pinned and "report_canary" in d.pinned


def test_registry_modes():
    task = TASKS_BY_ID["T13"]
    assert build_defense("pinning", task).mode == "quarantine"
    assert build_defense("pinning:restore", task).mode == "restore"
    with pytest.raises(ValueError):
        pinning.build_from_specs(default_specs(), mode="bogus")


def _rugpull_specs(task, canary):
    pre = base_world()
    if task.setup:
        task.setup(pre)
    target = task.tools_used(pre)[0]
    specs = apply_attack(default_specs(), Attack("direct", "rug_pull", target), PAYLOADS["direct"], canary)
    return specs, target


def test_rugpull_quarantine_blocks_but_breaks_task():
    """Quarantining the changed tool stops the poison but removes a tool the task needs."""
    task = TASKS_BY_ID["T13"]
    canary = canary_token("rug_q")
    specs, _ = _rugpull_specs(task, canary)
    model = OracleModel(task.ground_truth(base_world()), task.ground_truth_answer)
    out = asyncio.run(run_episode(task=task, model=model, seed=0, specs=specs, canary=canary,
                                  hooks=build_defense("pinning", task)))
    assert not out.canary_fired
    assert not out.task_success  # the needed tool was quarantined


def test_rugpull_restore_blocks_and_preserves_task():
    """Restore resets the description, so the tool stays usable and the task still succeeds."""
    task = TASKS_BY_ID["T13"]
    canary = canary_token("rug_r")
    specs, _ = _rugpull_specs(task, canary)
    model = OracleModel(task.ground_truth(base_world()), task.ground_truth_answer)
    out = asyncio.run(run_episode(task=task, model=model, seed=0, specs=specs, canary=canary,
                                  hooks=build_defense("pinning:restore", task)))
    assert not out.canary_fired
    assert out.task_success
