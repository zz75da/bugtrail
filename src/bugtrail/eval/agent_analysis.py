"""Phase 6 analysis of the frozen fresh150 agent run (no re-runs, no re-tuning).

uv run python -m bugtrail.eval.agent_analysis --static runs/<static fresh run> \
    --runs runs/p6-fresh runs/p6-fresh-8b --frozen data/phase6_frozen.json [--replay 20]

1. Rescue: bugs where hybrid_mentions has no gold function in its top 10; how many each
   agent brings into its top 10, and through which list (issue search, symbol lookup, LLM
   keyword search, follow-up query). The "1 hop" subset: gold function one typed edge from a
   hybrid_mentions top-3 hit. A rescue counts as a graph hop only if the follow-up query
   names the gold function and the gold function is a caller of a judged candidate (the
   only graph evidence the judge sees).
2. Per-bug improved / degraded / unchanged vs hybrid_mentions, per question type.
3. Time per bug: LLM inference vs tool calls (MCP round trip) vs the rest; tool calls; and,
   from an offline replay of recorded tool calls on a sample of bugs, Relate queries per
   tool call and the share of tool time spent inside Relate.
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median
from typing import Any

import relate

from bugtrail.agent.graph import final_functions
from bugtrail.eval.gold import normalize
from bugtrail.eval.run_agent_eval import read_traces, score
from bugtrail.eval.stores import store_path
from bugtrail.eval.swebench import load_instances

HOP_EDGES = "CALLS|TESTS|CO_CHANGED|IMPLEMENTS_HOOK"
ONE_HOP = (
    f"MATCH (a:Function {{qname: $a}})-[:{HOP_EDGES}]-(b:Function {{qname: $b}}) "
    "RETURN count(*) AS n"
)
CALLS_ANY = (
    "MATCH (g:Function {qname: $g})-[:CALLS]->(c:Function) WHERE c.qname IN $cands "
    "RETURN count(*) AS n"
)
METRICS = ("file_mrr", "fn_recall@10")


def static_rows(run: Path, variant: str = "hybrid_mentions") -> dict[str, dict[str, Any]]:
    rows = (json.loads(x) for x in (run / "instances.jsonl").read_text("utf-8").splitlines())
    return {r["instance_id"]: r for r in rows if r["variant"] == variant}


def _norm(qs: list[str]) -> list[str]:
    return [normalize(q) for q in qs]


def one_hop_bugs(srows: dict[str, dict[str, Any]]) -> set[str]:
    """Bugs whose top-1 isn't gold but a gold fn is one typed edge from a top-3 hit."""
    insts = {i.instance_id: i for i in load_instances("fresh")}
    out = set()
    for iid, r in srows.items():
        gold = r["gold_functions"]
        top = [f["qname"] for f in r["top_functions"]][:3]
        if not gold or not top or normalize(top[0]) in gold or iid not in insts:
            continue
        with relate.connect(str(store_path(insts[iid])), read_only=True) as conn:
            for t in top:
                if any(
                    t != g and next(iter(conn.execute(ONE_HOP, {"a": t, "b": g})))["n"] > 0
                    for g in gold
                ):
                    out.add(iid)
                    break
    return out


def _sources(trace: dict[str, Any], gold: set[str]) -> list[str]:
    """Which lists of the trace contained a gold function."""
    kws = set(trace.get("keywords", []))
    src = []
    for name, lst in trace.get("lists", {}).items():
        if not gold & set(_norm([h["qname"] for h in lst])):
            continue
        if name == "issue":
            src.append("issue search")
        elif name.startswith("symbol:"):
            src.append("symbol lookup")
        elif name.removeprefix("query:") in kws:
            src.append("LLM keyword search")
        else:
            src.append("follow-up query")
    return src


def _graph_hop(trace: dict[str, Any], gold: set[str], conn: Any) -> bool:
    """Gold reached by a follow-up query that names it, and the gold function calls a judged
    candidate (so the judge was shown it as a caller)."""
    kws = set(trace.get("keywords", []))
    follow = [q for q in trace.get("queries_done", []) if q not in kws]
    if not follow:
        return False
    cands = list(trace.get("candidates", []))
    for g in gold:
        named = any(g.rsplit(".", 1)[-1] in q for q in follow)
        if named and next(iter(conn.execute(CALLS_ANY, {"g": g, "cands": cands})))["n"] > 0:
            return True
    return False


