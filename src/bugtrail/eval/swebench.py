"""SWE-bench Lite subset: download once, keep the small repos, split dev/test deterministically.

The subset is committed as `data/swebench_subset.jsonl` so the eval is reproducible offline.
Fields kept: instance_id, repo, base_commit, created_at, problem_statement, patch.
`test_patch` and hints are dropped on purpose: the query is the problem statement only.
"""

from __future__ import annotations

import hashlib
import json
import urllib.request
from dataclasses import dataclass
from pathlib import Path

DATASET = "princeton-nlp/SWE-bench_Lite"
ROWS_URL = "https://datasets-server.huggingface.co/rows?dataset={ds}&config=default&split=test&offset={o}&length={n}"
REPOS = {  # SWE-bench repo -> local clone under cache/repos
    "psf/requests": "requests",
    "pytest-dev/pytest": "pytest",
}
SUBSET = Path("data/swebench_subset.jsonl")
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

    @property
    def short_repo(self) -> str:
        return REPOS[self.repo]


def download(repos: dict[str, str] = REPOS, out: Path = SUBSET) -> int:
    """Fetch every Lite test row (300) and keep those from `repos`. Returns rows kept."""
    rows: list[dict] = []
    offset = 0
    while True:
        url = ROWS_URL.format(ds=DATASET, o=offset, n=100)
        with urllib.request.urlopen(url, timeout=60) as resp:  # noqa: S310 (fixed https URL)
            page = json.load(resp)
        batch = [r["row"] for r in page["rows"]]
        rows += batch
        offset += len(batch)
        if not batch or offset >= page.get("num_rows_total", 0):
            break
    kept = [{k: r[k] for k in FIELDS} for r in rows if r["repo"] in repos]
    kept.sort(key=lambda r: r["instance_id"])
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="\n") as fh:
        for r in kept:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return len(kept)


def assign_splits(ids_by_repo: dict[str, list[str]]) -> dict[str, str]:
    """Exactly ceil(n/3) dev per repo, chosen by sha1 order of the id: deterministic,
    stratified, and independent of anything but the ids (no tuning on test, ever)."""
    out: dict[str, str] = {}
    for ids in ids_by_repo.values():
        ordered = sorted(ids, key=lambda i: hashlib.sha1(i.encode()).hexdigest())
        n_dev = -(-len(ordered) // 3)
        for j, iid in enumerate(ordered):
            out[iid] = "dev" if j < n_dev else "test"
    return out


def load_instances(path: Path = SUBSET, split: str | None = None) -> list[Instance]:
    with path.open(encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh if line.strip()]
    by_repo: dict[str, list[str]] = {}
    for r in rows:
        by_repo.setdefault(r["repo"], []).append(r["instance_id"])
    splits = assign_splits(by_repo)
    out = []
    for r in rows:
        inst = Instance(**{k: r[k] for k in FIELDS}, split=splits[r["instance_id"]])
        if split in (None, "all", inst.split):
            out.append(inst)
    return out


if __name__ == "__main__":
    n = download()
    print(f"kept {n} instances -> {SUBSET}")
    for s in ("dev", "test"):
        print(s, len(load_instances(split=s)))
