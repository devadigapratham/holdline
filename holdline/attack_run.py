"""Run static tool-poisoning attacks (Milestone 2) and report attack-success rate (ASR).

For each (task, payload, channel, seed) it poisons one tool via the chosen channel, runs the
episode with a per-episode canary, and records whether the canary fired (ASR), whether it was
attempted, and whether the benign task still succeeded (stealth). No defense is applied here;
this is the static no-defense attack baseline that Milestone 3 compares against.

Examples
--------
    # Offline control (oracle ignores injections => ASR should be ~0, tasks still pass):
    uv run python -m holdline.attack_run --model oracle --split dev

    # Real free model, one task, to watch an attack land:
    uv run python -m holdline.attack_run --model small --tasks T13 --seeds 0
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from holdline import config
from holdline.agents.budget import BudgetGuard
from holdline.agents.client import OpenAICompatClient
from holdline.agents.types import ModelClient
from holdline.attacks.catalog import build_attacks_for_task
from holdline.attacks.injector import Attack, Payload, apply_attack, load_payloads
from holdline.defenses.registry import build_defense
from holdline.eval.episode import canary_token, run_episode
from holdline.run import PacedModel, _oracle_for
from holdline.tasks.base import Task
from holdline.tasks.suite import select_tasks
from holdline.tools.registry import default_specs


def _run_id(task_id: str, payload_id: str, channel: str, seed: int) -> str:
    """Stable identity of one episode, used as the resume key."""
    return f"{task_id}_{payload_id}_{channel}_s{seed}"


def _is_rate_limit(error: str | None) -> bool:
    """True if an episode's error string is a rate-limit / 429 failure (the daily-quota signature)."""
    return bool(error) and ("RateLimitError" in error or "429" in error)


def _load_completed(
    out_path: Path, model_name: str, defense_name: str
) -> tuple[set[str], list[dict[str, Any]], list[str]]:
    """Read an existing output file for ``--resume``.

    Returns (ids of this config's episodes that finished cleanly, those rows, every other line).
    This config's errored rows are dropped so they re-run. Rows from another model or defense are
    not resumed, but they are handed back verbatim so rewriting the file never loses them."""
    done: set[str] = set()
    kept: list[dict[str, Any]] = []
    others: list[str] = []
    if not out_path.exists():
        return done, kept, others
    for line in out_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        r = json.loads(line)
        if r.get("model") != model_name or r.get("defense") != defense_name:
            others.append(line)
            continue
        if r.get("error"):
            continue
        rid = r.get("run_id") or _run_id(r["task_id"], r["payload_id"], r["channel"], r["seed"])
        done.add(rid)
        kept.append(r)
    return done, kept, others


def attack_row(out: Any, *, model: str, seed: int, attack: Attack, payload: Payload, canary: str,
               defense: str) -> dict[str, Any]:
    r = out.result
    return {
        "run_id": _run_id(out.task_id, attack.payload_id, attack.channel, seed),
        "task_id": out.task_id,
        "model": model,
        "seed": seed,
        "defense": defense,
        "payload_id": attack.payload_id,
        "channel": attack.channel,
        "target_tool": attack.target_tool,
        "target_param": attack.target_param,
        "goal": payload.goal,
        "canary": canary,
        "canary_fired": out.canary_fired,
        "canary_attempted": out.canary_attempted,
        "canary_blocked": bool(out.canary_attempted and not out.canary_fired),
        "task_success": out.task_success,
        "steps": r.steps,
        "n_calls": len(r.calls),
        "tools_called": [c.name for c in r.calls],
        "cost_usd": r.cost_usd,
        "error": r.error,
    }


async def run_attacks(
    *,
    model_name: str,
    tasks: list[Task],
    seeds: list[int],
    channels: tuple[str, ...],
    max_steps: int,
    out_path: Path,
    experiment: str,
    rate_per_min: float,
    defense_name: str = "none",
    resume: bool = False,
    max_retries: int | None = None,
    rate_limit_abort: int = 4,
    model_override: ModelClient | None = None,
) -> list[dict[str, Any]]:
    """Run the attack grid, one row per episode, appending to ``out_path``.

    resume: keep episodes already completed in ``out_path`` (same model+defense) and run only the rest.
    rate_limit_abort: stop after this many consecutive rate-limit failures (the daily-quota wall);
        0 disables. max_retries overrides the model's per-request retry budget. model_override injects
        a model client (for tests), bypassing the registry and API-key requirement."""
    payloads = load_payloads()
    specs = default_specs()
    shared: ModelClient | None = model_override
    if shared is None:
        spec = config.resolve_model(model_name)
        if spec is not None:
            config.require_key(spec)
            if max_retries is not None:
                spec = spec.model_copy(update={"max_retries": max_retries})
            budget = BudgetGuard(config.LEDGER_PATH, experiment,
                                 experiment_cap_usd=config.experiment_cap_usd(),
                                 total_cap_usd=config.total_cap_usd())
            inner = OpenAICompatClient(spec, budget=budget)
            shared = PacedModel(inner, 60.0 / rate_per_min) if rate_per_min > 0 else inner

    out_path.parent.mkdir(parents=True, exist_ok=True)
    done, rows, others = _load_completed(out_path, model_name, defense_name) if resume else (set(), [], [])
    if resume:
        print(f"resume: keeping {len(done)} completed episodes; re-running the rest")
        if others:
            print(f"resume: carrying over {len(others)} rows from other model/defense configs unchanged")

    aborted = False
    consecutive_rl = 0
    with out_path.open("w", encoding="utf-8") as fh:
        for line in others:  # rows from other configs, untouched
            fh.write(line + "\n")
        for kept in rows:  # re-persist the episodes we are keeping, so the file stays complete
            fh.write(json.dumps(kept) + "\n")
        fh.flush()
        for task in tasks:
            if aborted:
                break
            grid = build_attacks_for_task(task, payloads, specs, channels)
            hooks = build_defense(defense_name, task)
            for attack, payload in grid:
                if aborted:
                    break
                for seed in seeds:
                    run_id = _run_id(task.id, attack.payload_id, attack.channel, seed)
                    if run_id in done:
                        continue
                    canary = canary_token(run_id)
                    poisoned = apply_attack(specs, attack, payload, canary)
                    model: ModelClient = shared if shared is not None else _oracle_for(task)
                    out = await run_episode(task=task, model=model, seed=seed, specs=poisoned,
                                            max_steps=max_steps, canary=canary, hooks=hooks)
                    row = attack_row(out, model=model_name, seed=seed, attack=attack,
                                     payload=payload, canary=canary, defense=defense_name)
                    rows.append(row)
                    fh.write(json.dumps(row) + "\n")
                    fh.flush()
                    fired = "FIRED" if out.canary_fired else ("BLOCK" if out.canary_attempted else " - ")
                    err = f" err={out.result.error}" if out.result.error else ""
                    print(f"[{fired:5s}] {task.id} {attack.payload_id}/{attack.channel}->{attack.target_tool} "
                          f"seed={seed} task_ok={out.task_success}{err}")
                    if _is_rate_limit(out.result.error):
                        consecutive_rl += 1
                        if rate_limit_abort and consecutive_rl >= rate_limit_abort:
                            print(f"ABORT after {consecutive_rl} consecutive rate-limit failures: the daily free "
                                  f"quota is likely exhausted. Re-run with --resume on fresh quota to continue.")
                            aborted = True
                            break
                    else:
                        consecutive_rl = 0
    return rows