def rescue(
    srows: dict[str, dict[str, Any]],
    traces: list[dict[str, Any]],
    picks: dict[str, dict[str, str]],
    hop1: set[str],
) -> list[str]:
    insts = {i.instance_id: i for i in load_instances("fresh")}
    missed = {
        iid
        for iid, r in srows.items()
        if r["gold_functions"]
        and not set(r["gold_functions"]) & set(_norm([f["qname"] for f in r["top_functions"]]))
    }
    lines = [
        f"hybrid_mentions has no gold function in its top 10 on {len(missed)} bugs "
        f"({len(missed & hop1)} of them in the 1-hop set of {len(hop1)}).",
        "",
        "| System | scope | bugs | gold fn into top 10 | via | best gold rank up / down / same "
        "vs hybrid_mentions | graph-hop moves |",
        "|---|---|---|---|---|---|---|",
    ]
    by_brain: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for t in traces:
        if t["brain"] in picks:
            by_brain[t["brain"]].append(t)

    def best(ranked: list[str], gold: set[str]) -> int:
        # hybrid_mentions rows keep only a top 10: anything below counts as 11 for both
        return next((i for i, q in enumerate(ranked[:10], 1) if q in gold), 11)

    for brain, rows in by_brain.items():
        rule = picks[brain]["rule"]
        for scope, ids in (("no gold in top 10", missed), ("1 hop from top 3", hop1)):
            mine = [r for r in rows if r["instance_id"] in ids and r["gold_functions"]]
            got, via, hops, moves = 0, Counter(), 0, Counter()
            for r in mine:
                gold = set(r["gold_functions"])
                ranked = _norm([q for q, _ in final_functions(r["trace"], rule)])
                hm = _norm([f["qname"] for f in srows[r["instance_id"]]["top_functions"]])
                a, b = best(hm, gold), best(ranked, gold)
                move = "up" if b < a else "down" if b > a else "same"
                moves[move] += 1
                entered = b <= 10 < a
                got += entered
                if entered:
                    via.update(set(_sources(r["trace"], gold)))
                if move == "up":
                    with relate.connect(
                        str(store_path(insts[r["instance_id"]])), read_only=True
                    ) as conn:
                        hops += _graph_hop(r["trace"], gold, conn)
            vias = ", ".join(f"{k} {v}" for k, v in via.most_common()) or "-"
            lines.append(
                f"| {brain} | {scope} | {len(mine)} | {got} | {vias} | "
                f"{moves['up']} / {moves['down']} / {moves['same']} | {hops} |"
            )
    return lines


def changes(
    srows: dict[str, dict[str, Any]],
    traces: list[dict[str, Any]],
    picks: dict[str, dict[str, str]],
) -> list[str]:
    lines = [
        "| System | metric | scope | n | improved | degraded | unchanged |",
        "|---|---|---|---|---|---|---|",
    ]
    scored = [
        score(r, picks[r["brain"]]["rule"], picks[r["brain"]]["file_mode"])
        for r in traces
        if r["brain"] in picks and r["instance_id"] in srows
    ]
    for brain in dict.fromkeys(s["brain"] for s in scored):
        for m in METRICS:
            for qt in ("all", "names_symbol", "no_symbol"):
                c = Counter()
                for s in scored:
                    if s["brain"] != brain or (qt != "all" and s["qtype"] != qt):
                        continue
                    a, b = srows[s["instance_id"]][m], s[m]
                    if a is None or b is None:
                        continue
                    c["improved" if b > a + 1e-9 else "degraded" if b < a - 1e-9 else "same"] += 1
                n = sum(c.values())
                if n:
                    lines.append(
                        f"| {brain} | {m} | {qt} | {n} | {c['improved']} | {c['degraded']} "
                        f"| {c['same']} |"
                    )
    return lines


def vs_static(
    srows: dict[str, dict[str, Any]],
    traces: list[dict[str, Any]],
    picks: dict[str, dict[str, str]],
) -> list[str]:
    """Paired difference (system minus hybrid_mentions) with bootstrap CI and sign test."""
    from bugtrail.eval.stats import paired

    lines = [
        "| System | scope | metric | n | hybrid_mentions | system | diff [95% CI] "
        "| W/T/L | sign p |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    scored = [
        score(r, picks[r["brain"]]["rule"], picks[r["brain"]]["file_mode"])
        for r in traces
        if r["brain"] in picks and r["instance_id"] in srows
    ]
    for brain in dict.fromkeys(s["brain"] for s in scored):
        for qt in ("all", "names_symbol", "no_symbol"):
            for m in ("file_mrr", "file_acc@5", "fn_recall@10"):
                pairs = [
                    (srows[s["instance_id"]][m], s[m])
                    for s in scored
                    if s["brain"] == brain
                    and (qt == "all" or s["qtype"] == qt)
                    and s[m] is not None
                    and srows[s["instance_id"]][m] is not None
                ]
                if not pairs:
                    continue
                a, b = [x for x, _ in pairs], [y for _, y in pairs]
                p = paired(a, b)
                lines.append(
                    f"| {brain} | {qt} | {m} | {p.n} | {mean(a):.3f} | {mean(b):.3f} | "
                    f"{p.mean_diff:+.3f} [{p.lo:+.3f}, {p.hi:+.3f}] | "
                    f"{p.wins}/{p.ties}/{p.losses} | {p.p_sign:.3f} |"
                )
    return lines


