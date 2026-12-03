"""Retrieval strategies over a BugTrail Relate store."""

from __future__ import annotations

from dataclasses import replace

import relate

from bugtrail.ingest.ast_parser import is_test_file
from bugtrail.ingest.embed import Embedder
from bugtrail.retrieval.base import FILE_MODES, Hit, Retriever, file_ranking
from bugtrail.retrieval.bm25 import BM25Retriever
from bugtrail.retrieval.graph_expand import GraphExpandRetriever, GraphWeights
from bugtrail.retrieval.hybrid import HybridRetriever
from bugtrail.retrieval.vector import VectorRetriever

# hybrid_mentions = hybrid + issue-mention seeds, no edge traversal: isolates what the
# mention lookup adds from what graph expansion adds (hybrid_graph = both)
STRATEGIES = ("bm25", "vector", "hybrid", "hybrid_mentions", "hybrid_graph")


class ProductionOnly:
    """D23: never return functions that live in test files (fixtures, helpers, factories).

    `is_test` only marks test functions themselves; a fix never lands in a test file, so
    any hit there is noise. Filtering at query time keeps existing stores valid.
    """

    def __init__(self, inner: Retriever) -> None:
        self.inner = inner
        self.name = inner.name

    def retrieve(self, query: str, k: int = 10) -> list[Hit]:
        hits = self.inner.retrieve(query, 2 * k + 20)
        return [h for h in hits if not is_test_file(h.file)][:k]


def make_retriever(
    name: str,
    conn: relate.Connection,
    repo: str,
    embedder: Embedder,
    weights: GraphWeights | None = None,
    production_only: bool = False,
) -> Retriever:
    r = _make(name, conn, repo, embedder, weights)
    return ProductionOnly(r) if production_only else r


def _make(
    name: str,
    conn: relate.Connection,
    repo: str,
    embedder: Embedder,
    weights: GraphWeights | None,
) -> Retriever:
    if name == "bm25":
        return BM25Retriever(conn, repo)
    if name == "vector":
        return VectorRetriever(conn, repo, embedder)
    if name == "hybrid":
        return HybridRetriever(conn, repo, embedder)
    if name == "hybrid_graph":
        return GraphExpandRetriever(conn, repo, embedder, weights)
    if name == "hybrid_mentions":
        w = replace(weights or GraphWeights(), expand=False)
        return GraphExpandRetriever(conn, repo, embedder, w)
    raise ValueError(f"unknown strategy {name!r}; choose from {STRATEGIES}")


__all__ = [
    "FILE_MODES",
    "STRATEGIES",
    "ProductionOnly",
    "BM25Retriever",
    "GraphExpandRetriever",
    "GraphWeights",
    "Hit",
    "HybridRetriever",
    "Retriever",
    "VectorRetriever",
    "file_ranking",
    "make_retriever",
]
