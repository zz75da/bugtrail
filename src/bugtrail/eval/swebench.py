"""SWE-bench instances for small Python repos: download once, commit, split deterministically.

Two committed files (offline, reproducible):
- `data/swebench_subset.jsonl`: the 23 SWE-bench Lite instances used in Phase 5. They have all
  been looked at (tuning, error analysis), so from Phase 5b on they form the **tune** split.
  Their Phase 5 dev/test labels are kept (`dev`, `test`) to reproduce `docs/results_v1.md`.
- `data/swebench_fresh.jsonl`: every other instance of the same repos (+ pallets/flask) from
  SWE-bench Verified, Lite and the full test set, never looked at before evaluation: the
  **fresh** split, the clean test set.

Fields kept: instance_id, repo, base_commit, created_at, problem_statement, patch (+ source).
`test_patch` and hints are dropped on purpose: the query is the problem statement only.
"""

from __future__ import annotations

import hashlib
import json
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

REPOS = {  # SWE-bench repo -> local clone under cache/repos
    "psf/requests": "requests",
    "pytest-dev/pytest": "pytest",
    "pallets/flask": "flask",
}
# Phase 6 dev set (`dev6`): small Python repos disjoint from the frozen fresh split. SWE-bench's
# test split has no requests/pytest/flask bugs left, so these come from its `dev` and `train`
# splits: repo -> (local clone name, SWE-bench split).
DEV6_REPOS = {
    "marshmallow-code/marshmallow": ("marshmallow", "dev"),
    "pylint-dev/astroid": ("astroid", "dev"),
    "tiangolo/fastapi": ("fastapi", "train"),
}
DEV6_MAX = 80
ALL_REPOS = {**REPOS, **{r: name for r, (name, _) in DEV6_REPOS.items()}}
# Order matters: an instance is tagged with the first (most curated) dataset that has it.
SOURCES = {
    "verified": "princeton-nlp/SWE-bench_Verified",
    "lite": "princeton-nlp/SWE-bench_Lite",
    "full": "princeton-nlp/SWE-bench",
}
FILTER_URL = "https://datasets-server.huggingface.co/filter?"
SUBSET = Path("data/swebench_subset.jsonl")
FRESH = Path("data/swebench_fresh.jsonl")
DEV6 = Path("data/swebench_dev6.jsonl")
FIELDS = ("instance_id", "repo", "base_commit", "created_at", "problem_statement", "patch")


@dataclass(frozen=True)
class Instance:
    instance_id: str
    repo: str
    base_commit: str
    created_at: str
    problem_statement: str
    patch: str
    split: str = ""
    source: str = "lite"

    @property
    def short_repo(self) -> str:
        return ALL_REPOS[self.repo]


def _get(params: dict[str, str | int], tries: int = 6) -> dict:
    url = FILTER_URL + urllib.parse.urlencode(params)
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=60) as resp:  # noqa: S310 (fixed https)
                return json.load(resp)
        except OSError:  # 503s happen: the datasets-server is shared
            if attempt == tries - 1:
                raise
            time.sleep(5 * (attempt + 1))
    raise AssertionError("unreachable")


def fetch_repo(dataset: str, repo: str, split: str = "test") -> list[dict]:
    rows: list[dict] = []
    while True:
        page = _get(
            {
                "dataset": dataset,
                "config": "default",
                "split": split,
                "where": f"\"repo\"='{repo}'",
                "offset": len(rows),
                "length": 100,
            }
        )
        batch = [r["row"] for r in page["rows"]]
        rows += batch
        if not batch or len(rows) >= page.get("num_rows_total", 0):
            return rows


def download_fresh(out: Path = FRESH) -> int:
    """Every instance of REPOS in Verified/Lite/full SWE-bench that is not in SUBSET."""
    used = {r["instance_id"] for r in _read(SUBSET)}
    kept: dict[str, dict] = {}
    for source, dataset in SOURCES.items():
        for repo in REPOS:
            for r in fetch_repo(dataset, repo):
                iid = r["instance_id"]
                if iid not in used and iid not in kept:
                    kept[iid] = {**{k: r[k] for k in FIELDS}, "source": source}
    rows = sorted(kept.values(), key=lambda r: r["instance_id"])
    with out.open("w", encoding="utf-8", newline="\n") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return len(rows)


def download_dev6(out: Path = DEV6) -> int:
    """Phase 6 dev set: every instance of DEV6_REPOS (capped at DEV6_MAX by sha1 order)."""
    frozen = {r["instance_id"] for r in [*_read(SUBSET), *_read(FRESH)]}
    rows: list[dict] = []
    for repo, (_, split) in DEV6_REPOS.items():
        for r in fetch_repo(SOURCES["full"], repo, split):
            if r["instance_id"] not in frozen:
                rows.append({**{k: r[k] for k in FIELDS}, "source": f"full-{split}"})
    rows.sort(key=lambda r: hashlib.sha1(r["instance_id"].encode()).hexdigest())
    rows = sorted(rows[:DEV6_MAX], key=lambda r: r["instance_id"])
    with out.open("w", encoding="utf-8", newline="\n") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return len(rows)


def assign_splits(ids_by_repo: dict[str, list[str]]) -> dict[str, str]:
    """Phase 5 split of SUBSET: exactly ceil(n/3) dev per repo, by sha1 order of the id."""
    out: dict[str, str] = {}
    for ids in ids_by_repo.values():
        ordered = sorted(ids, key=lambda i: hashlib.sha1(i.encode()).hexdigest())
        n_dev = -(-len(ordered) // 3)
        for j, iid in enumerate(ordered):
            out[iid] = "dev" if j < n_dev else "test"
    return out


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def load_instances(split: str | None = None) -> list[Instance]:
    """Splits: `dev` / `test` (Phase 5 labels of SUBSET), `tune` (all of SUBSET),
    `fresh` (FRESH: the clean test set), `dev6` (Phase 6 dev set), `all` (= tune + fresh)."""
    if split == "dev6":
        return [
            Instance(**{k: r[k] for k in FIELDS}, split="dev6", source=r["source"])
            for r in _read(DEV6)
        ]
    rows = _read(SUBSET)
    by_repo: dict[str, list[str]] = {}
    for r in rows:
        by_repo.setdefault(r["repo"], []).append(r["instance_id"])
    old = assign_splits(by_repo)
    out: list[Instance] = []
    if split in (None, "all", "tune", "dev", "test"):
        for r in rows:
            inst = Instance(**{k: r[k] for k in FIELDS}, split=old[r["instance_id"]])
            if split in (None, "all", "tune", inst.split):
                out.append(inst)
    if split in (None, "all", "fresh"):
        for r in _read(FRESH):
            out.append(Instance(**{k: r[k] for k in FIELDS}, split="fresh", source=r["source"]))
    return out


if __name__ == "__main__":
    import sys

    if sys.argv[1:] == ["dev6"]:
        print(f"kept {download_dev6()} dev6 instances -> {DEV6}")
        for repo in DEV6_REPOS:
            print(repo, sum(i.repo == repo for i in load_instances("dev6")))
        raise SystemExit
    n = download_fresh()
    print(f"kept {n} fresh instances -> {FRESH}")
    fresh = load_instances("fresh")
    for repo in REPOS:
        sub = [i for i in fresh if i.repo == repo]
        by_src = {s: sum(i.source == s for i in sub) for s in SOURCES}
        print(repo, len(sub), by_src)
