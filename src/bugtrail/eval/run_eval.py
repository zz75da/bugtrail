"""Evaluate retrieval strategies on SWE-bench instances. Zero cost with `--llm none`.

uv run python -m bugtrail.eval.run_eval tune               # tune split -> data/eval_config.json
uv run python -m bugtrail.eval.run_eval run --split fresh  # clean test set -> runs/<timestamp>/

Query = problem_statement only. Each instance is answered from a store indexed at its
base_commit (history cut there): the fix is never in the graph. Tuning only reads the tune split.
"""

from __future__ import annotations

import argparse
import itertools
import json
import time
from dataclasses import asdict, replace
from pathlib import Path
from statistics import mean
from typing import Any

import relate

from bugtrail.eval.gold import Gold, gold_for
from bugtrail.eval.metrics import aggregate, instance_metrics, question_type
from bugtrail.eval.stats import bootstrap_ci, paired
from bugtrail.eval.stores import ensure_store, repo_dir
from bugtrail.eval.swebench import Instance, load_instances
from bugtrail.ingest.embed import FastEmbedder
from bugtrail.llm.budget import BudgetGuard
from bugtrail.retrieval import STRATEGIES, GraphWeights, file_ranking, make_retriever
from bugtrail.retrieval.mentions import resolve_mentions

CONFIG = Path("data/eval_config.json")  # Phase 5b (tuned on tune23)
CONFIG_P6 = Path("data/eval_config_p6.json")  # Phase 6 (tuned on dev6, frozen before fresh)
FETCH_K = 50  # function hits fetched per query (files are aggregated from these)
GRAPHLIKE = ("hybrid_mentions", "hybrid_graph")
GRID_FILE_MODES = ("max", "sum3", "wtop3")
GRID_MENTION_FN = (0.5, 1.0)
GRID_MENTION_FILE = (0.1, 0.3)
GRID_ALPHA = (0.1, 0.25, 0.5)
GRID_COMBINE = ("sum", "max")
TABLE_COLS = ["file_acc@1", "file_acc@5", "file_mrr", "fn_recall@5", "fn_recall@10", "fn_mrr"]
CI_COLS = ["file_acc@5", "file_mrr", "fn_recall@10"]
QTYPES = ("names_symbol", "no_symbol")
PAIRS = [
    ("hybrid", "hybrid_mentions"),
    ("hybrid", "hybrid_graph"),
    ("hybrid_mentions", "hybrid_graph"),
]
PAIR_METRICS = ["file_mrr", "file_acc@5", "fn_recall@10"]
Variant = tuple[str, str, str, GraphWeights]  # (label, strategy, file_mode, weights)


def _li_file_mrr(retriever, query: str, gold: Gold, mode: str) -> float:
    """MRR from LlamaIndex's RetrieverEvaluator, used to cross-check our own value."""
    from llama_index.core.evaluation import RetrieverEvaluator

    from bugtrail.retrieval.llamaindex_adapter import BugTrailRetriever

    li = BugTrailRetriever(retriever, k=FETCH_K, level="file", file_mode=mode, fetch_k=FETCH_K)
    ev = RetrieverEvaluator.from_metric_names(["mrr"], retriever=li)
    return ev.evaluate(query=query, expected_ids=gold.files).metric_vals_dict["mrr"]


