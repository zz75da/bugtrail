"""Evaluate retrieval strategies on the SWE-bench Lite subset. Zero cost with `--llm none`.

uv run python -m bugtrail.eval.run_eval tune             # dev split -> data/eval_config.json
uv run python -m bugtrail.eval.run_eval run --split test # report: runs/<timestamp>/

Query = problem_statement only. Each instance is answered from a store indexed at its
base_commit (history cut there): the fix is never in the graph.
"""

from __future__ import annotations

import argparse
import itertools
import json
import time
from dataclasses import asdict
from pathlib import Path
from statistics import mean
from typing import Any

import relate

from bugtrail.eval.gold import Gold, gold_for
from bugtrail.eval.metrics import aggregate, instance_metrics, question_type
from bugtrail.eval.stores import ensure_store, repo_dir
from bugtrail.eval.swebench import Instance, load_instances
from bugtrail.ingest.embed import FastEmbedder
from bugtrail.llm.budget import BudgetGuard
from bugtrail.retrieval import STRATEGIES, GraphWeights, file_ranking, make_retriever

CONFIG = Path("data/eval_config.json")
FETCH_K = 50  # function hits fetched per query (files are aggregated from these)
DEFAULT_CONFIG: dict[str, Any] = {
    "file_mode": {s: "max" for s in STRATEGIES},
    "graph": asdict(GraphWeights()),
}
GRID_FILE_MODES = ("max", "sum3")
GRID_ALPHA = (0.1, 0.25, 0.5, 1.0)
GRID_COMBINE = ("sum", "max")
TABLE_COLS = ["file_acc@1", "file_acc@5", "file_mrr", "fn_recall@5", "fn_recall@10", "fn_mrr"]


def _li_file_mrr(retriever, query: str, gold: Gold, mode: str) -> float:
    """MRR from LlamaIndex's RetrieverEvaluator, used to cross-check our own value."""
    from llama_index.core.evaluation import RetrieverEvaluator

    from bugtrail.retrieval.llamaindex_adapter import BugTrailRetriever

    li = BugTrailRetriever(retriever, k=FETCH_K, level="file", file_mode=mode, fetch_k=FETCH_K)
    ev = RetrieverEvaluator.from_metric_names(["mrr"], retriever=li)
    return ev.evaluate(query=query, expected_ids=gold.files).metric_vals_dict["mrr"]


def evaluate(
    instances: list[Instance],
    variants: list[tuple[str, str, str, GraphWeights]],  # (label, strategy, file_mode, weights)
    cross_check: bool = True,
) -> list[dict[str, Any]]:
    """One row per (instance, variant) with metrics, latency and the top answers."""
    emb = FastEmbedder()
    emb.embed_query("warm-up: load the ONNX model before any timing")
    rows: list[dict[str, Any]] = []
    for inst in instances:
        db = ensure_store(inst, emb)
        gold = gold_for(repo_dir(inst), inst.base_commit, inst.patch)
        qtype = question_type(inst.problem_statement, gold.functions)
        with relate.connect(str(db), read_only=True) as conn:
            for label, strategy, mode, weights in variants:
                r = make_retriever(strategy, conn, inst.short_repo, emb, weights)
                t = time.perf_counter()
                hits = r.retrieve(inst.problem_statement, FETCH_K)
                latency = (time.perf_counter() - t) * 1000
                files = [f for f, _ in file_ranking(hits, mode)]
                m = instance_metrics(files, [h.qname for h in hits], gold.files, gold.functions)
                row = {
                    "instance_id": inst.instance_id,
                    "repo": inst.repo,
                    "split": inst.split,
                    "variant": label,
                    "strategy": strategy,
                    "qtype": qtype,
                    "latency_ms": latency,
                    "llm_tokens": 0,
                    "eur": 0.0,
                    **m,
                    "gold_files": gold.files,
                    "gold_functions": gold.functions,
                    "top_files": files[:5],
                    "top_functions": [
                        {"qname": h.qname, "score": round(h.score, 4), "path": h.explain()}
                        for h in hits[:10]
                    ],
                }
                if cross_check:
                    li = _li_file_mrr(r, inst.problem_statement, gold, mode)
                    if abs(li - m["file_mrr"]) > 1e-9:  # type: ignore[operator]
                        raise AssertionError(f"MRR mismatch {inst.instance_id} {label}: {li}")
                    row["li_file_mrr"] = li
                rows.append(row)
        print(f"{inst.instance_id} done", flush=True)
    return rows


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for label in dict.fromkeys(r["variant"] for r in rows):
        mine = [r for r in rows if r["variant"] == label]
        agg = aggregate([{k: r[k] for k in TABLE_COLS} for r in mine])
        agg["latency_ms"] = mean(r["latency_ms"] for r in mine)
        agg["llm_tokens"] = sum(r["llm_tokens"] for r in mine)
        agg["eur_per_query"] = mean(r["eur"] for r in mine)
        by_type = {}
        for qt in ("explicit", "implicit"):
            sub = [r for r in mine if r["qtype"] == qt]
            if sub:
                by_type[qt] = aggregate([{k: r[k] for k in TABLE_COLS} for r in sub])
        out[label] = {"all": agg, "by_qtype": by_type}
    return out


