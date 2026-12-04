"""Strategy 4: hybrid seeds, then 1-2 hop expansion over the code graph.

A personalized-PageRank-lite: each seed starts with its normalized RRF score; score flows along
CALLS (both ways), TESTS (test -> tested function) and CO_CHANGED edges, multiplied by an edge
weight and divided by sqrt(degree) of the sender, then decayed per hop. A node's final score is
its own seed score plus everything it received. The single strongest contribution is kept as
the hit's `evidence_path`, so every answer comes with the chain of relationships behind it.

Tests can be seeds (an issue often quotes a failing test or its reproduction code) but are never
returned: they pass their score to the functions they test.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass

import relate

from bugtrail.ingest.embed import Embedder
from bugtrail.retrieval.base import Hit
from bugtrail.retrieval.hybrid import HybridRetriever
from bugtrail.retrieval.mentions import resolve_mentions
from bugtrail.retrieval.past_fixes import seed_bonuses, similar_commits

Q_NEIGHBORS = """
UNWIND $qs AS q
MATCH (a:Function {qname: q})-[r:CALLS|TESTS|CO_CHANGED|IMPLEMENTS_HOOK]-(b:Function)
RETURN q AS src, type(r) AS t, startNode(r) = a AS out,
       coalesce(r.confidence, 1.0) AS conf, coalesce(r.count, 0) AS n,
       b.qname AS dst, b.file AS file, b.is_test AS is_test