def evaluate(
    instances: list[Instance],
    variants: list[Variant],
    cross_check: bool = True,
    production_only: bool = False,
) -> tuple[list[dict[str, Any]], list[str]]:
    """One row per (instance, variant). Returns (rows, skipped instance ids).

    An instance is skipped when its fix touches no indexable production file (e.g. docs
    only, or a file the parser can't read): no file can be "right", so it can't be scored.
    """
    emb = FastEmbedder()
    emb.embed_query("warm-up: load the ONNX model before any timing")
    rows: list[dict[str, Any]] = []
    skipped: list[str] = []
    for inst in instances:
        gold = gold_for(repo_dir(inst), inst.base_commit, inst.patch)
        db = ensure_store(inst, emb)
        with relate.connect(str(db), read_only=True) as conn:
            known = {r["p"] for r in conn.execute("MATCH (f:File) RETURN f.path AS p")}
            gold.files = [f for f in gold.files if f in known]
            if not gold.files:
                skipped.append(inst.instance_id)
                continue
            qtype = question_type(inst.problem_statement, gold.functions, gold.files)
            n_mentions = len(resolve_mentions(conn, inst.short_repo, inst.problem_statement))
            for label, strategy, mode, weights in variants:
                r = make_retriever(strategy, conn, inst.short_repo, emb, weights, production_only)
                t = time.perf_counter()
                hits = r.retrieve(inst.problem_statement, FETCH_K)
                latency = (time.perf_counter() - t) * 1000
                files = [f for f, _ in file_ranking(hits, mode)]
                m = instance_metrics(files, [h.qname for h in hits], gold.files, gold.functions)
                row = {
                    "instance_id": inst.instance_id,
                    "repo": inst.repo,
                    "split": inst.split,
                    "source": inst.source,
                    "variant": label,
                    "strategy": strategy,
                    "qtype": qtype,
                    "mention_hits": n_mentions,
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
    return rows, skipped


def _ci(rows: list[dict[str, Any]], col: str) -> list[float] | None:
    vals = [r[col] for r in rows if r.get(col) is not None]
    return list(bootstrap_ci(vals)) if vals else None


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for label in dict.fromkeys(r["variant"] for r in rows):
        mine = [r for r in rows if r["variant"] == label]
        agg = aggregate([{k: r[k] for k in TABLE_COLS} for r in mine])
        agg["latency_ms"] = mean(r["latency_ms"] for r in mine)
        agg["llm_tokens"] = sum(r["llm_tokens"] for r in mine)
        agg["eur_per_query"] = mean(r["eur"] for r in mine)
        by_type = {}
        for qt in QTYPES:
            sub = [r for r in mine if r["qtype"] == qt]
            if sub:
                by_type[qt] = aggregate([{k: r[k] for k in TABLE_COLS} for r in sub])
                by_type[qt]["ci"] = {c: _ci(sub, c) for c in CI_COLS}
        out[label] = {"all": agg, "ci": {c: _ci(mine, c) for c in CI_COLS}, "by_qtype": by_type}
    return out


def paired_report(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Paired comparisons on the same bugs: overall and per question type."""
    by = {(r["instance_id"], r["variant"]): r for r in rows}
    ids = list(dict.fromkeys(r["instance_id"] for r in rows))
    out: dict[str, Any] = {}
    for a, b in PAIRS:
        if (ids[0], a) not in by or (ids[0], b) not in by:
            continue
        for scope in ("all", *QTYPES):
            scope_ids = [i for i in ids if scope == "all" or by[(i, a)]["qtype"] == scope]
            for metric in PAIR_METRICS:
                pairs = [
                    (by[(i, a)][metric], by[(i, b)][metric])
                    for i in scope_ids
                    if by[(i, a)][metric] is not None
                ]
                if pairs:
                    p = paired([x for x, _ in pairs], [y for _, y in pairs])
                    out[f"{b} vs {a} | {scope} | {metric}"] = asdict(p) | {"text": p.text()}
    return out


def objective(agg: dict[str, float]) -> float:
    """Tuning objective: file MRR + function MRR (rank-sensitive at both levels)."""
    return agg.get("file_mrr", 0.0) + agg.get("fn_mrr", 0.0)


def tune_variants() -> list[Variant]:
    variants: list[Variant] = []
    for s in ("bm25", "vector", "hybrid"):
        variants += [(f"{s}|{m}", s, m, GraphWeights()) for m in GRID_FILE_MODES]
    for mode, mfn, mfile in itertools.product(GRID_FILE_MODES, GRID_MENTION_FN, GRID_MENTION_FILE):
        w = GraphWeights(mention_fn=mfn, mention_file=mfile, expand=False)
        variants.append(
            (f"hybrid_mentions|{mode}|mfn={mfn}|mfile={mfile}", "hybrid_mentions", mode, w)
        )
    for mode, mfn, mfile, alpha, comb in itertools.product(
        GRID_FILE_MODES, GRID_MENTION_FN, GRID_MENTION_FILE, GRID_ALPHA, GRID_COMBINE
    ):
        w = GraphWeights(mention_fn=mfn, mention_file=mfile, alpha=alpha, combine=comb)
        label = f"hybrid_graph|{mode}|mfn={mfn}|mfile={mfile}|a={alpha}|{comb}"
        variants.append((label, "hybrid_graph", mode, w))
    return variants


def tune(split: str = "tune", production_only: bool = False, out: Path = CONFIG) -> dict[str, Any]:
    variants = tune_variants()
    rows, skipped = evaluate(
        load_instances(split=split), variants, cross_check=False, production_only=production_only
    )
    summary = summarize(rows)
    weights_by_label = {lbl: w for lbl, _, _, w in variants}
    config: dict[str, Any] = {
        "tuned_on": split,
        "production_only": production_only,
        "file_mode": {},
        "weights": {},
        "scores": {},
    }
    for s in STRATEGIES:
        best = max(
            (lbl for lbl in summary if lbl.split("|")[0] == s),
            key=lambda lbl: (objective(summary[lbl]["all"]), lbl),
        )
        config["file_mode"][s] = best.split("|")[1]
        if s in GRAPHLIKE:
            config["weights"][s] = asdict(weights_by_label[best])
    config["scores"] = {lbl: round(objective(v["all"]), 4) for lbl, v in summary.items()}
    config["skipped"] = skipped
    out.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    out_dir = _run_dir(f"tune-{split}" + ("-prod" if production_only else ""))
    (out_dir / "metrics.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    _write_rows(out_dir, rows)
    print(json.dumps({k: v for k, v in config.items() if k != "scores"}, indent=2))
    return config


def load_config(path: Path = CONFIG) -> dict[str, Any]:
    cfg = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    cfg.setdefault("file_mode", {})
    weights = cfg.setdefault("weights", {})
    if "graph" in cfg:  # Phase 5 format (data/eval_config_v1.json)
        weights.setdefault("hybrid_graph", cfg["graph"])
    return cfg


def weights_for(cfg: dict[str, Any], strategy: str) -> GraphWeights:
    w = GraphWeights(**cfg["weights"].get(strategy, {}))
    return replace(w, expand=False) if strategy == "hybrid_mentions" else w


def _run_dir(tag: str) -> Path:
    d = Path("runs") / f"{time.strftime('%Y%m%d-%H%M%S')}-{tag}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _write_rows(out_dir: Path, rows: list[dict[str, Any]]) -> None:
    with (out_dir / "instances.jsonl").open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")


def _f(v: float | None) -> str:
    return "–" if v is None else f"{v:.2f}"


def _fci(ci: list[float] | None) -> str:
    return "–" if not ci else f"{ci[0]:.2f} [{ci[1]:.2f}, {ci[2]:.2f}]"


def results_table(
    summary: dict[str, Any], pairs: dict[str, Any], split: str, n: int, skipped: list[str]
) -> str:
    head = "| Strategy | " + " | ".join(TABLE_COLS) + " | latency (ms) | LLM tokens | €/query |"
    lines = [
        f"## Results ({split} split, {n} bugs scored, `--llm none`)",
        "",
        f"Skipped (fix touches no indexable production file): {len(skipped)}.",
        "",
        head,
        "|" + "---|" * (len(TABLE_COLS) + 4),
    ]
    for label, v in summary.items():
        a = v["all"]
        cells = " | ".join(_f(a.get(c)) for c in TABLE_COLS)
        lines.append(
            f"| {label} | {cells} | {a['latency_ms']:.0f} | {a['llm_tokens']} "
            f"| {a['eur_per_query']:.2f} |"
        )
    lines += ["", "### 95% bootstrap confidence intervals (10,000 resamples)", ""]
    lines += ["| Strategy | " + " | ".join(CI_COLS) + " |", "|---|" + "---|" * len(CI_COLS)]
    for label, v in summary.items():
        lines.append(f"| {label} | " + " | ".join(_fci(v["ci"][c]) for c in CI_COLS) + " |")
    lines += ["", "### By question type (does the issue name the symbol, file or module?)", ""]
    lines += [
        "| Strategy | type | n | " + " | ".join(CI_COLS) + " |",
        "|---|---|---|" + "---|" * len(CI_COLS),
    ]
    for label, v in summary.items():
        for qt, a in v["by_qtype"].items():
            cells = " | ".join(_fci(a["ci"][c]) for c in CI_COLS)
            lines.append(f"| {label} | {qt} | {a['n']} | {cells} |")
    lines += [
        "",
        "### Paired comparisons (same bugs; difference = second minus first)",
        "",
        "| Comparison | scope | metric | mean diff [95% CI]; wins/ties/losses; sign test |",
        "|---|---|---|---|",
    ]
    for key, p in pairs.items():
        comp, scope, metric = key.split(" | ")
        lines.append(f"| {comp} | {scope} | {metric} | {p['text']} |")
    return "\n".join(lines) + "\n"


def run(split: str, strategies: list[str], llm: str, config: Path = CONFIG) -> Path:
    if llm != "none":
        raise SystemExit("agents are evaluated by bugtrail.eval.run_agent_eval")
    cfg = load_config(config)
    variants = [(s, s, cfg["file_mode"].get(s, "max"), weights_for(cfg, s)) for s in strategies]
    instances = load_instances(split=split)
    rows, skipped = evaluate(
        instances, variants, production_only=bool(cfg.get("production_only", False))
    )
    summary = summarize(rows)
    pairs = paired_report(rows)
    n = len({r["instance_id"] for r in rows})
    out_dir = _run_dir(split)
    meta = {
        "split": split,
        "n": n,
        "skipped": skipped,
        "llm": llm,
        "config": cfg,
        "fetch_k": FETCH_K,
    }
    (out_dir / "metrics.json").write_text(
        json.dumps({"meta": meta, "summary": summary, "paired": pairs}, indent=2),
        encoding="utf-8",
    )
    _write_rows(out_dir, rows)
    table = results_table(summary, pairs, split, n, skipped)
    (out_dir / "results.md").write_text(table, encoding="utf-8")
    from bugtrail.eval.chart import bar_chart

    bar_chart(summary, out_dir / "chart.png", f"{split} split, n={n}")
    print(table)
    print(f"written to {out_dir}")
    print(BudgetGuard().summary())
    return out_dir


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m bugtrail.eval.run_eval")
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("tune", help="grid on a tuning split, writes a config JSON")
    t.add_argument("--split", default="tune", choices=["tune", "dev", "dev6"])
    t.add_argument("--production-only", action="store_true", help="D23: drop test-file hits")
    t.add_argument("--out", type=Path, default=CONFIG)
    r = sub.add_parser("run", help="evaluate strategies on a split")
    r.add_argument(
        "--split", default="fresh", choices=["fresh", "tune", "dev", "test", "all", "dev6"]
    )
    r.add_argument("--strategies", default=",".join(STRATEGIES))
    r.add_argument("--llm", default="none", choices=["none", "ollama", "anthropic", "gemini"])
    r.add_argument("--config", type=Path, default=CONFIG)
    args = ap.parse_args(argv)
    if args.cmd == "tune":
        tune(args.split, args.production_only, args.out)
        print(BudgetGuard().summary())
    else:
        run(args.split, args.strategies.split(","), args.llm, args.config)


if __name__ == "__main__":
    main()
