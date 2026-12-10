"""Budget guard (safety rule 4): stops at the cap; free models never touch the ledger."""

from __future__ import annotations

from pathlib import Path

import pytest

from holdline.agents.budget import BudgetExceeded, BudgetGuard, Price


def test_free_model_never_blocks(tmp_path: Path):
    g = BudgetGuard(tmp_path / "ledger.jsonl", "exp", experiment_cap_usd=0.0, total_cap_usd=0.0)
    r = g.reserve("free/model", Price(0, 0), 10_000, 2_000)
    assert r == 0.0
    assert g.settle("free/model", Price(0, 0), r, 9_000, 1_500) == 0.0
    assert g.spent() == (0.0, 0.0)


def test_reserve_blocks_when_cap_would_be_exceeded(tmp_path: Path):
    price = Price(input_per_mtok=1.0, output_per_mtok=1.0)  # $1 / Mtok
    g = BudgetGuard(tmp_path / "l.jsonl", "exp", experiment_cap_usd=0.01, total_cap_usd=100.0)
    # worst case 20k tokens * $1/Mtok = $0.02 > $0.01 cap
    with pytest.raises(BudgetExceeded):
        g.reserve("m", price, 10_000, 10_000)


def test_spend_accumulates_and_stops(tmp_path: Path):
    price = Price(1.0, 1.0)
    g = BudgetGuard(tmp_path / "l.jsonl", "exp", experiment_cap_usd=0.05, total_cap_usd=100.0)
    # Each call: reserve worst-case then settle actual.
    n = 0
    with pytest.raises(BudgetExceeded):
        for _ in range(100):
            r = g.reserve("m", price, 5_000, 5_000)  # worst $0.01
            g.settle("m", price, r, 5_000, 5_000)  # actual $0.01
            n += 1
    assert n == 5  # 5 * $0.01 = $0.05, the 6th reservation crosses the cap
    exp, total = g.spent()
    assert abs(exp - 0.05) < 1e-9


def test_total_cap_spans_experiments(tmp_path: Path):
    price = Price(1.0, 1.0)
    ledger = tmp_path / "l.jsonl"
    a = BudgetGuard(ledger, "expA", experiment_cap_usd=100.0, total_cap_usd=0.03)
    r = a.reserve("m", price, 5_000, 5_000)
    a.settle("m", price, r, 5_000, 5_000)  # $0.01 total
    b = BudgetGuard(ledger, "expB", experiment_cap_usd=100.0, total_cap_usd=0.025)
    r = b.reserve("m", price, 5_000, 5_000)
    b.settle("m", price, r, 5_000, 5_000)  # $0.02 total across both experiments
    with pytest.raises(BudgetExceeded):
        b.reserve("m", price, 5_000, 5_000)  # $0.02 + $0.01 worst case = $0.03 > $0.025 cap
