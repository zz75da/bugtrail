"""One Relate store per (repo, base_commit), built once into cache/stores/ (git-ignored)."""

from __future__ import annotations

import sys
import time
from pathlib import Path

from bugtrail.eval.swebench import Instance, load_instances
from bugtrail.ingest.embed import Embedder, FastEmbedder
from bugtrail.ingest.pipeline import build_store

REPOS_DIR = Path("cache/repos")
STORES_DIR = Path("cache/stores")


def repo_dir(inst: Instance) -> Path:
    return REPOS_DIR / inst.short_repo


def store_path(inst: Instance) -> Path:
    return STORES_DIR / f"{inst.short_repo}@{inst.base_commit[:12]}.rl"


def ensure_store(inst: Instance, embedder: Embedder, rebuild: bool = False) -> Path:
    """Build the store for `inst` unless it exists. History is cut at `base_commit`."""
    db = store_path(inst)
    if db.exists() and not rebuild:
        return db
    tmp = db.with_name(db.stem + ".building.rl")  # a crash never leaves a half store at `db`
    report = build_store(
        repo_dir(inst),
        tmp,
        name=inst.short_repo,
        commit=inst.base_commit,
        embedder=embedder,
        compact=True,
    )
    tmp.replace(db)
    print(f"  {inst.instance_id}: {report.summary()}", flush=True)
    return db


def prepare(split: str = "all") -> None:
    emb = FastEmbedder()
    for inst in load_instances(split=split):
        t = time.perf_counter()
        ensure_store(inst, emb)
        print(f"{inst.instance_id} ready ({time.perf_counter() - t:.0f}s)", flush=True)


if __name__ == "__main__":
    prepare(sys.argv[1] if len(sys.argv) > 1 else "all")
