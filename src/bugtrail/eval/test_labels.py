"""Test-selection ground truth from SWE-bench: which tests a fix is checked by (WP3).

Downloaded once and committed as `data/swebench_test_labels.jsonl`, separate from the
instance files so the query side never sees it. Per instance:
- `fail_to_pass`: pytest node ids that fail before the fix and pass after (SWE-bench's
  FAIL_TO_PASS); `pass_to_pass_n`: how many PASS_TO_PASS tests there are (count only);
- `test_files_modified` / `test_files_added`: test files the instance's `test_patch` changes
  (existing at base_commit) or creates. Only paths are kept, never test code.

uv run python -m bugtrail.eval.test_labels
"""

from __future__ import annotations

import json
from pathlib import Path

from bugtrail.eval.swebench import DEV6, FRESH, SOURCES, SUBSET, _read, fetch_repo

LABELS = Path("data/swebench_test_labels.jsonl")


def _as_list(v: object) -> list[str]:
    if isinstance(v, str):
        v = json.loads(v) if v.strip() else []
    return [str(x) for x in (v or [])]


def patch_files(patch: str) -> tuple[list[str], list[str]]:
    """(modified, added) file paths of a unified diff."""
    modified: list[str] = []
    added: list[str] = []
    old: str | None = None
    for line in patch.splitlines():
        if line.startswith("--- "):
            old = line[6:] if line.startswith("--- a/") else None
        elif line.startswith("+++ b/"):
            new = line[6:]
            (modified if old is not None else added).append(new)
    return sorted(set(modified)), sorted(set(added))


def _dataset_for(row: dict) -> tuple[str, str]:
    src = row.get("source", "lite")
    if src.startswith("full-"):
        return SOURCES["full"], src.removeprefix("full-")
    return SOURCES[src], "test"


def download(out: Path = LABELS) -> int:
    wanted = {r["instance_id"]: r for r in [*_read(SUBSET), *_read(FRESH), *_read(DEV6)]}
    groups: dict[tuple[str, str, str], set[str]] = {}
    for iid, r in wanted.items():
        ds, split = _dataset_for(r)
        groups.setdefault((ds, split, r["repo"]), set()).add(iid)
    rows: dict[str, dict] = {}
    for (ds, split, repo), ids in sorted(groups.items()):
        for r in fetch_repo(ds, repo, split):
            if r["instance_id"] not in ids:
                continue
            modified, added = patch_files(r.get("test_patch") or "")
            rows[r["instance_id"]] = {
                "instance_id": r["instance_id"],
                "fail_to_pass": _as_list(r.get("FAIL_TO_PASS")),
                "pass_to_pass_n": len(_as_list(r.get("PASS_TO_PASS"))),
                "test_files_modified": modified,
                "test_files_added": added,
            }
    missing = sorted(set(wanted) - set(rows))
    if missing:
        raise SystemExit(f"labels missing for {len(missing)} instances: {missing[:5]}")
    with out.open("w", encoding="utf-8", newline="\n") as fh:
        for iid in sorted(rows):
            fh.write(json.dumps(rows[iid], ensure_ascii=False) + "\n")
    return len(rows)


def load_labels(path: Path = LABELS) -> dict[str, dict]:
    return {r["instance_id"]: r for r in _read(path)}


if __name__ == "__main__":
    print(f"kept {download()} instances -> {LABELS}")
