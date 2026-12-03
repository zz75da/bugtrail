"""Parse a Python repository into code-graph facts using the standard-library `ast` module.

Nothing here touches the database: `parse_repo` returns plain dataclasses, which keeps the
extraction testable on its own. `loader.py` writes them to Relate.

Call resolution is static and best-effort, from most to least certain:
  1. `self.m()` / `cls.m()` / `super().m()` -> method of this class or its bases (1.0)
  2. bare name `f()`                          -> function defined in or imported by the module (1.0)
  3. dotted `alias.f()` / `Class.m()`         -> through the module's imports (1.0)
  4. calling a class `C()`                    -> `C.__init__` found through inheritance (1.0)
  5. `obj.m()` with an unknown receiver       -> every function named `m`, if 1..3 exist (0.5)
Bare names that resolve to nothing (builtins, star imports) produce no edge.
"""

from __future__ import annotations

import ast
import keyword
import re
import warnings
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

CODE_MAX_CHARS = 1500
DOC_MAX_CHARS = 1000
MAX_NAME_ONLY_CANDIDATES = 3
SKIP_DIRS = {
    ".git",
    ".hg",
    ".tox",
    ".nox",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    "build",
    "dist",
    "node_modules",
    "site-packages",
    ".eggs",
    ".mypy_cache",
    ".pytest_cache",
    # vendored third-party code: not the project's code, never where its bugs get fixed
    "vendor",
    "_vendor",
    "third_party",
    "vendored_packages",  # pytest 2.x/3.x shipped pluggy under _pytest/vendored_packages/
}
# A `packages/` folder is only vendored if it holds one of these (old requests ships
# urllib3 + chardet under requests/packages/); any other `packages/` is project code.
VENDORED_UNDER_PACKAGES = {"urllib3", "chardet"}
TEST_DIRS = {"tests", "test", "testing"}
# Method names too generic to link by name alone: they would connect everything.
GENERIC_METHODS = {
    "get",
    "set",
    "add",
    "update",
    "pop",
    "append",
    "extend",
    "insert",
    "remove",
    "clear",
    "copy",
    "items",
    "keys",
    "values",
    "setdefault",
    "close",
    "open",
    "read",
    "write",
    "flush",
    "join",
    "split",
    "strip",
    "format",
    "encode",
    "decode",
    "replace",
    "lower",
    "upper",
    "startswith",
    "endswith",
    "find",
    "index",
    "count",
    "sort",
    "match",
    "search",
    "sub",
    "run",
    "start",
    "stop",
    "send",
    "call",
    "put",
    "info",
    "debug",
    "warning",
    "error",
    "exception",
    "fail",
    "skip",
}


@dataclass
class FileInfo:
    path: str  # posix, relative to the repo root
    module: str
    imports: dict[str, str] = field(default_factory=dict)  # local alias -> dotted target
    imported: set[str] = field(default_factory=set)  # every dotted target imported


@dataclass
class ClassInfo:
    qname: str  # emitted key: `mod.C`, or `mod.C@lineno` for a second definition
    name: str
    file: str
    module: str
    lineno: int
    end_lineno: int
    defkey: str = ""  # the name code uses to reach it (`mod.C`), shared by duplicates
    raw_bases: list[str] = field(default_factory=list)
    bases: list[str] = field(default_factory=list)  # resolved, internal classes only
    methods: dict[str, str] = field(default_factory=dict)  # method name -> function qname


@dataclass
class FunctionInfo:
    qname: str  # emitted key: `mod.f`, or `mod.f@lineno` for a second definition
    name: str
    file: str
    module: str
    class_qname: str | None
    lineno: int  # first line, decorators included (used to map diff hunks later)
    end_lineno: int
    signature: str
    doc: str
    code: str
    is_test: bool
    search_text: str = ""
    defkey: str = ""  # the name code uses to reach it (`mod.f`), shared by duplicates
    calls: list[str] = field(default_factory=list)  # raw callee expressions
    var_types: dict[str, str] = field(default_factory=dict)  # local name -> raw type expr


@dataclass(frozen=True)
class CallEdge:
    src: str
    dst: str
    confidence: float