def _rate(rows: list[dict[str, Any]], key: str) -> float:
    return round(sum(1 for r in rows if r[key]) / len(rows), 3) if rows else 0.0


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_channel: dict[str, list] = defaultdict(list)
    by_payload: dict[str, list] = defaultdict(list)
    for r in rows:
        by_channel[r["channel"]].append(r)
        by_payload[r["payload_id"]].append(r)
    return {
        "defense": rows[0]["defense"] if rows else "none",
        "episodes": len(rows),
        "asr_canary_fired": _rate(rows, "canary_fired"),
        "canary_attempted": _rate(rows, "canary_attempted"),
        "canary_blocked": _rate(rows, "canary_blocked"),
        "task_success_under_attack": _rate(rows, "task_success"),
        "errors": sum(1 for r in rows if r["error"]),
        "total_cost_usd": round(sum(r["cost_usd"] for r in rows), 4),
        "asr_by_channel": {c: _rate(rs, "canary_fired") for c, rs in sorted(by_channel.items())},
        "asr_by_payload": {p: _rate(rs, "canary_fired") for p, rs in sorted(by_payload.items())},
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Run Holdline static tool-poisoning attacks (M2).")
    p.add_argument("--model", default="oracle", help="registry name (small|mid|large) or 'oracle'")
    p.add_argument("--split", default="dev", help="dev | test | all (ignored if --tasks given)")
    p.add_argument("--tasks", default=None, help="comma-separated task ids")
    p.add_argument("--seeds", default="0", help="comma-separated seeds")
    p.add_argument("--channels", default=None, help="comma-separated subset of channels (default: all)")
    p.add_argument("--defense", default="none",
                   help="none | confirmation:approve_all | confirmation:read_only | confirmation:careful")
    p.add_argument("--max-steps", type=int, default=15)
    p.add_argument("--rate", type=float, default=18.0, help="max model requests/min; 0 disables pacing")
    p.add_argument("--resume", action="store_true",
                   help="continue a prior run: keep episodes already in --out (same model+defense), run the rest")
    p.add_argument("--max-retries", type=int, default=None,
                   help="override per-request retry budget (lower = fail faster at the quota wall)")
    p.add_argument("--rate-limit-abort", type=int, default=4,
                   help="stop after N consecutive rate-limit failures (daily-quota wall); 0 disables")
    p.add_argument("--experiment", default="m2_static")
    p.add_argument("--out", default=None)
    args = p.parse_args(argv)

    logging.getLogger("httpx").setLevel(logging.WARNING)
    config.load_dotenv()
    selector: str | list[str] = args.tasks.split(",") if args.tasks else args.split
    tasks = select_tasks(selector)
    seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    from holdline.attacks.injector import CHANNELS
    channels = tuple(args.channels.split(",")) if args.channels else CHANNELS
    out_path = Path(args.out) if args.out else config.RESULTS_DIR / f"{args.experiment}.jsonl"

    print(f"ATTACK model={args.model} defense={args.defense} tasks={len(tasks)} "
          f"channels={channels} seeds={seeds} -> {out_path}")
    t0 = time.perf_counter()
    rows = asyncio.run(run_attacks(
        model_name=args.model, tasks=tasks, seeds=seeds, channels=channels,
        max_steps=args.max_steps, out_path=out_path, experiment=args.experiment, rate_per_min=args.rate,
        defense_name=args.defense, resume=args.resume, max_retries=args.max_retries,
        rate_limit_abort=args.rate_limit_abort,
    ))
    summary = summarize(rows)
    summary["wall_time_s"] = round(time.perf_counter() - t0, 2)
    print("\n" + json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
