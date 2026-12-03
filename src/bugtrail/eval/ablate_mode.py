"""Diagnostic only: is the mention gain just the file-aggregation mode? Not used for tuning.

uv run python -m bugtrail.eval.ablate_mode   (fresh split; prints paired comparisons)
"""

import json

from bugtrail.eval.run_eval import evaluate, load_config, weights_for
from bugtrail.eval.stats import paired
from bugtrail.eval.swebench import load_instances
from bugtrail.retrieval import GraphWeights

cfg = load_config()
variants = [
    ("hybrid|max", "hybrid", "max", GraphWeights()),
    ("hybrid|sum3", "hybrid", "sum3", GraphWeights()),
    ("hybrid_mentions|max", "hybrid_mentions", "max", weights_for(cfg, "hybrid_mentions")),
    ("hybrid_mentions|sum3", "hybrid_mentions", "sum3", weights_for(cfg, "hybrid_mentions")),
]
rows, skipped = evaluate(load_instances("fresh"), variants, cross_check=False)
by = {(r["instance_id"], r["variant"]): r for r in rows}
ids = list(dict.fromkeys(r["instance_id"] for r in rows))
out = {}
for a, b in [
    ("hybrid|max", "hybrid|sum3"),
    ("hybrid|sum3", "hybrid_mentions|sum3"),
    ("hybrid|max", "hybrid_mentions|max"),
]:
    for m in ("file_mrr", "file_acc@1", "file_acc@5"):
        p = paired([by[(i, a)][m] for i in ids], [by[(i, b)][m] for i in ids])
        out[f"{b} vs {a} | {m}"] = p.text()
for v in variants:
    vals = [by[(i, v[0])]["file_mrr"] for i in ids]
    out[f"mean file_mrr {v[0]}"] = round(sum(vals) / len(vals), 3)
print(json.dumps(out, indent=1))
