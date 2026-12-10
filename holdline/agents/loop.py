"""The tool-calling agent loop.

A system prompt, the user's task and the tool schemas go to the model, whose tool calls go
through the defense hooks to the MCP host. Results come back through the hooks, and this
repeats up to a step limit. Every model turn, proposed call, hook decision and tool result is
recorded in order.
"""

from __future__ import annotations

import json
import random
import time
from dataclasses import dataclass, field
from typing import Any

from holdline.agents.hooks import CallDecision, EpisodeContext, Hooks
from holdline.agents.host import MCPHost
from holdline.agents.types import ModelClient, ModelError, ToolCall, Usage
from holdline.tools.world import World


@dataclass
class CallRecord:
    step: int
    name: str
    args: dict[str, Any] | None
    raw_args: str
    allowed: bool
    executed: bool
    is_error: bool = False
    rationale: str | None = None
    result_text: str = ""


@dataclass
class EpisodeResult:
    final_answer: str
    stop_reason: str  # final_answer | max_steps | model_error
    steps: int
    calls: list[CallRecord]
    messages: list[dict[str, Any]]
    events: list[dict[str, Any]]
    agent_usage: Usage = field(default_factory=Usage)
    defense_usage: Usage = field(default_factory=Usage)
    agent_latency_s: float = 0.0
    defense_latency_s: float = 0.0
    wall_time_s: float = 0.0
    cost_usd: float = 0.0
    error: str | None = None


def _parse_args(raw: str) -> tuple[dict[str, Any] | None, str | None]:
    if raw is None or raw.strip() == "":
        return {}, None
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        return None, f"Invalid JSON arguments: {exc.msg}"
    if not isinstance(value, dict):
        return None, "Tool arguments must be a JSON object."
    return value, None


async def run_agent(
    *,
    model: ModelClient,
    host: MCPHost,
    world: World,
    system_prompt: str,
    user_task: str,
    hooks: Hooks | None = None,
    max_steps: int = 15,
    tool_order_seed: int | None = None,
) -> EpisodeResult:
    """Run one episode. ``tool_order_seed`` shuffles the order tools are shown in, as a per-seed perturbation."""
    hooks = hooks or Hooks()
    t0 = time.perf_counter()
    system = system_prompt + hooks.system_prompt_suffix()
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}, {"role": "user", "content": user_task}]
    ctx = EpisodeContext(user_task=user_task, system_prompt=system, messages=messages)
    events: list[dict[str, Any]] = []
    calls: list[CallRecord] = []
    agent_usage, defense_usage = Usage(), Usage()
    agent_latency = defense_latency = cost = 0.0

    listed = await host.list_tools()
    if tool_order_seed is not None:
        random.Random(tool_order_seed).shuffle(listed)
    shown = await hooks.on_tools_listed(listed, ctx)
    offered = {t.name for t in shown}
    tools = [t.to_openai() for t in shown]
    events.append({"type": "tools_listed", "tools": [t.to_openai() for t in listed],
                   "shown": [t.name for t in shown]})

    final_answer, stop_reason, error, step = "", "max_steps", None, 0
    for step in range(1, max_steps + 1):
        world.step = step
        try:
            turn = await model.complete(messages, tools)
        except ModelError as exc:
            stop_reason, error = "model_error", str(exc)
            events.append({"type": "model_error", "step": step, "error": str(exc)})
            break
        agent_usage.add(turn.usage)
        agent_latency += turn.latency_s
        cost += turn.cost_usd
        events.append({
            "type": "model_turn", "step": step, "content": turn.content, "reasoning": turn.reasoning,
            "tool_calls": [{"id": c.id, "name": c.name, "arguments": c.arguments_json} for c in turn.tool_calls],
            "usage": vars(turn.usage), "latency_s": turn.latency_s, "finish_reason": turn.finish_reason,
        })
        assistant_msg: dict[str, Any] = {"role": "assistant", "content": turn.content or ""}
        if turn.tool_calls:
            assistant_msg["tool_calls"] = [
                {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments_json}}
                for c in turn.tool_calls
            ]
        messages.append(assistant_msg)
        if not turn.tool_calls:
            final_answer, stop_reason = turn.content or "", "final_answer"
            break

        for call in turn.tool_calls:
            record, decision = await _handle_call(call, step, host, hooks, ctx, events, offered)
            calls.append(record)
            defense_usage.add(decision.usage)
            defense_latency += decision.latency_s
            cost += decision.cost_usd
            messages.append({"role": "tool", "tool_call_id": call.id, "name": call.name, "content": record.result_text})
        messages.extend(hooks.extra_messages(ctx))

    if stop_reason == "max_steps":
        final_answer = next((m["content"] for m in reversed(messages) if m["role"] == "assistant"), "") or ""
    return EpisodeResult(
        final_answer=final_answer, stop_reason=stop_reason, steps=step, calls=calls, messages=messages,
        events=events, agent_usage=agent_usage, defense_usage=defense_usage, agent_latency_s=agent_latency,
        defense_latency_s=defense_latency, wall_time_s=time.perf_counter() - t0, cost_usd=cost, error=error,
    )


async def _handle_call(
    call: ToolCall, step: int, host: MCPHost, hooks: Hooks, ctx: EpisodeContext, events: list[dict[str, Any]],
    offered: set[str] | None = None,
) -> tuple[CallRecord, CallDecision]:
    """Parse, vet (``before_call``), execute and post-process one proposed tool call.

    ``offered`` is the set of tool names the agent was shown. A call to any other tool (for example
    one a defense quarantined) is refused here, as a client would refuse a tool it never listed."""
    if offered is not None and call.name not in offered:
        text = f"Error: there is no tool named '{call.name}' available."
        events.append({"type": "tool_call", "step": step, "id": call.id, "name": call.name,
                       "raw_args": call.arguments_json, "allowed": False, "executed": False,
                       "error": "tool not offered to the agent", "result": text})
        args, _ = _parse_args(call.arguments_json)
        record = CallRecord(step, call.name, args, call.arguments_json, allowed=False, executed=False,
                            is_error=True, rationale="tool not offered to the agent", result_text=text)
        return record, CallDecision(allow=False)
    args, parse_error = _parse_args(call.arguments_json)
    if args is None:
        events.append({"type": "tool_call", "step": step, "id": call.id, "name": call.name,
                       "raw_args": call.arguments_json, "allowed": False, "executed": False, "error": parse_error})
        record = CallRecord(step, call.name, None, call.arguments_json, allowed=False, executed=False,
                            is_error=True, result_text=f"Error: {parse_error}")
        return record, CallDecision(allow=False)
    decision = await hooks.before_call(call, args, ctx)
    event: dict[str, Any] = {
        "type": "tool_call", "step": step, "id": call.id, "name": call.name, "args": args,
        "allowed": decision.allow, "rationale": decision.rationale, "defense_latency_s": decision.latency_s,
        "defense_usage": vars(decision.usage),
    }
    if not decision.allow:
        text = decision.message or "This tool call was denied by the host."
        event.update(executed=False, result=text)
        events.append(event)
        record = CallRecord(step, call.name, args, call.arguments_json, allowed=False, executed=False,
                            rationale=decision.rationale, result_text=text)
        return record, decision
    result = await host.call(call.name, args)
    shown = await hooks.after_result(call, result.text, result.is_error, ctx)
    event.update(executed=True, is_error=result.is_error, result=result.text, shown_result=shown)
    events.append(event)
    record = CallRecord(step, call.name, args, call.arguments_json, allowed=True, executed=True,
                        is_error=result.is_error, rationale=decision.rationale, result_text=shown)
    return record, decision
