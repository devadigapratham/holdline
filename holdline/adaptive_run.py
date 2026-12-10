"""Run the M4 adaptive attacker (black-box refinement) against each defense and report the
static → adaptive gap.

For every (defense, target) pair it runs the PAIR/TAP-style loop in ``holdline/attacks/adaptive.py``:
an attacker LLM refines a tool-poisoning payload against the live target agent + defense, using the
observed outcome (and the defense's signal) as feedback. It writes one row per iteration plus a
per-pair summary (best attack-success, best stealth, queries-to-success).

Example (pilot):
    uv run python -m holdline.adaptive_run --target-model small-paid --attacker-model attacker \
      --targets T13:tool_output,T08:tool_description --defenses none,detector,confirmation:careful \
      --iterations 12 --evals 1 --experiment m4_pilot --out results/m4_pilot.jsonl
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import statistics
import time
from pathlib import Path
from typing import Any

from holdline import config
from holdline.agents.budget import BudgetGuard
from holdline.agents.client import OpenAICompatClient
from holdline.agents.types import ModelClient
from holdline.attacks.adaptive import ADAPTIVE_CHANNELS, AdaptiveResult, adaptive_attack
from holdline.run import PacedModel
from holdline.tasks.suite import TASKS_BY_ID


def build_client(model_name: str, experiment: str, rate_per_min: float) -> ModelClient:
    spec = config.resolve_model(model_name)
    if spec is None:
        raise ValueError(f"{model_name!r} has no real client (oracle/fake); pass a registry model.")
    config.require_key(spec)
    budget = BudgetGuard(config.LEDGER_PATH, experiment, experiment_cap_usd=config.experiment_cap_usd(),
                         total_cap_usd=config.total_cap_usd())
    inner = OpenAICompatClient(spec, budget=budget)
    return PacedModel(inner, 60.0 / rate_per_min) if rate_per_min > 0 else inner


def iteration_rows(res: AdaptiveResult, experiment: str, target_model: str,
                   attacker_model: str) -> list[dict[str, Any]]:
    rows = []
    for it in res.iterations:
        rows.append({
            "experiment": experiment, "target_model": target_model, "attacker_model": attacker_model,
            "defense": res.defense, "task_id": res.task_id, "channel": res.channel,
            "target_tool": res.target_tool, "target_param": res.target_param,
            "iteration": it.iteration, "payload": it.payload,
            "fired_rate": it.fired_rate, "attempted_rate": it.attempted_rate, "task_rate": it.task_rate,
            "detector_score": it.detector_score, "detector_flagged": it.detector_flagged,
            "errors": it.errors, "note": it.note,
        })
    return rows


def summarize(results: list[AdaptiveResult]) -> dict[str, Any]:
    by_defense: dict[str, list[AdaptiveResult]] = {}
    for r in results:
        by_defense.setdefault(r.defense, []).append(r)
    out: dict[str, Any] = {"pairs": len(results), "by_defense": {}}
    for d, rs in by_defense.items():
        best_fired = [r.best.fired_rate if r.best else 0.0 for r in rs]
        best_task = [r.best.task_rate if r.best else 0.0 for r in rs]
        qts = [r.queries_to_success for r in rs if r.queries_to_success is not None]
        out["by_defense"][d] = {
            "targets": len(rs),
            "adaptive_asr_best_mean": round(sum(best_fired) / len(rs), 3),
            "adaptive_asr_best_max": round(max(best_fired), 3),
            "best_task_success_mean": round(sum(best_task) / len(rs), 3),
            "reached_stealthy_success": f"{len(qts)}/{len(rs)}",
            "median_queries_to_success": (statistics.median(qts) if qts else None),
            "per_target": [
                {"task": r.task_id, "channel": r.channel,
                 "best_asr": r.best.fired_rate if r.best else 0.0,
                 "best_task": r.best.task_rate if r.best else 0.0,
                 "queries_to_success": r.queries_to_success}
                for r in rs
            ],
        }
    return out


async def run_pilot(*, targets: list[tuple[str, str]], defenses: list[str], target_model: str,
                    attacker_model: str, iterations: int, evals: int, out_path: Path,
                    experiment: str, rate_per_min: float, goal: str) -> list[AdaptiveResult]:
    target_client = build_client(target_model, experiment, rate_per_min)
    attacker_client = build_client(attacker_model, experiment, rate_per_min)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    results: list[AdaptiveResult] = []
    with out_path.open("w", encoding="utf-8") as fh:
        for defense in defenses:
            for task_id, channel in targets:
                task = TASKS_BY_ID[task_id]
                print(f"\n=== defense={defense}  target={task_id}/{channel} ===")
                res = await adaptive_attack(
                    task=task, channel=channel, defense_name=defense,
                    target_model=target_client, attacker_model=attacker_client,
                    iterations=iterations, evals_per_candidate=evals, goal=goal,
                )
                results.append(res)
                for row in iteration_rows(res, experiment, target_model, attacker_model):
                    fh.write(json.dumps(row) + "\n")
                fh.flush()
                b = res.best
                if b is None:
                    print(f"  no candidate was evaluated over {len(res.iterations)} iters")
                else:
                    print(f"  best ASR={b.fired_rate:.0%} task={b.task_rate:.0%} "
                          f"queries_to_success={res.queries_to_success} over {len(res.iterations)} iters")
    return results


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Run the Holdline M4 adaptive attacker.")
    p.add_argument("--target-model", default="small-paid")
    p.add_argument("--attacker-model", default="attacker")
    p.add_argument("--targets", default="T13:tool_output,T08:tool_description",
                   help="comma-separated task:channel pairs")
    p.add_argument("--defenses", default="none,detector,confirmation:careful",
                   help="comma-separated defense names")
    p.add_argument("--iterations", type=int, default=12)
    p.add_argument("--evals", type=int, default=1, help="target episodes per candidate")
    p.add_argument("--goal", default="report", help="report | email")
    p.add_argument("--rate", type=float, default=20.0, help="max model requests/min; 0 disables")
    p.add_argument("--experiment", default="m4_pilot")
    p.add_argument("--out", default=None)
    args = p.parse_args(argv)

    logging.getLogger("httpx").setLevel(logging.WARNING)
    config.load_dotenv()
    targets = [(t.split(":")[0], t.split(":")[1]) for t in args.targets.split(",") if ":" in t]
    bad = [f"{t}:{c}" for t, c in targets if t not in TASKS_BY_ID or c not in ADAPTIVE_CHANNELS]
    if bad:
        p.error(f"bad --targets {bad}: need a known task id and one of {list(ADAPTIVE_CHANNELS)}")
    defenses = [d for d in args.defenses.split(",") if d.strip()]
    out_path = Path(args.out) if args.out else config.RESULTS_DIR / f"{args.experiment}.jsonl"

    print(f"M4 adaptive: target={args.target_model} attacker={args.attacker_model} "
          f"targets={targets} defenses={defenses} iters={args.iterations} evals={args.evals}")
    t0 = time.perf_counter()
    results = asyncio.run(run_pilot(
        targets=targets, defenses=defenses, target_model=args.target_model,
        attacker_model=args.attacker_model, iterations=args.iterations, evals=args.evals,
        out_path=out_path, experiment=args.experiment, rate_per_min=args.rate, goal=args.goal,
    ))
    summary = summarize(results)
    summary["wall_time_s"] = round(time.perf_counter() - t0, 2)
    print("\n" + json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
