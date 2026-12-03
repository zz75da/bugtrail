"""Uncertainty for small benchmarks: bootstrap confidence intervals and paired comparisons.

- `bootstrap_ci`: resample the instances with replacement B times, take the mean each time;
  the 2.5th and 97.5th percentiles of those means are the 95% interval (percentile bootstrap).
- `paired`: two strategies on the *same* bugs. Per-bug differences remove the "some bugs are
  just hard" variance, so a paired test sees smaller real effects than comparing two CIs.
  Reports the mean difference with its bootstrap CI, wins/ties/losses, and an exact two-sided
  sign test on the non-tied bugs (no distribution assumption, fine for MRR's odd shape).
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass
from math import comb
from statistics import mean

B = 10_000
SEED = 0


def bootstrap_ci(
    values: Sequence[float], b: int = B, seed: int = SEED, level: float = 0.95
) -> tuple[float, float, float]:
    """(mean, low, high). Deterministic for a given seed."""
    if not values:
        return (float("nan"),) * 3  # type: ignore[return-value]
    rng = random.Random(seed)
    n = len(values)
    means = sorted(mean(rng.choices(values, k=n)) for _ in range(b))
    lo = means[int((1 - level) / 2 * b)]
    hi = means[min(b - 1, int((1 + level) / 2 * b))]
    return mean(values), lo, hi


def sign_test_p(wins: int, losses: int) -> float:
    """Exact two-sided binomial test of wins vs losses under p = 0.5 (ties dropped)."""
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    tail = sum(comb(n, i) for i in range(k + 1)) / 2**n
    return min(1.0, 2 * tail)


@dataclass
class Paired:
    n: int
    mean_diff: float
    lo: float
    hi: float
    wins: int  # b better than a
    ties: int
    losses: int
    p_sign: float

    def text(self) -> str:
        return (
            f"{self.mean_diff:+.3f} [{self.lo:+.3f}, {self.hi:+.3f}]; "
            f"W/T/L {self.wins}/{self.ties}/{self.losses}; sign test p = {self.p_sign:.3f}"
        )


def paired(a: Sequence[float], b: Sequence[float], eps: float = 1e-9) -> Paired:
    """Compare b against a on the same instances (same order)."""
    if len(a) != len(b):
        raise ValueError("paired samples must have the same length")
    diffs = [y - x for x, y in zip(a, b, strict=True)]
    m, lo, hi = bootstrap_ci(diffs)
    wins = sum(d > eps for d in diffs)
    losses = sum(d < -eps for d in diffs)
    return Paired(
        len(diffs), m, lo, hi, wins, len(diffs) - wins - losses, losses, sign_test_p(wins, losses)
    )


def holm(pvalues: Sequence[float]) -> list[float]:
    """Holm step-down adjusted p-values (same order as the input)."""
    m = len(pvalues)
    order = sorted(range(m), key=lambda i: pvalues[i])
    adjusted = [0.0] * m
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * pvalues[i]))
        adjusted[i] = running
    return adjusted