def dev_score(agg: dict[str, float]) -> float:
    """Tuning objective on dev: file MRR + function MRR (rank-sensitive at both levels)."""
    return agg.get("file_mrr", 0.0) + agg.get("fn_mrr", 0.0)


def tune() -> dict[str, Any]:
    dev = load_instances(split="dev")
    variants = []
    for s in STRATEGIES:
        if s != "hybrid_graph":
            variants += [(f"{s}|{mode}", s, mode, GraphWeights()) for mode in GRID_FILE_MODES]
            continue
        for mode, alpha, comb in itertools.product(GRID_FILE_MODES, GRID_ALPHA, GRID_COMBINE):
            w = GraphWeights(alpha=alpha, combine=comb)
            variants.append((f"{s}|{mode}|{alpha}|{comb}", s, mode, w))
    rows = evaluate(dev, variants, cross_check=False)
    summary = summarize(rows)
    config: dict[str, Any] = {"file_mode": {}, "graph": asdict(GraphWeights()), "dev_scores": {}}
    for s in STRATEGIES:
        best = max(
            (lbl for lbl in summary if lbl.split("|")[0] == s),
            key=lambda lbl: (dev_score(summary[lbl]["all"]), lbl),
        )
        parts = best.split("|")
        config["file_mode"][s] = parts[1]
        if s == "hybrid_graph":
            config["graph"]["alpha"] = float(parts[2])
            config["graph"]["combine"] = parts[3]
    config["dev_scores"] = {lbl: round(dev_score(v["all"]), 4) for lbl, v in summary.items()}
    CONFIG.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    out_dir = _run_dir("tune")
    (out_dir / "metrics.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    _write_rows(out_dir, rows)
    print(json.dumps(config, indent=2))
    return config


def load_config() -> dict[str, Any]:
    if CONFIG.exists():
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    return DEFAULT_CONFIG


def _run_dir(tag: str) -> Path:
    d = Path("runs") / f"{time.strftime('%Y%m%d-%H%M%S')}-{tag}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _write_rows(out_dir: Path, rows: list[dict[str, Any]]) -> None:
    with (out_dir / "instances.jsonl").open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")


def results_table(summary: dict[str, Any], split: str, n: int) -> str:
    def fmt(v: float | None) -> str:
        return "–" if v is None else f"{v:.2f}"

    head = "| Strategy | " + " | ".join(TABLE_COLS) + " | latency (ms) | LLM tokens | €/query |"
    sep = "|" + "---|" * (len(TABLE_COLS) + 4)
    lines = [f"## Results ({split} split, {n} instances, `--llm none`)", "", head, sep]
    for label, v in summary.items():
        a = v["all"]
        cells = " | ".join(fmt(a.get(c)) for c in TABLE_COLS)
        lines.append(
            f"| {label} | {cells} | {a['latency_ms']:.0f} | {a['llm_tokens']} "
            f"| {a['eur_per_query']:.2f} |"
        )
    lines += ["", "### By question type", ""]
    lines.append("| Strategy | type | n | file_acc@1 | file_acc@5 | file_mrr | fn_recall@10 |")
    lines.append("|---|---|---|---|---|---|---|")
    for label, v in summary.items():
        for qt, a in v["by_qtype"].items():
            lines.append(
                f"| {label} | {qt} | {a['n']} | {fmt(a.get('file_acc@1'))} | "
                f"{fmt(a.get('file_acc@5'))} | {fmt(a.get('file_mrr'))} | "
                f"{fmt(a.get('fn_recall@10'))} |"
            )
    return "\n".join(lines) + "\n"


def run(split: str, strategies: list[str], llm: str) -> Path:
    if llm != "none":
        raise SystemExit("only --llm none is implemented in this phase (agent: Phase 6)")
    cfg = load_config()
    weights = GraphWeights(**{k: v for k, v in cfg["graph"].items()})
    variants = [(s, s, cfg["file_mode"][s], weights) for s in strategies]
    instances = load_instances(split=split)
    rows = evaluate(instances, variants)
    summary = summarize(rows)
    out_dir = _run_dir(split)
    meta = {"split": split, "n": len(instances), "llm": llm, "config": cfg, "fetch_k": FETCH_K}
    (out_dir / "metrics.json").write_text(
        json.dumps({"meta": meta, "summary": summary}, indent=2), encoding="utf-8"
    )
    _write_rows(out_dir, rows)
    table = results_table(summary, split, len(instances))
    (out_dir / "results.md").write_text(table, encoding="utf-8")
    try:
        from bugtrail.eval.chart import bar_chart

        bar_chart(summary, out_dir / "chart.png", f"{split} split, n={len(instances)}")
    except ImportError:
        pass
    print(table)
    print(f"written to {out_dir}")
    print(BudgetGuard().summary())
    return out_dir


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m bugtrail.eval.run_eval")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("tune", help="grid on the dev split, writes data/eval_config.json")
    r = sub.add_parser("run", help="evaluate strategies on a split")
    r.add_argument("--split", default="test", choices=["dev", "test", "all"])
    r.add_argument("--strategies", default=",".join(STRATEGIES))
    r.add_argument("--llm", default="none", choices=["none", "ollama", "anthropic", "gemini"])
    args = ap.parse_args(argv)
    if args.cmd == "tune":
        tune()
        print(BudgetGuard().summary())
    else:
        run(args.split, args.strategies.split(","), args.llm)


if __name__ == "__main__":
    main()
