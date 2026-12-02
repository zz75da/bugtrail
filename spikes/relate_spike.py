"""Phase 1 spike: learn Relate's graph, vector, full-text and hybrid search on a toy graph.

Run:  uv run python spikes/relate_spike.py [--db cache/spike.rl]

The toy graph mimics what BugTrail will store later: Function nodes with code text and
an embedding, CALLS and TESTS edges. Embeddings here are *fake*: each function gets a
mix of 4 hand-picked "topics" (config, http, parsing, testing) placed on the first 4 of
384 dimensions. That keeps the spike free of any ML dependency while letting vector
search and BM25 disagree in a controlled way, which is what makes RRF interesting.
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path
from typing import Any

import relate

DIM = 384
REPO = "toy"
TOPICS = ("config", "http", "parsing", "testing")


def topic_vector(**weights: float) -> list[float]:
    """Unit vector with the given topic weights on the first dims, zeros elsewhere."""
    v = [0.0] * DIM
    for i, t in enumerate(TOPICS):
        v[i] = weights.get(t, 0.0)
    norm = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / norm for x in v]


FUNCTIONS: list[dict[str, Any]] = [
    {
        "qname": "app.config.load_settings",
        "name": "load_settings",
        "doc": "Read the settings file and return a dict.",
        "code": "def load_settings(path): return parse_ini(open(path).read())",
        "is_test": False,
        "emb": topic_vector(config=1.0, parsing=0.3),
    },
    {
        "qname": "app.config.parse_ini",
        "name": "parse_ini",
        "doc": "Parse INI text into sections.",
        "code": "def parse_ini(text): return split_sections(text)",
        "is_test": False,
        "emb": topic_vector(parsing=1.0, config=0.4),
    },
    {
        "qname": "app.config.split_sections",
        "name": "split_sections",
        "doc": "Split raw text on [section] headers.",
        "code": "def split_sections(text): ...",
        "is_test": False,
        "emb": topic_vector(parsing=1.0),
    },
    {
        "qname": "app.http.make_request",
        "name": "make_request",
        "doc": "Send an HTTP request with retries.",
        "code": "def make_request(url): return send(build_headers(url))",
        "is_test": False,
        "emb": topic_vector(http=1.0),
    },
    {
        "qname": "app.http.build_headers",
        "name": "build_headers",
        "doc": "Build request headers from the settings.",
        "code": "def build_headers(url): s = load_settings(PATH); ...",
        "is_test": False,
        "emb": topic_vector(http=0.8, config=0.5),
    },
    {
        "qname": "app.http.send",
        "name": "send",
        "doc": "Low level socket send.",
        "code": "def send(headers): ...",
        "is_test": False,
        "emb": topic_vector(http=1.0, parsing=0.1),
    },
    {
        "qname": "tests.test_config.test_load_settings_empty_file",
        "name": "test_load_settings_empty_file",
        "doc": "An empty settings file must not crash.",
        "code": "def test_load_settings_empty_file(tmp_path): load_settings(tmp_path / 'x.ini')",
        "is_test": True,
        "emb": topic_vector(testing=1.0, config=0.6),
    },
    {
        "qname": "tests.test_http.test_make_request",
        "name": "test_make_request",
        "doc": "make_request returns a response.",
        "code": "def test_make_request(): make_request('http://x')",
        "is_test": True,
        "emb": topic_vector(testing=1.0, http=0.6),
    },
]

CALLS = [
    ("app.config.load_settings", "app.config.parse_ini"),
    ("app.config.parse_ini", "app.config.split_sections"),
    ("app.http.make_request", "app.http.build_headers"),
    ("app.http.make_request", "app.http.send"),
    ("app.http.build_headers", "app.config.load_settings"),
]
TESTS = [
    ("tests.test_config.test_load_settings_empty_file", "app.config.load_settings"),
    ("tests.test_http.test_make_request", "app.http.make_request"),
]

# ---------------------------------------------------------------- Cypher (all parameterized)

SCHEMA = [
    "CREATE CONSTRAINT fn_qname IF NOT EXISTS FOR (f:Function) REQUIRE f.qname IS UNIQUE",
    # Filterable properties for vector search must be declared in WITH [...]
    """CREATE VECTOR INDEX fn_embedding IF NOT EXISTS
       FOR (f:Function) ON (f.embedding) WITH [f.repo]
       OPTIONS {indexConfig: {`vector.dimensions`: 384, `vector.similarity_function`: 'cosine'}}""",
    "CREATE FULLTEXT INDEX fn_text IF NOT EXISTS "
    "FOR (f:Function) ON EACH [f.name, f.qname, f.doc, f.code]",
]

LOAD_FUNCTIONS = """
UNWIND $rows AS row
MERGE (f:Function {qname: row.qname})
SET f.name = row.name, f.doc = row.doc, f.code = row.code, f.is_test = row.is_test,
    f.repo = $repo,
    f.embedding = vector(row.emb, 384, FLOAT32)
