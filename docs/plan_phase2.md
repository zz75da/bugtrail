# Phase 2 plan: ingestion from the syntax tree (AST)

Status: implemented in commit `10cfbd4`. Review points (a)–(c) done in the follow-up commit
(see `docs/decisions.md` D1–D4 and `docs/progress.md`).

## Goal

Turn a Python repository into `File`, `Class` and `Function` nodes linked by `CONTAINS`,
`HAS_METHOD`, `CALLS`, `IMPORTS`, `INHERITS` and `TESTS`, stored in Relate.
`graph_stats` prints the counts.

## Files

| File | Contents |
|---|---|
| `tests/fixtures/toyrepo/` | A tiny but realistic package (config, HTTP client, class hierarchy, tests) covering the tricky cases: `self.` calls, inherited methods, `import x as y`, `from m import f`, a relative import, a re-export through `__init__`, an ambiguous `obj.render()`, a `test_foo` → `foo` pair |
| `src/bugtrail/ingest/ast_parser.py` | `parse_repo(root) -> ParsedRepo` with typed dataclasses (`FileInfo`, `ClassInfo`, `FunctionInfo`, `CallEdge`, `TestEdge`); call resolution; test linking; `split_identifier()` |
| `src/bugtrail/ingest/loader.py` | `create_schema()`, `load(conn, parsed, repo)` (one transaction, batched, parameterized `UNWIND` + `MERGE`), `graph_stats(conn)` |
| `src/bugtrail/ingest/__main__.py` | `uv run python -m bugtrail.ingest <repo> --db cache/x.rl`; also `invoke ingest` |
| `tests/test_ast_parser.py`, `tests/test_loader.py` | Unit tests on the fixture repo |

## Design decisions

1. **How calls are resolved, from most to least certain**
   - `self.x()` / `cls.x()` / `super().x()` → a method of the current class or a class it inherits from (confidence 1.0)
   - a bare name → a function in the same module or imported by name (1.0)
   - `alias.f()` on an imported module (re-exports followed) → that module's `f` (1.0)
   - calling a class → its `__init__`, inherited if needed (1.0)
   - `x.m()` where `x: Cls` (annotation) or `x = Cls(...)` → `Cls.m` (1.0). *Added during the phase after measuring pytest.*
   - `x.m()` where `x` has a known external type (`p: Path`) → no edge
   - otherwise `obj.m()` matches by name only (0.5), only with 1–3 candidates; generic names (`get`, `append`, …) are skipped
2. **TESTS edges** carry `via`: `call` (the test calls it) or `name` (only the `test_foo` → `foo` rule). Test functions are named `test*` (or sit in `Test*` classes) inside test files (`test_*.py`, `*_test.py`, `conftest.py`, or under `tests/`, `test/`, `testing/`).
3. **`search_text`**: names split into words (`load_settings` → `load settings`, `parseINI` → `parse ini`) plus docstring, Python keywords dropped. The full-text index is on `name`, `qname`, `search_text`. Fixes the Phase 1 underscore finding.
4. **Nested functions are folded into their parent.** *(Decision confirmed by the user.)* Their calls count as the parent's calls.
5. **Node keys**: `qname` with a unique constraint; a second definition with the same name becomes `qname@lineno`.
6. Every node gets a `repo` property, for vector-index filtering in Phase 3. The vector index itself comes in Phase 3.
7. Small model addition: `(Repo)-[:HAS_FILE]->(File)`.

## Trade-offs

No full type inference: `obj.method()` on an untyped receiver stays a 0.5 guess. Calls through
decorators, `getattr` or runtime imports are missed. Standard library `ast` only, no new dependency.

## Real-repo check (done)

| Repo | Functions | Parse + load | Store | Name-only CALLS |
|---|---|---|---|---|
| psf/requests | 638 | 1.4 s | 1.9 MB | 10% |
| pytest-dev/pytest | 6,078 | 13 s | 21 MB | 36% (79% before receiver typing) |

## Review points (follow-ups)

**(a) Emitted keys everywhere.** Store the emitted key (`qname` or `qname@lineno`) on each parsed
object and resolve `CALLS`, `INHERITS` and `TESTS` against it. Add a fixture with duplicate definitions.
*Current state:* `FunctionInfo.qname` / `ClassInfo.qname` already hold the emitted key and
`ClassInfo.methods` points to it, but `_Resolver.name_in_module()` looks names up as
`module.name`, so a call can only ever reach the **first** definition, never `name@lineno`.
The existing duplicate test only checks node keys, not edges.

**(b) Delete the repo's slice on re-ingest.** Before loading, delete that repo's nodes and
relationships, so a function removed from the code doesn't survive as a stale node. Add a
stale-node test. *Current state:* the CLI deletes the whole `.rl` file, but `load()` called on an
existing store only `MERGE`s, so stale nodes from a previous load stay.

**(c) Relative imports and test files outside the package.** Normalize relative imports (including
`from .. import x` and imports from `__init__.py`), and handle test files that live outside the
package (`tests/` at the repo root, no `__init__.py`). Add fixture cases for both. *Current state:*
handled in the simple cases covered by the fixture; not yet tested for multi-level `..`,
`__init__.py`-relative imports or root-level test directories without `__init__.py`.
