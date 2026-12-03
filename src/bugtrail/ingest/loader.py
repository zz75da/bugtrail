"""Write a ParsedRepo into a Relate store. Every statement is a fixed string with $parameters."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import asdict
from typing import Any

import relate

from bugtrail.ingest.ast_parser import ParsedRepo
from bugtrail.ingest.embed import DIM
from bugtrail.ingest.git_history import History

BATCH = 1000

SCHEMA = [
    "CREATE CONSTRAINT repo_name IF NOT EXISTS FOR (r:Repo) REQUIRE r.name IS UNIQUE",
    "CREATE CONSTRAINT file_path IF NOT EXISTS FOR (f:File) REQUIRE f.path IS UNIQUE",
    "CREATE CONSTRAINT class_qname IF NOT EXISTS FOR (c:Class) REQUIRE c.qname IS UNIQUE",
    "CREATE CONSTRAINT fn_qname IF NOT EXISTS FOR (f:Function) REQUIRE f.qname IS UNIQUE",
    "CREATE CONSTRAINT commit_sha IF NOT EXISTS FOR (c:Commit) REQUIRE c.sha IS UNIQUE",
    # search_text holds identifiers split into words (Relate's analyzer keeps `a_b` whole)
    "CREATE FULLTEXT INDEX fn_text IF NOT EXISTS "
    "FOR (f:Function) ON EACH [f.name, f.qname, f.search_text]",
    # exact cosine scan in Relate 1.5; `repo` and `is_test` are filterable inside SEARCH
    "CREATE VECTOR INDEX fn_embedding IF NOT EXISTS "
    "FOR (f:Function) ON (f.embedding) WITH [f.repo, f.is_test] "
    f"OPTIONS {{indexConfig: {{`vector.dimensions`: {DIM}, "
    "`vector.similarity_function`: 'cosine'}}",
]

Q_COMMITS = """
UNWIND $rows AS row
MERGE (c:Commit {sha: row.sha})
SET c.date = row.date, c.message = row.message, c.author_hash = row.author_hash, c.repo = $repo
"""

Q_MODIFIED = """
UNWIND $rows AS row
MATCH (c:Commit {sha: row.sha}), (f:Function {qname: row.qname})
MERGE (c)-[:MODIFIED]->(f)
"""

# Summary of the history on the function itself: cheap to read at query time
Q_FN_HISTORY = """
UNWIND $rows AS row
MATCH (f:Function {qname: row.qname})
SET f.change_count = row.n, f.last_modified = row.last
"""

Q_CO_CHANGED = """
UNWIND $rows AS row
MATCH (a:Function {qname: row.a}), (b:Function {qname: row.b})
MERGE (a)-[r:CO_CHANGED]->(b)
SET r.count = row.n
"""

Q_EMBEDDINGS = f"""
UNWIND $rows AS row
MATCH (f:Function {{qname: row.qname}})
SET f.embedding = vector(row.emb, {DIM}, FLOAT32)
"""

Q_REPO = "MERGE (r:Repo {name: $name}) SET r.url = $url, r.commit = $commit"

# Every node BugTrail writes for a repo carries `repo`; dropping that slice before a load means
# a function deleted from the code can't survive as a stale node from an earlier load.
Q_DELETE_REPO = "MATCH (n) WHERE n.repo = $repo DETACH DELETE n"

FUNCTION_COLUMNS = (
    "qname",
    "name",
    "file",
    "lineno",
    "end_lineno",
    "signature",
    "doc",
    "code",
    "is_test",
    "search_text",
)

Q_FILES = """
UNWIND $rows AS row
MERGE (f:File {path: row.path})
SET f.module = row.module, f.repo = $repo
WITH f
MATCH (r:Repo {name: $repo})
MERGE (r)-[:HAS_FILE]->(f)
"""

Q_CLASSES = """
UNWIND $rows AS row
MERGE (c:Class {qname: row.qname})
SET c.name = row.name, c.file = row.file, c.lineno = row.lineno,
    c.end_lineno = row.end_lineno, c.repo = $repo
WITH c, row
MATCH (f:File {path: row.file})
MERGE (f)-[:CONTAINS]->(c)
"""

Q_FUNCTIONS = """
UNWIND $rows AS row
MERGE (fn:Function {qname: row.qname})
SET fn.name = row.name, fn.file = row.file, fn.lineno = row.lineno,
    fn.end_lineno = row.end_lineno, fn.signature = row.signature, fn.doc = row.doc,
    fn.code = row.code, fn.is_test = row.is_test, fn.search_text = row.search_text,
    fn.repo = $repo