"""

LOAD_EDGES = """
UNWIND $pairs AS p
MATCH (a:Function {qname: p[0]}), (b:Function {qname: p[1]})
MERGE (a)-[:%s]->(b)
"""  # %s is a fixed relationship type from this file, never user input

BM25 = """
MATCH (f:Function)
SEARCH f IN (FULLTEXT INDEX fn_text FOR $q LIMIT $k) SCORE AS score
RETURN f.qname AS qname, score
ORDER BY score DESC, qname
"""

VECTOR = """
MATCH (f:Function)
SEARCH f IN (VECTOR INDEX fn_embedding FOR $v WHERE f.repo = $repo LIMIT $k) SCORE AS score
RETURN f.qname AS qname, score
ORDER BY score DESC, qname
"""

# Reciprocal Rank Fusion: each branch ranks its own hits (1, 2, ...), then we sum
# 1 / (60 + rank) per node. Ranks, not scores, because BM25 and cosine use different scales.
HYBRID_RRF = """
CALL () {
  MATCH (f:Function)
  SEARCH f IN (FULLTEXT INDEX fn_text FOR $q LIMIT $k) SCORE AS score
  WITH f, score ORDER BY score DESC, f.qname
  WITH collect(f) AS hits
  UNWIND range(0, size(hits) - 1) AS i
  RETURN hits[i] AS node, i + 1 AS rank, 'bm25' AS source
  UNION ALL
  MATCH (f:Function)
  SEARCH f IN (VECTOR INDEX fn_embedding FOR $v WHERE f.repo = $repo LIMIT $k) SCORE AS score
  WITH f, score ORDER BY score DESC, f.qname
  WITH collect(f) AS hits
  UNWIND range(0, size(hits) - 1) AS i
  RETURN hits[i] AS node, i + 1 AS rank, 'vector' AS source
}
WITH node, sum(1.0 / (60 + rank)) AS rrf, collect(source + '#' + toString(rank)) AS ranks
RETURN node.qname AS qname, rrf, ranks
ORDER BY rrf DESC, qname
LIMIT $k
"""

# Graph traversal: from a test, follow TESTS then CALLS up to 2 hops, keep the path.
TRAVERSE = """
MATCH p = (t:Function {qname: $test})-[:TESTS|CALLS*1..2]->(g:Function)
RETURN g.qname AS qname, length(p) AS hops,
       [r IN relationships(p) | type(r)] AS rels
ORDER BY hops, qname
"""


# ---------------------------------------------------------------- functions


def build(conn: relate.Connection) -> None:
    """Create schema, load nodes and edges."""
    for stmt in SCHEMA:
        conn.execute(stmt)
    conn.execute(LOAD_FUNCTIONS, {"rows": FUNCTIONS, "repo": REPO})
    conn.execute(LOAD_EDGES % "CALLS", {"pairs": [list(p) for p in CALLS]})
    conn.execute(LOAD_EDGES % "TESTS", {"pairs": [list(p) for p in TESTS]})


def rows(conn: relate.Connection, query: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    return [r.data() for r in conn.execute(query, params)]


def bm25(conn: relate.Connection, q: str, k: int = 5) -> list[dict[str, Any]]:
    return rows(conn, BM25, {"q": q, "k": k})


def vector(conn: relate.Connection, v: list[float], k: int = 5) -> list[dict[str, Any]]:
    return rows(conn, VECTOR, {"v": v, "k": k, "repo": REPO})


def hybrid(conn: relate.Connection, q: str, v: list[float], k: int = 5) -> list[dict[str, Any]]:
    return rows(conn, HYBRID_RRF, {"q": q, "v": v, "k": k, "repo": REPO})


def traverse(conn: relate.Connection, test_qname: str) -> list[dict[str, Any]]:
    return rows(conn, TRAVERSE, {"test": test_qname})


def rrf_by_hand(*ranked_lists: list[str], k0: int = 60) -> dict[str, float]:
    """Reference RRF in plain Python, to cross-check the Cypher version."""
    scores: dict[str, float] = {}
    for lst in ranked_lists:
        for rank, qname in enumerate(lst, start=1):
            scores[qname] = scores.get(qname, 0.0) + 1.0 / (k0 + rank)
    return scores


# The demo question: an issue that talks about "settings" and a crash, with a meaning
# close to config + parsing.
DEMO_QUERY = "settings file crash"
DEMO_VECTOR = topic_vector(config=0.6, parsing=1.0)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="cache/spike.rl")
    args = ap.parse_args()
    db = Path(args.db)
    db.parent.mkdir(parents=True, exist_ok=True)
    if db.exists():
        db.unlink()

    with relate.connect(str(db)) as conn:
        build(conn)
        n = conn.execute("MATCH (n) RETURN count(n) AS n").single()["n"]
        r = conn.execute("MATCH ()-[r]->() RETURN count(r) AS n").single()["n"]
        print(f"store: {db}  nodes={n}  rels={r}\n")

        print(f"BM25   for {DEMO_QUERY!r}")
        for row in bm25(conn, DEMO_QUERY):
            print(f"  {row['score']:.3f}  {row['qname']}")
        print("VECTOR for topic mix config=0.6, parsing=1.0")
        for row in vector(conn, DEMO_VECTOR):
            print(f"  {row['score']:.3f}  {row['qname']}")
        print("HYBRID (RRF)")
        for row in hybrid(conn, DEMO_QUERY, DEMO_VECTOR):
            print(f"  {row['rrf']:.4f}  {row['qname']}  {row['ranks']}")
        test = "tests.test_config.test_load_settings_empty_file"
        print(f"TRAVERSE from {test}")
        for row in traverse(conn, test):
            print(f"  hops={row['hops']}  {' -> '.join(row['rels'])}  {row['qname']}")


if __name__ == "__main__":
    main()
