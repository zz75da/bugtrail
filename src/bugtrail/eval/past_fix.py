"""Past-fix memory measurement, as pre-registered in docs/past_fix_memory_design.md.

uv run python -m bugtrail.eval.past_fix prepare --split dev6  # index commits, leakage check
uv run python -m bugtrail.eval.past_fix tune                  # dev6 -> data/past_fix_config.json
uv run python -m bugtrail.eval.past_fix run                   # ONE run on the frozen 150

The base is the frozen benchmark's `hybrid_mentions` (data/eval_config_p6.json); only the
`past_fix*` weights are added. The frozen configs are read, never written.
"""

from __future__ import annotations

import argparse
import itertools
import json
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from bugtrail.eval.run_eval import (
    CONFIG_P6,
    _run_dir,
    _write_rows,
    evaluate,
    load_config,
    objective,
    summarize,
    weights_for,
)
from bugtrail.eval.stats import bootstrap_ci, holm, paired
from bugtrail.eval.stores import ensure_store, repo_dir
from bugtrail.eval.swebench import load_instances
from bugtrail.ingest.commit_index import upgrade_store
from bugtrail.ingest.embed import FastEmbedder
from bugtrail.llm.budget import BudgetGuard
from bugtrail.retrieval import GraphWeights

PAST_FIX_CONFIG = Path("data/past_fix_config.json")
STRATEGY = "hybrid_mentions"
GRID_W = (0.1, 0.25, 0.5, 1.0)
GRID_C = (3, 5, 10)
GRID_NORM = (0.0, 0.5)
BASE = "hybrid_mentions"
PF = "hybrid_mentions+past_fix"
CONFIRMATORY = [("file_mrr", "all"), ("fn_recall@10", "all"), ("file_mrr", "no_symbol"),
                ("fn_recall@10", "no_symbol")]  # fmt: skip
DESCRIPTIVE = ["file_acc@5", "any_file@5", "file_acc@1", "fn_mrr"]


def base_weights() -> tuple[str, GraphWeights, bool]:
    cfg = load_config(CONFIG_P6)
    mode = cfg["file_mode"].get(STRATEGY, "wtop3")
    return mode, weights_for(cfg, STRATEGY), bool(cfg.get("production_only", False))


def prepare(split: str) -> None:
    """Build missing stores, then index their commits; re-checks leakage on every store."""
    emb = FastEmbedder()
    for inst in load_instances(split=split):
        db = ensure_store(inst, emb)
        n = upgrade_store(db, emb, repo_dir(inst), inst.base_commit)
        print(f"{inst.instance_id}: {n} commits indexed", flush=True)


def grid() -> list[tuple[str, str, str, GraphWeights]]:
    mode, w0, _ = base_weights()
    out = [(BASE, STRATEGY, mode, w0)]
    for w, c, b in itertools.product(GRID_W, GRID_C, GRID_NORM):
        wv = replace(w0, past_fix=w, past_fix_commits=c, past_fix_norm=b)
        out.append((f"{PF}|w={w}|C={c}|norm={b}", STRATEGY, mode, wv))
    return out


def _tie_key(label: str) -> tuple[float, int, float]:
    if label == BASE:
        return (0.0, 0, 0.0)
    _, w, c, b = label.split("|")
    return (float(w[2:]), int(c[2:]), float(b[5:]))


