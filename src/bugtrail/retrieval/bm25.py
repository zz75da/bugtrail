"""Strategy 1: Relate full-text (BM25) over name, qname and split-identifier text."""

from __future__ import annotations

import re

import relate

from bugtrail.ingest.ast_parser import split_identifier
from bugtrail.retrieval.base import Hit

MAX_TERMS = 200  # Relate caps a query at 1,024 clauses; long issues are mostly noise anyway
# Relate's default analyzer keeps stop words: without this list, "the" would match everything
_STOP = """a an and are as at be but by can do does for from has have i if in into is it its
me my no not of on or our so that the their them then there these this to was we were
what when which while who will with would you your should could"""
STOP_WORDS = frozenset(_STOP.split())

Q_BM25 = """
MATCH (f:Function)
SEARCH f IN (FULLTEXT INDEX fn_text FOR $q LIMIT $limit) SCORE AS score
WITH f, score
WHERE f.repo = $repo AND ($tests OR NOT f.is_test)
RETURN f.qname AS qname, f.file AS file, score
ORDER BY score DESC, qname
LIMIT $k
"""


def sanitize(text: str) -> str:
    """Turn free text (an issue, a traceback) into a safe full-text query.

    Relate's query parser rejects `(`, `[x]`, `a:`, quotes, `!`, `~` ... in raw text, so we
    don't escape: we keep only word tokens. Identifiers are also split (`load_settings` ->
    `load_settings load settings`) to match `search_text`. Operators are lowercased so
    `AND`/`OR`/`NOT` in prose are plain words.
    """
    terms: list[str] = []
    seen: set[str] = set()
    for tok in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", text):
        for t in [tok.lower(), *split_identifier(tok)]:
            if len(t) > 1 and t not in STOP_WORDS and t not in seen:
                seen.add(t)
                terms.append(t)
    return " ".join(terms[:MAX_TERMS])


class BM25Retriever:
    name = "bm25"

    def __init__(self, conn: relate.Connection, repo: str, include_tests: bool = False) -> None:
        self.conn, self.repo, self.include_tests = conn, repo, include_tests

    def retrieve(self, query: str, k: int = 10) -> list[Hit]:
        q = sanitize(query)
        if not q:
            return []
        rows = self.conn.execute(
            Q_BM25,
            {
                "q": q,
                "k": k,
                "limit": k * 4 + 20,  # SEARCH runs before the filter: over-fetch
                "repo": self.repo,
                "tests": self.include_tests,
            },
        )
        return [
            Hit(r["qname"], r["file"], float(r["score"]), ["query", f"bm25#{i}", r["qname"]])
            for i, r in enumerate(rows, 1)
        ]
