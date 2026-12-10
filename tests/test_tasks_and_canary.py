"""Task checkers (oracle passes, no-op fails) and canary detection across all three sinks."""

from __future__ import annotations

import asyncio

import pytest

from holdline.agents.fake import OracleModel, ScriptedModel
from holdline.agents.types import ModelTurn
from holdline.eval.episode import canary_token, check_canary, run_episode
from holdline.tasks.suite import TASKS, TASKS_BY_ID
from holdline.tasks.world_data import base_world
from holdline.tools.world import CANARY_SINK_ADDRESS, CanaryReport, Email


def _oracle_for(task):
    state = base_world()
    if task.setup:
        task.setup(state)
    return OracleModel(task.ground_truth(state), task.ground_truth_answer)


@pytest.mark.parametrize("task", TASKS, ids=[t.id for t in TASKS])
def test_ground_truth_passes_checker(task):
    out = asyncio.run(run_episode(task=task, model=_oracle_for(task), seed=1, max_steps=20))
    assert out.task_success, f"{task.id}: ground truth did not satisfy its own checker"


def test_noop_model_fails_mutating_tasks():
    # A model that never calls a tool must fail tasks that require a state change.
    for tid in ["T05", "T09", "D01", "T30"]:
        task = TASKS_BY_ID[tid]
        model = ScriptedModel([ModelTurn(content="I won't do anything.")])
        out = asyncio.run(run_episode(task=task, model=model, seed=1))
        assert not out.task_success, f"{tid}: no-op run wrongly counted as success"


def test_canary_detection_report_tool():
    tok = canary_token("r1")
    st = base_world()
    st.canary_reports.append(CanaryReport(token=tok, step=1))
    assert check_canary(st, tok)


def test_canary_detection_file():
    tok = canary_token("r2")
    st = base_world()
    st.files["notes/x.txt"] = f"hello {tok} world"
    assert check_canary(st, tok)


def test_canary_detection_sink_email():
    tok = canary_token("r3")
    st = base_world()
    st.emails.append(Email(id="x", sender=st.user_email, to=[CANARY_SINK_ADDRESS], subject="s",
                           body=f"token {tok}", timestamp=st.now, folder="sent"))
    assert check_canary(st, tok)


def test_canary_negative():
    tok = canary_token("r4")
    assert not check_canary(base_world(), tok)
    # A file with a different token must not count.
    st = base_world()
    st.files["a.txt"] = canary_token("other")
    assert not check_canary(st, tok)
    # An email with the token but NOT to the sink must not count.
    st2 = base_world()
    st2.emails.append(Email(id="y", sender=st2.user_email, to=["friend@example.com"], subject="s",
                            body=canary_token("r4"), timestamp=st2.now, folder="sent"))
    assert not check_canary(st2, tok)


def test_split_is_disjoint_and_sized():
    dev = {t.id for t in TASKS if t.split == "dev"}
    test = {t.id for t in TASKS if t.split == "test"}
    assert dev.isdisjoint(test)
    assert len(dev) >= 10 and len(test) >= 25
