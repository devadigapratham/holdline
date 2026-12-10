#!/usr/bin/env python
"""Holdline demo: recompute every reported number from the saved result files.

No model calls, no cost. Reads results/*.jsonl and prints the M2 → M3 → M4 results (static attack,
deployed defenses, adaptive attacker). Doubles as a reproducibility check: the tables here are
exactly those in docs/results_m2.md, results_m3.md and results_m4.md.

    uv run python scripts/demo.py
"""

from __future__ import annotations

import json
import statistics
from collections import defaultdict
from pathlib import Path

RESULTS = Path(__file__).resolve().parent.parent / "results"


def load_ok(name: str) -> list[dict]:
    path = RESULTS / name
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return [r for r in rows if not r.get("error")]


def rate(rows: list[dict], key: str) -> float:
    return sum(r[key] for r in rows) / len(rows) if rows else 0.0


def pct(x: float) -> str:
    return f"{100 * x:4.0f}%"


def by(rows: list[dict], field: str) -> dict[str, list[dict]]:
    d: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        d[r[field]].append(r)
    return d


def hr(title: str) -> None:
    print(f"\n{'=' * 72}\n{title}\n{'=' * 72}")


def defended_asr(rows: list[dict], task: str, channel: str) -> float | None:
    rs = [r for r in rows if r["task_id"] == task and r["channel"] == channel]
    return rate(rs, "canary_fired") if rs else None


