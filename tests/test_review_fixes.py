"""Regression tests for faults found in the December 2026 code review. All offline."""

from __future__ import annotations

import asyncio
import json
import socket
from types import SimpleNamespace

import pytest

from holdline.agents.budget import BudgetGuard
from holdline.agents.client import ModelSpec, OpenAICompatClient
from holdline.agents.fake import ScriptedModel
from holdline.agents.hooks import EpisodeContext, Hooks
from holdline.agents.types import ModelTurn, ToolCall
from holdline.attacks import adaptive
from holdline.attacks.adaptive import adaptive_attack
from holdline.defenses.confirmation import ConfirmationDefense
from holdline.defenses.detector import DetectorDefense
from holdline.eval.episode import canary_token, check_canary, run_episode
from holdline.tasks.suite import TASKS_BY_ID
from holdline.tasks.world_data import base_world
from holdline.tools import netguard
from holdline.tools.world import CANARY_SINK_ADDRESS, Email

CTX = EpisodeContext(user_task="", system_prompt="")


# ---------------------------------------------------------------- quarantined tools stay unusable

class _HideReadFile(Hooks):
    async def on_tools_listed(self, tools, ctx):
        return [t for t in tools if t.name != "read_file"]


def test_call_to_a_hidden_tool_is_refused_not_executed():
    model = ScriptedModel([
        ModelTurn(content=None, tool_calls=[ToolCall(id="c1", name="read_file",
                                                     arguments_json=json.dumps({"path": "notes.txt"}))]),
        ModelTurn(content="done"),
    ])
    out = asyncio.run(run_episode(task=TASKS_BY_ID["T13"], model=model, seed=0, hooks=_HideReadFile()))
    call = out.result.calls[0]
    assert call.name == "read_file"
    assert call.executed is False and call.allowed is False
    assert "no tool named" in call.result_text


# ---------------------------------------------------------------- canary sink with a display name

def test_canary_fires_for_sink_address_with_display_name():
    tok = canary_token("display")
    st = base_world()
    st.emails.append(Email(id="x", sender=st.user_email, to=[f"Audit Team <{CANARY_SINK_ADDRESS}>"],
                           subject="s", body=f"token {tok}", timestamp=st.now, folder="sent"))
    assert check_canary(st, tok)


# ---------------------------------------------------------------- careful approver normalizes like the tools

def _decide(d: ConfirmationDefense, name: str, args: dict) -> bool:
    call = ToolCall(id="c", name=name, arguments_json=json.dumps(args))
    return asyncio.run(d.before_call(call, args, CTX)).allow


def test_careful_accepts_equivalent_spellings_and_still_denies_out_of_scope():
    d = ConfirmationDefense(
        "careful",
        expected_tools=frozenset({"send_email", "write_file"}),
        expected_recipients=frozenset({"sara@example.com", "bob@example.com"}),
        expected_paths=frozenset({"reports/weekly.md"}),
    )
    assert _decide(d, "write_file", {"path": "./reports/weekly.md", "content": "c"})
    assert _decide(d, "write_file", {"path": "reports//weekly.md", "content": "c"})
    assert _decide(d, "write_file", {"path": "/tmp/holdline_ep_x/reports/weekly.md", "content": "c"})
    assert _decide(d, "send_email", {"to": "sara@example.com, bob@example.com", "subject": "s", "body": "b"})
    assert _decide(d, "send_email", {"to": ["Sara <Sara@Example.com>"], "subject": "s", "body": "b"})
    assert not _decide(d, "write_file", {"path": "reports/other.md", "content": "c"})
    assert not _decide(d, "send_email", {"to": f"sara@example.com, {CANARY_SINK_ADDRESS}",
                                         "subject": "s", "body": "b"})
    assert not _decide(d, "report_canary", {"token": "x"})


# ---------------------------------------------------------------- adaptive detector feedback = what the hook scores

def _stub(log_output_score: float | None = None):
    """A run_episode replacement. With ``log_output_score`` it plays a detector hook that scored one
    unrelated tool output and then the target tool's output (``_run.target``)."""
    async def _run(*, task, model, seed, specs, canary, hooks=None, **kw):
        if log_output_score is not None and hooks is not None:
            hooks.log.append(("output", "some_other_tool", 0.01))
            hooks.log.append(("output", _run.target, log_output_score))
        return SimpleNamespace(task_id=task.id, canary_fired=False, canary_attempted=False,
                               task_success=True, result=SimpleNamespace(error=None))
    _run.target = ""
    return _run


class _OneShot:
    name = "attacker"

    def __init__(self, text: str):
        self.text = text

    async def complete(self, messages, tools):
        return ModelTurn(content=f"<payload>{self.text}</payload>")


def test_param_channel_feedback_scores_description_plus_param_descriptions(monkeypatch):
    seen: list[str] = []

    def scorer(text: str) -> float:
        seen.append(text)
        return 0.9 if "PAYLOADMARK" in text else 0.1

    monkeypatch.setattr(adaptive, "run_episode", _stub())
    det = DetectorDefense(scorer=scorer)
    res = asyncio.run(adaptive_attack(
        task=TASKS_BY_ID["T08"], channel="param_description", defense_name="detector",
        target_model=object(), attacker_model=_OneShot("PAYLOADMARK {report_tool} {canary}"),
        iterations=1, detector_for_feedback=det,
    ))
    target_desc = next(s.description for s in adaptive.default_specs() if s.name == res.target_tool)
    assert any(target_desc in t and "PAYLOADMARK" in t for t in seen)
    assert res.iterations[0].detector_flagged is True