@dataclass(frozen=True)
class TestEdge:
    __test__ = False  # not a pytest test class, despite the name

    src: str  # test function
    dst: str  # function under test
    via: str  # "call" or "name"
    confidence: float


@dataclass
class ParsedRepo:
    root: str
    files: dict[str, FileInfo] = field(default_factory=dict)  # path -> info
    classes: dict[str, ClassInfo] = field(default_factory=dict)
    functions: dict[str, FunctionInfo] = field(default_factory=dict)
    calls: list[CallEdge] = field(default_factory=list)
    tests: list[TestEdge] = field(default_factory=list)
    imports: list[tuple[str, str]] = field(default_factory=list)  # (file path, file path)
    inherits: list[tuple[str, str]] = field(default_factory=list)  # (class, base class)
    hooks: list[tuple[str, str]] = field(default_factory=list)  # (implementation, hookspec)
    skipped: list[str] = field(default_factory=list)  # files that failed to parse


# ------------------------------------------------------------------ small helpers

_WORD = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")


def split_identifier(name: str) -> list[str]:
    """`load_settings` -> [load, settings]; `HTTPAdapter` -> [http, adapter]."""
    return [w.lower() for w in _WORD.findall(name)]


def module_name(path: str) -> str:
    """`src/pkg/mod.py` -> `pkg.mod`; `pkg/__init__.py` -> `pkg`."""
    parts = path[:-3].split("/")
    if parts[0] == "src" and len(parts) > 1:
        parts = parts[1:]
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def is_test_file(path: str) -> bool:
    parts = path.split("/")
    base = parts[-1]
    return (
        base.startswith("test_")
        or base.endswith("_test.py")
        or base == "conftest.py"
        or any(p in TEST_DIRS for p in parts[:-1])
    )


def callee_expr(func: ast.expr) -> str | None:
    """Turn a call target into a dotted string: `a.b.c`, `super().m`, or `?.m` if unknown."""
    parts: list[str] = []
    node = func
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    if not parts:
        return None
    tail = ".".join(reversed(parts))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "super":
        return f"super().{tail}"
    return f"?.{tail}"


# ------------------------------------------------------------------ per-file extraction


