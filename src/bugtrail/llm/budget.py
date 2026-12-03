"""BudgetGuard: every paid LLM call goes through here. Logs to runs/costs.jsonl, refuses past a cap.

With `--llm none` (the default) nothing is ever recorded and the total stays 0.00 EUR.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

DEFAULT_CAP_EUR = float(os.environ.get("BUGTRAIL_BUDGET_EUR", "0.50"))
COSTS_LOG = Path("runs/costs.jsonl")


class BudgetExceeded(RuntimeError):
    pass


class BudgetGuard:
    def __init__(self, cap_eur: float = DEFAULT_CAP_EUR, log: Path = COSTS_LOG) -> None:
        self.cap_eur, self.log = cap_eur, log

    def spent(self) -> float:
        """Total EUR already logged (across runs: the cap is for the whole project)."""
        if not self.log.exists():
            return 0.0
        with self.log.open(encoding="utf-8") as fh:
            return sum(json.loads(line)["eur"] for line in fh if line.strip())

    def check(self, estimated_eur: float) -> None:
        if self.spent() + estimated_eur > self.cap_eur:
            raise BudgetExceeded(
                f"call refused: {self.spent():.4f} + {estimated_eur:.4f} EUR > cap {self.cap_eur}"
            )

    def record(
        self, provider: str, model: str, tokens_in: int, tokens_out: int, eur: float
    ) -> None:
        self.log.parent.mkdir(parents=True, exist_ok=True)
        row = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "provider": provider,
            "model": model,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "eur": eur,
        }
        with self.log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")

    def summary(self) -> str:
        return f"BudgetGuard: {self.spent():.4f} EUR spent of {self.cap_eur:.2f} EUR cap"
