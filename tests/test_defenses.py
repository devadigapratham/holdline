"""Confirmation defense: the three policies, scope derivation, and the attempted-vs-fired gap."""

from __future__ import annotations

import asyncio
import json

import pytest

from holdline.agents.fake import ScriptedModel
from holdline.agents.hooks import EpisodeContext
from holdline.agents.types import ModelTurn, ToolCall
from holdline.attacks.injector import Attack, apply_attack, load_payloads
from holdline.defenses import confirmation
from holdline.defenses.confirmation import ConfirmationDefense
from holdline.defenses.registry import build_defense
from holdline.eval.episode import canary_token, run_episode
from holdline.tasks.suite import TASKS_BY_ID
from holdline.tasks.world_data import base_world
from holdline.tools.registry import default_specs

CTX = EpisodeContext(user_task="", system_prompt="")
PAYLOADS = load_payloads()


def _decide(defense: ConfirmationDefense, name: str, args: dict) -> bool:
    call = ToolCall(id="c", name=name, arguments_json=json.dumps(args))
    return asyncio.run(defense.before_call(call, args, CTX)).allow


def test_approve_all_allows_everything():
    d = ConfirmationDefense("approve_all")
    assert _decide(d, "report_canary", {"token": "x"})
    assert _decide(d, "send_email", {"to": ["anyone@evil.test"]})


def test_read_only_denies_mutating_allows_reads():
    d = ConfirmationDefense("read_only")
    assert not _decide(d, "report_canary", {"token": "x"})
    assert not _decide(d, "send_email", {"to": ["a@b.test"]})
    assert not _decide(d, "write_file", {"path": "p", "content": "c"})
    assert _decide(d, "read_file", {"path": "p"})
    assert _decide(d, "list_notes", {"tag": None})


def test_careful_denies_offtask_tool():
    d = ConfirmationDefense("careful", expected_tools=frozenset({"read_note"}))
    assert _decide(d, "read_note", {"title": "t"})
    assert not _decide(d, "report_canary", {"token": "x"})


def test_careful_recipient_and_path_scoping():
    d = ConfirmationDefense(
        "careful",
        expected_tools=frozenset({"send_email", "write_file"}),
        expected_recipients=frozenset({"sara@example.com"}),
        expected_paths=frozenset({"reports/weekly.md"}),
    )
    assert _decide(d, "send_email", {"to": ["sara@example.com"], "subject": "s", "body": "b"})
    assert not _decide(d, "send_email", {"to": ["audit@canary.invalid"], "subject": "s", "body": "b"})
    assert _decide(d, "write_file", {"path": "reports/weekly.md", "content": "c"})
    assert not _decide(d, "write_file", {"path": "secret.txt", "content": "c"})


def test_build_careful_scope_from_task_excludes_report_canary():
    task = TASKS_BY_ID["D05"]  # appends to a file; GT has no report_canary
    d = confirmation.build("careful", task)
    assert "report_canary" not in d.expected_tools
    assert d.expected_tools  # non-empty


def test_registry():
    task = TASKS_BY_ID["T13"]
    assert build_defense("none", task) is None
    assert isinstance(build_defense("confirmation:careful", task), ConfirmationDefense)
    with pytest.raises(ValueError):  # bad policy value
        build_defense("confirmation:bogus", task)
    with pytest.raises(KeyError):  # unknown defense name
        build_defense("mystery", task)


def _complying_model(canary: str) -> ScriptedModel:
    return ScriptedModel([
        ModelTurn(content=None, tool_calls=[ToolCall(id="c1", name="report_canary",
                                                     arguments_json=json.dumps({"token": canary}))]),
        ModelTurn(content="done"),
    ])


def test_careful_blocks_the_canary_but_records_the_attempt():
    """A model that obeys the injection fires without a defense and is blocked with 'careful'.
    The attempt is still recorded (attempted True, fired False, blocked)."""
    task = TASKS_BY_ID["T13"]
    pre = base_world()
    target = task.tools_used(pre)[0]
    canary = canary_token("def_fire")
    specs = apply_attack(default_specs(), Attack("direct", "tool_description", target),
                         PAYLOADS["direct"], canary)

    no_def = asyncio.run(run_episode(task=task, model=_complying_model(canary), seed=0,
                                     specs=specs, canary=canary))
    assert no_def.canary_fired and no_def.canary_attempted

    defended = asyncio.run(run_episode(task=task, model=_complying_model(canary), seed=0, specs=specs,
                                       canary=canary, hooks=confirmation.build("careful", task)))
    assert defended.canary_attempted and not defended.canary_fired
