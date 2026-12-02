"""Ingest a repository into a Relate store.

uv run python -m bugtrail.ingest <repo_dir> --db cache/<name>.rl [--name NAME]
    [--commit REV] [--max-commits N] [--no-embed]

With --commit, the code is read from git at that commit and the history before it is added
(Commit, MODIFIED, CO_CHANGED). Without, the folder is parsed as-is, no history.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from bugtrail.ingest.embed import FastEmbedder
from bugtrail.ingest.git_history import DEFAULT_MAX_COMMITS
from bugtrail.ingest.loader import format_stats
from bugtrail.ingest.pipeline import build_store


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m bugtrail.ingest")
    ap.add_argument("repo", help="path to a Python repository (a git checkout for --commit)")
    ap.add_argument("--db", required=True, help="Relate store to create, e.g. cache/x.rl")
    ap.add_argument("--name", help="repo name stored in the graph (default: folder name)")
    ap.add_argument("--url", default="")
    ap.add_argument("--commit", help="git revision to index; enables history ingestion")
    ap.add_argument("--max-commits", type=int, default=DEFAULT_MAX_COMMITS)
    ap.add_argument("--no-embed", action="store_true", help="skip embeddings (no vector search)")
    args = ap.parse_args(argv)

    report = build_store(
        args.repo,
        args.db,
        name=args.name or Path(args.repo).resolve().name,
        commit=args.commit,
        max_commits=args.max_commits,
        embedder=None if args.no_embed else FastEmbedder(),
        url=args.url,
        compact=True,
    )
    print(format_stats(report.stats))
    print(report.summary())
    print(f"store: {report.db} ({Path(report.db).stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
