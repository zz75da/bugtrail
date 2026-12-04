"""WP3: which tests should run for a bug report? Graph selection vs text baselines.

Pre-registered in docs/test_selection_design.md. Ground truth (data/swebench_test_labels.jsonl):
(a) test level: FAIL_TO_PASS tests that already exist at base_commit (a Function node of
    the bug's store); (b) test-file level: test files the instance's test_patch modifies
    that exist at base_commit.

Systems (each returns a ranked list of test functions; files are aggregated from it,
except `name_match`, which ranks files directly):
- graph_oracle: tests linked by TESTS / IMPLEMENTS_HOOK / CO_CHANGED to the gold functions;
- graph_top5:   the same from the top 5 suspects of hybrid_mentions (the product's ranking);
- bm25_tests:   Relate full-text over test functions, issue text as the query;
- vector_tests: cosine between the issue and each test function (same model as the store);
- fused:        RRF of graph_top5 and bm25_tests (secondary);
- name_match:   test files named after the suspects' files, `x.py` -> `test_x.py` (secondary).

uv run python -m bugtrail.eval.test_selection eligibility --split fresh
uv run python -m bugtrail.eval.test_selection tune     # dev6 -> data/test_selection_config.json
uv run python -m bugtrail.eval.test_selection run --split fresh
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import re
import time
from pathlib import Path
from statistics import mean
from typing import Any

import relate

from bugtrail.eval.gold import gold_for, normalize
from bugtrail.eval.stats import bootstrap_ci, holm, paired
from bugtrail.eval.stores import repo_dir, store_path
from bugtrail.eval.swebench import Instance, load_instances
from bugtrail.eval.test_labels import load_labels
from bugtrail.ingest.ast_parser import is_test_file
from bugtrail.ingest.embed import EMBED_MAX_CHARS, Embedder
from bugtrail.retrieval import Hit
from bugtrail.retrieval.bm25 import sanitize
from bugtrail.tools import Toolbox
from bugtrail.triage import TestWeights, rank_tests

CONFIG = Path("data/test_selection_config.json")
POOL = 50  # tests kept per system before metrics
TOP_SUSPECTS = 5
RRF_K = 60
SYSTEMS = ("graph_oracle", "graph_top5", "bm25_tests", "vector_tests", "fused", "name_match")
FILE_MODES = ("max", "sum3")
TEST_KS = (5, 10, 20)
FILE_KS = (1, 3, 5)
PRIMARY_METRIC = "file_recall@3"
HYPOTHESES = [  # (id, baseline, system, metric) — Holm over these two (design §5, after dev6)
    ("H1", "bm25_tests", "fused", PRIMARY_METRIC),
    ("H2", "vector_tests", "fused", PRIMARY_METRIC),
]
SECONDARY = [  # (baseline, system, metric): descriptive, no correction
    ("bm25_tests", "graph_top5", PRIMARY_METRIC),
    ("vector_tests", "graph_top5", PRIMARY_METRIC),
    ("bm25_tests", "fused", "test_hit@10"),
    ("bm25_tests", "graph_top5", "test_hit@10"),
    ("name_match", "graph_top5", PRIMARY_METRIC),
    ("graph_top5", "graph_oracle", PRIMARY_METRIC),
]

Q_FILES = "MATCH (fl:File) WHERE fl.repo = $repo RETURN fl.path AS path, fl.module AS module"
Q_TEST_FNS = """
MATCH (fl:File)-[:CONTAINS]->(t:Function)
WHERE t.repo = $repo AND t.is_test = true
RETURN t.qname AS qname, t.file AS file, t.signature AS signature, t.doc AS doc, t.code AS code
"""
Q_BM25_TESTS = """
MATCH (f:Function)
SEARCH f IN (FULLTEXT INDEX fn_text FOR $q LIMIT 2000) SCORE AS score
WITH f, score
WHERE f.repo = $repo AND f.is_test = true
RETURN f.qname AS qname, f.file AS file, score
ORDER BY score DESC, qname
LIMIT $k
"""
_PARAM = re.compile(r"\[.*\]$")


# ---------------------------------------------------------------- ground truth


def node_to_qname(node_id: str, modules: dict[str, str]) -> str | None:
    """`tests/test_x.py::TestA::test_b[1-2]` -> `tests.test_x.TestA.test_b` (None if the file
    isn't in the store)."""
    parts = node_id.split("::")
    path = parts[0]
    if path not in modules or len(parts) < 2:
        return None
    rest = [_PARAM.sub("", p) for p in parts[1:]]
    return ".".join([modules[path], *rest])


def ground_truth(conn: relate.Connection, repo: str, label: dict[str, Any]) -> dict[str, Any]:
    files = {r["path"]: r["module"] for r in conn.execute(Q_FILES, {"repo": repo})}
    tests = {normalize(r["qname"]) for r in conn.execute(Q_TEST_FNS, {"repo": repo})}
    f2p = [node_to_qname(n, files) for n in label["fail_to_pass"]]
    existing = sorted({q for q in f2p if q and q in tests})
    test_files = sorted(p for p in label["test_files_modified"] if p in files and is_test_file(p))
    return {
        "f2p_total": len(label["fail_to_pass"]),
        "f2p_existing": existing,
        "test_files": test_files,
        "test_files_added": len(label["test_files_added"]),
    }


# ---------------------------------------------------------------- systems


def _cos(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


def graph_tests(tb: Toolbox, suspects: list[Hit], w: TestWeights) -> list[tuple[str, str, float]]:
    return [(t["test"], t["file"], t["score"]) for t in rank_tests(tb, suspects, k=POOL, w=w)]


def bm25_tests(tb: Toolbox, issue: str) -> list[tuple[str, str, float]]:
    q = sanitize(issue)
    if not q:
        return []
    rows = tb.conn.execute(Q_BM25_TESTS, {"q": q, "repo": tb.repo, "k": POOL})
    return [(r["qname"], r["file"], float(r["score"])) for r in rows]


def vector_tests(tb: Toolbox, issue: str) -> list[tuple[str, str, float]]:
    fns = [r.data() for r in tb.conn.execute(Q_TEST_FNS, {"repo": tb.repo})]
    if not fns:
        return []
    texts = [
        f"{f['qname']}\n{f['signature'] or ''}\n{f['doc'] or ''}\n{f['code'] or ''}".strip()[
            :EMBED_MAX_CHARS
        ]
        for f in fns
    ]
    vecs = tb.embedder.embed_documents(texts)
    qv = tb.embedder.embed_query(issue)
    scored = [(f["qname"], f["file"], _cos(qv, v)) for f, v in zip(fns, vecs, strict=True)]
    scored.sort(key=lambda x: (-x[2], x[0]))
    return scored[:POOL]


def rrf(*lists: list[tuple[str, str, float]]) -> list[tuple[str, str, float]]:
    score: dict[str, float] = {}
    file: dict[str, str] = {}
    for lst in lists:
        for i, (q, f, _) in enumerate(lst, 1):
            score[q] = score.get(q, 0.0) + 1.0 / (RRF_K + i)
            file[q] = f
    out = sorted(score.items(), key=lambda x: (-x[1], x[0]))
    return [(q, file[q], s) for q, s in out[:POOL]]


def name_match_files(tb: Toolbox, suspects: list[Hit]) -> list[str]:
    """Test files named after the suspects' files (`sessions.py` -> `test_sessions.py`),
    in suspect order."""
    paths = [r["path"] for r in tb.conn.execute(Q_FILES, {"repo": tb.repo})]
    tests_by_base: dict[str, list[str]] = {}
    for p in paths:
        if is_test_file(p):
            tests_by_base.setdefault(p.rsplit("/", 1)[-1], []).append(p)
    out: list[str] = []
    for h in suspects:
        base = h.file.rsplit("/", 1)[-1]
        for cand in (f"test_{base}", f"{base[:-3]}_test.py"):
            for p in sorted(tests_by_base.get(cand, [])):
                if p not in out:
                    out.append(p)
    return out


def files_from_tests(tests: list[tuple[str, str, float]], mode: str) -> list[str]:
    per: dict[str, list[float]] = {}
    for _, f, s in tests:
        per.setdefault(f, []).append(s)
    if mode == "max":
        agg = {f: max(s) for f, s in per.items()}
    elif mode == "sum3":
        agg = {f: sum(sorted(s, reverse=True)[:3]) for f, s in per.items()}
    else:
        raise ValueError(mode)
    return [f for f, _ in sorted(agg.items(), key=lambda x: (-x[1], x[0]))]


def by_rank(tests: list[tuple[str, str, float]]) -> list[tuple[str, str, float]]:
    """Scores replaced by 1/rank, so `sum3` file aggregation is comparable across systems."""
    return [(q, f, 1.0 / i) for i, (q, f, _) in enumerate(tests, 1)]


# ---------------------------------------------------------------- metrics


def recall_at(ranked: list[str], gold: list[str], k: int) -> float:
    if not gold:
        return float("nan")
    return len(set(ranked[:k]) & set(gold)) / len(set(gold))


def first_hit_rr(ranked: list[str], gold: list[str]) -> float:
    for i, x in enumerate(ranked, 1):
        if x in gold:
            return 1.0 / i
    return 0.0


def metrics(tests: list[str], files: list[str], gt: dict[str, Any]) -> dict[str, float]:
    m: dict[str, float] = {}
    tq = [normalize(q) for q in tests]
    for k in TEST_KS:
        m[f"test_recall@{k}"] = recall_at(tq, gt["f2p_existing"], k)
        # recall@k is capped at k/n when a bug has n >> k failing tests; hit@k is not
        m[f"test_hit@{k}"] = (
            float(bool(set(tq[:k]) & set(gt["f2p_existing"])))
            if gt["f2p_existing"]
            else float("nan")
        )
    for k in FILE_KS:
        m[f"file_recall@{k}"] = recall_at(files, gt["test_files"], k)
    m["file_mrr"] = first_hit_rr(files, gt["test_files"]) if gt["test_files"] else float("nan")
    m["returned"] = float(bool(tests or files))
    return m


# ---------------------------------------------------------------- one bug


def run_instance(
    inst: Instance,
    label: dict[str, Any],
    embedder: Embedder,
    variants: dict[str, dict[str, Any]],
    gold_functions: list[str],
) -> dict[str, Any]:
    """Every system (and every tuning variant of the graph systems) on one bug."""
    db = store_path(inst)
    tb = Toolbox.open(db, embedder)
    try:
        gt = ground_truth(tb.conn, tb.repo, label)
        t0 = time.perf_counter()
        suspects = tb.retriever().retrieve(inst.problem_statement, TOP_SUSPECTS)
        gold_set = set(gold_functions)
        gold_hits = [
            Hit(q, f, 1.0)
            for q, f in (
                (r["q"], r["f"])
                for r in tb.conn.execute(
                    "MATCH (f:Function) WHERE f.repo = $repo AND f.is_test = false "
                    "RETURN f.qname AS q, f.file AS f",
                    {"repo": tb.repo},
                )
            )
            if normalize(q) in gold_set
        ]
        text_lists = {
            "bm25_tests": bm25_tests(tb, inst.problem_statement),
            "vector_tests": vector_tests(tb, inst.problem_statement),
        }
        out: dict[str, Any] = {"instance_id": inst.instance_id, "repo": inst.repo, "gt": gt}
        res: dict[str, dict[str, Any]] = {}
        for vname, v in variants.items():
            w = TestWeights(**v["weights"])
            mode = v["file_mode"]
            g5 = graph_tests(tb, suspects, w)
            go = graph_tests(tb, gold_hits, TestWeights(**{**v["weights"], "uniform": True}))
            lists = {
                "graph_top5": g5,
                "graph_oracle": go,
                **text_lists,
                "fused": rrf(g5, text_lists["bm25_tests"]),
            }
            for sname, lst in lists.items():
                files = files_from_tests(by_rank(lst), mode)
                res[f"{sname}|{vname}"] = {
                    "metrics": metrics([q for q, _, _ in lst], files, gt),
                    "tests": [q for q, _, _ in lst[:10]],
                    "files": files[:5],
                }
        nm = name_match_files(tb, suspects)
        res["name_match|-"] = {"metrics": metrics([], nm, gt), "tests": [], "files": nm[:5]}
        out["results"] = res
        out["suspects"] = [h.qname for h in suspects]
        out["gold_functions"] = len(gold_hits)
        out["seconds"] = round(time.perf_counter() - t0, 2)
        return out
    finally:
        tb.close()


# ---------------------------------------------------------------- tuning + run


def tune_variants() -> dict[str, dict[str, Any]]:
    out = {}
    for co, hook, mode in itertools.product((0.0, 0.3, 0.6, 1.0), (0.0, 0.5), FILE_MODES):
        name = f"co={co}|hook={hook}|{mode}"
        out[name] = {"weights": {"tests": 1.0, "hooks": hook, "co_changed": co}, "file_mode": mode}
    return out


def _labels_for(insts: list[Instance]) -> dict[str, dict[str, Any]]:
    labels = load_labels()
    missing = [i.instance_id for i in insts if i.instance_id not in labels]
    if missing:
        raise SystemExit(f"no labels for {missing[:3]}...: run bugtrail.eval.test_labels")
    return labels


def _embedder(hash_: bool = False) -> Embedder:
    if hash_:
        from bugtrail.ingest.embed import HashEmbedder

        return HashEmbedder()
    from bugtrail.ingest.embed import FastEmbedder

    return FastEmbedder()


def in_benchmark(inst: Instance, gold_files: list[str]) -> bool:
    """Same rule as the frozen benchmark (run_eval.evaluate): the fix must touch a production
    file that the store indexes (drops psf__requests-2466 from fresh: 150 bugs)."""
    with relate.connect(str(store_path(inst)), read_only=True) as conn:
        known = {r["p"] for r in conn.execute("MATCH (f:File) RETURN f.path AS p")}
    return any(f in known for f in gold_files)


def collect(
    split: str, variants: dict[str, dict[str, Any]], out: Path, limit: int | None = None
) -> list[dict[str, Any]]:
    insts = load_instances(split)[:limit]
    labels = _labels_for(insts)
    emb = _embedder()
    rows = []
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="\n") as fh:
        for i, inst in enumerate(insts, 1):
            if not store_path(inst).exists():
                print(f"[{i}/{len(insts)}] {inst.instance_id}: no store, skipped", flush=True)
                continue
            gold = gold_for(repo_dir(inst), inst.base_commit, inst.patch)
            if not in_benchmark(inst, gold.files):
                print(f"[{i}/{len(insts)}] {inst.instance_id}: no production file, skipped")
                continue
            row = run_instance(inst, labels[inst.instance_id], emb, variants, gold.functions)
            rows.append(row)
            fh.write(json.dumps(row) + "\n")
            print(f"[{i}/{len(insts)}] {inst.instance_id} {row['seconds']} s", flush=True)
    return rows


def aggregate(rows: list[dict[str, Any]], key: str, metric: str) -> tuple[float, int]:
    vals = [r["results"][key]["metrics"][metric] for r in rows if key in r["results"]]
    vals = [v for v in vals if not math.isnan(v)]
    return (mean(vals) if vals else float("nan")), len(vals)


def tune(limit: int | None = None) -> dict[str, Any]:
    """Pick the graph weights + file mode on dev6, by graph_top5's primary metric
    (ties -> test_recall@10, then the simpler variant: fewer non-zero weights)."""
    variants = tune_variants()
    rows = collect("dev6", variants, Path("runs/test_selection_dev6.jsonl"), limit)
    scores = {}
    for v in variants:
        p, _ = aggregate(rows, f"graph_top5|{v}", PRIMARY_METRIC)
        t, _ = aggregate(rows, f"graph_top5|{v}", "test_recall@10")
        scores[v] = (round(p, 4), round(t, 4))

    def simplicity(v: str) -> int:
        w = variants[v]["weights"]
        return -sum(x > 0 for x in (w["hooks"], w["co_changed"]))

    best = max(variants, key=lambda v: (scores[v][0], scores[v][1], simplicity(v)))
    cfg = {
        "tuned_on": "dev6",
        "chosen": best,
        **variants[best],
        "scores": {v: list(s) for v, s in scores.items()},
        "n_bugs": len(rows),
    }
    CONFIG.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    return cfg


SPECIFIC_OUT = Path("data/test_selection_specific.json")


def specific_variants() -> dict[str, TestWeights]:
    base = json.loads(CONFIG.read_text(encoding="utf-8"))["weights"]
    out = {}
    grid = itertools.product((0.0, 0.2), (0.0, 0.5, 1.0), (0.0, 0.5, 1.0), ("sum", "max"))
    for hub, spec, ov, agg in grid:
        name = f"hub={hub}|spec={spec}|name={ov}|{agg}"
        out[name] = TestWeights(**base, hub_share=hub, specificity=spec, name_overlap=ov, agg=agg)
    return out


def tune_specific(limit: int | None = None) -> dict[str, Any]:
    """Post-hoc D41: the browser's "specific tests" variant, tuned on dev6 ONLY. Selection:
    test_hit@5 (the product shows 5 tests), then file_recall@3. Never run on the 150."""
    variants = specific_variants()
    mode = json.loads(CONFIG.read_text(encoding="utf-8"))["file_mode"]
    insts = load_instances("dev6")[:limit]
    labels = _labels_for(insts)
    emb = _embedder()
    per: dict[str, list[dict[str, float]]] = {v: [] for v in variants}
    for i, inst in enumerate(insts, 1):
        if not store_path(inst).exists():
            continue
        gold = gold_for(repo_dir(inst), inst.base_commit, inst.patch)
        if not in_benchmark(inst, gold.files):
            continue
        tb = Toolbox.open(store_path(inst), emb)
        try:
            gt = ground_truth(tb.conn, tb.repo, labels[inst.instance_id])
            suspects = tb.retriever().retrieve(inst.problem_statement, TOP_SUSPECTS)
            for v, w in variants.items():
                lst = [
                    (t["test"], t["file"], t["score"])
                    for t in rank_tests(
                        tb, suspects, k=POOL, w=w, issue_text=inst.problem_statement
                    )
                ]
                files = files_from_tests(by_rank(lst), mode)
                per[v].append(metrics([q for q, _, _ in lst], files, gt))
        finally:
            tb.close()
        print(f"[{i}/{len(insts)}] {inst.instance_id}", flush=True)

    def avg(v: str, m: str) -> float:
        vals = [x[m] for x in per[v] if not math.isnan(x[m])]
        return round(mean(vals), 4) if vals else float("nan")

    keys = ("test_hit@5", "file_recall@3", "test_hit@10", "test_recall@5")
    scores = {v: {m: avg(v, m) for m in keys} for v in variants}
    best = max(variants, key=lambda v: (scores[v]["test_hit@5"], scores[v]["file_recall@3"]))
    cfg = {
        "tuned_on": "dev6",
        "post_hoc": "D41: chosen after the WP3 run; not measured on the frozen 150",
        "chosen": best,
        "n_bugs": len(per[best]),
        "scores": scores,
    }
    SPECIFIC_OUT.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    return cfg


def report(rows: list[dict[str, Any]], vname: str) -> str:
    keys = {s: f"{s}|{vname}" for s in SYSTEMS if s != "name_match"}
    keys["name_match"] = "name_match|-"
    cols = [
        "test_hit@10",
        *(f"test_recall@{k}" for k in TEST_KS),
        *(f"file_recall@{k}" for k in FILE_KS),
        "file_mrr",
    ]
    n_a = sum(bool(r["gt"]["f2p_existing"]) for r in rows)
    n_b = sum(bool(r["gt"]["test_files"]) for r in rows)
    lines = [
        f"bugs: {len(rows)}; eligible (a) test level: {n_a}; (b) test-file level: {n_b}",
        "",
        "| System | " + " | ".join(cols) + " | returns tests |",
        "|---|" + "---|" * (len(cols) + 1),
    ]
    for s, key in keys.items():
        cells = []
        for c in cols:
            vals = [r["results"][key]["metrics"][c] for r in rows]
            vals = [v for v in vals if not math.isnan(v)]
            if not vals:
                cells.append("–")
                continue
            m, lo, hi = bootstrap_ci(vals)
            cells.append(f"{m:.2f} [{lo:.2f}, {hi:.2f}]" if c == PRIMARY_METRIC else f"{m:.2f}")
        ret = mean(r["results"][key]["metrics"]["returned"] for r in rows)
        lines.append(f"| {s} | " + " | ".join(cells) + f" | {ret:.2f} |")
    lines += ["", "Pre-registered hypotheses (paired, eligible (b) bugs, sign test, Holm):", ""]
    ps, texts = [], []
    for hid, base, sys_, metric in HYPOTHESES:
        pairs = [
            (
                r["results"][f"{base}|{vname}"]["metrics"][metric],
                r["results"][f"{sys_}|{vname}"]["metrics"][metric],
            )
            for r in rows
            if r["gt"]["test_files"]
        ]
        p = paired([a for a, _ in pairs], [b for _, b in pairs])
        ps.append(p.p_sign)
        texts.append(f"{hid} {sys_} vs {base}, {metric}: {p.text()}")
    for t, adj in zip(texts, holm(ps), strict=True):
        lines.append(f"- {t}; Holm p = {adj:.3f}")
    lines += ["", "Secondary (paired, no correction):", ""]
    for base, sys_, metric in SECONDARY:
        scope = "test_files" if metric.startswith("file") else "f2p_existing"
        bk = "name_match|-" if base == "name_match" else f"{base}|{vname}"
        pairs = [
            (
                r["results"][bk]["metrics"][metric],
                r["results"][f"{sys_}|{vname}"]["metrics"][metric],
            )
            for r in rows
            if r["gt"][scope]
        ]
        if pairs:
            p = paired([a for a, _ in pairs], [b for _, b in pairs])
            lines.append(f"- {sys_} vs {base}, {metric} (n = {p.n}): {p.text()}")
    return "\n".join(lines)


def detail(run_dir: Path) -> str:
    """Descriptive tables from a finished run's saved rows (nothing is re-run): 95% bootstrap
    CIs for every system at every k, and paired comparisons of the graph systems against
    both text baselines. Only H1/H2 are confirmatory; everything here is uncorrected."""
    rows = [json.loads(x) for x in (run_dir / "instances.jsonl").open(encoding="utf-8")]
    vname = "frozen"  # run() stores the one pre-registered config under this name

    def key(s: str) -> str:
        return "name_match|-" if s == "name_match" else f"{s}|{vname}"

    levels = [
        ("(b) test-file level", "test_files", [f"file_recall@{k}" for k in FILE_KS] + ["file_mrr"]),
        ("(a) test level", "f2p_existing", ["test_hit@5", "test_hit@10", "test_recall@10"]),
    ]
    out = []
    for title, scope, cols in levels:
        sub = [r for r in rows if r["gt"][scope]]
        out += [f"### {title}, n = {len(sub)}", "", "| System | " + " | ".join(cols) + " |"]
        out.append("|---|" + "---|" * len(cols))
        for s in SYSTEMS:
            if s == "name_match" and scope == "f2p_existing":
                continue
            cells = []
            for c in cols:
                m, lo, hi = bootstrap_ci([r["results"][key(s)]["metrics"][c] for r in sub])
                cells.append(f"{m:.2f} [{lo:.2f}, {hi:.2f}]")
            out.append(f"| {s} | " + " | ".join(cells) + " |")
        out += ["", "Paired (difference = system minus baseline, sign test, no correction):", ""]
        for sys_ in ("fused", "graph_top5"):
            for base in ("bm25_tests", "vector_tests"):
                for c in cols:
                    p = paired(
                        [r["results"][key(base)]["metrics"][c] for r in sub],
                        [r["results"][key(sys_)]["metrics"][c] for r in sub],
                    )
                    out.append(f"- {sys_} vs {base}, {c}: {p.text()}")
        out.append("")
    return "\n".join(out)


def run(split: str, limit: int | None = None) -> Path:
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    variants = {"frozen": {"weights": cfg["weights"], "file_mode": cfg["file_mode"]}}
    out_dir = Path("runs") / (time.strftime("%Y%m%d-%H%M%S") + f"-testsel-{split}")
    rows = collect(split, variants, out_dir / "instances.jsonl", limit)
    text = report(rows, "frozen")
    (out_dir / "results.md").write_text(text + "\n", encoding="utf-8")
    (out_dir / "config.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    print(text)
    return out_dir


def eligibility(split: str) -> str:
    """Ground-truth coverage only (no system is run): how many bugs each metric can score."""
    insts = load_instances(split)
    labels = _labels_for(insts)
    n = n_a = n_b = 0
    f2p_tot = f2p_ex = added_only = 0
    for inst in insts:
        if not store_path(inst).exists():
            continue
        if not in_benchmark(inst, gold_for(repo_dir(inst), inst.base_commit, inst.patch).files):
            continue
        with relate.connect(str(store_path(inst)), read_only=True) as conn:
            repo = next(iter(conn.execute("MATCH (r:Repo) RETURN r.name AS n")))["n"]
            gt = ground_truth(conn, repo, labels[inst.instance_id])
        n += 1
        n_a += bool(gt["f2p_existing"])
        n_b += bool(gt["test_files"])
        f2p_tot += gt["f2p_total"]
        f2p_ex += len(gt["f2p_existing"])
        added_only += not gt["test_files"] and gt["test_files_added"] > 0
    return (
        f"{split}: {n} bugs with a store; (a) >= 1 FAIL_TO_PASS test existing at base: {n_a} "
        f"({f2p_ex} of {f2p_tot} F2P tests exist); (b) >= 1 modified test file existing at "
        f"base: {n_b}; only new test files: {added_only}"
    )


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m bugtrail.eval.test_selection")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("eligibility")
    e.add_argument("--split", default="fresh")
    t = sub.add_parser("tune")
    t.add_argument("--limit", type=int)
    r = sub.add_parser("run")
    r.add_argument("--split", default="fresh")
    r.add_argument("--limit", type=int)
    s = sub.add_parser("tune-specific", help="post-hoc D41 variant, dev6 only")
    s.add_argument("--limit", type=int)
    d = sub.add_parser("detail", help="CIs + paired tables from a finished run (no re-run)")
    d.add_argument("run_dir", type=Path)
    args = ap.parse_args(argv)
    if args.cmd == "detail":
        print(detail(args.run_dir))
    elif args.cmd == "eligibility":
        print(eligibility(args.split))
    elif args.cmd == "tune-specific":
        cfg = tune_specific(args.limit)
        best = cfg["chosen"]
        base = "hub=0.0|spec=0.0|name=0.0|sum"
        print(f"chosen {best} on {cfg['n_bugs']} dev6 bugs: {cfg['scores'][best]}")
        print(f"measured config ({base}): {cfg['scores'][base]}")
    elif args.cmd == "tune":
        cfg = tune(args.limit)
        print(json.dumps({k: v for k, v in cfg.items() if k != "scores"}, indent=2))
    else:
        print(run(args.split, args.limit))


if __name__ == "__main__":
    main()
