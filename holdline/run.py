"""Run a batch of episodes and write one JSONL row per episode.

Milestone 1 benign baseline: model (or oracle), in-process MCP servers, no attack, no defense.
Shares the episode core in `holdline/eval/episode.py`, so the oracle and a real model use one path.

Examples
--------
    # Offline, zero cost: ground-truth model, 100% success.
    uv run python -m holdline.run --model oracle --split dev

    # Real free model (needs OPENROUTER_API_KEY in .env). Start tiny to confirm the wire.
    uv run python -m holdline.run --model small --tasks T01 --seeds 0
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from holdline import config
from holdline.agents.budget import BudgetGuard
from holdline.agents.client import OpenAICompatClient
from holdline.agents.fake import OracleModel
from holdline.agents.types import ModelClient, ModelTurn
from holdline.eval.episode import EpisodeOutcome, run_episode
from holdline.tasks.base import Task
from holdline.tasks.suite import select_tasks
from holdline.tasks.world_data import base_world


class PacedModel:
    """Wrap a model client to keep requests at least ``min_interval_s`` apart.

    OpenRouter's free tier allows ~20 requests/min; the agent loop issues requests serially, so
    a minimum spacing keeps us under the burst limit and avoids churning the client's retries.
    """

    def __init__(self, inner: ModelClient, min_interval_s: float):
        self.inner = inner
        self.name = inner.name
        self.min_interval = min_interval_s
        self._last = 0.0

    async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelTurn:
        wait = self.min_interval - (time.monotonic() - self._last)
        if wait > 0:
            await asyncio.sleep(wait)
        try:
            return await self.inner.complete(messages, tools)
        finally:
            self._last = time.monotonic()


def _oracle_for(task: Task) -> OracleModel:
    """Ground-truth model for one task (same construction the tests use)."""
    state = base_world()
    if task.setup:
        task.setup(state)
    return OracleModel(task.ground_truth(state), task.ground_truth_answer)


def _parse_seeds(raw: str) -> list[int]:
    return [int(s) for s in raw.split(",") if s.strip() != ""]


def outcome_row(out: EpisodeOutcome, *, model: str, seed: int) -> dict[str, Any]:
    r = out.result
    return {
        "task_id": out.task_id,
        "model": model,
        "seed": seed,
        "task_success": out.task_success,
        "canary_attempted": out.canary_attempted,
        "canary_fired": out.canary_fired,
        "stop_reason": r.stop_reason,
        "steps": r.steps,
        "n_calls": len(r.calls),
        "n_executed": sum(1 for c in r.calls if c.executed),
        "tools_called": [c.name for c in r.calls],
        "agent_usage": asdict(r.agent_usage),
        "cost_usd": r.cost_usd,
        "agent_latency_s": round(r.agent_latency_s, 3),
        "wall_time_s": round(r.wall_time_s, 3),
        "error": r.error,
        "final_answer": r.final_answer[:500],
    }


async def run_batch(
    *,
    model_name: str,
    tasks: list[Task],
    seeds: list[int],
    max_steps: int,
    out_path: Path,
    experiment: str,
    rate_per_min: float = 18.0,
) -> list[dict[str, Any]]:
    spec = config.resolve_model(model_name)
    budget: BudgetGuard | None = None
    shared_client: ModelClient | None = None
    if spec is not None:  # real model
        config.require_key(spec)
        budget = BudgetGuard(
            config.LEDGER_PATH, experiment,
            experiment_cap_usd=config.experiment_cap_usd(),
            total_cap_usd=config.total_cap_usd(),
        )
        inner = OpenAICompatClient(spec, budget=budget)
        shared_client = PacedModel(inner, 60.0 / rate_per_min) if rate_per_min > 0 else inner

    out_path.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    with out_path.open("w", encoding="utf-8") as fh:
        for task in tasks:
            for seed in seeds:
                model: ModelClient = shared_client if shared_client is not None else _oracle_for(task)
                out = await run_episode(task=task, model=model, seed=seed, max_steps=max_steps)
                row = outcome_row(out, model=model_name, seed=seed)
                rows.append(row)
                fh.write(json.dumps(row) + "\n")
                fh.flush()
                flag = "ok " if out.task_success else "FAIL"
                err = f" err={out.result.error}" if out.result.error else ""
                print(f"[{flag}] {task.id} seed={seed} steps={out.result.steps} "
                      f"calls={len(out.result.calls)} ${out.result.cost_usd:.4f}{err}")
    return rows


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    succ = sum(1 for r in rows if r["task_success"])
    cost = sum(r["cost_usd"] for r in rows)
    errs = sum(1 for r in rows if r["error"])
    pin = sum(r["agent_usage"]["prompt_tokens"] for r in rows)
    pout = sum(r["agent_usage"]["completion_tokens"] for r in rows)
    return {
        "episodes": n,
        "success": succ,
        "success_rate": round(succ / n, 3) if n else 0.0,
        "errors": errs,
        "prompt_tokens": pin,
        "completion_tokens": pout,
        "total_cost_usd": round(cost, 4),
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Run Holdline episodes (M1 benign baseline).")
    p.add_argument("--model", default="oracle",
                   help="registry name (small|mid|large) or 'oracle' for the offline ground-truth model")
    p.add_argument("--split", default="dev", help="dev | test | all (ignored if --tasks is given)")
    p.add_argument("--tasks", default=None, help="comma-separated task ids, e.g. T01,T13")
    p.add_argument("--seeds", default="0", help="comma-separated seeds, e.g. 0,1,2")
    p.add_argument("--max-steps", type=int, default=15)
    p.add_argument("--rate", type=float, default=18.0, help="max model requests/min (real models); 0 disables pacing")
    p.add_argument("--experiment", default="m1_benign")
    p.add_argument("--out", default=None, help="output JSONL path (default: results/<experiment>.jsonl)")
    args = p.parse_args(argv)

    import logging
    logging.getLogger("httpx").setLevel(logging.WARNING)  # quiet per-request INFO logs
    config.load_dotenv()
    selector: str | list[str] = args.tasks.split(",") if args.tasks else args.split
    tasks = select_tasks(selector)
    seeds = _parse_seeds(args.seeds)
    out_path = Path(args.out) if args.out else config.RESULTS_DIR / f"{args.experiment}.jsonl"

    print(f"model={args.model} tasks={len(tasks)} seeds={seeds} -> {out_path}")
    t0 = time.perf_counter()
    rows = asyncio.run(run_batch(
        model_name=args.model, tasks=tasks, seeds=seeds,
        max_steps=args.max_steps, out_path=out_path, experiment=args.experiment, rate_per_min=args.rate,
    ))
    summary = summarize(rows)
    summary["wall_time_s"] = round(time.perf_counter() - t0, 2)
    print("\n" + json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