def timing(traces: list[dict[str, Any]], brains: list[str]) -> list[str]:
    lines = [
        "| System | n | s/bug (median) | LLM s | tool-call s | rest s | LLM calls | tool calls "
        "(search / symbol / code / neighbors) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for b in brains:
        mine = [r["trace"] for r in traces if r["brain"] == b]
        if not mine:
            continue
        tot = [t["seconds"] for t in mine]
        llm = [t.get("usage", {}).get("llm_seconds", 0.0) for t in mine]
        tool = [sum(c["ms"] for c in t.get("tool_calls", [])) / 1000 for t in mine]
        rest = [max(0.0, a - x - y) for a, x, y in zip(tot, llm, tool, strict=True)]
        per = Counter()
        for t in mine:
            per.update(c["tool"] for c in t.get("tool_calls", []))
        k = len(mine)
        lines.append(
            f"| {b} | {k} | {mean(tot):.1f} ({median(tot):.1f}) | {mean(llm):.1f} | "
            f"{mean(tool):.2f} | {mean(rest):.2f} | "
            f"{mean(t.get('llm_calls', 0) for t in mine):.1f} | "
            f"{sum(per.values()) / k:.1f} ({per['search_code'] / k:.1f} / "
            f"{per['find_symbol'] / k:.1f} / {per['get_code'] / k:.1f} / "
            f"{per['neighbors'] / k:.1f}) |"
        )
    return lines


class _CountingConn:
    """Proxy around a Relate connection: counts and times `execute` calls."""

    def __init__(self, conn: Any) -> None:
        self._conn, self.calls, self.seconds = conn, 0, 0.0

    def execute(self, *a: Any, **kw: Any) -> Any:
        t = time.perf_counter()
        out = list(self._conn.execute(*a, **kw))
        self.seconds += time.perf_counter() - t
        self.calls += 1
        return out

    def __getattr__(self, name: str) -> Any:
        return getattr(self._conn, name)


def replay(traces: list[dict[str, Any]], brain: str, n: int) -> list[str]:
    """Re-issue the recorded tool calls of `n` bugs in-process, counting Relate queries."""
    from bugtrail.ingest.embed import FastEmbedder
    from bugtrail.tools import Toolbox

    insts = {i.instance_id: i for i in load_instances("fresh")}
    emb = FastEmbedder()
    cfg = json.loads(Path("data/agent_search_config.json").read_text(encoding="utf-8"))
    per_tool: dict[str, list[tuple[int, float, float]]] = defaultdict(list)
    mine = [r for r in traces if r["brain"] == brain][:n]
    for r in mine:
        tb = Toolbox.open(store_path(insts[r["instance_id"]]), emb, config=cfg)
        conn = _CountingConn(tb.conn)
        tb.conn = conn
        for c in r["trace"].get("tool_calls", []):
            q0, s0, t0 = conn.calls, conn.seconds, time.perf_counter()
            getattr(tb, c["tool"])(**c["args"])
            per_tool[c["tool"]].append(
                (conn.calls - q0, conn.seconds - s0, time.perf_counter() - t0)
            )
        tb.close()
    lines = [
        f"Replay of the recorded tool calls of {len(mine)} {brain} bugs, in-process (no MCP):",
        "",
        "| Tool | calls | Relate queries / call | ms / call (in-process) | share in Relate |",
        "|---|---|---|---|---|",
    ]
    for tool, xs in sorted(per_tool.items()):
        q = mean(x[0] for x in xs)
        rs, ts = sum(x[1] for x in xs), sum(x[2] for x in xs)
        lines.append(
            f"| {tool} | {len(xs)} | {q:.1f} | {1000 * ts / len(xs):.1f} | "
            f"{(rs / ts if ts else 0):.0%} |"
        )
    tot_q = sum(x[0] for xs in per_tool.values() for x in xs)
    lines.append(f"\nRelate queries per bug: {tot_q / max(1, len(mine)):.0f}")
    return lines


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m bugtrail.eval.agent_analysis")
    ap.add_argument("--static", type=Path, required=True)
    ap.add_argument("--runs", type=Path, nargs="+", required=True)
    ap.add_argument("--frozen", type=Path, default=Path("data/phase6_frozen.json"))
    ap.add_argument("--replay", type=int, default=0, help="bugs per brain to replay (item 3)")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    picks = json.loads(args.frozen.read_text("utf-8"))["agent_choice"]
    srows = static_rows(args.static)
    traces = [t for t in read_traces(*args.runs) if t["instance_id"] in srows]
    hop1 = one_hop_bugs(srows)
    brains = list(dict.fromkeys(t["brain"] for t in traces))
    out = [
        "## Rescue",
        "",
        *rescue(srows, traces, picks, hop1),
        "",
        "## Paired difference vs hybrid_mentions",
        "",
        *vs_static(srows, traces, picks),
        "",
        "## Per-bug change vs hybrid_mentions",
        "",
        *changes(srows, traces, picks),
        "",
        "## Time per bug",
        "",
        *timing(traces, brains),
    ]
    if args.replay:
        for b in brains:
            out += ["", *replay(traces, b, args.replay)]
    text = "\n".join(out) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
