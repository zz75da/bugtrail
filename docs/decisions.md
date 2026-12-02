# Decisions log

Decisions taken while working autonomously. Each one: what, alternatives, why.
Rule used: pick the simplest reproducible option that serves the judging grid.

## Phase 2 follow-ups

### D1. Calls to a duplicated name link to every definition
- **Decision:** when a name has several definitions (`if/else`, `try/except`), a resolved call
  gets one `CALLS` edge per definition (`mod.f` and `mod.f@12`), each with the rule's confidence.
  Same for `INHERITS` and name-based `TESTS`.
- **Alternatives:** link only the last definition (Python's "last one wins" for plain
  redefinition); link with confidence 1/n.
- **Why:** conditional definitions are the common case in real repos (version shims), and we
  can't know statically which branch runs. For bug localization, missing the right definition
  costs more than one extra edge. Keeping the rule's confidence keeps the meaning of `confidence`
  ("how sure is the resolution rule"), not "how many candidates".
- **Known gap:** methods reached through a duplicated *class* resolve to the first class
  definition's method only (`C.m`, not `C@5.m`); `C@5.m` still gets name-only edges.

### D2. Re-ingest deletes the repo's slice first
- **Decision:** `load()` runs `MATCH (n) WHERE n.repo = $repo DETACH DELETE n` in the same
  transaction before writing.
- **Alternatives:** diff old vs new and delete only stale nodes; keep "the CLI deletes the file".
- **Why:** one line, deterministic, and makes the store a pure function of the parsed input.
  Diffing is more code for no observable benefit at our sizes (pytest loads in ~3 s).
- **Consequence:** one store holds one snapshot per repo name. Uniqueness constraints are on
  `File.path` / `Function.qname` (not per repo), so two *different* repos with clashing paths
  can't share a store. Fine: we use one store per `(repo, base_commit)`.

### D3. Rootless imports are re-anchored on the importing file's package
- **Decision:** in a non-package file, an absolute import whose first component is not a module
  of the repo is rewritten to `<file's package>.<target>` if that names a repo module
  (`tests/test_a.py: from helpers import x` → `tests.helpers.x`).
- **Alternatives:** model `sys.path` (rootdir, `conftest.py` insertion, `pythonpath` ini option).
- **Why:** covers the common pytest layout (tests folder without `__init__.py`) in ~15 lines;
  stdlib/third-party imports are left alone because the rewrite only applies when the target
  exists in the repo.

### D4. `parse_sources(dict)` next to `parse_repo(folder)`
- **Decision:** the parser takes `{path: source}`; `parse_repo` just reads a folder into it.
- **Why:** Phase 3/5 parse a repo at `base_commit` straight from git blobs, with no checkout and
  no worktree, so the working copy is never touched and the snapshot is exact.
