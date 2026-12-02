"""Retrieval strategies over a BugTrail Relate store."""

from __future__ import annotations

import relate

from bugtrail.ingest.embed import Embedder
from bugtrail.retrieval.base import Hit, Retriever, file_ranking
from bugtrail.retrieval.bm25 import BM25Retriever
from bugtrail.retrieval.graph_expand import GraphExpandRetriever, GraphWeights
from bugtrail.retrieval.hybrid import HybridRetriever
from bugtrail.retrieval.vector import VectorRetriever

STRATEGIES = ("bm25", "vector", "hybrid", "hybrid_graph")


def make_retriever(
    name: str,
    conn: relate.Connection,
    repo: str,
    embedder: Embedder,
    weights: GraphWeights | None = None,
) -> Retriever:
    if name == "bm25":
        return BM25Retriever(conn, repo)
    if name == "vector":
        return VectorRetriever(conn, repo, embedder)
    if name == "hybrid":
        return HybridRetriever(conn, repo, embedder)
    if name == "hybrid_graph":
        return GraphExpandRetriever(conn, repo, embedder, weights)
    raise ValueError(f"unknown strategy {name!r}; choose from {STRATEGIES}")


__all__ = [
    "STRATEGIES",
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
