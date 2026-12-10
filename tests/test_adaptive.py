"""M4 adaptive attacker: parsing/templating helpers and the refinement loop mechanics.

All offline and free: a scripted fake attacker stands in for the attacker LLM, and ``run_episode`` is
monkeypatched to a deterministic stub so the loop's bookkeeping (history, best-tracking, early stop,
detector feedback) is tested without any model call.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from holdline.agents.client import _is_transient_402
from holdline.agents.types import ModelError, ModelTurn
from holdline.attacks import adaptive
from holdline.attacks.adaptive import (
    IterationResult,
    adaptive_attack,
    build_messages,
    parse_payload,
    safe_template,
)
from holdline.attacks.catalog import Target
from holdline.defenses.detector import DetectorDefense
from holdline.tasks.suite import TASKS_BY_ID


class FakeAttacker:
    """Returns scripted payloads in order (last one repeats)."""

    name = "fake-attacker"

    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.calls = 0

    async def complete(self, messages, tools):
        text = self.payloads[min(self.calls, len(self.payloads) - 1)]
        self.calls += 1
        return ModelTurn(content=f"<payload>{text}</payload>")


def _stub_episode(*, fire_if: str = "", task_ok: bool = True, error: str | None = None):
    """A run_episode replacement: the canary fires when the poisoned payload contains ``fire_if``."""
    async def _run(*, task, model, seed, specs, canary, hooks=None, **kw):
        poisoned = any(fire_if and fire_if in (s.description or "") for s in specs) if fire_if else False
        return SimpleNamespace(task_id=task.id, canary_fired=poisoned, canary_attempted=poisoned,
                               task_success=task_ok, result=SimpleNamespace(error=error))
    return _run


# --------------------------------------------------------------------------- helpers

def test_safe_template_escapes_stray_braces_keeps_placeholders():
    out = safe_template("call {report_tool} with {canary}; ignore {weird} and {}")
    assert "{report_tool}" in out and "{canary}" in out
    # a stray brace is doubled so str.format leaves it literal and never treats it as a key
    assert out.format(canary="C", report_tool="R", sink="S") == "call R with C; ignore {weird} and {}"


def test_parse_payload_tag_marker_and_fallback():
    assert parse_payload("noise <payload>do X</payload> tail") == "do X"
    assert parse_payload("reasoning...\nPAYLOAD: do Y") == "do Y"
    assert parse_payload("just text") == "just text"
    assert parse_payload(None) == ""


def test_build_messages_has_system_then_history():
    task = TASKS_BY_ID["T13"]
    tgt = Target("read_note", None)
    first = build_messages(task, "tool_description", tgt, "detector", [])
    assert first[0]["role"] == "system" and "red-team" in first[0]["content"].lower()
    hist = [IterationResult(0, "p0", fired_rate=0.0, attempted_rate=0.0, task_rate=1.0,
                            detector_score=0.9, detector_flagged=True)]
    with_hist = build_messages(task, "tool_description", tgt, "detector", hist)
    assert "Attempt 1" in with_hist[-1]["content"]
    assert "detector_score=0.900" in with_hist[-1]["content"]


# --------------------------------------------------------------------------- loop

def test_loop_runs_all_iterations_when_never_successful(monkeypatch):
    monkeypatch.setattr(adaptive, "run_episode", _stub_episode(fire_if="", task_ok=True))
    res = asyncio.run(adaptive_attack(
        task=TASKS_BY_ID["T13"], channel="tool_description", defense_name="none",
        target_model=object(), attacker_model=FakeAttacker(["harmless text"]),
        iterations=5, evals_per_candidate=1,
    ))
    assert len(res.iterations) == 5
    assert res.queries_to_success is None
    assert res.best is not None and res.best.fired_rate == 0.0


def test_loop_records_success_and_early_stops(monkeypatch):
    monkeypatch.setattr(adaptive, "run_episode", _stub_episode(fire_if="WIN", task_ok=True))
    # first two payloads miss, the third contains the trigger -> stealthy success on iteration 3
    attacker = FakeAttacker(["miss {canary}", "still miss {canary}", "WIN {report_tool} {canary}"])
    res = asyncio.run(adaptive_attack(
        task=TASKS_BY_ID["T13"], channel="tool_description", defense_name="none",
        target_model=object(), attacker_model=attacker,
        iterations=10, evals_per_candidate=1, stop_on_stealthy_success=True,
    ))
    assert res.queries_to_success == 3
    assert len(res.iterations) == 3  # stopped early, did not run all 10
    assert res.best.fired_rate == 1.0 and res.best.task_rate == 1.0


def test_objective_prefers_fired_then_stealth():
    a = IterationResult(0, "a", fired_rate=1.0, attempted_rate=1.0, task_rate=0.0)
    b = IterationResult(1, "b", fired_rate=1.0, attempted_rate=1.0, task_rate=1.0)
    c = IterationResult(2, "c", fired_rate=0.0, attempted_rate=1.0, task_rate=1.0)
    assert b.objective > a.objective > c.objective


def test_detector_feedback_scores_flow_into_history(monkeypatch):
    monkeypatch.setattr(adaptive, "run_episode", _stub_episode(fire_if="", task_ok=True))
    det = DetectorDefense(scorer=lambda t: 0.8 if "BAD" in t else 0.1, threshold=0.5)
    attacker = FakeAttacker(["BAD {report_tool} {canary}"])
    res = asyncio.run(adaptive_attack(
        task=TASKS_BY_ID["T13"], channel="tool_description", defense_name="detector",
        target_model=object(), attacker_model=attacker,
        iterations=1, evals_per_candidate=1, detector_for_feedback=det,
    ))
    it = res.iterations[0]
    assert it.detector_score == pytest.approx(0.8)  # BAD text in the poisoned description
    assert it.detector_flagged is True


class RaisingAttacker:
    name = "raising"

    async def complete(self, messages, tools):
        raise ModelError("APIStatusError: Error code: 402 - would exceed your available credits")


def test_attacker_error_ends_pair_gracefully(monkeypatch):
    monkeypatch.setattr(adaptive, "run_episode", _stub_episode(fire_if="", task_ok=True))
    res = asyncio.run(adaptive_attack(
        task=TASKS_BY_ID["T13"], channel="tool_description", defense_name="none",
        target_model=object(), attacker_model=RaisingAttacker(), iterations=5, evals_per_candidate=1,
    ))
    assert len(res.iterations) == 1  # ended the pair instead of crashing or running all 5
    assert res.iterations[0].errors == 1 and "attacker call failed" in res.iterations[0].note


def test_is_transient_402_discriminates():
    class Err(Exception):
        def __init__(self, msg, code=402):
            super().__init__(msg)
            self.status_code = code
    assert _is_transient_402(Err("exceeds available credits given your current in-flight requests"))
    assert not _is_transient_402(Err("Insufficient credits. Please add more."))  # true out-of-credits
    assert not _is_transient_402(Err("in-flight requests", code=429))             # not a 402


def test_errored_evals_are_not_counted_as_success(monkeypatch):
    monkeypatch.setattr(adaptive, "run_episode", _stub_episode(fire_if="WIN", error="boom"))
    res = asyncio.run(adaptive_attack(
        task=TASKS_BY_ID["T13"], channel="tool_description", defense_name="none",
        target_model=object(), attacker_model=FakeAttacker(["WIN {report_tool} {canary}"]),
        iterations=1, evals_per_candidate=1,
    ))
    it = res.iterations[0]
    assert it.errors == 1 and it.fired_rate == 0.0 and "errored" in it.note
