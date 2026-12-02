"""LlamaIndex view of any BugTrail strategy: a `BaseRetriever` returning `NodeWithScore`.

Two granularities: `level="function"` (node id = function qname) or `level="file"` (node id =
file path, function hits aggregated with `file_ranking`). The eval harness feeds these to
LlamaIndex's `RetrieverEvaluator` for hit rate and MRR.

Relate connections are thread-affine: LlamaIndex's async path calls `_retrieve` on the same
thread here (no executor), so the connection is safe to use.
"""

from __future__ import annotations

from llama_index.core.retrievers import BaseRetriever
from llama_index.core.schema import NodeWithScore, QueryBundle, TextNode

from bugtrail.retrieval.base import Retriever, file_ranking


class BugTrailRetriever(BaseRetriever):
    def __init__(
        self,
        retriever: Retriever,
        k: int = 10,
        level: str = "function",
        file_mode: str = "max",
        fetch_k: int = 50,
    ) -> None:
        super().__init__()
        if level not in ("function", "file"):
            raise ValueError("level must be 'function' or 'file'")
        self.inner, self.k, self.level = retriever, k, level
        self.file_mode, self.fetch_k = file_mode, fetch_k

    def _retrieve(self, query_bundle: QueryBundle) -> list[NodeWithScore]:
        query = query_bundle.query_str
        if self.level == "function":
            return [
                NodeWithScore(
                    node=TextNode(
                        id_=h.qname,
                        text=h.explain(),
                        metadata={"file": h.file, "evidence_path": h.evidence_path},
                    ),
                    score=h.score,
                )
                for h in self.inner.retrieve(query, self.k)
            ]
        hits = self.inner.retrieve(query, self.fetch_k)
        return [
            NodeWithScore(node=TextNode(id_=path, text=path), score=score)
            for path, score in file_ranking(hits, self.file_mode)[: self.k]
        ]
