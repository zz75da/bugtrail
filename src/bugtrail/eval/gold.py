"""Gold locations of a benchmark bug: the files and functions its fix touches, at `base_commit`.

Only the changed lines count, not the diff's context lines (those can reach into a
neighbouring function). A removed line `-` sits at its old line number; an added line `+` is
attributed to the old line just before the insertion point (the enclosing function, when the
insertion is inside one). Functions are matched by `defkey` in the base version of the file.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from bugtrail.ingest.ast_parser import is_indexed_path, is_test_file
from bugtrail.ingest.git_history import BlobReader, function_spans, git

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@")
_AT = re.compile(r"@\d+")


def normalize(qname: str) -> str:
    """`mod.f@12` -> `mod.f`: compare functions by the name code uses, not the node key."""
    return _AT.sub("", qname)


@dataclass
class Gold:
    files: list[str] = field(default_factory=list)  # indexed, non-test .py files touched
    functions: list[str] = field(default_factory=list)  # defkeys present at base_commit
    lines: dict[str, list[int]] = field(default_factory=dict)


def changed_old_lines(patch: str) -> dict[str, list[int]]:
    """`{old path: sorted old-side line numbers touched}` from a unified diff."""
    out: dict[str, set[int]] = {}
    path: str | None = None
    old = 0
    in_hunk = False
    for line in patch.splitlines():
        if line.startswith("diff --git "):
            path, in_hunk = None, False
        elif line.startswith("--- ") and not in_hunk:
            path = line[6:] if line.startswith("--- a/") else None  # /dev/null: new file
            if path is not None:
                out.setdefault(path, set())
        elif line.startswith("+++ ") and not in_hunk:
            continue
        elif line.startswith("@@"):
            m = _HUNK.match(line)
            if m:
                old, in_hunk = int(m.group(1)), True
                if m.group(2) == "0":  # pure insertion after line `old`
                    old += 1
        elif in_hunk and path is not None:
            if line.startswith("-"):
                out[path].add(old)
                old += 1
            elif line.startswith("+"):
                out[path].add(max(old - 1, 1))
            elif line.startswith("\\"):  # "\ No newline at end of file"
                continue
            else:
                old += 1
    return {p: sorted(s) for p, s in out.items()}


def gold_for(repo_dir: str | Path, base_commit: str, patch: str) -> Gold:
    lines = {
        p: ls
        for p, ls in changed_old_lines(patch).items()
        if is_indexed_path(p) and not is_test_file(p)
    }
    gold = Gold(files=sorted(lines), lines=lines)
    funcs: set[str] = set()
    listing = git(repo_dir, "ls-tree", base_commit, "--", *lines) if lines else ""
    blobs = {item.split("\t", 1)[1]: item.split()[2] for item in listing.splitlines()}
    with BlobReader(repo_dir) as reader:
        for path, ls in lines.items():
            src = reader.read(blobs[path]) if path in blobs else None
            if src is None:
                continue
            for first, end, key in function_spans(src, path):
                if any(first <= n <= end for n in ls):
                    funcs.add(key)
    gold.functions = sorted(funcs)
    return gold
