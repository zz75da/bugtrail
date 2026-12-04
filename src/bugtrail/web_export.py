"""Export the demo store for the zero-install browser demo (WP5).

Relate's WebAssembly build has no `.rl` loader: the browser starts an in-memory store and
loads it with the same `UNWIND $rows ...` statements as `ingest.loader`. This writes:
- `web/data/graph.json`: nodes (Function without code, Class, File, Commit) and
  relationships, plus production-function embeddings (384-d, rounded) for the vector index;
- `web/data/samples.json`: sample issues with a precomputed query vector (the browser has no
  embedding model, so pasted text uses full-text + graph only) and the Python triage
  result for each, which the parity test compares with the browser's.

uv run python -m bugtrail.web_export
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import relate

from bugtrail.ingest.embed import QUERY_PREFIX

OUT = Path("web/data")
DIGITS = 4

Q_NODES = {
    "Function": "MATCH (f:Function) RETURN f.qname AS qname, f.name AS name, f.file AS file, "
    "f.lineno AS lineno, f.end_lineno AS end_lineno, f.signature AS signature, f.doc AS doc, "
    "f.is_test AS is_test, f.search_text AS search_text, f.change_count AS change_count, "
    "f.last_modified AS last_modified, f.repo AS repo, f.embedding AS embedding",
    "Class": "MATCH (c:Class) RETURN c.qname AS qname, c.name AS name, c.file AS file, "
    "c.lineno AS lineno, c.repo AS repo",
    "File": "MATCH (f:File) RETURN f.path AS path, f.module AS module, f.repo AS repo",
    "Commit": "MATCH (c:Commit) RETURN c.sha AS sha, c.date AS date, c.message AS message, "
    "c.author_hash AS author_hash, c.repo AS repo, c.search_text AS search_text, "
    "c.refs AS refs, c.pr AS pr, c.embedding AS embedding",
    "Repo": "MATCH (r:Repo) RETURN r.name AS name, r.url AS url, r.commit AS commit",
}

# (type, start label, start key, end label, end key, extra properties)
RELS = [
    ("CALLS", "Function", "qname", "Function", "qname", ["confidence"]),
    ("TESTS", "Function", "qname", "Function", "qname", ["via", "confidence"]),
    ("CO_CHANGED", "Function", "qname", "Function", "qname", ["count"]),
    ("IMPLEMENTS_HOOK", "Function", "qname", "Function", "qname", []),
    ("HAS_METHOD", "Class", "qname", "Function", "qname", []),
    ("INHERITS", "Class", "qname", "Class", "qname", []),
    ("CONTAINS", "File", "path", "Function", "qname", []),
    ("CONTAINS", "File", "path", "Class", "qname", []),
    ("IMPORTS", "File", "path", "File", "path", []),
    ("MODIFIED", "Commit", "sha", "Function", "qname", []),
    ("HAS_FILE", "Repo", "name", "File", "path", []),
]


def _first_line(s: str | None, n: int = 160) -> str:
    lines = (s or "").strip().splitlines()
    return lines[0][:n] if lines else ""


def export_graph(db: str | Path) -> dict[str, Any]:
    with relate.connect(str(db), read_only=True) as conn:
        nodes: dict[str, list[dict[str, Any]]] = {}
        for label, q in Q_NODES.items():
            rows = [r.data() for r in conn.execute(q)]
            for r in rows:
                if label in ("Function", "Commit"):
                    emb = r.pop("embedding")
                    if emb is not None:
                        vals = emb.values if hasattr(emb, "values") else emb
                        r["embedding"] = [round(float(x), DIGITS) for x in vals]
                if label == "Function":
                    r["doc"] = _first_line(r["doc"])
                    r["last_modified"] = str(r["last_modified"] or "")[:10] or None
                if label == "Commit":
                    r["message"] = _first_line(r["message"], 120)
                    r["date"] = str(r["date"] or "")
                    refs = r["refs"]
                    r["refs"] = [int(x) for x in getattr(refs, "values", refs or [])]
            nodes[label] = rows
        rels = []
        for t, a, ak, b, bk, props in RELS:
            extra = "".join(f", r.{p} AS {p}" for p in props)
            q = f"MATCH (a:{a})-[r:{t}]->(b:{b}) RETURN a.{ak} AS a, b.{bk} AS b{extra}"
            rows = [r.data() for r in conn.execute(q)]
            rels.append({"type": t, "from": [a, ak], "to": [b, bk], "props": props, "rows": rows})
    m = meta()
    repo = (nodes.get("Repo") or [{}])[0]
    dates = {c["sha"]: c["date"] for c in nodes.get("Commit", [])}
    m["commit_date"] = (dates.get(repo.get("commit", "")) or _git_date(repo.get("commit", "")))[:10]
    return {"version": 1, "meta": m, "nodes": nodes, "rels": rels}


def _git_date(sha: str, repo_dir: str = "cache/repos/requests") -> str:
    import subprocess

    try:
        out = subprocess.run(
            ["git", "-C", repo_dir, "show", "-s", "--format=%cs", sha],
            capture_output=True,
            text=True,
            check=True,
        )
        return out.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def meta() -> dict[str, Any]:
    """Constants the browser engine must share with Python, so both rank the same way."""
    from bugtrail.ingest.ast_parser import GENERIC_METHODS, TEST_DIRS
    from bugtrail.retrieval.bm25 import MAX_TERMS, STOP_WORDS
    from bugtrail.retrieval.hybrid import RRF_K
    from bugtrail.retrieval.mentions import (
        MAX_FILES_PER_MENTION,
        MAX_FUNCS_PER_FILE,
        MAX_FUNCS_PER_MENTION,
    )
    from bugtrail.retrieval.past_fixes import DEPTH as PAST_FIX_DEPTH
    from bugtrail.tools import _default_config
    from bugtrail.triage import (
        K_PAST_FIXES,
        MAX_MODIFIED_SHOWN,
        POOL,
        SPECIFIC,
        TB_INNERMOST,
        TB_OTHER,
        W_CO,
        W_HOOK,
        W_TESTS,
    )

    cfg = _default_config()
    w = cfg["weights"]
    return {
        "stop_words": sorted(STOP_WORDS),
        "max_terms": MAX_TERMS,
        "generic_methods": sorted(GENERIC_METHODS),
        "test_dirs": sorted(TEST_DIRS),
        "rrf_k": RRF_K,
        "seeds": w.get("seeds", 30),
        "mention_fn": w.get("mention_fn", 1.0),
        "mention_file": w.get("mention_file", 0.3),
        "max_files_per_mention": MAX_FILES_PER_MENTION,
        "max_funcs_per_mention": MAX_FUNCS_PER_MENTION,
        "max_funcs_per_file": MAX_FUNCS_PER_FILE,
        "file_mode": cfg["file_mode"],
        "k_past_fixes": K_PAST_FIXES,
        "max_modified_shown": MAX_MODIFIED_SHOWN,
        "past_fix_depth": PAST_FIX_DEPTH,
        "pool": POOL,
        "tb_innermost": TB_INNERMOST,
        "tb_other": TB_OTHER,
        "w_tests": W_TESTS,
        "w_hook": W_HOOK,
        "w_co": W_CO,
        "specific": {
            "hub_share": SPECIFIC.hub_share,
            "specificity": SPECIFIC.specificity,
            "name_overlap": SPECIFIC.name_overlap,
            "agg": SPECIFIC.agg,
        },
    }


def export_samples(db: str | Path, samples: list[dict[str, str]]) -> list[dict[str, Any]]:
    from bugtrail.ingest.embed import FastEmbedder
    from bugtrail.tools import Toolbox
    from bugtrail.triage import Issue, render_markdown, triage

    emb = FastEmbedder()
    tb = Toolbox.open(db, emb)
    out = []
    try:
        for s in samples:
            issue = Issue(
                text=s["text"],
                title=s.get("title", ""),
                url=s.get("url", ""),
                created_at=s.get("created", ""),
            )
            vec = emb.embed_query(issue.full_text)
            r = triage(tb, issue, k=10)
            extra: dict[str, Any] = {}
            if s.get("fix"):
                extra["fix"] = {**s["fix"], "live_rank": live_rank(r, s["fix"]["functions"])}
            out.append(
                {
                    **s,
                    **extra,
                    "query_vector": [round(float(x), DIGITS) for x in vec],
                    "query_prefix": QUERY_PREFIX,
                    "python_suspects": [x["qname"] for x in r["suspects"][:5]],
                    "python_tests": [t["test"] for t in r["tests_to_run"]],
                    "python_past_fixes": [c["sha"] for c in r["past_fixes"]],
                    # the bot comment for the 5 suspects the page shows (parity check)
                    "python_markdown": render_markdown(triage(tb, issue)),
                }
            )
    finally:
        tb.close()
    return out


# The frozen comparative benchmark (Phase 6 config, docs/phase6_results.md). Nothing is re-run:
# ranks come from this run's instances.jsonl. Only the live in-browser ranks are recomputed,
# because the browser graph is psf/requests at the demo store's commit, not each bug's base.
FROZEN_RUN = Path("runs/20261203-192417-fresh")
FROZEN_VARIANT = "hybrid_mentions"


def _fresh() -> dict[str, dict[str, Any]]:
    with Path("data/swebench_fresh.jsonl").open(encoding="utf-8") as f:
        return {d["instance_id"]: d for d in map(json.loads, f)}


def _as_list(v: Any) -> list[Any]:
    import ast

    if isinstance(v, list):
        return v
    return ast.literal_eval(v) if v else []


def _num(v: Any) -> float | None:
    return None if v in (None, "", "None") else float(v)


def frozen_rows(run: Path = FROZEN_RUN, variant: str = FROZEN_VARIANT) -> list[dict[str, Any]]:
    """One row per benchmark bug, straight from the frozen run (no recomputation)."""
    fresh = _fresh()
    rows = []
    with (run / "instances.jsonl").open(encoding="utf-8") as f:
        for r in map(json.loads, f):
            if r["variant"] != variant:
                continue
            gold = _as_list(r["gold_functions"])
            top = [t["qname"] for t in _as_list(r["top_functions"])]
            files = _as_list(r["top_files"])
            gold_files = _as_list(r["gold_files"])
            fn_ranks = [top.index(g) + 1 for g in gold if g in top]
            file_ranks = [files.index(g) + 1 for g in gold_files if g in files]
            ps = fresh[r["instance_id"]]["problem_statement"]
            rows.append(
                {
                    "id": r["instance_id"],
                    "repo": r["repo"],
                    "source": r["source"],
                    "title": _first_line(ps, 140),
                    "mentions_code": r["qtype"] == "names_symbol",
                    "gold_functions": gold,
                    "gold_files": gold_files,
                    "fn_rank": min(fn_ranks) if fn_ranks else None,
                    "fn_ranked_of": len(top),
                    "file_rank": min(file_ranks) if file_ranks else None,
                    # file_acc@5: EVERY file the fix changed is in the top 5
                    "file_hit5": _num(r["file_acc@5"]) == 1.0,
                    "files_in_top5": len(set(gold_files) & set(files[:5])),
                    "fn_recall10": _num(r["fn_recall@10"]),
                    "created": fresh[r["instance_id"]]["created_at"][:10],
                }
            )
    rows.sort(key=lambda x: (x["repo"], int(x["id"].rsplit("-", 1)[1])))
    return rows


def live_rank(r: dict[str, Any], gold: list[str]) -> int | None:
    ranks = [s["rank"] for s in r["suspects"] if s["qname"] in gold]
    return min(ranks) if ranks else None


def export_benchmark(db: str | Path, run: Path = FROZEN_RUN) -> dict[str, Any]:
    """`web/data/benchmark.json`: all 150 frozen results; requests bugs also carry their text
    and query vector so the browser can triage them live on its (newer) requests graph."""
    from bugtrail.ingest.embed import FastEmbedder
    from bugtrail.tools import Toolbox
    from bugtrail.triage import Issue, triage

    rows = frozen_rows(run)
    fresh = _fresh()
    emb = FastEmbedder()
    tb = Toolbox.open(db, emb)
    try:
        known = {r["q"] for r in tb._rows("MATCH (f:Function) RETURN f.qname AS q")}
        for row in rows:
            if row["repo"] != "psf/requests":
                continue
            text = fresh[row["id"]]["problem_statement"]
            issue = Issue(text=text, created_at=row["created"])
            res = triage(tb, issue, k=10)
            row["text"] = text
            row["query_vector"] = [round(float(x), DIGITS) for x in emb.embed_query(text)]
            row["gold_in_graph"] = [g for g in row["gold_functions"] if g in known]
            row["live_rank"] = live_rank(res, row["gold_functions"])
            row["python_suspects"] = [x["qname"] for x in res["suspects"][:5]]
            row["python_past_fixes"] = [c["sha"] for c in res["past_fixes"]]
    finally:
        tb.close()
    n = len(rows)
    return {
        "run": run.name,
        "variant": FROZEN_VARIANT,
        "n": n,
        "file_hit5": round(sum(r["file_hit5"] for r in rows) / n, 4),
        "rows": rows,
    }


# Default first: a frozen-benchmark issue that doesn't name the code, whose real fix ranks #1
# both in the frozen run and on the browser graph (see docs/decisions.md D42).
DEFAULT_BENCH = "psf__requests-1768"
PAST_FIX_BENCH = "psf__requests-2153"


def default_samples() -> list[dict[str, Any]]:
    from bugtrail.triage import fetch_github_issue

    fresh = _fresh()
    frozen = {r["id"]: r for r in frozen_rows()} if FROZEN_RUN.exists() else {}
    ps = fresh[DEFAULT_BENCH]["problem_statement"]
    title, _, body = ps.partition("\n")
    gold = frozen.get(DEFAULT_BENCH, {})
    samples: list[dict[str, Any]] = [
        {
            "id": DEFAULT_BENCH,
            "chip": "Auth from URL (benchmark)",
            "title": title,
            "text": body.strip(),
            "created": fresh[DEFAULT_BENCH]["created_at"],
            "fix": {
                "functions": gold.get("gold_functions", ["requests.utils.get_auth_from_url"]),
                "files": gold.get("gold_files", ["src/requests/utils.py"]),
                "source": f"SWE-bench {DEFAULT_BENCH} gold patch, one of the frozen 150",
                "frozen_rank": gold.get("fn_rank", 1),
            },
        }
    ]
    demo = Path("data/demo_issue.md").read_text(encoding="utf-8")
    title, _, body = demo.partition("\n")
    samples.append(
        {
            "id": "demo",
            "chip": "Redirect method (tuning set)",
            "title": title.strip(),
            "text": body.strip(),
            "created": "2014-03-15T17:42:11Z",  # psf__requests-1963 (data/swebench_subset.jsonl)
            "fix": {
                "functions": ["requests.sessions.SessionRedirectMixin.resolve_redirects"],
                "files": ["src/requests/sessions.py"],
                "source": "SWE-bench psf__requests-1963 gold patch (tuning split: seen during "
                "development, not one of the 150)",
            },
        }
    )
    # Past-fix example (D43): the frozen ranking missed this fix (not in the top 10); one of
    # the similar commits older than the fix PR (SWE-bench's created_at) modified the function
    # the fix changed. The GitHub issue (#2045, 2014-05-16) is older than that commit.
    pf = frozen.get(PAST_FIX_BENCH, {})
    title, _, body = fresh[PAST_FIX_BENCH]["problem_statement"].partition("\n")
    samples.append(
        {
            "id": PAST_FIX_BENCH,
            "chip": "Socket timeout (past fix)",
            "title": title.strip(),
            "text": body.strip(),
            "created": fresh[PAST_FIX_BENCH]["created_at"],
            "fix": {
                "functions": pf.get("gold_functions", ["requests.models.Response.iter_content"]),
                "files": pf.get("gold_files", ["requests/compat.py", "requests/models.py"]),
                "source": f"SWE-bench {PAST_FIX_BENCH} gold patch, one of the frozen 150",
                "frozen_rank": pf.get("fn_rank"),
            },
        }
    )
    try:
        gh = fetch_github_issue("https://github.com/psf/requests/issues/6643", refresh=True)
        samples.append(
            {
                "id": "gh6643",
                "chip": "#6643 with traceback (a miss)",
                "title": gh.title,
                "text": gh.text,
                "url": gh.url,
                "created": gh.created_at,
                "fix": {
                    "functions": ["requests.adapters.HTTPAdapter.request_url"],
                    "files": ["src/requests/adapters.py"],
                    "source": "commit 60389df6 (closes #6643); not in SWE-bench",
                },
            }
        )
    except Exception as e:  # noqa: BLE001 (offline: the other samples are enough)
        print(f"skipping GitHub sample: {e}")
    # search finds it, past fix finds what search missed, an honest miss, the tuning example
    order = {DEFAULT_BENCH: 0, PAST_FIX_BENCH: 1, "gh6643": 2, "demo": 3}
    return sorted(samples, key=lambda s: order[s["id"]])


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m bugtrail.web_export")
    ap.add_argument("--db", default="data/bugtrail.rl")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    g = export_graph(args.db)
    (args.out / "graph.json").write_text(json.dumps(g, separators=(",", ":")), encoding="utf-8")
    s = export_samples(args.db, default_samples())
    (args.out / "samples.json").write_text(json.dumps(s, indent=1), encoding="utf-8")
    if FROZEN_RUN.exists():  # runs/ is not committed: keep the last benchmark.json otherwise
        b = export_benchmark(args.db)
        (args.out / "benchmark.json").write_text(
            json.dumps(b, separators=(",", ":")), encoding="utf-8"
        )
        print(f"benchmark.json: {b['n']} bugs, file_hit5 {b['file_hit5']}")
    else:
        print(f"{FROZEN_RUN} not found: benchmark.json left as is")
    n = {k: len(v) for k, v in g["nodes"].items()}
    size = (args.out / "graph.json").stat().st_size / 1e6
    print(f"graph.json: {n}, {sum(len(r['rows']) for r in g['rels'])} rels, {size:.1f} MB")
    print(f"samples.json: {len(s)} samples")


if __name__ == "__main__":
    main()
