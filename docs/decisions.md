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

## Phase 3: git history + embeddings

### D5. Hunks mapped through the commit's own file version, matched by name
- **Decision:** for each commit, parse the *new* blob of each changed file, find the functions
  whose line span overlaps a hunk's new-side lines, and link to the base-commit function with
  the same `defkey` (module + class + name).
- **Alternatives:** map hunk line numbers directly onto the base-commit line ranges (wrong as
  soon as lines drift); use git's `diff=python` funcname header (only gives the enclosing line
  before the hunk, no class qualification).
- **Why:** exact for the commit, robust to line drift; one `git cat-file --batch` process and a
  per-blob cache keep it fast. Renames/moves are not followed (`--no-renames`), so a moved file's
  older history is lost: accepted.

### D6. History window and mass-edit filter
- **Decision:** last 1,000 non-merge commits touching `*.py` before `base_commit`
  (`--max-count`, configurable). Commits touching > 50 functions are dropped entirely; commits
  touching > 20 still give `MODIFIED` but no `CO_CHANGED` pairs. `CO_CHANGED` needs ≥ 2 shared
  commits.
- **Alternatives:** full history (pytest: 18k commits); a date window.
- **Why:** measured on requests/pytest: the biggest commits are formatter migrations, a `src/`
  move, and annotation sweeps (470, 769, 248 functions...): they say nothing about which code
  belongs together. Median commit touches 1–2 functions. A commit-count window is
  reproducible regardless of commit dates.

### D7. Leakage guard = `git log <base>` + explicit ancestor check
- **Decision:** the snapshot is read from blobs at `base_commit` (no checkout); history comes
  from `git log <base_commit>` (ancestors only); every stored commit is re-checked against
  `git rev-list <base_commit>` and the build fails otherwise.
- **Why:** the first guarantee is structural, the second is a cheap tripwire. Tested in
  `test_no_leakage_after_base_commit` with a "future fix" commit.

### D8. Embeddings: production functions only, 600 chars, sorted batches
- **Decision:** embed non-test functions only; text = qname + signature + docstring + code,
  cut at 600 chars; texts sorted by length, batch 16; SQLite cache keyed by sha1(model + text).
  Queries get the BGE instruction prefix.
- **Alternatives:** embed everything at full length (measured 4.5 texts/s → ~22 min for
  pytest); a GPU; a smaller model.
- **Why:** measured ~15 texts/s at 600 chars on this CPU; pytest has 2,385 production
  functions of 6,078 (≈ 3 min, then cached across commits). Tests stay reachable via BM25 and
  `TESTS` edges.

### D9. Compact stores with `relate clone`
- **Decision:** after a build, `relate clone` the store into a fresh file and replace it, when
  the CLI is available.
- **Why:** measured: pytest store 75 MB right after the one-transaction load, 18.7 MB after
  clone, same content (counts checked). Matters for the committed demo store (< 50 MB). The
  Python package has no clone/compact call (see `relate_notes.md`).

## Phase 4–5: retrieval and evaluation

### D10. Dataset access: datasets-server JSON API, subset committed
- **Decision:** fetch SWE-bench Lite rows from `datasets-server.huggingface.co/rows` (stdlib
  `urllib`), keep `psf/requests` (6) + `pytest-dev/pytest` (17) = 23 instances, commit
  `data/swebench_subset.jsonl` (instance_id, repo, base_commit, created_at, problem_statement,
  patch). No `test_patch`, no hints.
- **Alternatives:** `datasets` / parquet + pyarrow (heavy dependencies for 300 rows).
- **Why:** zero new dependency; the eval then runs offline and judges see exactly the data used.
  Flask not added (cut order in the master prompt).

### D11. Split: exactly ⌈n/3⌉ dev per repo, by sha1 order of the instance id
- **Decision:** dev = 2 requests + 6 pytest = 8; test = 15.
- **Alternatives:** `hash % 3` per id (gave 5/18: too unbalanced); random with a seed.
- **Why:** deterministic, stratified by repo, depends only on ids. Tuning only ever reads dev.

### D12. Metric definitions
- File Acc@k = **all** gold files in the top k (LocAgent/Agentless convention); function
  Recall@k; MRR at file and function level. Functions compared by `defkey` (`f@12` → `f`).
- Gold = changed lines only (context lines ignored), test files excluded, functions taken in
  the `base_commit` version. An instance whose fix touches no existing function (pytest-5227
  changes a module constant) counts for file metrics only (function metrics: excluded, not 0).
- Files are aggregated from the top 50 function hits.
- Question type: `explicit` if the issue text contains a distinctive gold function name
  (≥ 4 chars, not a generic method), else `implicit`. Used only to split the table.
- Latency: query embeddings are cached (SQLite), so vector latencies after the first run
  exclude embedding time; the ONNX model is warmed before timing.

### D13. Vendored directories are not indexed
- **Decision:** skip `vendor`, `_vendor`, `vendored`, `third_party`, `packages` directories.
- **Why:** seen on the dev split: old requests ships urllib3/chardet under `requests/packages/`,
  which filled the top ranks for a timeout issue. It's third-party code: the project's fixes
  never land there. Decided from dev observations, before any test-split run.

### D14. Graph tuning grid on dev
- **Decision:** `hybrid_graph` is tuned on dev over file aggregation (`max`/`sum3`) ×
  alpha (0.1, 0.25, 0.5, 1.0) × combine (`sum` of received score, or only the `max`).
  The other strategies only pick `max`/`sum3`. Objective: file MRR + function MRR.
- **Why:** seen on dev: hubs such as `Session.request` collect score from many seeds; the
  normalized RRF seed scores are compressed (≈ 0.65–1.0), so propagation can dominate. The
  grid lets dev data decide how much the graph should weigh, instead of guessing.
  With 8 dev instances, these choices are noisy: reported as such.
- **Outcome (v1):** best graph variant alpha 0.1 + `max` (the smallest weight in the grid);
  `sum3` won for every strategy. Every graph variant scored below plain hybrid on dev.

### D15. One fix after looking at test failures, reported transparently
- **Decision:** `search_text` is built from the *whole* function body (it was built from the
  1,500-char display copy). Found by the test-split error analysis (2 of 3 failures).
  Protocol: keep v1 test numbers (`docs/results_v1.md`) as the pre-registered result; rebuild,
  **re-tune on dev only**, re-run test as v2; publish both, labelled.
- **Alternatives:** silently re-run (test-set tuning in disguise); don't fix (ship a known
  indexing bug).
- **Why:** it's an ingestion bug, not a hyper-parameter: the fix is right regardless of the
  benchmark. Showing v1 and v2 side by side lets a reader discount the v2 gain for having
  peeked. The grid was not extended after looking at test.
