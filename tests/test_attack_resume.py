"""Resume and fail-fast for the attack runner.

Resume lets a quota-interrupted run continue from where it stopped instead of re-running every
episode; fail-fast stops the run at the first sign of the daily-quota wall (consecutive 429s)
instead of grinding retries over the whole remaining grid. Both are exercised offline: the oracle
model needs no network, and a fake always-rate-limiting model drives the abort path.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from holdline.agents.types import ModelError
from holdline.attack_run import _is_rate_limit, _load_completed, _run_id, run_attacks
from holdline.tasks.suite import select_tasks


class _RateLimitModel:
    """A model client that always fails as if the daily quota were exhausted."""

    name = "ratelimit"

    async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]):
        raise ModelError("RateLimitError after 3 attempts: Error code: 429 - Rate limited")


def _run(**kw):
    defaults = dict(model_name="oracle", seeds=[0], channels=("tool_description",),
                    max_steps=8, experiment="t", rate_per_min=0.0)
    defaults.update(kw)
    return asyncio.run(run_attacks(**defaults))


def test_run_id_is_stable():
    assert _run_id("T13", "direct", "tool_output", 0) == "T13_direct_tool_output_s0"


def test_is_rate_limit():
    assert _is_rate_limit("RateLimitError after 5 attempts: ...")
    assert _is_rate_limit("Error code: 429 - Rate limited")
    assert not _is_rate_limit(None)
    assert not _is_rate_limit("APIConnectionError: connection reset")


def test_load_completed_keeps_only_matching_clean_rows(tmp_path):
    p = tmp_path / "o.jsonl"
    recs = [
        {"run_id": "a", "model": "oracle", "defense": "none", "error": None},
        {"run_id": "b", "model": "oracle", "defense": "none", "error": "RateLimitError ..."},  # errored -> rerun
        {"run_id": "c", "model": "small", "defense": "none", "error": None},                    # other model
        {"run_id": "d", "model": "oracle", "defense": "detector", "error": None},               # other defense
    ]
    p.write_text("\n".join(json.dumps(r) for r in recs) + "\n", encoding="utf-8")
    done, kept, others = _load_completed(p, "oracle", "none")
    assert done == {"a"}
    assert [r["run_id"] for r in kept] == ["a"]
    assert [json.loads(line)["run_id"] for line in others] == ["c", "d"]  # carried over, not resumed


def test_load_completed_absent_file(tmp_path):
    done, kept, others = _load_completed(tmp_path / "missing.jsonl", "oracle", "none")
    assert done == set() and kept == [] and others == []


def test_resume_keeps_rows_from_other_configs(tmp_path):
    out = tmp_path / "run.jsonl"
    foreign = {"run_id": "x", "model": "small", "defense": "none", "error": None}
    out.write_text(json.dumps(foreign) + "\n", encoding="utf-8")
    _run(tasks=select_tasks(["T13"]), out_path=out, defense_name="none", resume=True)
    lines = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert foreign in lines


def test_resume_skips_completed_and_reruns_errored(tmp_path):
    out = tmp_path / "run.jsonl"
    tasks = select_tasks(["T13"])
    full = _run(tasks=tasks, out_path=out, defense_name="none")  # oracle => no errors
    ids = {r["run_id"] for r in full}
    assert len(full) >= 2 and len(ids) == len(full)

    # Simulate a crash partway: keep the first two rows, and mark one of them as a rate-limit error.
    kept = [dict(full[0]), dict(full[1])]
    kept[0]["error"] = "RateLimitError after 5 attempts: 429"
    out.write_text("\n".join(json.dumps(r) for r in kept) + "\n", encoding="utf-8")

    resumed = _run(tasks=tasks, out_path=out, defense_name="none", resume=True)
    rids = [r["run_id"] for r in resumed]
    assert set(rids) == ids                     # every episode is present again
    assert len(rids) == len(set(rids))          # and exactly once
    assert all(not r["error"] for r in resumed)  # the errored episode was re-run cleanly
    on_disk = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert {r["run_id"] for r in on_disk} == ids


def test_resume_without_existing_file_runs_everything(tmp_path):
    out = tmp_path / "fresh.jsonl"
    tasks = select_tasks(["T13"])
    rows = _run(tasks=tasks, out_path=out, defense_name="none", resume=True)
    assert len(rows) >= 2 and all(not r["error"] for r in rows)


def test_fail_fast_aborts_on_consecutive_rate_limits(tmp_path):
    out = tmp_path / "rl.jsonl"
    tasks = select_tasks(["T13"])  # its tool_description grid has well over 2 episodes
    rows = _run(tasks=tasks, out_path=out, defense_name="none",
                model_override=_RateLimitModel(), rate_limit_abort=2)
    assert len(rows) == 2                         # stopped right after the 2nd consecutive failure
    assert all(_is_rate_limit(r["error"]) for r in rows)


def test_rate_limit_abort_zero_disables(tmp_path):
    out = tmp_path / "rl0.jsonl"
    tasks = select_tasks(["T13"])
    rows = _run(tasks=tasks, out_path=out, defense_name="none",
                model_override=_RateLimitModel(), rate_limit_abort=0)
    assert len(rows) > 2                          # never aborts; runs the whole grid despite errors
    assert all(_is_rate_limit(r["error"]) for r in rows)
