"""Ingest a repository into a Relate store.

uv run python -m bugtrail.ingest <repo_dir> --db cache/<name>.rl [--name NAME]
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import relate

from bugtrail.ingest.ast_parser import parse_repo
from bugtrail.ingest.loader import format_stats, graph_stats, load


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m bugtrail.ingest")
    ap.add_argument("repo", help="path to a Python repository checkout")
    ap.add_argument("--db", required=True, help="Relate store to create, e.g. cache/x.rl")
    ap.add_argument("--name", help="repo name stored in the graph (default: folder name)")
    ap.add_argument("--url", default="")
    ap.add_argument("--commit", default="")
    args = ap.parse_args(argv)

    db = Path(args.db)
    db.parent.mkdir(parents=True, exist_ok=True)
    if db.exists():
        db.unlink()  # always rebuild from scratch: one store per (repo, commit)

    t0 = time.perf_counter()
    parsed = parse_repo(args.repo)
    t1 = time.perf_counter()
    with relate.connect(str(db)) as conn:
        load(
            conn,
            parsed,
            repo=args.name or Path(args.repo).resolve().name,
            url=args.url,
            commit=args.commit,
        )
        t2 = time.perf_counter()
        print(format_stats(graph_stats(conn)))
    print(
        f"parsed {len(parsed.files)} files in {t1 - t0:.2f}s, loaded in {t2 - t1:.2f}s"
        + (f", skipped {len(parsed.skipped)} unparsable" if parsed.skipped else "")
    )
    print(f"store: {db} ({db.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