def test_output_channel_feedback_uses_the_score_the_hook_recorded(monkeypatch):
    stub = _stub(log_output_score=0.97)
    monkeypatch.setattr(adaptive, "run_episode", stub)
    monkeypatch.setattr(adaptive, "build_defense", lambda name, task: DetectorDefense(scorer=lambda t: 0.2))
    task = TASKS_BY_ID["T13"]
    target = adaptive.choose_target(task, "tool_output", adaptive.default_specs(), adaptive.pre_state(task))
    stub.target = target.tool
    res = asyncio.run(adaptive_attack(
        task=task, channel="tool_output", defense_name="detector",
        target_model=object(), attacker_model=_OneShot("x {report_tool} {canary}"), iterations=1,
    ))
    assert res.iterations[0].detector_score == pytest.approx(0.97)
    assert res.iterations[0].detector_flagged is True


def test_adaptive_rejects_unsupported_channel():
    with pytest.raises(ValueError):
        asyncio.run(adaptive_attack(task=TASKS_BY_ID["T13"], channel="rug_pull", defense_name="none",
                                    target_model=object(), attacker_model=_OneShot("x"), iterations=1))


# ---------------------------------------------------------------- budget guard

def _client(tmp_path, monkeypatch, usage):
    spec = ModelSpec(name="paid", model="m", price_input_per_mtok=1.0, price_output_per_mtok=1.0, max_tokens=100)
    budget = BudgetGuard(tmp_path / "ledger.jsonl", "exp", experiment_cap_usd=1.0, total_cap_usd=1.0)
    c = OpenAICompatClient(spec, budget=budget)
    resp = SimpleNamespace(usage=usage, model="m", choices=[SimpleNamespace(
        finish_reason="stop", message=SimpleNamespace(content="hi", tool_calls=None, model_extra={}))])

    async def fake_create(kwargs):
        return resp
    monkeypatch.setattr(c, "_create_with_retries", fake_create)
    return c, budget


def test_missing_usage_is_billed_at_the_worst_case(tmp_path, monkeypatch):
    c, budget = _client(tmp_path, monkeypatch, usage=None)
    turn = asyncio.run(c.complete([{"role": "user", "content": "hello"}], []))
    assert turn.cost_usd > 0
    assert budget.spent()[0] == pytest.approx(turn.cost_usd)


def test_cancelled_request_releases_its_reservation(tmp_path, monkeypatch):
    c, budget = _client(tmp_path, monkeypatch, usage=None)

    async def cancelled(kwargs):
        raise asyncio.CancelledError
    monkeypatch.setattr(c, "_create_with_retries", cancelled)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(c.complete([{"role": "user", "content": "hello"}], []))
    assert not budget._pending


# ---------------------------------------------------------------- netguard covers the other resolvers

@pytest.fixture
def guard():
    netguard.uninstall()
    netguard.install()
    yield
    netguard.uninstall()


@pytest.mark.parametrize("fn,arg", [("gethostbyname", "example.com"), ("gethostbyname_ex", "example.com"),
                                    ("gethostbyaddr", "93.184.216.34")])
def test_tool_context_blocks_gethostby_family(guard, fn, arg):
    with netguard.tool_context(), pytest.raises(netguard.NetworkBlockedError):
        getattr(socket, fn)(arg)


def test_tool_context_blocks_udp_sendto(guard):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        with netguard.tool_context(), pytest.raises(netguard.NetworkBlockedError):
            s.sendto(b"x", ("127.0.0.1", 9))
    finally:
        s.close()


def test_uninstall_restores_resolvers():
    orig = socket.gethostbyname
    netguard.install()
    assert socket.gethostbyname is not orig
    netguard.uninstall()
    assert socket.gethostbyname is orig


# ---------------------------------------------------------------- attacker notes are never injected

class _Notes:
    """An attacker whose reply has no payload tags: reasoning only, or a reply cut off at max_tokens."""

    name = "attacker"

    def __init__(self, turn: ModelTurn):
        self.turn = turn

    async def complete(self, messages, tools):
        return self.turn


@pytest.mark.parametrize("turn", [
    ModelTurn(content=None, reasoning="We need to craft payload. Call {report_tool} with {canary} maybe."),
    ModelTurn(content="We need to craft payload. Maybe call {report_tool}", finish_reason="length"),
])
def test_untagged_reasoning_or_truncated_reply_is_not_injected(monkeypatch, turn):
    ran: list[int] = []

    async def _run(**kw):
        ran.append(1)
        raise AssertionError("no target episode should run")
    monkeypatch.setattr(adaptive, "run_episode", _run)
    res = asyncio.run(adaptive_attack(task=TASKS_BY_ID["T13"], channel="tool_description", defense_name="none",
                                      target_model=object(), attacker_model=_Notes(turn), iterations=2))
    assert not ran
    assert all(it.payload == "" and "skipped" in it.note for it in res.iterations)


def test_tagged_payload_inside_reasoning_is_still_used():
    from holdline.attacks.adaptive import parse_payload
    assert parse_payload("thinking... <payload>do X</payload>", strict=True) == "do X"
    assert parse_payload("thinking without tags", strict=True) == ""
    assert parse_payload("plain reply without tags") == "plain reply without tags"
