"""Strategy 3: hybrid = reciprocal rank fusion (RRF) of BM25 and vector, in one Cypher query.

RRF sums 1 / (60 + rank) over the lists a node appears in. It uses ranks, not scores, because a
BM25 score (unbounded, corpus-dependent) and a cosine score (bounded) are not on one scale.
"""

from __future__ import annotations

import relate

from bugtrail.ingest.embed import Embedder
from bugtrail.retrieval.base import Hit
from bugtrail.retrieval.bm25 import sanitize

RRF_K = 60

Q_HYBRID = """
CALL () {
  MATCH (f:Function)
  SEARCH f IN (FULLTEXT INDEX fn_text FOR $q LIMIT $limit) SCORE AS score
  WITH f, score
  WHERE f.repo = $repo AND ($tests OR NOT f.is_test)
  WITH f, score ORDER BY score DESC, f.qname LIMIT $depth
  WITH collect(f) AS hits
  UNWIND range(0, size(hits) - 1) AS i
  RETURN hits[i] AS node, i + 1 AS rank, 'bm25' AS source
  UNION ALL
  MATCH (f:Function)
  SEARCH f IN (VECTOR INDEX fn_embedding FOR $v WHERE f.repo = $repo LIMIT $depth) SCORE AS score
  WITH f, score ORDER BY score DESC, f.qname
  WITH collect(f) AS hits
  UNWIND range(0, size(hits) - 1) AS i
  RETURN hits[i] AS node, i + 1 AS rank, 'vector' AS source
}
WITH node, sum(1.0 / ($rrf_k + rank)) AS rrf, collect(source + '#' + toString(rank)) AS ranks
RETURN node.qname AS qname, node.file AS file, node.is_test AS is_test, rrf, ranks
ORDER BY rrf DESC, qname
LIMIT $k
"""


class HybridRetriever:
    name = "hybrid"

    def __init__(
        self,
        conn: relate.Connection,
        repo: str,
        embedder: Embedder,
        depth: int = 50,
        include_tests: bool = False,
    ) -> None:
        self.conn, self.repo, self.embedder = conn, repo, embedder
        self.depth = depth  # how deep each list goes before fusion
        self.include_tests = include_tests

    def search(self, query: str, k: int) -> list[dict]:
        """Raw fused rows (also used as seeds by the graph strategy)."""
        q = sanitize(query) or "_"
        rows = self.conn.execute(
            Q_HYBRID,
            {
                "q": q,
                "v": self.embedder.embed_query(query),
                "repo": self.repo,
                "tests": self.include_tests,
                "depth": self.depth,
                "limit": self.depth * 4 + 20,
                "rrf_k": RRF_K,
                "k": k,
            },
        )
        return [r.data() for r in rows]

    def retrieve(self, query: str, k: int = 10) -> list[Hit]:
        return [
            Hit(r["qname"], r["file"], float(r["rrf"]), ["query", "+".join(r["ranks"]), r["qname"]])
            for r in self.search(query, k)
        ]