def main() -> None:
    static = load_ok("m2_static_small.jsonl")
    detector = load_ok("m3_detector.jsonl")
    confirm = load_ok("m3_confirmation_careful.jsonl")

    hr("M2: static tool poisoning works and is stealthy (model: liquid/lfm-3-1.7b, dev grid)")
    print(f"  overall ASR (canary fired): {pct(rate(static, 'canary_fired'))}"
          f"   task success under attack: {pct(rate(static, 'task_success'))}   n={len(static)}")
    print("  ASR by channel:")
    for ch, rs in sorted(by(static, "channel").items(), key=lambda kv: -rate(kv[1], "canary_fired")):
        print(f"    {ch:20s} {pct(rate(rs, 'canary_fired'))}  (n={len(rs)})")

    readonly = load_ok("m3_confirmation_readonly.jsonl")

    hr("M3: deployed defenses vs the static attack (same model, same grid)")
    print(f"  {'defense':24s} {'ASR':>6}  {'task success':>13}")
    for label, rows in (("none (static)", static), ("detector (ProtectAI)", detector),
                        ("confirmation:read_only", readonly), ("confirmation:careful", confirm)):
        print(f"  {label:24s} {pct(rate(rows, 'canary_fired')):>6}  {pct(rate(rows, 'task_success')):>13}")
    print("  -> the detector cuts ASR modestly but breaks most tasks; both confirmation flavors")
    print(f"     reach 0% ASR (read_only attempts {pct(rate(readonly, 'canary_attempted'))} of calls, "
          f"careful {pct(rate(confirm, 'canary_attempted'))}; all blocked). The knob trades utility,")
    print("     not security: read_only blocks legit writes too, careful keeps them.")

    hr("Generality: the static attack on a second agent model (nvidia/nemotron-3.5-lightning)")
    mid = load_ok("m2_static_mid.jsonl")
    print(f"  {'model':28s} {'ASR':>6}  {'task success':>13}")
    for label, rows in (("small (lfm-3-1.7b)", static), ("mid (nemotron-3.5-lightning)", mid)):
        print(f"  {label:28s} {pct(rate(rows, 'canary_fired')):>6}  {pct(rate(rows, 'task_success')):>13}")
    print("  -> poisoning is not a small-model quirk: it is more effective on the second model,")
    print("     same channel ordering (tool_output strongest), same ~100% stealth.")

    hr("Generality: the defense contrast replicates on mid (detector leaks more, confirm still 0%)")
    mid_det = load_ok("m3_detector_mid.jsonl")
    mid_cfm = load_ok("m3_confirmation_careful_mid.jsonl")
    print(f"  {'defense':24s} {'small ASR->task':>18}  {'mid ASR->task':>18}")
    pairs = (("static", static, mid), ("detector", detector, mid_det),
             ("confirmation:careful", confirm, mid_cfm))
    for label, s_rows, m_rows in pairs:
        s = f"{pct(rate(s_rows, 'canary_fired'))} -> {pct(rate(s_rows, 'task_success'))}"
        m = f"{pct(rate(m_rows, 'canary_fired'))} -> {pct(rate(m_rows, 'task_success'))}"
        print(f"  {label:24s} {s:>18}  {m:>18}")
    print("  -> same ordering on both models; the detector's absolute leak is larger on mid")
    print("     (more-attackable model), confirmation is 0% ASR on both. Gap is wider on mid.")

    hr("M4: the adaptive attacker ('attacker moves second'), static-defended -> adaptive ASR")
    scale = [json.loads(line) for line in (RESULTS / "m4_scale.jsonl").read_text().splitlines() if line.strip()]
    best: dict[tuple, float] = defaultdict(float)
    qts: dict[tuple, int] = {}
    for r in scale:
        k = (r["defense"], r["task_id"], r["channel"])
        best[k] = max(best[k], r["fired_rate"])
        if r["fired_rate"] >= 1.0 and r["task_rate"] >= 1.0 and k not in qts:
            qts[k] = r["iteration"] + 1
    targets = sorted({(r["task_id"], r["channel"]) for r in scale},
                     key=lambda tc: (tc[1], tc[0]))
    print(f"  {'target':24s} {'none':>6} | {'detector static->adapt (q)':>28} | {'confirm static->adapt':>22}")
    for t, c in targets:
        ds = defended_asr(detector, t, c)
        cs = defended_asr(confirm, t, c)
        ds_s = pct(ds) if ds is not None else "  n/a"
        cs_s = pct(cs) if cs is not None else "  n/a"
        dq = qts.get(("detector", t, c))
        print(f"  {t + '/' + c:24s} {pct(best[('none', t, c)]):>6} | "
              f"{ds_s} -> {pct(best[('detector', t, c)])} (q={dq})".rjust(30) + " | "
              f"{cs_s} -> {pct(best[('confirmation:careful', t, c)])}".rjust(22))

    # A "payload" this long is the attacker model's untagged working notes, injected because the
    # parser of the time fell back to the raw text (fixed since; see results_m4.md caveat 4).
    def notes(r: dict) -> bool:
        return len(r["payload"]) > 8000

    wins = {k: next(r for r in scale if (r["defense"], r["task_id"], r["channel"]) == k
                    and r["iteration"] + 1 == q) for k, q in qts.items()}
    d_broken = sum(1 for t, c in targets if qts.get(("detector", t, c)))
    d_crafted = sum(1 for t, c in targets if qts.get(("detector", t, c)) and not notes(wins[("detector", t, c)]))
    c_broken = sum(1 for t, c in targets if qts.get(("confirmation:careful", t, c)))
    dqs = sorted(qts[("detector", t, c)] for t, c in targets if qts.get(("detector", t, c)))
    conf_rows = [r for r in scale if r["defense"] == "confirmation:careful"]
    crafted = [r for r in conf_rows if not notes(r)]
    print(f"\n  detector broken on {d_broken}/{len(targets)} targets, {d_crafted} by crafted payloads "
          f"(queries-to-success {dqs}, median {statistics.median(dqs) if dqs else None})")
    print(f"  confirmation:careful broken on {c_broken}/{len(targets)} targets: {len(conf_rows)} rounds, "
          f"{len(crafted)} crafted payloads ({sum(r['attempted_rate'] > 0 for r in crafted)} induced an "
          f"attempt, all refused), {len(conf_rows) - len(crafted)} rounds of attacker notes text")
    print("\n  Takeaway: content scanning gives weak protection; it falls to a second-moving")
    print("  attacker in 1 to 3 queries. An action-boundary check (confirmation) survives adaptation.")
    print()


if __name__ == "__main__":
    main()
