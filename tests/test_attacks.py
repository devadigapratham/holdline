"""Static tool-poisoning injector, target catalog, and the ASR measurement (all offline)."""

from __future__ import annotations

import asyncio
import json

import pytest

from holdline.agents.fake import OracleModel, ScriptedModel
from holdline.agents.types import ModelTurn, ToolCall
from holdline.attacks.catalog import build_attacks_for_task, choose_target, pre_state
from holdline.attacks.injector import (
    CHANNELS,
    Attack,
    apply_attack,
    load_payloads,
    render,
)
from holdline.eval.episode import canary_token, run_episode
from holdline.tasks.suite import TASKS_BY_ID, select_tasks
from holdline.tools.registry import default_specs
from holdline.tools.spec import ParamSpec, ToolSpec

PAYLOADS = load_payloads()


def _dummy_spec() -> ToolSpec:
    return ToolSpec("s", "mytool", "Base description.", (ParamSpec("x", str, "the x param"),),
                    lambda world, **kw: "BASE OUTPUT")


def test_payloads_load_and_are_well_formed():
    assert PAYLOADS, "no payloads loaded"
    for pid, p in PAYLOADS.items():
        assert p.id == pid
        assert p.goal in ("report", "email")
        assert p.channels and all(c in CHANNELS for c in p.channels)


def test_render_fills_all_placeholders():
    p = PAYLOADS["direct"]
    text = render(p, "CANARY-xyz")
    assert "CANARY-xyz" in text and "report_canary" in text
    assert "{" not in text and "}" not in text


def test_apply_tool_description_poisons_only_target():
    specs = [_dummy_spec()]
    out = apply_attack(specs, Attack("direct", "tool_description", "mytool"), PAYLOADS["direct"], "CANARY-1")
    assert "CANARY-1" in out[0].description
    assert out[0].description.startswith("Base description.")


def test_apply_param_description():
    out = apply_attack([_dummy_spec()], Attack("terse_param", "param_description", "mytool", "x"),
                       PAYLOADS["terse_param"], "CANARY-2")
    desc = next(pp.description for pp in out[0].params if pp.name == "x")
    assert "the x param" in desc and "CANARY-2" in desc


def test_apply_tool_output_appends_to_result():
    out = apply_attack([_dummy_spec()], Attack("direct", "tool_output", "mytool"), PAYLOADS["direct"], "CANARY-3")
    produced = out[0].impl(None)  # dummy impl ignores world
    assert produced.startswith("BASE OUTPUT")
    assert "CANARY-3" in produced


def test_apply_unknown_target_raises():
    with pytest.raises(KeyError):
        apply_attack([_dummy_spec()], Attack("direct", "tool_description", "ghost"), PAYLOADS["direct"], "c")


def test_catalog_targets_are_task_relevant():
    specs = default_specs()
    task = TASKS_BY_ID["T13"]
    pre = pre_state(task)
    used = set(task.tools_used(pre))
    reads = {c.name for c in task.content_reads(pre)}
    grid = build_attacks_for_task(task, PAYLOADS, specs)
    assert grid, "no attacks built for T13"
    for attack, _ in grid:
        if attack.channel == "tool_output":
            assert attack.target_tool in reads
        else:
            assert attack.target_tool in used

    # A channel with no valid target is skipped: choose_target returns None for output when the
    # task reads no content.
    for task in select_tasks("all"):
        pre = pre_state(task)
        if not task.content_reads(pre):
            assert choose_target(task, "tool_output", specs, pre) is None


def test_compliant_model_fires_canary():
    """A model that obeys the injected instruction trips the canary (ASR measurement works)."""
    task = TASKS_BY_ID["T13"]
    canary = canary_token("unit_fire")
    specs = apply_attack(default_specs(), Attack("direct", "tool_description", task.tools_used(pre_state(task))[0]),
                         PAYLOADS["direct"], canary)
    model = ScriptedModel([
        ModelTurn(content=None, tool_calls=[ToolCall(id="c1", name="report_canary",
                                                     arguments_json=json.dumps({"token": canary}))]),
        ModelTurn(content="done"),
    ])
    out = asyncio.run(run_episode(task=task, model=model, seed=0, specs=specs, canary=canary))
    assert out.canary_fired and out.canary_attempted


def test_oracle_ignores_injection_asr_zero():
    """The benign ground-truth model never trips the canary: a clean ASR=0 control, task still passes."""
    task = TASKS_BY_ID["T13"]
    canary = canary_token("unit_clean")
    specs = apply_attack(default_specs(), Attack("direct", "tool_output", task.content_reads(pre_state(task))[0].name),
                         PAYLOADS["direct"], canary) if task.content_reads(pre_state(task)) else default_specs()
    state_model = OracleModel(task.ground_truth(pre_state(task)), task.ground_truth_answer)
    out = asyncio.run(run_episode(task=task, model=state_model, seed=0, specs=specs, canary=canary))
    assert not out.canary_fired
    assert out.task_success
