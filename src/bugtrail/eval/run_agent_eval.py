"""Evaluate the deterministic loop and the LLM agent through the bugtrail MCP server.

python -m bugtrail.eval.run_agent_eval run --split dev6 --brains det,qwen3:4b --out runs/p6-dev6
python -m bugtrail.eval.run_agent_eval choose --runs runs/p6-dev6       # dev6 only
python -m bugtrail.eval.run_agent_eval report --runs runs/p6-fresh --frozen data/phase6_frozen.json
(prefix each with `uv run`)

- One MCP server per bug, on that bug's base_commit store; every brain uses the same tools.
- Every trace goes to <out>/traces.jsonl (resumable: done (bug, brain) pairs are skipped)
  and to runs/agent_traces.jsonl.
- Scoring is offline from the traces: the combine rule (llm_first / rrf / anchored) and
  the file mode (max / sum3 / wtop3) are chosen on dev6 without extra LLM calls.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path
from statistics import mean
from typing import Any

import relate

from bugtrail.agent.graph import (
    COMBINE_RULES,
    Agent,
    LLMBrain,
    RuleBrain,
    final_functions,
    mcp_tools,
)
from bugtrail.eval.gold import gold_for
from bugtrail.eval.metrics import aggregate, instance_metrics, question_type
from bugtrail.eval.run_eval import TABLE_COLS
from bugtrail.eval.stats import bootstrap_ci, holm, paired
from bugtrail.eval.stores import repo_dir, store_path
from bugtrail.eval.swebench import Instance, load_instances
from bugtrail.llm.budget import BudgetGuard
from bugtrail.llm.providers import JsonLLM
from bugtrail.retrieval import FILE_MODES, Hit, file_ranking

GLOBAL_TRACES = Path("runs/agent_traces.jsonl")
SEARCH_CONFIG = Path("data/agent_search_config.json")


def make_brain(spec: str) -> Any:
    """`det` -> deterministic loop; `qwen3:4b` / `qwen3:8b+think` -> LLM agent."""
    if spec == "det":
        return RuleBrain()
    model, _, flag = spec.partition("+")
    return LLMBrain(JsonLLM(model=model, think=flag == "think"))


def _gold(inst: Instance) -> dict[str, Any] | None:
    gold = gold_for(repo_dir(inst), inst.base_commit, inst.patch)
    with relate.connect(str(store_path(inst)), read_only=True) as conn:
        known = {r["p"] for r in conn.execute("MATCH (f:File) RETURN f.path AS p")}
    files = [f for f in gold.files if f in known]
    if not files:
        return None
    return {
        "gold_files": files,
        "gold_functions": gold.functions,
        "qtype": question_type(inst.problem_statement, gold.functions, files),
    }


def _slim(trace: dict[str, Any]) -> dict[str, Any]:
    """Drop the bulky evidence text (candidate code) from a trace before logging it."""
    t = dict(trace)
    t["candidates"] = [c["qname"] for c in trace.get("candidates", [])]
    t.pop("issue", None)
    return t


async def run_split(
    instances: list[Instance],
    brains: list[str],
    out: Path,
    search_config: Path | None,
    qtype_filter: str | None = None,
) -> None:
    out.mkdir(parents=True, exist_ok=True)
    path = out / "traces.jsonl"
    done = set()
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            done.add((r["instance_id"], r["brain"]))
    built = {b: make_brain(b) for b in brains}
    for n, inst in enumerate(instances, 1):
        todo = [b for b in brains if (inst.instance_id, built[b].name) not in done]
        if not todo:
            continue
        info = _gold(inst)
        if info is None:
            print(f"[{n}/{len(instances)}] {inst.instance_id}: skipped (no indexable gold file)")
            continue
        if qtype_filter and info["qtype"] != qtype_filter:
            continue
        async with mcp_tools(store_path(inst), search_config) as tools:
            for b in todo:
                trace = await Agent(built[b], tools).run(inst.short_repo, inst.problem_statement)
                row = {
                    "instance_id": inst.instance_id,
                    "repo": inst.repo,
                    "source": inst.source,
                    "split": inst.split,
                    "brain": built[b].name,
                    **info,
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "trace": _slim(trace),
                }
                line = json.dumps(row) + "\n"
                with path.open("a", encoding="utf-8") as fh:
                    fh.write(line)
                GLOBAL_TRACES.parent.mkdir(parents=True, exist_ok=True)
                with GLOBAL_TRACES.open("a", encoding="utf-8") as fh:
                    fh.write(line)
                u = trace.get("usage", {})
                print(
                    f"[{n}/{len(instances)}] {inst.instance_id} {built[b].name}: "
                    f"{trace['seconds']:.0f}s, {trace.get('llm_calls', 0)} LLM calls, "
                    f"{u.get('tokens_in', 0)}/{u.get('tokens_out', 0)} tok, "
                    f"{len(trace.get('tool_calls', []))} tool calls",
                    flush=True,
                )


# ---------------------------------------------------------------- scoring
def read_traces(*dirs: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for d in dirs:
        p = d / "traces.jsonl"
        rows += [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
    return rows


def score(row: dict[str, Any], rule: str, mode: str) -> dict[str, Any]:
    t = row["trace"]
    fns = final_functions(t, rule)
    hits = [Hit(q, f, 1.0 / (i + 1)) for i, (q, f) in enumerate(fns)]
    files = [f for f, _ in file_ranking(hits, mode)]
    files += [f for f in t.get("search_files", []) if f not in files]
    m = instance_metrics(files, [q for q, _ in fns], row["gold_files"], row["gold_functions"])
    u = t.get("usage", {})
    return {
        "instance_id": row["instance_id"],
        "variant": f"{row['brain']}|{rule}|{mode}",
        "brain": row["brain"],
        "qtype": row["qtype"],
        "repo": row["repo"],
        "latency_ms": 1000 * t.get("seconds", 0.0),
        "llm_tokens": u.get("tokens_in", 0) + u.get("tokens_out", 0),
        "llm_calls": t.get("llm_calls", 0),
        "tool_calls": len(t.get("tool_calls", [])),
        "followup": t.get("rounds", 1) > 1,
        "eur": 0.0,
        **m,
    }


def all_scores(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for r in rows:
        rules = ("llm_first", "anchored") if r["brain"] == "deterministic" else COMBINE_RULES
        for rule in rules:
            for mode in FILE_MODES:
                out.append(score(r, rule, mode))
    return out


def objective(a: dict[str, Any]) -> float:
    return (a.get("file_mrr") or 0.0) + (a.get("fn_mrr") or 0.0)


def choose(rows: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    """Per brain: the (rule, file mode) with the best file MRR + fn MRR. Dev6 only."""
    scored = all_scores(rows)
    best: dict[str, dict[str, Any]] = {}
    for v in sorted({s["variant"] for s in scored}):
        mine = [s for s in scored if s["variant"] == v]
        a = aggregate([{k: s[k] for k in TABLE_COLS} for s in mine])
        brain, rule, mode = v.split("|")
        print(f"{v:45} n={a['n']:3} " + " ".join(f"{c}={a.get(c) or 0:.3f}" for c in TABLE_COLS))
        if brain not in best or objective(a) > best[brain]["obj"]:
            best[brain] = {"rule": rule, "file_mode": mode, "obj": round(objective(a), 4)}
    return best


def report(rows: list[dict[str, Any]], frozen: dict[str, Any]) -> str:
    """Main table with CIs, per question type, and the pre-registered paired tests."""
    picks = frozen["agent_choice"]
    scored = [
        score(r, picks[r["brain"]]["rule"], picks[r["brain"]]["file_mode"])
        for r in rows
        if r["brain"] in picks
    ]
    by = {(s["instance_id"], s["brain"]): s for s in scored}
    brains = list(dict.fromkeys(s["brain"] for s in scored))
    lines = [
        "| System | n | file_acc@1 | file_acc@5 [95% CI] | file_mrr [95% CI] | "
        "fn_recall@10 [95% CI] | fn_mrr | s/bug | LLM tok/bug | tool calls/bug | €/bug |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]

    def ci(vals: list[float]) -> str:
        m, lo, hi = bootstrap_ci(vals)
        return f"{m:.2f} [{lo:.2f}, {hi:.2f}]"

    for qt in (None, "names_symbol", "no_symbol"):
        if qt:
            lines += ["", f"**{qt}**", "", lines[0], lines[1]]
        for b in brains:
            mine = [s for s in scored if s["brain"] == b and (qt is None or s["qtype"] == qt)]
            if not mine:
                continue
            fr = [s["fn_recall@10"] for s in mine if s["fn_recall@10"] is not None]
            fm = [s["fn_mrr"] for s in mine if s["fn_mrr"] is not None]
            lines.append(
                f"| {b} | {len(mine)} | {mean(s['file_acc@1'] for s in mine):.2f} | "
                f"{ci([s['file_acc@5'] for s in mine])} | {ci([s['file_mrr'] for s in mine])} | "
                f"{ci(fr)} | {mean(fm):.2f} | {mean(s['latency_ms'] for s in mine) / 1000:.0f} | "
                f"{mean(s['llm_tokens'] for s in mine):.0f} | "
                f"{mean(s['tool_calls'] for s in mine):.1f} | 0.00 |"
            )
    lines += [
        "",
        "| Hypothesis | comparison | scope | metric | n | diff [95% CI] | W/T/L | sign p "
        "| Holm p (primary) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    results: dict[str, Any] = {}
    for h in frozen["hypotheses"]:
        a, b_, scope, metric = h["baseline"], h["system"], h["scope"], h["metric"]
        ids = [
            i
            for (i, br) in by
            if br == a
            and (i, b_) in by
            and (scope == "all" or by[(i, a)]["qtype"] == scope)
            and by[(i, a)][metric] is not None
        ]
        if ids:
            results[h["id"]] = paired(
                [by[(i, a)][metric] for i in ids], [by[(i, b_)][metric] for i in ids]
            )
    primary = [h["id"] for h in frozen["hypotheses"] if h.get("primary") and h["id"] in results]
    adj = dict(zip(primary, holm([results[i].p_sign for i in primary]), strict=True))
    for h in frozen["hypotheses"]:
        a, b_, scope, metric = h["baseline"], h["system"], h["scope"], h["metric"]
        p = results.get(h["id"])
        if p is None:
            lines.append(f"| {h['id']} | {b_} vs {a} | {scope} | {metric} | 0 | not run | | | |")
            continue
        holm_p = f"{adj[h['id']]:.4f}" if h["id"] in adj else ""
        lines.append(
            f"| {h['id']} | {b_} vs {a} | {scope} | {metric} | {p.n} | "
            f"{p.mean_diff:+.3f} [{p.lo:+.3f}, {p.hi:+.3f}] | "
            f"{p.wins}/{p.ties}/{p.losses} | {p.p_sign:.4f} | {holm_p} |"
        )
    lines += ablation(rows, frozen.get("ablation"))
    return "\n".join(lines) + "\n"


def ablation(rows: list[dict[str, Any]], spec: dict[str, Any] | None) -> list[str]:
    """File-mode ablation for one brain: each mode's file metrics, and each mode paired
    against `spec["system"]` (the weighted top-3) on file MRR."""
    if not spec:
        return []
    mine = [r for r in rows if r["brain"] == spec["brain"]]
    if not mine:
        return ["", f"Ablation: no traces for {spec['brain']}."]
    rule = spec.get("rule", "llm_first")
    per = {m: [score(r, rule, m) for r in mine] for m in FILE_MODES}
    ref = spec["system"]
    out = [
        "",
        f"**Ablation ({spec['id']}): file mode, {spec['brain']}, n = {len(mine)}**",
        "",
        f"| File mode | file_acc@1 | file_acc@5 | file_mrr | file_mrr: {ref} minus this [95% CI] "
        "| W/T/L | sign p |",
        "|---|---|---|---|---|---|---|",
    ]
    for m in FILE_MODES:
        s = per[m]
        row = (
            f"| {m} | {mean(x['file_acc@1'] for x in s):.3f} | "
            f"{mean(x['file_acc@5'] for x in s):.3f} | {mean(x['file_mrr'] for x in s):.3f} |"
        )
        if m == ref:
            out.append(row + " (reference) | | |")
            continue
        p = paired([x["file_mrr"] for x in s], [x["file_mrr"] for x in per[ref]])
        out.append(
            row + f" {p.mean_diff:+.3f} [{p.lo:+.3f}, {p.hi:+.3f}] | "
            f"{p.wins}/{p.ties}/{p.losses} | {p.p_sign:.4f} |"
        )
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m bugtrail.eval.run_agent_eval")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--split", required=True, choices=["dev6", "tune", "fresh"])
    r.add_argument("--brains", default="det,qwen3:4b")
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--search-config", type=Path, default=SEARCH_CONFIG)
    r.add_argument("--qtype", choices=["names_symbol", "no_symbol"])
    r.add_argument("--limit", type=int, default=0, help="first N bugs only (smoke tests)")
    c = sub.add_parser("choose")
    c.add_argument("--runs", type=Path, nargs="+", required=True)
    p = sub.add_parser("report")
    p.add_argument("--runs", type=Path, nargs="+", required=True)
    p.add_argument("--frozen", type=Path, required=True)
    args = ap.parse_args(argv)
    if args.cmd == "run":
        insts = load_instances(args.split)
        if args.limit:
            insts = insts[: args.limit]
        cfg = args.search_config if args.search_config.exists() else None
        asyncio.run(run_split(insts, args.brains.split(","), args.out, cfg, args.qtype))
        print(BudgetGuard().summary())
    elif args.cmd == "choose":
        print(json.dumps(choose(read_traces(*args.runs)), indent=2))
    else:
        frozen = json.loads(args.frozen.read_text(encoding="utf-8"))
        text = report(read_traces(*args.runs), frozen)
        (args.runs[0] / "results.md").write_text(text, encoding="utf-8")
        print(text)


if __name__ == "__main__":
    main()
