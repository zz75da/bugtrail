# Progress log

<!-- SUMMARY: rewritten at the end of each autonomous session -->
## Summary (latest session)

In progress: Phase 2 follow-ups done; next Phase 3.

---

## Phase 1: setup + Relate spike (commit `c94d51c`)

Done before this log existed. See `docs/relate_notes.md`.

## Phase 2: AST ingestion (commit `10cfbd4` + follow-ups)

### Done
- Review point (a): every parsed object carries its emitted key (`qname`, possibly `qname@lineno`)
  and its `defkey` (the name code uses). `CALLS`, `INHERITS` and `TESTS` reach every
  definition of a duplicated name. Fixture: `toyapp/compat.py` (functions and classes defined
  in `if/else`). Tests: `test_duplicate_definitions_in_fixture`,
  `test_inherits_reaches_every_definition_of_the_base`, `test_tests_edges_reach_duplicates`,
  `test_every_edge_endpoint_is_an_emitted_key`, `test_methods_of_duplicate_classes`.
- Review point (b): `load()` deletes the repo's slice first (D2). Test: `test_reload_drops_stale_nodes`.
- Review point (c): multi-level `..` imports, relative imports inside `__init__.py`, and a
  `tests/` folder without `__init__.py` importing a sibling helper (D3). Fixture:
  `toyapp/sub/{__init__,fmt}.py`, `tests/helpers.py`, `tests/test_compat.py`. Tests:
  `test_relative_and_rootless_imports` (5 cases), `test_rootless_import_makes_file_edge`,
  `test_rootless_rewrite_leaves_stdlib_alone`.
- `parse_sources({path: source})` added so later phases parse from git blobs (D4).

### Numbers
| Repo (HEAD) | Functions | CALLS | Name-only CALLS | TESTS | Duplicate defs | Parse |
|---|---|---|---|---|---|---|
| psf/requests | 638 | 955 | 9% (was 10%) | 724 | 20 | 1.3 s |
| pytest-dev/pytest | 6,078 | 15,916 | 31% (was 36%) | 14,095 | 72 | 11.9 s |

Tests: 69 passed. Ruff clean.

### Open questions
- Methods of a duplicated *class* (`C@5.m`) only get name-only edges (D1 known gap).

### What you learned
- **Emitted key vs lookup key.** A node key must be unique (`f@12`), but code refers to `f`.
  Keeping both on each object (`qname`, `defkey`) and expanding at edge time is the clean way
  to resolve "which `f`?" without guessing.
- **Idempotent loads come from delete-then-write, not from MERGE alone.** MERGE never removes
  anything, so a deleted function would survive forever. Deleting the slice in the same
  transaction gives "store = f(code)", which is what reproducibility needs.
- **Python's import system depends on `sys.path`, not only on files.** pytest puts test
  folders on `sys.path`, so `from helpers import x` works there. A static analyzer has to
  model the common case explicitly.
- **Accept sources, not folders.** A pure function over `{path: text}` can be fed from disk,
  from git blobs or from a test string: one parser, three uses.