def tune(split: str = "dev6") -> dict[str, Any]:
    _, _, prod = base_weights()
    variants = grid()
    prepare(split)
    rows, skipped = evaluate(
        load_instances(split=split), variants, cross_check=False, production_only=prod
    )
    summary = summarize(rows)
    scores = {lbl: objective(v["all"]) for lbl, v in summary.items()}
    pf_labels = [lbl for lbl in scores if lbl != BASE]
    best = max(pf_labels, key=lambda lb: (round(scores[lb], 10), *(-x for x in _tie_key(lb))))
    w = {v[0]: v[3] for v in variants}[best]
    config = {
        "tuned_on": split,
        "base": CONFIG_P6.as_posix(),
        "past_fix": w.past_fix,
        "past_fix_commits": w.past_fix_commits,
        "past_fix_norm": w.past_fix_norm,
        "dev_objective": {"baseline": round(scores[BASE], 4), "chosen": round(scores[best], 4)},
        "beats_baseline_on_dev": scores[best] > scores[BASE],
        "scores": {lbl: round(s, 4) for lbl, s in scores.items()},
        "skipped": skipped,
    }
    PAST_FIX_CONFIG.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    out_dir = _run_dir(f"pastfix-tune-{split}")
    (out_dir / "metrics.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    _write_rows(out_dir, rows)
    print(json.dumps({k: v for k, v in config.items() if k != "scores"}, indent=2))
    return config


def any_file_at5(row: dict[str, Any]) -> float:
    """At least one fixed file in the top 5 (secondary; file_acc@5 needs all of them)."""
    return float(bool(set(row["gold_files"]) & set(row["top_files"][:5])))


Q_GOLD_HISTORY = """
UNWIND $qs AS q
MATCH (f:Function {qname: q})
RETURN q AS qname, coalesce(f.change_count, 0) AS n
"""


def coverage(instances: list[Any], gold: dict[str, list[str]], k: int) -> dict[str, Any]:
    """Amendment §7.4, from the stores and gold patches only (no ranking):
    - covered: a gold function has at least one stored commit that MODIFIED it;
    - upper: one of the top-k similar commits modified a gold function (an upper bound on
      what the panel could point at, not a result)."""
    import relate

    from bugtrail.retrieval.past_fixes import similar_commits

    emb = FastEmbedder()
    out: dict[str, Any] = {}
    for inst in instances:
        g = gold.get(inst.instance_id)
        if g is None:
            continue  # skipped bug
        with relate.connect(str(ensure_store(inst, emb)), read_only=True) as conn:
            hist = {
                r.data()["qname"]: r.data()["n"] for r in conn.execute(Q_GOLD_HISTORY, {"qs": g})
            }
            text = inst.problem_statement
            commits = similar_commits(conn, inst.short_repo, text, k, vector=emb.embed_query(text))
        out[inst.instance_id] = {
            "covered": any(n > 0 for n in hist.values()),
            "upper": any(q in g for c in commits for q, _ in c.functions),
        }
    return out


def report(rows: list[dict[str, Any]], cov: dict[str, Any] | None = None) -> dict[str, Any]:
    for r in rows:
        r["any_file@5"] = any_file_at5(r)
    by = {(r["instance_id"], r["variant"]): r for r in rows}
    ids = list(dict.fromkeys(r["instance_id"] for r in rows))
    scopes = {
        "all": ids,
        "no_symbol": [i for i in ids if by[(i, BASE)]["qtype"] == "no_symbol"],
        "names_symbol": [i for i in ids if by[(i, BASE)]["qtype"] == "names_symbol"],
    }
    if cov:  # secondary (amendment §7.4): unadjusted, outside the Holm family
        scopes["covered"] = [i for i in ids if cov.get(i, {}).get("covered")]
        scopes["not_covered"] = [i for i in ids if not cov.get(i, {}).get("covered")]
    metrics = [m for m, _ in CONFIRMATORY[:2]] + DESCRIPTIVE
    levels: dict[str, Any] = {}
    comps: dict[str, Any] = {}
    for scope, sids in scopes.items():
        for m in metrics:
            for v in (BASE, PF):
                vals = [by[(i, v)][m] for i in sids if by[(i, v)][m] is not None]
                levels[f"{v} | {scope} | {m}"] = list(bootstrap_ci(vals)) + [len(vals)]
            pairs = [
                (by[(i, BASE)][m], by[(i, PF)][m]) for i in sids if by[(i, BASE)][m] is not None
            ]
            if not pairs:
                continue
            p = paired([a for a, _ in pairs], [b for _, b in pairs])
            comps[f"{scope} | {m}"] = asdict(p) | {"text": p.text()}
    raw = [comps[f"{s} | {m}"]["p_sign"] for m, s in CONFIRMATORY]
    adj = holm(raw)
    confirm = {
        f"{s} | {m}": {"p": p, "p_holm": a, "diff": comps[f"{s} | {m}"]["mean_diff"]}
        for (m, s), p, a in zip(CONFIRMATORY, raw, adj, strict=True)
    }
    n = {s: len(v) for s, v in scopes.items()}
    out = {"n": n, "levels": levels, "paired": comps, "confirmatory": confirm}
    if cov:
        scored = [cov[i] for i in ids if i in cov]
        out["coverage"] = {
            "n": len(scored),
            "covered": sum(c["covered"] for c in scored),
            "upper_bound": sum(c["upper"] for c in scored),
        }
    return out


def _fci(v: list[float]) -> str:
    return f"{v[0]:.3f} [{v[1]:.3f}, {v[2]:.3f}]"


def report_md(rep: dict[str, Any], cfg: dict[str, Any], out_dir: Path) -> str:
    lines = [
        f"## Past-fix memory: the one run on the frozen 150 (`{out_dir.as_posix()}`)",
        "",
        f"Chosen on dev6: w = {cfg['past_fix']}, C = {cfg['past_fix_commits']}, "
        f"norm = {cfg['past_fix_norm']}. Scored bugs: {rep['n']['all']} "
        f"(no_symbol {rep['n']['no_symbol']}, names_symbol {rep['n']['names_symbol']}).",
        "",
    ]
    if "coverage" in rep:
        c = rep["coverage"]
        lines += [
            f"History-covered bugs (a gold function has a stored MODIFIED commit): "
            f"{c['covered']} of {c['n']}. Coverage upper bound (one of the top "
            f"{cfg['past_fix_commits']} similar commits modified a gold function): "
            f"{c['upper_bound']} of {c['n']}; an upper bound, not a result.",
            "",
        ]
    lines += [
        "### Levels (95% bootstrap CI)",
        "",
        "| Scope | Metric | hybrid_mentions | + past fixes |",
        "|---|---|---|---|",
    ]
    for key in rep["paired"]:
        scope, m = key.split(" | ")
        a = rep["levels"][f"{BASE} | {scope} | {m}"]
        b = rep["levels"][f"{PF} | {scope} | {m}"]
        lines.append(f"| {scope} | {m} | {_fci(a)} | {_fci(b)} |")
    lines += [
        "",
        "### Paired differences (+ past fixes minus hybrid_mentions)",
        "",
        "| Scope | Metric | mean diff [95% CI]; wins/ties/losses; sign test |",
        "|---|---|---|",
    ]
    for key, p in rep["paired"].items():
        scope, m = key.split(" | ")
        lines.append(f"| {scope} | {m} | {p['text']} |")
    lines += [
        "",
        "### Confirmatory tests (Holm-corrected, pre-registered)",
        "",
        "| Test | diff | p | p (Holm) |",
        "|---|---|---|---|",
    ]
    for key, c in rep["confirmatory"].items():
        lines.append(f"| {key} | {c['diff']:+.3f} | {c['p']:.3f} | {c['p_holm']:.3f} |")
    return "\n".join(lines) + "\n"


def run(split: str = "fresh") -> Path:
    if not PAST_FIX_CONFIG.exists():
        raise SystemExit("run `tune` first: data/past_fix_config.json is missing")
    cfg = json.loads(PAST_FIX_CONFIG.read_text(encoding="utf-8"))
    mode, w0, prod = base_weights()
    wpf = replace(
        w0,
        past_fix=cfg["past_fix"],
        past_fix_commits=cfg["past_fix_commits"],
        past_fix_norm=cfg["past_fix_norm"],
    )
    prepare(split)
    variants = [(BASE, STRATEGY, mode, w0), (PF, STRATEGY, mode, wpf)]
    instances = load_instances(split=split)
    rows, skipped = evaluate(instances, variants, production_only=prod)
    out_dir = _run_dir(f"pastfix-{split}")
    gold = {r["instance_id"]: r["gold_functions"] for r in rows if r["variant"] == BASE}
    cov = coverage(instances, gold, cfg["past_fix_commits"])
    rep = report(rows, cov)
    summary = summarize(rows)
    meta = {
        "split": split,
        "skipped": skipped,
        "past_fix_config": cfg,
        "base": CONFIG_P6.as_posix(),
        "coverage": cov,
    }
    (out_dir / "metrics.json").write_text(
        json.dumps({"meta": meta, "summary": summary, "report": rep}, indent=2), encoding="utf-8"
    )
    _write_rows(out_dir, rows)
    md = report_md(rep, cfg, out_dir)
    (out_dir / "results.md").write_text(md, encoding="utf-8")
    print(md)
    print(f"written to {out_dir}")
    print(BudgetGuard().summary())
    return out_dir


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m bugtrail.eval.past_fix")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare", help="index commit messages in the split's stores")
    p.add_argument("--split", default="dev6", choices=["dev6", "fresh", "tune"])
    t = sub.add_parser("tune", help="dev6 grid -> data/past_fix_config.json")
    t.add_argument("--split", default="dev6", choices=["dev6"])
    sub.add_parser("run", help="the one pre-registered run on the frozen 150")
    args = ap.parse_args(argv)
    if args.cmd == "prepare":
        prepare(args.split)
    elif args.cmd == "tune":
        tune(args.split)
    else:
        run()


if __name__ == "__main__":
    main()
