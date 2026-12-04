"""Paired comparison of two static eval runs on the same bugs, per strategy.

uv run python -m bugtrail.eval.compare_runs runs/<baseline> runs/<new> [--label-a 5b --label-b p6]

Reads each run's instances.jsonl (one row per bug x variant), pairs rows by
(instance_id, variant), and prints mean(new - baseline) with a bootstrap 95% CI,
wins/ties/losses and the exact sign test, overall and per question type. Analysis only.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from bugtrail.eval.stats import paired

METRICS = ("file_mrr", "file_acc@5", "fn_recall@10")
SCOPES = ("all", "names_symbol", "no_symbol")


def load(run: Path) -> dict[tuple[str, str], dict[str, Any]]:
    rows = (json.loads(x) for x in (run / "instances.jsonl").read_text("utf-8").splitlines())
    return {(r["instance_id"], r["variant"]): r for r in rows}


def compare(a: Path, b: Path, la: str = "A", lb: str = "B") -> str:
    ra, rb = load(a), load(b)
    keys = sorted(set(ra) & set(rb))
    variants = list(dict.fromkeys(v for _, v in keys))
    lines = [
        f"| Strategy | scope | n | metric | {la} | {lb} | {lb} - {la} [95% CI] | W/T/L | sign p |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for v in variants:
        for scope in SCOPES:
            ids = [
                i
                for (i, vv) in keys
                if vv == v and (scope == "all" or ra[(i, v)]["qtype"] == scope)
            ]
            for m in METRICS:
                pairs = [
                    (ra[(i, v)][m], rb[(i, v)][m])
                    for i in ids
                    if ra[(i, v)][m] is not None and rb[(i, v)][m] is not None
                ]
                if not pairs:
                    continue
                xa, xb = [p[0] for p in pairs], [p[1] for p in pairs]
                p = paired(xa, xb)
                lines.append(
                    f"| {v} | {scope} | {p.n} | {m} | {sum(xa) / p.n:.3f} | {sum(xb) / p.n:.3f} | "
                    f"{p.mean_diff:+.3f} [{p.lo:+.3f}, {p.hi:+.3f}] | "
                    f"{p.wins}/{p.ties}/{p.losses} | {p.p_sign:.3f} |"
                )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m bugtrail.eval.compare_runs")
    ap.add_argument("baseline", type=Path)
    ap.add_argument("new", type=Path)
    ap.add_argument("--label-a", default="A")
    ap.add_argument("--label-b", default="B")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    text = compare(args.baseline, args.new, args.label_a, args.label_b)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
