"""Retrieval strategies over a BugTrail Relate store."""

from __future__ import annotations

from dataclasses import replace

import relate

from bugtrail.ingest.embed import Embedder
from bugtrail.retrieval.base import Hit, Retriever, file_ranking
from bugtrail.retrieval.bm25 import BM25Retriever
from bugtrail.retrieval.graph_expand import GraphExpandRetriever, GraphWeights
from bugtrail.retrieval.hybrid import HybridRetriever
from bugtrail.retrieval.vector import VectorRetriever

# hybrid_mentions = hybrid + issue-mention seeds, no edge traversal: isolates what the
# mention lookup adds from what graph expansion adds (hybrid_graph = both)
STRATEGIES = ("bm25", "vector", "hybrid", "hybrid_mentions", "hybrid_graph")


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
    if name == "hybrid_mentions":
        w = replace(weights or GraphWeights(), expand=False)
        return GraphExpandRetriever(conn, repo, embedder, w)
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
