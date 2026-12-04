"""One call from a repository (folder or git commit) to a ready Relate store."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import relate

from bugtrail.ingest.ast_parser import ParsedRepo, parse_repo, parse_sources
from bugtrail.ingest.commit_index import index_commits
from bugtrail.ingest.embed import Embedder, function_text
from bugtrail.ingest.git_history import (
    DEFAULT_MAX_COMMITS,
    History,
    assert_no_leakage,
    read_history,
    read_tree,
    resolve_commit,
)
from bugtrail.ingest.loader import graph_stats, load


def relate_cli() -> str | None:
    """Path of the `relate` CLI, also when the installer's PATH change isn't visible yet."""
    found = shutil.which("relate")
    if found:
        return found
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "relate" / "relate.exe"
    return str(local) if local.is_file() else None


def compact_store(db: str | Path) -> bool:
    """Rewrite a `.rl` bundle with `relate clone`, which drops the retained write-ahead log.

    Measured on pytest: 75 MB after one big load transaction, 18.7 MB after clone, same
    content. The Python package has no clone/compact call, so this needs the CLI; without
    it the store is left as is (still correct, just bigger). Returns True if compacted.
    """
    cli = relate_cli()
    if cli is None:
        return False
    db = Path(db)
    tmp = db.with_name(db.stem + ".compact.rl")
    if tmp.exists():
        tmp.unlink()
    subprocess.run([cli, "clone", str(db), str(tmp)], check=True, capture_output=True)
    os.replace(tmp, db)
    return True


@dataclass
class BuildReport:
    db: str
    repo: str
    commit: str
    parsed: ParsedRepo
    history: History | None
    stats: dict[str, dict[str, int]]
    timings: dict[str, float] = field(default_factory=dict)
    embedded: int = 0

    def summary(self) -> str:
        t = ", ".join(f"{k} {v:.1f}s" for k, v in self.timings.items())
        h = ""
        if self.history is not None:
            h = (
                f"; history: walked {self.history.walked} commits, kept "
                f"{len(self.history.commits)}, dropped {self.history.mass_edits} mass edits"
            )
        skipped = f"; skipped {len(self.parsed.skipped)} unparsable" if self.parsed.skipped else ""
        return f"{len(self.parsed.files)} files; {t}{h}{skipped}"


def build_store(
    repo_dir: str | Path,
    db: str | Path,
    name: str,
    commit: str | None = None,
    max_commits: int = DEFAULT_MAX_COMMITS,
    embedder: Embedder | None = None,
    url: str = "",
    fresh: bool = True,
    compact: bool = False,
) -> BuildReport:
    """Parse, read history (git mode), embed, and load into `db`.

    With `commit`, the snapshot is read from git blobs at that commit and history is cut at
    it (no leakage). Without, the folder is parsed as-is and no history is loaded.
    """
    db = Path(db)
    db.parent.mkdir(parents=True, exist_ok=True)
    if fresh and db.exists():
        db.unlink()
    timings: dict[str, float] = {}

    t = time.perf_counter()
    history: History | None = None
    sha = ""
    if commit:
        sha = resolve_commit(repo_dir, commit)
        parsed = parse_sources(read_tree(repo_dir, sha), root=str(repo_dir))
    else:
        parsed = parse_repo(repo_dir)
    timings["parse"] = time.perf_counter() - t

    if commit:
        t = time.perf_counter()
        history = read_history(repo_dir, sha, parsed, max_commits=max_commits)
        assert_no_leakage(repo_dir, sha, [c.sha for c in history.commits])
        timings["history"] = time.perf_counter() - t

    embeddings: dict[str, list[float]] | None = None
    if embedder is not None:
        t = time.perf_counter()
        # production code only: tests are reached through BM25 and TESTS edges, and skipping
        # them cuts CPU embedding time ~2.5x on pytest (2,385 of 6,078 functions)
        fns = [f for f in parsed.functions.values() if not f.is_test]
        vecs = embedder.embed_documents([function_text(f) for f in fns])
        embeddings = {f.qname: v for f, v in zip(fns, vecs, strict=True)}
        timings["embed"] = time.perf_counter() - t

    t = time.perf_counter()
    with relate.connect(str(db)) as conn:
        load(conn, parsed, repo=name, url=url, commit=sha, history=history, embeddings=embeddings)
        if embedder is not None and history is not None:
            index_commits(conn, embedder)  # past-fix memory: commit full-text + vector
        stats = graph_stats(conn)
    timings["load"] = time.perf_counter() - t
    if compact:
        t = time.perf_counter()
        if compact_store(db):
            timings["compact"] = time.perf_counter() - t
    return BuildReport(str(db), name, sha, parsed, history, stats, timings, len(embeddings or {}))