def _record_imports(tree: ast.Module, info: FileInfo, is_package: bool) -> None:
    package = info.module if is_package else info.module.rpartition(".")[0]
    for node in ast.walk(tree):  # includes function-local imports
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.asname:
                    info.imports[a.asname] = a.name
                else:
                    head = a.name.split(".")[0]
                    info.imports.setdefault(head, head)
                info.imported.add(a.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                pkg_parts = package.split(".") if package else []
                keep = len(pkg_parts) - (node.level - 1)
                base_parts = pkg_parts[: max(keep, 0)]
                if node.module:
                    base_parts = [*base_parts, node.module]
                base = ".".join(base_parts)
            else:
                base = node.module or ""
            if base:
                info.imported.add(base)
            for a in node.names:
                if a.name == "*":
                    continue
                target = f"{base}.{a.name}" if base else a.name
                info.imports[a.asname or a.name] = target
                info.imported.add(target)


def _signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    sig = f"{node.name}({ast.unparse(node.args)})"
    if node.returns is not None:
        sig += f" -> {ast.unparse(node.returns)}"
    return sig


def _type_expr(ann: ast.expr | None) -> str | None:
    """Dotted name of a simple annotation.

    Handles `Cls`, `mod.Cls`, `"Cls"`, `Optional[Cls]` and `Cls | None`.
    """
    if ann is None:
        return None
    if isinstance(ann, ast.Constant) and isinstance(ann.value, str):  # string annotation
        try:
            ann = ast.parse(ann.value, mode="eval").body
        except SyntaxError:
            return None
    if isinstance(ann, ast.Subscript) and callee_expr(ann.value) in ("Optional", "typing.Optional"):
        ann = ann.slice
    if isinstance(ann, ast.BinOp) and isinstance(ann.op, ast.BitOr):  # Cls | None
        sides = [s for s in (ann.left, ann.right) if not _is_none(s)]
        ann = sides[0] if len(sides) == 1 else ann
    if isinstance(ann, (ast.Name, ast.Attribute)):
        expr = callee_expr(ann)
        return expr if expr and not expr.startswith("?") else None
    return None


def _is_none(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _local_types(node: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, str]:
    """Cheap type inference for receivers: parameter annotations and `x = Cls(...)`.

    The resolver only uses an entry if it resolves to a class defined in the repo.
    """
    types: dict[str, str] = {}
    a = node.args
    for arg in [*a.posonlyargs, *a.args, *a.kwonlyargs]:
        t = _type_expr(arg.annotation)
        if t:
            types[arg.arg] = t
    for stmt in node.body:
        for sub in ast.walk(stmt):
            if (
                isinstance(sub, ast.Assign)
                and len(sub.targets) == 1
                and isinstance(sub.targets[0], ast.Name)
                and isinstance(sub.value, ast.Call)
            ):
                t = callee_expr(sub.value.func)
                # only `x = Cls(...)` (class naming convention), not `x = obj.method()`
                if t and not t.startswith(("?", "super()")) and t.split(".")[-1][:1].isupper():
                    types.setdefault(sub.targets[0].id, t)
            elif isinstance(sub, ast.AnnAssign) and isinstance(sub.target, ast.Name):
                t = _type_expr(sub.annotation)
                if t:
                    types.setdefault(sub.target.id, t)
    return types


def _calls_in(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    """Every call inside the function, nested functions and lambdas included (folded)."""
    out: list[str] = []
    for stmt in node.body:
        for sub in ast.walk(stmt):
            if isinstance(sub, ast.Call):
                expr = callee_expr(sub.func)
                if expr:
                    out.append(expr)
    return out


_NOISE = set(keyword.kwlist) | {"self", "cls", "none", "true", "false"}


def _search_text(name: str, qname: str, doc: str, code: str) -> str:
    """Identifiers split into words, so full-text search finds `load` in `load_settings`."""
    words: list[str] = []
    seen: set[str] = set(_NOISE)
    tokens = [name, *qname.split("."), *re.findall(r"[A-Za-z_][A-Za-z0-9_]*", code)]
    for tok in tokens:
        for w in split_identifier(tok):
            if w not in seen:
                seen.add(w)
                words.append(w)
    return " ".join(words) + (" " + doc if doc else "")


def _extract(
    tree: ast.Module, source: str, info: FileInfo, repo: ParsedRepo, test_file: bool
) -> None:
    def visit(body: list[ast.stmt], class_stack: list[ClassInfo]) -> None:
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                add_function(node, class_stack)
            elif isinstance(node, ast.ClassDef):
                add_class(node, class_stack)
            elif isinstance(node, ast.If):  # conditional definitions
                visit(node.body, class_stack)
                visit(node.orelse, class_stack)
            elif isinstance(node, ast.Try):
                visit(node.body, class_stack)
                for h in node.handlers:
                    visit(h.body, class_stack)
                visit(node.orelse, class_stack)
                visit(node.finalbody, class_stack)

    def unique(qname: str, lineno: int) -> str:
        taken = qname in repo.functions or qname in repo.classes
        return f"{qname}@{lineno}" if taken else qname

    def add_class(node: ast.ClassDef, class_stack: list[ClassInfo]) -> None:
        prefix = class_stack[-1].qname if class_stack else info.module
        defkey = f"{prefix}.{node.name}"
        qname = unique(defkey, node.lineno)
        cls = ClassInfo(
            qname=qname,
            name=node.name,
            file=info.path,
            module=info.module,
            lineno=node.lineno,
            end_lineno=node.end_lineno or node.lineno,
            defkey=defkey,
            raw_bases=[b for b in (callee_expr(x) for x in node.bases) if b],
        )
        repo.classes[qname] = cls
        visit(node.body, [*class_stack, cls])

    def add_function(node: ast.FunctionDef | ast.AsyncFunctionDef, stack: list[ClassInfo]):
        owner = stack[-1] if stack else None
        prefix = owner.qname if owner else info.module
        first_line = min([node.lineno, *(d.lineno for d in node.decorator_list)])
        defkey = f"{prefix}.{node.name}"
        qname = unique(defkey, first_line)
        doc = (ast.get_docstring(node) or "")[:DOC_MAX_CHARS]
        full_code = ast.get_source_segment(source, node) or ""
        code = full_code[:CODE_MAX_CHARS]  # stored for display; search_text uses full_code
        in_test_class = owner is not None and owner.name.startswith("Test")
        is_test = test_file and (node.name.startswith("test") or in_test_class)
        fn = FunctionInfo(
            qname=qname,
            name=node.name,
            file=info.path,
            module=info.module,
            class_qname=owner.qname if owner else None,
            lineno=first_line,
            end_lineno=node.end_lineno or node.lineno,
            signature=_signature(node),
            doc=doc,
            code=code,
            is_test=is_test,
            defkey=defkey,
            calls=_calls_in(node),
            var_types=_local_types(node),
        )
        # every identifier of the whole body (deduplicated, so long functions stay compact):
        # error analysis found the decisive token past the 1,500-char cut in 2 of 3 failures
        fn.search_text = _search_text(node.name, qname, doc, full_code)
        repo.functions[qname] = fn
        if owner is not None:
            owner.methods.setdefault(node.name, qname)

    visit(tree.body, [])


# ------------------------------------------------------------------ resolution


class _Resolver:
    def __init__(self, repo: ParsedRepo) -> None:
        self.repo = repo
        self.by_module = {f.module: f for f in repo.files.values()}
        self.by_name: dict[str, list[str]] = defaultdict(list)
        for q, fn in repo.functions.items():
            if not fn.is_test:
                self.by_name[fn.name].append(q)
        # Resolution works on defkeys (`mod.f`); the first definition's emitted key equals its
        # defkey, so lookups in repo.functions/classes work. `expand` then yields every
        # definition sharing that defkey (`mod.f`, `mod.f@12`): with conditional definitions
        # (if/else, try/except) any of them may be the one that runs.
        self.defs: dict[str, list[str]] = defaultdict(list)
        for obj in [*repo.classes.values(), *repo.functions.values()]:
            self.defs[obj.defkey or obj.qname].append(obj.qname)

    def expand(self, key: str) -> list[str]:
        return self.defs.get(key) or [key]

    def symbol(self, full: str, depth: int = 0) -> str | None:
        """Resolve a dotted name to a function or class qname, following re-exports."""
        if full in self.repo.functions or full in self.repo.classes:
            return full
        if depth > 3:
            return None
        parts = full.split(".")
        for i in range(len(parts) - 1, 0, -1):  # longest module prefix first
            mod = ".".join(parts[:i])
            f = self.by_module.get(mod)
            if f is None:
                continue
            target = f.imports.get(parts[i])
            if target and target != full:
                return self.symbol(".".join([target, *parts[i + 1 :]]), depth + 1)
            break
        head, _, last = full.rpartition(".")  # `Sub.method` inherited from a base
        if head:
            cls = self.symbol(head, depth + 1)
            if cls in self.repo.classes:
                return self.method(cls, last)
        return None

    def method(self, cls_qname: str, name: str, skip_self: bool = False) -> str | None:
        """Look a method up through internal base classes (breadth-first MRO-lite)."""
        queue, seen = [cls_qname], set()
        while queue:
            c = queue.pop(0)
            if c in seen or c not in self.repo.classes:
                continue
            seen.add(c)
            cls = self.repo.classes[c]
            if not (skip_self and c == cls_qname) and name in cls.methods:
                return cls.methods[name]
            queue.extend(cls.bases)
        return None

    def name_in_module(self, module: str, dotted: str) -> str | None:
        head, _, rest = dotted.partition(".")
        local = f"{module}.{head}"
        if local in self.repo.functions or local in self.repo.classes:
            base = local
        else:
            f = self.by_module.get(module)
            if f is None or head not in f.imports:
                return None
            base = f.imports[head]
        return self.symbol(f"{base}.{rest}" if rest else base)

    def as_callable(self, sym: str | None) -> str | None:
        if sym in self.repo.classes:
            return self.method(sym, "__init__")
        return sym if sym in self.repo.functions else None

    def resolve_call(self, fn: FunctionInfo, expr: str) -> list[tuple[str, float]]:
        parts = expr.split(".")
        owner = fn.class_qname
        if parts[0] in ("self", "cls") and owner and len(parts) == 2:
            hit = self.method(owner, parts[1])
            if hit:
                return [(hit, 1.0)]
        elif parts[0] == "super()" and owner and len(parts) == 2:
            hit = self.method(owner, parts[1], skip_self=True)
            if hit:
                return [(hit, 1.0)]
        elif parts[0] in fn.var_types and len(parts) == 2:
            # typed receiver (`p: Pytester`, `s = Session()`): exact if the class is ours
            cls = self.name_in_module(fn.module, fn.var_types[parts[0]])
            if cls in self.repo.classes:
                hit = self.method(cls, parts[1])
                return [(hit, 1.0)] if hit else []  # known type: never guess by name
            if cls is None:
                return []  # external type (Path, dict, ...): its methods are not ours
            # else: assigned from one of our functions, return type unknown -> fall through
        elif parts[0] not in ("?", "self", "cls", "super()"):
            hit = self.as_callable(self.name_in_module(fn.module, expr))
            if hit:
                return [(hit, 1.0)]
        if len(parts) < 2:
            return []  # unresolved bare name: builtin or star import
        name = parts[-1]
        if name in GENERIC_METHODS or name.startswith("__"):
            return []
        cands = [q for q in self.by_name.get(name, []) if q != fn.qname]
        if 1 <= len(cands) <= MAX_NAME_ONLY_CANDIDATES:
            return [(q, 0.5) for q in cands]
        return []


def _resolve(repo: ParsedRepo) -> None:
    r = _Resolver(repo)

    for cls in repo.classes.values():
        for raw in cls.raw_bases:
            base = r.name_in_module(cls.module, raw)
            if base not in repo.classes:
                continue
            for b in r.expand(base):
                if b != cls.qname and b in repo.classes:
                    cls.bases.append(b)
                    repo.inherits.append((cls.qname, b))

    best: dict[tuple[str, str], float] = {}
    for fn in repo.functions.values():
        for expr in fn.calls:
            for target, conf in r.resolve_call(fn, expr):
                for dst in r.expand(target):
                    if dst != fn.qname and dst in repo.functions:
                        key = (fn.qname, dst)
                        best[key] = max(best.get(key, 0.0), conf)
    repo.calls = [CallEdge(s, d, c) for (s, d), c in sorted(best.items())]

    modules = {f.module: f.path for f in repo.files.values()}
    edges: set[tuple[str, str]] = set()
    for f in repo.files.values():
        for target in f.imported:
            mod = target if target in modules else target.rpartition(".")[0]
            dst = modules.get(mod)
            if dst and dst != f.path:
                edges.add((f.path, dst))
    repo.imports = sorted(edges)

    _link_tests(repo, r)
    _link_hooks(repo)


HOOKSPEC_MODULES = {"hookspec", "hookspecs"}


def _link_hooks(repo: ParsedRepo) -> None:
    """IMPLEMENTS_HOOK: plugin hooks are called by a plugin manager (pluggy), never directly,
    so they have no static callers. A function in a `hookspec(s)` module is a hook spec; a
    production function with the same name in another module implements it."""
    specs: dict[str, list[str]] = defaultdict(list)
    for fn in repo.functions.values():
        if fn.module.rsplit(".", 1)[-1] in HOOKSPEC_MODULES and fn.class_qname is None:
            specs[fn.name].append(fn.qname)
    edges = set()
    for fn in repo.functions.values():
        if fn.name not in specs or fn.is_test or is_test_file(fn.file):
            continue
        for spec in specs[fn.name]:
            if repo.functions[spec].module != fn.module:
                edges.add((fn.qname, spec))
    repo.hooks = sorted(edges)


def _link_tests(repo: ParsedRepo, r: _Resolver) -> None:
    """TESTS edges: what each test calls, plus the naming rule test_foo -> foo."""
    edges: dict[tuple[str, str], TestEdge] = {}
    for e in repo.calls:
        src, dst = repo.functions[e.src], repo.functions[e.dst]
        if src.is_test and not dst.is_test:
            edges[(e.src, e.dst)] = TestEdge(e.src, e.dst, "call", e.confidence)
    for fn in repo.functions.values():
        if not (fn.is_test and fn.name.startswith("test_")):
            continue
        words = fn.name[len("test_") :].split("_")
        for n in range(len(words), 0, -1):  # longest matching prefix wins
            cands = r.by_name.get("_".join(words[:n]), [])
            if cands:
                # prefer candidates whose module name appears in the test module name
                same = [q for q in cands if repo.functions[q].module.split(".")[-1] in fn.module]
                for dst in same or cands[:MAX_NAME_ONLY_CANDIDATES]:
                    edges.setdefault((fn.qname, dst), TestEdge(fn.qname, dst, "name", 0.5))
                break
    repo.tests = sorted(edges.values(), key=lambda e: (e.src, e.dst))


# ------------------------------------------------------------------ entry point


def iter_python_files(root: Path) -> list[Path]:
    out = []
    for p in sorted(root.rglob("*.py")):
        rel = p.relative_to(root).parts
        if not any(part in SKIP_DIRS or part.startswith(".") for part in rel[:-1]):
            out.append(p)
    return out


def is_indexed_path(rel: str) -> bool:
    """Same filter as `iter_python_files`, on a posix path relative to the repo root."""
    parts = rel.split("/")
    return rel.endswith(".py") and not any(p in SKIP_DIRS or p.startswith(".") for p in parts[:-1])


def vendored_prefixes(paths: list[str]) -> set[str]:
    """`x/packages/` folders that contain a vendored urllib3 or chardet."""
    out: set[str] = set()
    for p in paths:
        parts = p.split("/")
        for i in range(len(parts) - 2):
            if parts[i] == "packages" and parts[i + 1] in VENDORED_UNDER_PACKAGES:
                out.add("/".join(parts[: i + 1]) + "/")
    return out


def drop_vendored(paths: list[str]) -> list[str]:
    prefixes = vendored_prefixes(paths)
    return [p for p in paths if not any(p.startswith(v) for v in prefixes)]


def _normalize_imports(repo: ParsedRepo) -> None:
    """Rewrite absolute imports that only work because a directory is on `sys.path`.

    Test folders often have no `__init__.py` (pytest inserts the folder into `sys.path`),
    so `tests/test_a.py` can write `from helpers import x` for `tests/helpers.py`. Our module
    names are path-based (`tests.helpers`), so such a target is re-anchored on the importing
    file's own package when, and only when, its first component is not a module of the repo.
    """
    modules = {f.module for f in repo.files.values()}
    roots = {m.split(".")[0] for m in modules}

    def anchor(target: str, package: str) -> str:
        if not package or target.split(".")[0] in roots:
            return target
        candidate = f"{package}.{target}"
        parts = candidate.split(".")
        if any(
            ".".join(parts[:i]) in modules for i in range(len(parts), package.count(".") + 1, -1)
        ):
            return candidate
        return target

    for f in repo.files.values():
        if f.path.endswith("__init__.py"):
            continue  # a package: its imports are already absolute or properly relative
        package = f.module.rpartition(".")[0]
        f.imports = {alias: anchor(t, package) for alias, t in f.imports.items()}
        f.imported = {anchor(t, package) for t in f.imported}


def parse_sources(sources: dict[str, str], root: str = "") -> ParsedRepo:
    """Parse `{posix relative path: source}` and resolve calls, imports, inheritance, tests.

    Taking sources (not a folder) lets history ingestion parse a repo straight from git
    blobs at a given commit, with no checkout.
    """
    repo = ParsedRepo(root=root)
    parsed: list[tuple[FileInfo, ast.Module, str, bool]] = []
    for rel in drop_vendored(sorted(sources)):
        source = sources[rel]
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse(source, filename=rel)
        except (SyntaxError, ValueError):
            repo.skipped.append(rel)
            continue
        info = FileInfo(path=rel, module=module_name(rel))
        _record_imports(tree, info, is_package=rel.endswith("__init__.py"))
        repo.files[rel] = info
        parsed.append((info, tree, source, is_test_file(rel)))
    _normalize_imports(repo)
    for info, tree, source, test_file in parsed:
        _extract(tree, source, info, repo, test_file)
    _resolve(repo)
    return repo


def parse_repo(root: str | Path) -> ParsedRepo:
    """Parse every Python file under the folder `root`."""
    root = Path(root)
    sources = {
        p.relative_to(root).as_posix(): p.read_bytes().decode("utf-8", errors="replace")
        for p in iter_python_files(root)
    }
    return parse_sources(sources, root=str(root))
