"""Past-fix memory: issue -> similar past commits -> the functions they modified.

One Cypher statement fuses BM25 over `commit_text` and cosine over `commit_embedding` with
reciprocal rank fusion (same as for functions), then one `MODIFIED` hop. Used two ways:
- evidence (always): the "similar past fixes" panel of a triage;
- seeds (optional, `GraphWeights.past_fix > 0`): a bonus on the functions those commits
  changed, measured under docs/past_fix_memory_design.md.

A store built before the commit indexes existed has no `commit_text` index: every function
here then returns nothing instead of failing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import relate

from bugtrail.ingest.ast_parser import is_test_file
from bugtrail.retrieval.bm25 import sanitize
from bugtrail.retrieval.hybrid import RRF_K

DEPTH = 50

Q_COMMITS_HYBRID = """
CALL () {
  MATCH (c:Commit)
  SEARCH c IN (FULLTEXT INDEX commit_text FOR $q LIMIT $limit) SCORE AS score
  WITH c, score
  WHERE c.repo = $repo AND ($before IS NULL OR c.date < $before)
  WITH c, score ORDER BY score DESC, c.sha LIMIT $depth
  WITH collect(c) AS hits
  UNWIND range(0, size(hits) - 1) AS i
  RETURN hits[i] AS node, i + 1 AS rank, 'bm25' AS source
  UNION ALL
  MATCH (c:Commit)
  SEARCH c IN (VECTOR INDEX commit_embedding FOR $v WHERE c.repo = $repo LIMIT $depth)
    SCORE AS score
  WITH c, score
  WHERE $before IS NULL OR c.date < $before
  WITH c, score ORDER BY score DESC, c.sha
  WITH collect(c) AS hits
  UNWIND range(0, size(hits) - 1) AS i
  RETURN hits[i] AS node, i + 1 AS rank, 'vector' AS source
}
WITH node, sum(1.0 / ($rrf_k + rank)) AS rrf, collect(source + '#' + toString(rank)) AS ranks
RETURN node.sha AS sha, node.date AS date, node.message AS message, node.refs AS refs,
       node.pr AS pr, rrf, ranks
ORDER BY rrf DESC, sha
LIMIT $k
"""

# Full-text only: the browser on pasted text (no embedding model there)
Q_COMMITS_TEXT = """
MATCH (c:Commit)
SEARCH c IN (FULLTEXT INDEX commit_text FOR $q LIMIT $limit) SCORE AS score
WITH c, score
WHERE c.repo = $repo AND ($before IS NULL OR c.date < $before)
WITH c, score ORDER BY score DESC, c.sha LIMIT $k
WITH collect(c) AS hits
UNWIND range(0, size(hits) - 1) AS i
WITH hits[i] AS node, i + 1 AS rank
RETURN node.sha AS sha, node.date AS date, node.message AS message, node.refs AS refs,
       node.pr AS pr, 1.0 / ($rrf_k + rank) AS rrf, ['bm25#' + toString(rank)] AS ranks
ORDER BY rrf DESC, sha
"""

Q_MODIFIED = """
UNWIND $shas AS s
MATCH (c:Commit {sha: s})-[:MODIFIED]->(f:Function)
WHERE f.is_test = false
RETURN s AS sha, f.qname AS qname, f.file AS file
ORDER BY sha, qname
"""


@dataclass
class PastFix:
    sha: str
    date: str
    message: str
    score: float  # RRF score / best commit's RRF score, in (0, 1]
    ranks: list[str]
    refs: list[int] = field(default_factory=list)
    pr: int | None = None
    functions: list[tuple[str, str]] = field(default_factory=list)  # (qname, file), production


def _plain_list(v: Any) -> list[int]:
    if v is None:
        return []
    vals = getattr(v, "values", v)
    return [int(x) for x in vals]


def similar_commits(
    conn: relate.Connection,
    repo: str,
    text: str,
    k: int,
    vector: list[float] | None = None,
    before: str | None = None,
) -> list[PastFix]:
    """Top-k past commits most similar to `text`, each with the production functions it
    modified. `vector` = the issue's query embedding; None = full-text only. `before` (ISO
    8601): only commits strictly older, e.g. when the issue was filed (an old issue triaged
    on today's graph must not be shown its own fix as a "past" fix)."""
    params: dict[str, Any] = {
        "q": sanitize(text) or "_",
        "repo": repo,
        "limit": DEPTH * 4 + 20,
        "depth": DEPTH,
        "rrf_k": RRF_K,
        "k": k,
        "before": before,
    }
    try:
        if vector is not None:
            rows = [r.data() for r in conn.execute(Q_COMMITS_HYBRID, params | {"v": vector})]
        else:
            rows = [r.data() for r in conn.execute(Q_COMMITS_TEXT, params)]
    except Exception as e:  # noqa: BLE001 - a store without commit indexes: no memory
        if "commit_text" in str(e) or "commit_embedding" in str(e) or "index" in str(e).lower():
            return []
        raise
    if not rows:
        return []
    top = max(r["rrf"] for r in rows) or 1.0
    out = [
        PastFix(
            sha=r["sha"],
            date=str(r["date"] or ""),
            message=r["message"] or "",
            score=r["rrf"] / top,
            ranks=list(r["ranks"]),
            refs=_plain_list(r["refs"]),
            pr=int(r["pr"]) if r["pr"] is not None else None,
        )
        for r in rows
    ]
    by_sha = {c.sha: c for c in out}
    for r in conn.execute(Q_MODIFIED, {"shas": list(by_sha)}):
        d = r.data()
        if not is_test_file(d["file"]):
            by_sha[d["sha"]].functions.append((d["qname"], d["file"]))
    return out


def seed_bonuses(
    commits: list[PastFix], weight: float, norm: float
) -> dict[str, tuple[float, str, list[str]]]:
    """qname -> (bonus, file, evidence path). A function's bonus is the strongest single
    commit contribution `weight * s_c / n_c ** norm` (n_c = production functions changed)."""
    out: dict[str, tuple[float, str, list[str]]] = {}
    for c in commits:
        n = len(c.functions)
        if n == 0:
            continue
        bonus = weight * c.score / (n**norm)
        for qname, file in c.functions:
            if qname not in out or bonus > out[qname][0]:
                path = ["query", "similar past fix", f"commit {c.sha[:8]}", "MODIFIED", qname]
                out[qname] = (bonus, file, path)
    return out
