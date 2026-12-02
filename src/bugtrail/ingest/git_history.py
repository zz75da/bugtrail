"""Read a repository at an exact commit, and its history strictly before it, from git.

No checkout: file contents come from blobs (`git cat-file --batch`), so the working copy is
never touched and the snapshot is exactly `base_commit`.

Leakage guard: `git log <base_commit>` only walks ancestors of `base_commit`, so a commit made
after it (e.g. the fix of a benchmark bug) can never reach the graph. `assert_no_leakage`
re-checks every stored commit with `git merge-base --is-ancestor`.

Hunk -> function mapping: each hunk's new-side line range is mapped to the functions that
contain it *in that commit's version of the file* (its blob is parsed), then matched to the
`base_commit` snapshot by `defkey` (module + class + name). Line numbers drift over history;
names mostly don't.
"""

from __future__ import annotations

import ast
import hashlib
import re
import subprocess
import warnings
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from itertools import combinations
from pathlib import Path

from bugtrail.ingest.ast_parser import ParsedRepo, is_indexed_path, module_name

DEFAULT_MAX_COMMITS = 1000
MASS_EDIT_FUNCS = 50  # formatter runs, src/ moves, type-annotation sweeps: no edges at all
CO_CHANGE_MAX_FUNCS = 20  # broad commits still count as MODIFIED, but make no CO_CHANGED pairs
CO_CHANGE_MIN_COUNT = 2
MESSAGE_MAX_CHARS = 300
NULL_SHA = "0" * 40


def git(repo_dir: str | Path, *args: str) -> str:
    out = subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        check=True,
        capture_output=True,
    )
    return out.stdout.decode("utf-8", errors="replace")


def resolve_commit(repo_dir: str | Path, rev: str) -> str:
    return git(repo_dir, "rev-parse", "--verify", f"{rev}^{{commit}}").strip()


