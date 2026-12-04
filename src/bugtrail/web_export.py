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
    "c.author_hash AS author_hash, c.repo AS repo",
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
                if label == "Function":
                    r["doc"] = _first_line(r["doc"])
                    emb = r.pop("embedding")
                    if emb is not None:
                        vals = emb.values if hasattr(emb, "values") else emb
                        r["embedding"] = [round(float(x), DIGITS) for x in vals]
                    r["last_modified"] = str(r["last_modified"] or "")[:10] or None
                if label == "Commit":
                    r["message"] = _first_line(r["message"], 120)
                    r["date"] = str(r["date"] or "")
            nodes[label] = rows
        rels = []
        for t, a, ak, b, bk, props in RELS:
            extra = "".join(f", r.{p} AS {p}" for p in props)
            q = f"MATCH (a:{a})-[r:{t}]->(b:{b}) RETURN a.{ak} AS a, b.{bk} AS b{extra}"
            rows = [r.data() for r in conn.execute(q)]
            rels.append({"type": t, "from": [a, ak], "to": [b, bk], "props": props, "rows": rows})
    return {"version": 1, "meta": meta(), "nodes": nodes, "rels": rels}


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
    from bugtrail.tools import _default_config
    from bugtrail.triage import POOL, TB_INNERMOST, TB_OTHER, W_CO, W_HOOK, W_TESTS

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
        "pool": POOL,
        "tb_innermost": TB_INNERMOST,
        "tb_other": TB_OTHER,
        "w_tests": W_TESTS,
        "w_hook": W_HOOK,
        "w_co": W_CO,
    }


def export_samples(db: str | Path, samples: list[dict[str, str]]) -> list[dict[str, Any]]:
    from bugtrail.ingest.embed import FastEmbedder
    from bugtrail.tools import Toolbox
    from bugtrail.triage import Issue, triage

    emb = FastEmbedder()
    tb = Toolbox.open(db, emb)
    out = []
    try:
        for s in samples:
            issue = Issue(text=s["text"], title=s.get("title", ""), url=s.get("url", ""))
            vec = emb.embed_query(issue.full_text)
            r = triage(tb, issue)
            out.append(
                {
                    **s,
                    "query_vector": [round(float(x), DIGITS) for x in vec],
                    "query_prefix": QUERY_PREFIX,
                    "python_suspects": [x["qname"] for x in r["suspects"]],
                    "python_tests": [t["test"] for t in r["tests_to_run"]],
                }
            )
    finally:
        tb.close()
    return out


def default_samples() -> list[dict[str, str]]:
    from bugtrail.triage import fetch_github_issue

    demo = Path("data/demo_issue.md").read_text(encoding="utf-8")
    samples = [{"id": "demo", "title": "Redirect issue (data/demo_issue.md)", "text": demo}]
    try:
        gh = fetch_github_issue("https://github.com/psf/requests/issues/6643")
        samples.append({"id": "gh6643", "title": gh.title, "text": gh.text, "url": gh.url})
    except Exception as e:  # noqa: BLE001 (offline: the demo sample is enough)
        print(f"skipping GitHub sample: {e}")
    return samples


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
    n = {k: len(v) for k, v in g["nodes"].items()}
    size = (args.out / "graph.json").stat().st_size / 1e6
    print(f"graph.json: {n}, {sum(len(r['rows']) for r in g['rels'])} rels, {size:.1f} MB")
    print(f"samples.json: {len(s)} samples")


if __name__ == "__main__":
    main()