WITH fn, row
MATCH (f:File {path: row.file})
MERGE (f)-[:CONTAINS]->(fn)
"""

Q_HAS_METHOD = """
UNWIND $rows AS row
MATCH (c:Class {qname: row.cls}), (fn:Function {qname: row.fn})
MERGE (c)-[:HAS_METHOD]->(fn)
"""

Q_CALLS = """
UNWIND $rows AS row
MATCH (a:Function {qname: row.src}), (b:Function {qname: row.dst})
MERGE (a)-[r:CALLS]->(b)
SET r.confidence = row.confidence
"""

Q_TESTS = """
UNWIND $rows AS row
MATCH (t:Function {qname: row.src}), (f:Function {qname: row.dst})
MERGE (t)-[r:TESTS]->(f)
SET r.via = row.via, r.confidence = row.confidence
"""

Q_IMPORTS = """
UNWIND $rows AS row
MATCH (a:File {path: row.src}), (b:File {path: row.dst})
MERGE (a)-[:IMPORTS]->(b)
"""

Q_INHERITS = """
UNWIND $rows AS row
MATCH (a:Class {qname: row.src}), (b:Class {qname: row.dst})
MERGE (a)-[:INHERITS]->(b)
"""

Q_HOOKS = """
UNWIND $rows AS row
MATCH (a:Function {qname: row.src}), (b:Function {qname: row.dst})
MERGE (a)-[:IMPLEMENTS_HOOK]->(b)
"""

Q_NODE_COUNTS = "MATCH (n) UNWIND labels(n) AS label RETURN label, count(*) AS n ORDER BY label"
Q_REL_COUNTS = "MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS n ORDER BY type"


def _batches(rows: Sequence[dict[str, Any]], size: int = BATCH) -> Iterator[list[dict[str, Any]]]:
    for i in range(0, len(rows), size):
        yield list(rows[i : i + size])


def create_schema(conn: relate.Connection) -> None:
    for stmt in SCHEMA:
        conn.execute(stmt)


def load(
    conn: relate.Connection,
    parsed: ParsedRepo,
    repo: str,
    url: str = "",
    commit: str = "",
    history: History | None = None,
    embeddings: dict[str, list[float]] | None = None,
) -> None:
    """Replace the repo's slice of the graph with `parsed`, in one transaction.

    The old slice (every node with `repo = $repo`) is deleted first, so the result depends
    only on the inputs, never on what an earlier load left behind.
    `history` adds Commit / MODIFIED / CO_CHANGED; `embeddings` maps qname -> vector.
    """
    create_schema(conn)
    functions = [{k: getattr(f, k) for k in FUNCTION_COLUMNS} for f in parsed.functions.values()]
    classes = [
        {
            k: v
            for k, v in asdict(c).items()
            if k in ("qname", "name", "file", "lineno", "end_lineno")
        }
        for c in parsed.classes.values()
    ]
    steps: list[tuple[str, list[dict[str, Any]]]] = [
        (Q_FILES, [{"path": f.path, "module": f.module} for f in parsed.files.values()]),
        (Q_CLASSES, classes),
        (Q_FUNCTIONS, functions),
        (
            Q_HAS_METHOD,
            [
                {"cls": f.class_qname, "fn": f.qname}
                for f in parsed.functions.values()
                if f.class_qname
            ],
        ),
        (Q_CALLS, [asdict(e) for e in parsed.calls]),
        (Q_TESTS, [asdict(e) for e in parsed.tests]),
        (Q_IMPORTS, [{"src": s, "dst": d} for s, d in parsed.imports]),
        (Q_INHERITS, [{"src": s, "dst": d} for s, d in parsed.inherits]),
        (Q_HOOKS, [{"src": s, "dst": d} for s, d in parsed.hooks]),
    ]
    if history is not None:
        steps += _history_steps(history)
    if embeddings:
        rows = [{"qname": q, "emb": v} for q, v in embeddings.items() if q in parsed.functions]
        steps.append((Q_EMBEDDINGS, rows))
    conn.autocommit = False
    try:
        conn.execute(Q_DELETE_REPO, {"repo": repo})
        conn.execute(Q_REPO, {"name": repo, "url": url, "commit": commit})
        for query, rows in steps:
            for batch in _batches(rows):
                conn.execute(query, {"rows": batch, "repo": repo})
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.autocommit = True


def _history_steps(history: History) -> list[tuple[str, list[dict[str, Any]]]]:
    commits = [
        {"sha": c.sha, "date": c.date, "message": c.message, "author_hash": c.author_hash}
        for c in history.commits
    ]
    modified = [{"sha": c.sha, "qname": q} for c in history.commits for q in sorted(c.functions)]
    per_fn: dict[str, list[str]] = {}
    for c in history.commits:
        for q in c.functions:
            per_fn.setdefault(q, []).append(c.date)
    fn_rows = [{"qname": q, "n": len(d), "last": max(d)} for q, d in sorted(per_fn.items())]
    co = [{"a": a, "b": b, "n": n} for a, b, n in history.co_changed]
    return [
        (Q_COMMITS, commits),
        (Q_MODIFIED, modified),
        (Q_FN_HISTORY, fn_rows),
        (Q_CO_CHANGED, co),
    ]


def graph_stats(conn: relate.Connection) -> dict[str, dict[str, int]]:
    """Node counts per label and relationship counts per type."""
    nodes = {r["label"]: r["n"] for r in conn.execute(Q_NODE_COUNTS)}
    rels = {r["type"]: r["n"] for r in conn.execute(Q_REL_COUNTS)}
    return {"nodes": nodes, "relationships": rels}


def format_stats(stats: dict[str, dict[str, int]]) -> str:
    lines = ["nodes:"]
    lines += [f"  {k:<10} {v:>7}" for k, v in stats["nodes"].items()]
    lines.append("relationships:")
    lines += [f"  {k:<10} {v:>7}" for k, v in stats["relationships"].items()]
    return "\n".join(lines)
