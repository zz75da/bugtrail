"""Strategy 2: Relate vector index (exact cosine) on local bge-small embeddings."""

from __future__ import annotations

import relate

from bugtrail.ingest.embed import Embedder
from bugtrail.retrieval.base import Hit

Q_VECTOR = """
MATCH (f:Function)
SEARCH f IN (VECTOR INDEX fn_embedding FOR $v WHERE f.repo = $repo LIMIT $k) SCORE AS score
RETURN f.qname AS qname, f.file AS file, score
ORDER BY score DESC, qname
"""


class VectorRetriever:
    name = "vector"

    def __init__(self, conn: relate.Connection, repo: str, embedder: Embedder) -> None:
        self.conn, self.repo, self.embedder = conn, repo, embedder

    def retrieve(self, query: str, k: int = 10) -> list[Hit]:
        v = self.embedder.embed_query(query)
        rows = self.conn.execute(Q_VECTOR, {"v": v, "k": k, "repo": self.repo})
        return [
            Hit(r["qname"], r["file"], float(r["score"]), ["query", f"vector#{i}", r["qname"]])
            for i, r in enumerate(rows, 1)
        ]