class BlobReader:
    """One long-lived `git cat-file --batch` process: fast random access to blobs."""

    def __init__(self, repo_dir: str | Path) -> None:
        self.proc = subprocess.Popen(
            ["git", "-C", str(repo_dir), "cat-file", "--batch"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )

    def read(self, sha: str) -> str | None:
        assert self.proc.stdin and self.proc.stdout
        self.proc.stdin.write(sha.encode() + b"\n")
        self.proc.stdin.flush()
        header = self.proc.stdout.readline().split()
        if len(header) < 3 or header[1] == b"missing":
            return None
        data = self.proc.stdout.read(int(header[2]))
        self.proc.stdout.read(1)  # trailing newline
        return data.decode("utf-8", errors="replace")

    def close(self) -> None:
        if self.proc.stdin:
            self.proc.stdin.close()
        self.proc.wait()

    def __enter__(self) -> BlobReader:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def read_tree(repo_dir: str | Path, commit: str) -> dict[str, str]:
    """`{posix path: source}` of every indexed Python file at `commit`."""
    listing = git(repo_dir, "ls-tree", "-r", "-z", commit)
    entries: list[tuple[str, str]] = []
    for item in listing.split("\0"):
        if not item:
            continue
        meta, path = item.split("\t", 1)
        _mode, kind, sha = meta.split()
        if kind == "blob" and is_indexed_path(path):
            entries.append((path, sha))
    out: dict[str, str] = {}
    with BlobReader(repo_dir) as blobs:
        for path, sha in entries:
            text = blobs.read(sha)
            if text is not None:
                out[path] = text
    return out


# ------------------------------------------------------------------ history


@dataclass
class FileChange:
    path: str
    blob: str  # new-side blob sha (NULL_SHA if deleted)
    lines: list[tuple[int, int]] = field(default_factory=list)  # new-side [start, end]


@dataclass
class CommitInfo:
    sha: str
    date: str  # author date, ISO 8601 in UTC (`2024-01-31T12:00:00Z`): sorts as text
    author_hash: str
    message: str
    changes: dict[str, FileChange] = field(default_factory=dict)
    functions: set[str] = field(default_factory=set)  # base-commit qnames modified


@dataclass
class History:
    base_commit: str
    commits: list[CommitInfo] = field(default_factory=list)  # only those touching a function
    co_changed: list[tuple[str, str, int]] = field(default_factory=list)  # (a, b, count), a < b
    walked: int = 0  # commits read from git log
    mass_edits: int = 0  # commits dropped for touching more than MASS_EDIT_FUNCS functions


def hash_email(email: str) -> str:
    """No personal data in the store: authors are a short salted-free hash of the email."""
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()[:12]


_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
_SEP = "\x1e"  # record separator in --format


def _read_log(repo_dir: str | Path, base_commit: str, max_commits: int) -> list[CommitInfo]:
    """Parse `git log --raw -p -U0` into commits with per-file new-side changed line ranges."""
    out = git(
        repo_dir,
        "log",
        base_commit,
        f"--max-count={max_commits}",
        "--no-merges",
        "--no-renames",
        "--raw",
        "--no-abbrev",
        "-p",
        "--unified=0",
        "--no-color",
        "--no-ext-diff",
        f"--format={_SEP}%H%x1f%at%x1f%ae%x1f%s",
        "--",
        "*.py",
    )
    commits: list[CommitInfo] = []
    for chunk in out.split(_SEP)[1:]:
        header, _, body = chunk.partition("\n")
        sha, ts, email, subject = header.split("\x1f", 3)
        date = datetime.fromtimestamp(int(ts), tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        c = CommitInfo(sha, date, hash_email(email), subject[:MESSAGE_MAX_CHARS])
        current: FileChange | None = None
        prev = ""
        for line in body.splitlines():
            if line.startswith(":") and current is None and "\t" in line:
                # raw: ":100644 100644 <old> <new> M\tpath" (before any patch)
                meta, _, path = line.partition("\t")
                new_sha = meta.split()[3]
                if is_indexed_path(path):
                    c.changes[path] = FileChange(path, new_sha)
            elif line.startswith("diff --git "):
                current = None
            elif line.startswith("+++ ") and prev.startswith("--- "):
                path = line[6:] if line.startswith("+++ b/") else ""
                current = c.changes.get(path)
            elif line.startswith("@@") and current is not None:
                m = _HUNK.match(line)
                if m:
                    start, count = int(m.group(1)), int(m.group(2) or "1")
                    # pure deletion (`+c,0`): the change sits between lines c and c+1
                    current.lines.append(
                        (start, start + count - 1) if count else (start, start + 1)
                    )
            prev = line
        commits.append(c)
    return commits


def function_spans(source: str, path: str) -> list[tuple[int, int, str]]:
    """`(first_line, end_line, defkey)` for top-level functions and methods of one file.

    Same naming as the parser (nested functions folded into their parent, decorators
    included in the span), but without `@lineno` suffixes: we want the lookup name.
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []
    spans: list[tuple[int, int, str]] = []

    def visit(body: list[ast.stmt], prefix: str) -> None:
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
                spans.append((first, node.end_lineno or node.lineno, f"{prefix}.{node.name}"))
            elif isinstance(node, ast.ClassDef):
                visit(node.body, f"{prefix}.{node.name}")
            elif isinstance(node, ast.If):
                visit(node.body, prefix)
                visit(node.orelse, prefix)
            elif isinstance(node, ast.Try):
                visit(node.body, prefix)
                for h in node.handlers:
                    visit(h.body, prefix)
                visit(node.orelse, prefix)
                visit(node.finalbody, prefix)

    visit(tree.body, module_name(path))
    return spans


def _touched(spans: list[tuple[int, int, str]], ranges: list[tuple[int, int]]) -> set[str]:
    hit: set[str] = set()
    for lo, hi in ranges:
        for first, end, key in spans:
            if first <= hi and lo <= end:
                hit.add(key)
    return hit


def read_history(
    repo_dir: str | Path,
    base_commit: str,
    parsed: ParsedRepo,
    max_commits: int = DEFAULT_MAX_COMMITS,
) -> History:
    """Commits before (and including) `base_commit` mapped to the snapshot's functions."""
    base = resolve_commit(repo_dir, base_commit)
    by_defkey: dict[str, list[str]] = defaultdict(list)
    for fn in parsed.functions.values():
        by_defkey[fn.defkey or fn.qname].append(fn.qname)

    commits = _read_log(repo_dir, base, max_commits)
    span_cache: dict[str, list[tuple[int, int, str]]] = {}
    with BlobReader(repo_dir) as blobs:
        for c in commits:
            for ch in c.changes.values():
                if ch.blob == NULL_SHA or not ch.lines:
                    continue  # deleted file: its functions are not in the snapshot by path
                spans = span_cache.get(ch.blob)
                if spans is None:
                    src = blobs.read(ch.blob)
                    spans = function_spans(src, ch.path) if src is not None else []
                    span_cache[ch.blob] = spans
                for key in _touched(spans, ch.lines):
                    c.functions.update(by_defkey.get(key, []))

    kept = [c for c in commits if 0 < len(c.functions) <= MASS_EDIT_FUNCS]
    pairs: Counter[tuple[str, str]] = Counter()
    for c in kept:
        if len(c.functions) <= CO_CHANGE_MAX_FUNCS:
            pairs.update(combinations(sorted(c.functions), 2))
    co = sorted((a, b, n) for (a, b), n in pairs.items() if n >= CO_CHANGE_MIN_COUNT)
    mass = sum(len(c.functions) > MASS_EDIT_FUNCS for c in commits)
    return History(base, commits=kept, co_changed=co, walked=len(commits), mass_edits=mass)


def assert_no_leakage(repo_dir: str | Path, base_commit: str, shas: list[str]) -> None:
    """Raise if any stored commit is not an ancestor of (or equal to) `base_commit`.

    One `git rev-list` (every ancestor) instead of one `merge-base --is-ancestor` per commit:
    process launches cost ~0.1 s each on Windows.
    """
    ancestors = set(git(repo_dir, "rev-list", base_commit).split())
    for sha in shas:
        if sha not in ancestors:
            raise AssertionError(f"commit {sha} is not an ancestor of {base_commit}: leakage")
