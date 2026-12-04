"""Past-fix memory, ingest side: full-text and vector indexes over the stored commit messages.

Works on the `Commit` nodes already in a store (history cut at `base_commit`), so an existing
store is upgraded in place: no re-parse, no new commits. Issue/PR numbers are parsed from the
message text only (no API calls); a message without a number gets no link.

    uv run python -m bugtrail.ingest.commit_index data/bugtrail.rl
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import relate

from bugtrail.ingest.ast_parser import split_identifier
from bugtrail.ingest.embed import DIM, Embedder

COMMIT_SCHEMA = [
    "CREATE FULLTEXT INDEX commit_text IF NOT EXISTS FOR (c:Commit) ON EACH [c.search_text]",
    "CREATE VECTOR INDEX commit_embedding IF NOT EXISTS "
    "FOR (c:Commit) ON (c.embedding) WITH [c.repo] "
    f"OPTIONS {{indexConfig: {{`vector.dimensions`: {DIM}, "
    "`vector.similarity_function`: 'cosine'}}",
]

Q_ALL = "MATCH (c:Commit) RETURN c.sha AS sha, c.message AS message, c.repo AS repo"
Q_MISSING = "MATCH (c:Commit) WHERE c.embedding IS NULL RETURN count(c) AS n"
Q_SET = f"""
UNWIND $rows AS row
MATCH (c:Commit {{sha: row.sha}})
SET c.search_text = row.text, c.refs = row.refs, c.pr = row.pr,
    c.embedding = vector(row.emb, {DIM}, FLOAT32)
"""

# GitHub's merge button and squash titles end with "(#123)": that number is the PR
_PR_SUFFIX = re.compile(r"\(#(\d+)\)\s*$")
_REF = re.compile(r"(?<![\w/&])#(\d{1,6})\b")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def parse_refs(message: str) -> tuple[list[int], int | None]:
    """(every `#N` in the message, in order; the PR number if the title ends with `(#N)`)."""
    refs = list(dict.fromkeys(int(n) for n in _REF.findall(message or "")))
    m = _PR_SUFFIX.search(message or "")
    return refs, int(m.group(1)) if m else None


def commit_search_text(message: str) -> str:
    """The message plus its code identifiers split into words (`_encode_files` -> encode files),
    because Relate's analyzer keeps `a_b` whole."""
    words = [
        w
        for tok in _IDENT.findall(message or "")
        if "_" in tok or any(c.isupper() for c in tok[1:])
        for w in split_identifier(tok)
    ]
    return f"{message} {' '.join(words)}".strip()


def commit_rows(commits: list[dict[str, Any]], embedder: Embedder) -> list[dict[str, Any]]:
    """Index fields for `{sha, message}` rows. The embedding is of the message itself."""
    msgs = [c["message"] or "" for c in commits]
    vecs = embedder.embed_documents(msgs) if msgs else []
    rows = []
    for c, msg, v in zip(commits, msgs, vecs, strict=True):
        refs, pr = parse_refs(msg)
        rows.append(
            {"sha": c["sha"], "text": commit_search_text(msg), "refs": refs, "pr": pr, "emb": v}
        )
    return rows


def index_commits(conn: relate.Connection, embedder: Embedder, force: bool = False) -> int:
    """Create the commit indexes and fill them. Idempotent: returns the number of commits
    (re)indexed, 0 when every commit already has an embedding (unless `force`)."""
    for stmt in COMMIT_SCHEMA:
        conn.execute(stmt)
    if not force and next(iter(conn.execute(Q_MISSING))).data()["n"] == 0:
        return 0
    commits = [r.data() for r in conn.execute(Q_ALL)]
    rows = commit_rows(commits, embedder)
    for i in range(0, len(rows), 500):
        conn.execute(Q_SET, {"rows": rows[i : i + 500]})
    return len(rows)


def stored_shas(db: str | Path) -> list[str]:
    with relate.connect(str(db), read_only=True) as conn:
        return [r.data()["sha"] for r in conn.execute("MATCH (c:Commit) RETURN c.sha AS sha")]


def upgrade_store(
    db: str | Path,
    embedder: Embedder,
    repo_dir: str | Path | None = None,
    base_commit: str | None = None,
    force: bool = False,
) -> int:
    """Index the commits of an existing store. With `repo_dir` and `base_commit`, first
    re-check that every stored commit is an ancestor of `base_commit` (no leakage)."""
    if repo_dir is not None and base_commit:
        from bugtrail.ingest.git_history import assert_no_leakage

        assert_no_leakage(repo_dir, base_commit, stored_shas(db))
    with relate.connect(str(db)) as conn:
        return index_commits(conn, embedder, force=force)


def main(argv: list[str] | None = None) -> None:
    from bugtrail.ingest.embed import FastEmbedder

    args = argv if argv is not None else sys.argv[1:]
    if not args:
        raise SystemExit("usage: python -m bugtrail.ingest.commit_index <store.rl> [...]")
    emb = FastEmbedder()
    for db in args:
        print(f"{db}: indexed {upgrade_store(db, emb)} commits")


if __name__ == "__main__":
    main()
