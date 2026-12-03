"""Common types for every retrieval strategy."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class Hit:
    """A function ranked for a query, with the path of relationships that justified it.

    `evidence_path` alternates nodes and edges, starting at the query:
    `["query", "bm25#1", "pkg.a", "CALLS", "pkg.b"]` reads
    "the query matched pkg.a (BM25 rank 1), which calls pkg.b".
    """

    qname: str
    file: str
    score: float
    evidence_path: list[str] = field(default_factory=list)

    def explain(self) -> str:
        p = self.evidence_path
        if not p:
            return self.qname
        parts = [p[0]]
        for i in range(1, len(p) - 1, 2):
            parts.append(f" -[{p[i]}]-> {p[i + 1]}")
        return "".join(parts)


FILE_MODES = ("max", "sum3", "wtop3")
WTOP3 = (1.0, 0.5, 0.25)


def file_ranking(hits: list[Hit], mode: str = "max") -> list[tuple[str, float]]:
    """Aggregate function hits into files: `max` score, `sum3` (sum of the top 3), or `wtop3`
    (top 3 weighted 1, 1/2, 1/4: several hits count, the best one counts most)."""
    per_file: dict[str, list[float]] = {}
    for h in hits:
        per_file.setdefault(h.file, []).append(h.score)
    top = {f: sorted(s, reverse=True)[:3] for f, s in per_file.items()}
    if mode == "max":
        scored = {f: s[0] for f, s in top.items()}
    elif mode == "sum3":
        scored = {f: sum(s) for f, s in top.items()}
    elif mode == "wtop3":
        scored = {f: sum(w * x for w, x in zip(WTOP3, s, strict=False)) for f, s in top.items()}
    else:
        raise ValueError(f"unknown file aggregation {mode!r}")
    return sorted(scored.items(), key=lambda x: (-x[1], x[0]))


class Retriever(Protocol):
    name: str

    def retrieve(self, query: str, k: int = 10) -> list[Hit]: ...
