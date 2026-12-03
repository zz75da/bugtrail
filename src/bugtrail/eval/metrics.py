"""Localization metrics. Pure functions over ranked lists, so each can be checked by hand.

- file Acc@k: *all* gold files are in the top k files (the strict definition used by
  LocAgent / Agentless; with one gold file it is plain "hit@k").
- function Recall@k: share of gold functions found in the top k functions.
- MRR: 1 / rank of the first gold item (0 if absent), averaged over instances.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from statistics import mean

from bugtrail.eval.gold import normalize
from bugtrail.ingest.ast_parser import GENERIC_METHODS


def acc_at_k(ranked: Sequence[str], gold: Sequence[str], k: int) -> float:
    return float(bool(gold) and set(gold) <= set(ranked[:k]))


def recall_at_k(ranked: Sequence[str], gold: Sequence[str], k: int) -> float:
    if not gold:
        return 0.0
    return len(set(gold) & set(ranked[:k])) / len(set(gold))


def reciprocal_rank(ranked: Sequence[str], gold: Sequence[str]) -> float:
    g = set(gold)
    for i, item in enumerate(ranked, 1):
        if item in g:
            return 1.0 / i
    return 0.0


def dedupe(items: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    return [x for x in items if not (x in seen or seen.add(x))]


def instance_metrics(
    ranked_files: Sequence[str],
    ranked_functions: Sequence[str],
    gold_files: Sequence[str],
    gold_functions: Sequence[str],
) -> dict[str, float | None]:
    fns = dedupe([normalize(q) for q in ranked_functions])
    has_fn = bool(gold_functions)
    return {
        "file_acc@1": acc_at_k(ranked_files, gold_files, 1),
        "file_acc@5": acc_at_k(ranked_files, gold_files, 5),
        "file_mrr": reciprocal_rank(ranked_files, gold_files),
        # None = not applicable (the fix changes no existing function): excluded from means
        "fn_recall@5": recall_at_k(fns, gold_functions, 5) if has_fn else None,
        "fn_recall@10": recall_at_k(fns, gold_functions, 10) if has_fn else None,
        "fn_mrr": reciprocal_rank(fns, gold_functions) if has_fn else None,
    }


def aggregate(rows: Sequence[dict[str, float | None]]) -> dict[str, float]:
    keys = [k for k in rows[0] if isinstance(rows[0][k], (int, float)) or rows[0][k] is None]
    out: dict[str, float] = {}
    for k in keys:
        vals = [r[k] for r in rows if r.get(k) is not None]
        if vals:
            out[k] = mean(vals)  # type: ignore[arg-type]
    out["n"] = len(rows)
    return out


def question_type(problem: str, gold_functions: Sequence[str]) -> str:
    """`explicit` if the issue names a gold function (a distinctive identifier), else
    `implicit`: the relation must be inferred. Used only to split the results table."""
    words = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", problem))
    for q in gold_functions:
        name = q.rsplit(".", 1)[-1]
        distinctive = len(name) >= 4 and name not in GENERIC_METHODS and not name.startswith("__")
        if distinctive and name in words:
            return "explicit"
    return "implicit"
