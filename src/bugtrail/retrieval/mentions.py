"""Explicit mentions in an issue: file paths, module names and symbols, resolved to graph nodes.

Issues often quote where the problem is: "In requests/sessions.py ...", "`Session.request`",
"`_pytest.pathlib.import_path()` fails". Text search dilutes these among all other words; here
they are looked up exactly in the graph and become high-confidence seeds.

Precision rules: a mention that matches too many nodes is dropped (a bare `request` or
`__init__.py` says nothing), and bare identifiers only count when they look like code
(`snake_case`, `CamelCase`, written as a call `f(` or in backticks).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import relate

from bugtrail.ingest.ast_parser import GENERIC_METHODS

MAX_FILES_PER_MENTION = 1  # a path or module must name exactly one file (`__init__.py` won't)
MAX_FUNCS_PER_MENTION = 3
MAX_FUNCS_PER_FILE = 300

_PATH = re.compile(r"(?<![\w/.-])((?:[\w.-]+/)*[\w-]+\.py)\b")
_DOTTED = re.compile(r"(?<![\w.])([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+)")
_CALL = re.compile(r"(?<![\w.])([A-Za-z_]\w{3,})\s*\(")
_TICKED = re.compile(r"`([A-Za-z_][\w.]{3,})`")
_URL = re.compile(r"https?://\S+")

Q_FILE_MENTIONS = """
UNWIND $mentions AS m
MATCH (f:File)
WHERE f.repo = $repo AND (f.path = m OR f.path ENDS WITH '/' + m OR f.module = m)
RETURN m AS mention, f.path AS path
"""

Q_FILE_FUNCTIONS = """
UNWIND $paths AS p
MATCH (:File {path: p})-[:CONTAINS]->(fn:Function)
RETURN p AS path, fn.qname AS qname, fn.is_test AS is_test
"""

Q_FN_MENTIONS = """
UNWIND $mentions AS m
MATCH (fn:Function)
WHERE fn.repo = $repo AND (fn.qname = m OR fn.qname ENDS WITH '.' + m)
RETURN m AS mention, fn.qname AS qname, fn.file AS file, fn.is_test AS is_test
"""


def _looks_like_code(name: str) -> bool:
    if name.lower() in GENERIC_METHODS or name.startswith("__"):
        return False
    return "_" in name or any(c.isupper() for c in name[1:]) or "." in name


@dataclass
class Mentions:
    paths: list[str] = field(default_factory=list)  # file paths or dotted module names
    symbols: list[str] = field(default_factory=list)  # dotted or bare code identifiers


def extract_mentions(text: str) -> Mentions:
    text = _URL.sub(" ", text)
    paths = list(dict.fromkeys(p.lstrip("./") for p in _PATH.findall(text)))
    dotted = [d for d in _DOTTED.findall(text) if not d.endswith(".py")]
    called = [c for c in _CALL.findall(text) if _looks_like_code(c)]
    ticked = [t for t in _TICKED.findall(text) if _looks_like_code(t)]
    symbols = list(dict.fromkeys([*dotted, *called, *ticked]))
    # a dotted name may be a module (`_pytest.pathlib`): try it as a file too
    paths += [d for d in dotted if d not in paths]
    return Mentions(paths=paths, symbols=symbols)


@dataclass
class MentionHit:
    qname: str
    file: str
    is_test: bool
    kind: str  # "function" or "file"
    mention: str


def resolve_mentions(conn: relate.Connection, repo: str, text: str) -> list[MentionHit]:
    m = extract_mentions(text)
    hits: list[MentionHit] = []
    if m.symbols:
        rows = [
            r.data() for r in conn.execute(Q_FN_MENTIONS, {"mentions": m.symbols, "repo": repo})
        ]
        by_mention: dict[str, list[dict]] = {}
        for r in rows:
            by_mention.setdefault(r["mention"], []).append(r)
        for mention, rs in by_mention.items():
            if len(rs) <= MAX_FUNCS_PER_MENTION:
                hits += [
                    MentionHit(r["qname"], r["file"], bool(r["is_test"]), "function", mention)
                    for r in rs
                ]
    if m.paths:
        rows = [
            r.data() for r in conn.execute(Q_FILE_MENTIONS, {"mentions": m.paths, "repo": repo})
        ]
        files: dict[str, str] = {}
        per_mention: dict[str, set[str]] = {}
        for r in rows:
            per_mention.setdefault(r["mention"], set()).add(r["path"])
        for mention, paths in per_mention.items():
            if len(paths) <= MAX_FILES_PER_MENTION:
                files.update({p: mention for p in paths})
        if files:
            fn_rows = [r.data() for r in conn.execute(Q_FILE_FUNCTIONS, {"paths": list(files)})]
            counts: dict[str, int] = {}
            for r in fn_rows:
                counts[r["path"]] = counts.get(r["path"], 0) + 1
            hits += [
                MentionHit(r["qname"], r["path"], bool(r["is_test"]), "file", files[r["path"]])
                for r in fn_rows
                if counts[r["path"]] <= MAX_FUNCS_PER_FILE
            ]
    return hits
