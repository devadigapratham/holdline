"""Hard spending cap for hosted models (safety rule 4).

Spend goes in an append-only JSONL ledger shared across processes with ``fcntl`` locking.
``reserve`` checks the worst case (estimated prompt tokens plus ``max_tokens`` at the configured
prices, plus in-flight reservations) and raises :class:`BudgetExceeded` if a cap would be
crossed. ``settle`` records actual usage. Models priced at zero (local vLLM) never touch the ledger.
"""

from __future__ import annotations

import fcntl
import json
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path


class BudgetExceeded(RuntimeError):
    """The next request could exceed a spending cap. The experiment must stop."""


@dataclass(frozen=True)
class Price:
    input_per_mtok: float = 0.0
    output_per_mtok: float = 0.0

    @property
    def is_free(self) -> bool:
        return self.input_per_mtok == 0 and self.output_per_mtok == 0

    def cost(self, prompt_tokens: int, completion_tokens: int) -> float:
        return (prompt_tokens * self.input_per_mtok + completion_tokens * self.output_per_mtok) / 1e6


class BudgetGuard:
    def __init__(
        self,
        ledger_path: Path,
        experiment: str,
        experiment_cap_usd: float = 50.0,
        total_cap_usd: float = 300.0,
    ):
        self.ledger_path = Path(ledger_path)
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        self.ledger_path.touch(exist_ok=True)
        self.experiment = experiment
        self.experiment_cap = experiment_cap_usd
        self.total_cap = total_cap_usd
        self._pending = 0.0  # worst-case cost of requests in flight in this process

    @contextmanager
    def _locked(self):
        with open(self.ledger_path, "a+", encoding="utf-8") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                yield fh
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)

    def _totals(self, fh) -> tuple[float, float]:
        fh.seek(0)
        exp_spent = total_spent = 0.0
        for line in fh:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            total_spent += row["cost_usd"]
            if row["experiment"] == self.experiment:
                exp_spent += row["cost_usd"]
        return exp_spent, total_spent

    def spent(self) -> tuple[float, float]:
        """Return (spent by this experiment, spent in total) according to the ledger."""
        with self._locked() as fh:
            return self._totals(fh)

    def reserve(self, model: str, price: Price, est_prompt_tokens: int, max_completion_tokens: int) -> float:
        """Reserve the worst-case cost of one request. Raises BudgetExceeded if a cap could be crossed."""
        if price.is_free:
            return 0.0
        worst = price.cost(est_prompt_tokens, max_completion_tokens)
        with self._locked() as fh:
            exp_spent, total_spent = self._totals(fh)
            if exp_spent + self._pending + worst > self.experiment_cap:
                raise BudgetExceeded(
                    f"Experiment '{self.experiment}' cap ${self.experiment_cap:.2f} would be exceeded "
                    f"(spent ${exp_spent:.4f}, in flight ${self._pending:.4f}, next request up to ${worst:.4f})."
                )
            if total_spent + self._pending + worst > self.total_cap:
                raise BudgetExceeded(
                    f"Total cap ${self.total_cap:.2f} would be exceeded (spent ${total_spent:.4f}, "
                    f"in flight ${self._pending:.4f}, next request up to ${worst:.4f})."
                )
            self._pending += worst
        return worst

    def settle(self, model: str, price: Price, reserved: float, prompt_tokens: int, completion_tokens: int) -> float:
        """Release a reservation and record actual usage. Returns the actual cost."""
        if price.is_free:
            return 0.0
        cost = price.cost(prompt_tokens, completion_tokens)
        row = {
            "ts": time.time(),
            "experiment": self.experiment,
            "model": model,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "cost_usd": cost,
        }
        with self._locked() as fh:
            fh.seek(0, 2)
            fh.write(json.dumps(row) + "\n")
            fh.flush()
            self._pending = max(0.0, self._pending - reserved)
        return cost

    def release(self, reserved: float) -> None:
        """Release a reservation for a request that failed without usage."""
        self._pending = max(0.0, self._pending - reserved)