"""


@dataclass
class GraphWeights:
    seeds: int = 30  # hybrid seeds (tests included)
    hop2_frontier: int = 20  # best hop-1 nodes expanded again
    calls_out: float = 0.5  # seed calls X: the bug may sit in a callee
    calls_in: float = 0.3  # X calls seed: a caller may be the one misusing it
    tests: float = 0.8  # seed is a test of X
    co_changed: float = 0.4  # X changed together with seed in past commits (x min(1, n/3))
    decay: float = 0.5  # second hop multiplier
    alpha: float = 1.0  # global weight of propagated score vs seed score
    combine: str = "sum"  # "sum" of everything received (PPR-like) or only the "max" (hub-proof)
    hooks: float = 0.5  # hook implementation <-> its hookspec, both ways
    mention_fn: float = 1.0  # seed bonus: the issue names this function (`Session.request`)
    mention_file: float = 0.3  # seed bonus: the issue names this function's file or module
    expand: bool = True  # False = mention seeds + hybrid only (ablation: no edge traversal)
    # past-fix memory (docs/past_fix_memory_design.md): 0 = off, the frozen behaviour
    past_fix: float = 0.0  # seed bonus x similarity of a past commit that modified the function
    past_fix_commits: int = 5  # how many similar past commits
    past_fix_norm: float = 0.0  # bonus / (functions the commit modified) ** norm


@dataclass
class _Node:
    file: str
    is_test: bool
    seed: float = 0.0
    received: float = 0.0
    best: float = 0.0  # strongest single propagated contribution
    seed_path: list[str] | None = None  # query -> this node
    prop_path: list[str] | None = None  # query -> seed -> ... -> this node (the best one)

    @property
    def path(self) -> list[str]:
        """The stronger explanation: direct match, or the best chain of relationships."""
        if self.seed_path is not None and self.seed >= self.best:
            return self.seed_path
        return self.prop_path or self.seed_path or []


class GraphExpandRetriever:
    name = "hybrid_graph"

    def __init__(
        self,
        conn: relate.Connection,
        repo: str,
        embedder: Embedder,
        weights: GraphWeights | None = None,
    ) -> None:
        self.conn, self.repo = conn, repo
        self.w = weights or GraphWeights()
        if not self.w.expand:
            self.name = "hybrid_mentions"
        self.hybrid = HybridRetriever(conn, repo, embedder, include_tests=True)

    def _edge_weight(self, row: dict, src_is_test: bool) -> float:
        t, out = row["t"], row["out"]
        if row["is_test"]:
            return 0.0  # never flow into tests
        if t == "TESTS":
            return self.w.tests * row["conf"] if out else 0.0
        if src_is_test:
            return 0.0  # a test's calls are already its TESTS edges
        if t == "CALLS":
            return (self.w.calls_out if out else self.w.calls_in) * row["conf"]
        if t == "CO_CHANGED":
            return self.w.co_changed * min(1.0, row["n"] / 3)
        if t == "IMPLEMENTS_HOOK":
            return self.w.hooks
        return 0.0

    def _spread(self, nodes: dict[str, _Node], senders: dict[str, float], hop_mult: float) -> None:
        if not senders:
            return
        rows = [r.data() for r in self.conn.execute(Q_NEIGHBORS, {"qs": list(senders)})]
        degree: dict[str, int] = defaultdict(int)
        for r in rows:
            degree[r["src"]] += 1
        for r in rows:
            src = nodes[r["src"]]
            w = self._edge_weight(r, src.is_test)
            if w <= 0 or r["dst"] == r["src"] or r["dst"] in src.path:
                continue  # no flow into tests, no cycles in an explanation
            gain = self.w.alpha * hop_mult * w * senders[r["src"]] / math.sqrt(degree[r["src"]])
            dst = nodes.setdefault(r["dst"], _Node(r["file"], r["is_test"]))
            dst.received += gain
            if gain > dst.best:
                dst.best = gain
                label = r["t"] if r["out"] else f"<-{r['t']}"  # `<-`: the edge points to src
                dst.prop_path = [*src.path, label, r["dst"]]

    def _add_mentions(self, nodes: dict[str, _Node], query: str) -> None:
        """Seeds from what the issue names explicitly, looked up exactly in the graph."""
        if self.w.mention_fn <= 0 and self.w.mention_file <= 0:
            return
        for m in resolve_mentions(self.conn, self.repo, query):
            bonus = self.w.mention_fn if m.kind == "function" else self.w.mention_file
            if bonus <= 0:
                continue
            n = nodes.setdefault(m.qname, _Node(m.file, m.is_test))
            path = (
                ["query", f"mentions `{m.mention}`", m.qname]
                if m.kind == "function"
                else ["query", f"mentions `{m.mention}`", m.file, "CONTAINS", m.qname]
            )
            if bonus >= n.seed:  # the mention is the stronger reason: explain with it
                n.seed_path = path
            n.seed += bonus

    def _add_past_fixes(self, nodes: dict[str, _Node], query: str) -> None:
        """Seeds from functions that similar past commits modified (off when past_fix = 0)."""
        if self.w.past_fix <= 0:
            return
        commits = similar_commits(
            self.conn,
            self.repo,
            query,
            self.w.past_fix_commits,
            vector=self.hybrid.embedder.embed_query(query),
        )
        for qname, (bonus, file, path) in seed_bonuses(
            commits, self.w.past_fix, self.w.past_fix_norm
        ).items():
            n = nodes.setdefault(qname, _Node(file, False))
            if bonus >= n.seed:
                n.seed_path = path
            n.seed += bonus

    def retrieve(self, query: str, k: int = 10) -> list[Hit]:
        seeds = self.hybrid.search(query, self.w.seeds)
        nodes: dict[str, _Node] = {}
        top = max((r["rrf"] for r in seeds), default=1.0)
        for r in seeds:
            n = _Node(r["file"], bool(r["is_test"]), seed=r["rrf"] / top)
            n.seed_path = ["query", "+".join(r["ranks"]), r["qname"]]
            nodes[r["qname"]] = n
        self._add_mentions(nodes, query)
        self._add_past_fixes(nodes, query)
        if not nodes:
            return []

        if self.w.expand:
            self._spread(nodes, {q: n.seed for q, n in nodes.items()}, 1.0)
            hop1 = sorted(
                ((q, n.received) for q, n in nodes.items() if n.received > 0 and n.seed == 0),
                key=lambda x: -x[1],
            )[: self.w.hop2_frontier]
            self._spread(nodes, dict(hop1), self.w.decay)

        hits = []
        for q, n in nodes.items():
            if n.is_test:
                continue
            gained = n.received if self.w.combine == "sum" else n.best
            hits.append(Hit(q, n.file, n.seed + gained, n.path or [q]))
        hits.sort(key=lambda h: (-h.score, h.qname))
        return hits[:k]
