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

### D13. Vendored directories are not indexed (narrowed in Phase 5b)
- **Decision (v1/v2):** skip `vendor`, `_vendor`, `vendored`, `third_party`, `packages` directories.
- **Why:** seen on the dev split: old requests ships urllib3/chardet under `requests/packages/`,
  which filled the top ranks for a timeout issue. It's third-party code: the project's fixes
  never land there. Decided from dev observations, before any test-split run.
- **Revision (5b):** the rule was too broad: any project directory called `packages` or
  `vendored` would vanish from the index. Now: always skip `vendor/`, `_vendor/`,
  `third_party/`, `vendored_packages/`; skip a `packages/` directory **only** when it holds a
  known vendored library (`urllib3` or `chardet` directly under it, i.e. `requests/packages/`).
  Decided from the path list (`drop_vendored`), so it also works on git blobs.
  Test: `test_vendored_rule_is_narrow` (a project `myproj/packages/core.py` is kept;
  `requests/packages/{urllib3,chardet,__init__.py}` and `_vendor/` are dropped).
- **Alternatives:** a hand list of paths per repo (doesn't generalize); read `setup.py` to
  find what the project ships (fragile on 10-year-old commits).

## Phase 5b: make the graph earn its place

### D16. Issue mentions are exact-lookup seeds, added before propagation
- **Decision:** extract file paths (`a/b.py`), dotted names (`_pytest.pathlib`,
  `Session.request`), calls `name(` and backticked identifiers from the issue (URLs removed);
  look them up **exactly** in the graph (qname equal or ending in `.name`; file path equal or
  ending in `/path`, or module equal). A function mention seeds that function (weight
  `mention_fn`), a file mention seeds every function in the file (weight `mention_file`).
  Seeds are added on top of the hybrid seeds, then the normal propagation runs.
- **Precision rules:** a symbol matching more than 3 functions is dropped (bare `request`);
  a path/module must match exactly one file (`__init__.py` won't); bare identifiers count only
  when they look like code (`snake_case`, `CamelCase`, call or backticks) and aren't generic
  method names; files with more than 300 functions are not expanded.
- **Alternatives:** boost BM25 with the mentions (still fuzzy and diluted); ask an LLM to
  extract locations (paid / Ollama not allowed here, and the point is to test the graph).
- **Why:** the Phase 5 error analysis found issues that literally name the file or function
  and still missed it in the top 5: text search spreads weight over every other word. An exact
  graph lookup is the cheapest high-precision signal, and its evidence path
  (`query → mentions "x" → file → CONTAINS → fn`) is self-explaining.

### D17. `hybrid_mentions` as an ablation
- **Decision:** a strategy = `hybrid_graph` with mention seeds but **no** edge expansion.
- **Why:** separates the two 5b changes. If `hybrid_graph` beats hybrid, the paired comparison
  against `hybrid_mentions` says whether the edges or just the mention seeds did it.

### D18. `IMPLEMENTS_HOOK` edges for pluggy hooks
- **Decision:** at parse time, a non-test function whose name equals a top-level function in a
  hookspec module (`hookspec.py` / `hookspecs.py`) and lives in another module gets
  `(impl)-[:IMPLEMENTS_HOOK]->(spec)`. Followed both ways in expansion (weight `hooks`=0.5).
- **Alternatives:** require the `pytest_` prefix (pytest-only); look for `@hookimpl`
  decorators (most old pytest hooks have none).
- **Why:** pytest's control flow goes through `config.hook.pytest_xxx(...)`, which static call
  resolution can't see: the hookspec and the plugin doing the work were disconnected islands.
  Name equality with a spec is how pluggy itself dispatches, so the edge is exact.

### D19. Evaluation protocol: tune on the old 23, test on fresh bugs
- **Decision:** the 23 Phase 5 instances (all already looked at) become the **tune** split.
  The clean test set (**fresh**) is every requests / pytest / flask instance of SWE-bench
  Verified, Lite and the full SWE-bench test set that isn't in the tune split: 151 instances
  (requests 38, pytest 102, flask 11; tagged by most curated source: 25 Verified, 3 Lite, 123
  full). Weights and file aggregation are picked on tune only; fresh is run once.
- **Alternatives:** Verified + Lite only (28 instances: below the 40 asked for); hand-pick.
- **Why:** 40+ bugs need the full set. Full-set instances are less curated (some vague issues,
  some fixes that touch tests or docs mostly), which makes the task harder, not easier: the
  source tag is kept so the Verified/Lite part can be read separately. Flask is not in tune
  at all, so its numbers also say something about transfer to an unseen repo.
- Instances whose gold files are not in the store (fix only in docs, tests or a new file) are
  skipped and counted, not scored 0.

### D20. Uncertainty: bootstrap CIs and a paired test
- **Decision:** 95% percentile bootstrap (10,000 resamples, seed 0) on every headline metric;
  paired comparison on the same bugs: mean difference with its bootstrap CI, wins/ties/losses
  and an exact two-sided sign test.
- **Alternatives:** Wilcoxon signed-rank (assumes symmetric differences; MRR differences are
  lumpy with many ties); t-test (normality: no).
- **Why:** with n ≈ 15–150, two strategies' CIs overlap almost always; pairing removes the
  "some bugs are just hard" variance and is the honest way to say "better".

### D21. Question type redefined: `names_symbol` / `no_symbol`
- **Decision:** `names_symbol` if the issue contains a distinctive gold function name, its
  class name, the gold file's base name (word-bounded, not `__init__.py`) or its dotted module;
  else `no_symbol`. Replaces D12's `explicit` / `implicit` (function name only).
- **Why:** the user asked for this split, and mention seeding uses file and module names too,
  so the split must count them to show where mentions can and can't help.

### D22. Tuning grid for 5b, and its outcome
- **Grid (tune split, 23 bugs):** file mode {max, sum3} for every strategy; `hybrid_mentions`
  × mention_fn {0.5, 1.0} × mention_file {0.1, 0.3}; `hybrid_graph` × the same × alpha
  {0.1, 0.25, 0.5} × combine {sum, max}. 62 variants. Objective unchanged: file MRR + fn MRR.
- **Picked:** hybrid `max`; all others `sum3`; mentions 1.0 / 0.3; graph alpha 0.5 + `max`.
  On tune, the objective was hybrid 1.02, hybrid_mentions 1.05, hybrid_graph 1.12. That was the
  first time the graph led on tuning data, but these 23 bugs also drove the error analysis.
- **Fresh outcome (n = 150):** the edges add nothing measurable over mentions only (file MRR
  −0.001, CI ±0.015); only 1 of 1,500 top-10 hits is explained by an edge. The +0.10 file MRR
  over hybrid comes mostly from the file mode (+0.079) and a little from mentions (+0.023,
  p = 0.06): see `docs/results.md`. **Conclusion recorded:** the graph does not help ranking
  in this setup; its role in BugTrail is explanation and navigation (Phase 6 tools).
- **Lesson:** a file-mode choice made on 23 bugs by a small margin was the largest single
  effect on 150. Next time, tie small tuning margins to the simpler, more robust option, or
  report both.

### D23. Bug found on fresh, not fixed in 5b
- Non-test functions inside test files (fixtures, helpers) are returnable; 7% of hybrid's top-5
  file slots. Fixing it now would mean changing the system after seeing the clean set. Logged,
  to be fixed first in the next phase with the D15 protocol (tune split only, fresh re-run
  labelled v2).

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

## Phase 6: MCP tools, deterministic loop, LLM agent

### D24. Dev set `dev6` from SWE-bench's dev/train splits
- **Decision:** 68 bugs: marshmallow (9) and astroid (31) from SWE-bench `dev`, fastapi (28)
  from SWE-bench `train` (cap 80, by sha1 order). All Phase 6 choices are made on it; the old
  23 (tune) are a secondary check; the 150 fresh bugs are never used for a choice.
- **Alternatives:** more requests/pytest/flask bugs (none left: the test split's are all in
  tune or fresh); bigger repos from the test split (django, sympy: too slow to index 60 times).
- **Why:** same kind of task (issue → fix location), small Python repos, disjoint from the 150.
  Train-split issues are less curated: noisier, so choices made on them are conservative.

### D25. The deterministic loop is the agent graph with rule-based decisions
- **Decision:** one LangGraph `StateGraph` (search → analyze → lookup → pool → judge →
  optional follow-up). The deterministic loop fills the two decision nodes with rules (symbols
  = names quoted in the issue, verdict = fused retrieval order); the LLM agent fills them with
  a model. Same tools, same MCP server, same pool.
- **Why:** the comparison then measures exactly what the model adds. (The Phase 6 brief's
  "Task 3 deterministic loop" text did not reach me; this is my reading of it.)

### D26. The LLM's job is small and its outputs tiny
- **Decision:** two calls per bug: (1) issue → ≤ 6 symbols + ≤ 6 search phrases, (2) rank
  ≤ 15 candidates shown with signature, doc, first lines, callers and tests, by number;
  optionally one follow-up query. JSON-schema output, temperature 0, `num_ctx` 4096,
  `num_predict` 200. Unknown or invalid indices are dropped; an empty answer falls back to
  the retrieval order.
- **Why:** the laptop GPU (GTX 1650 Ti, 4 GB) runs qwen3:4b at ~5 output tokens/s; 8k context
  pushed it half onto the CPU (3 tok/s) and free-form JSON ran to the token cap. With these
  limits one bug takes ~40 s with qwen3:4b. The model never writes Cypher.

### D27. D23 implemented as a query-time filter (`production_only`)
- **Decision:** hits in test files are dropped at query time (wrapper around any strategy),
  not at ingestion. The tool layer always uses it.
- **Why:** the 242 existing stores stay valid; dev6 measures the fix by running with and
  without the flag.

### D28. MCP server loads the embedding model before serving
- Found while testing: on stdio, stdout is the protocol channel. The ONNX model loaded lazily
  inside the first uncached query and the client hung (cached queries worked, so the
  deterministic loop passed and the LLM agent's new keywords did not). The server now loads
  the model at start-up with stdout redirected to stderr. Start-up ≈ 7 s per store.

### D29. Final ranking and file modes chosen offline on dev6
- **Decision:** the agent's final function order is either `llm_first` (the judge's picks,
  then the pool) or `rrf` (fusion of judge order and pool order); files come from
  `max`, `sum3` or `wtop3` (top 3 weighted 1, ½, ¼) over 1/rank function scores. All six
  combinations are scored from the same dev6 traces; the best (file MRR + fn MRR) per system
  is frozen.

### D30. qwen3:8b runs with thinking off
- **Measured** on one dev6 bug: thinking off 107 s (85 output tokens); thinking on 922 s
  (2,163 output tokens). 71 bugs with thinking on ≈ 18 h: impossible inside the Dec 4
  timebox. The master prompt's "think on" is dropped; the 8b row is labelled "think off".

### D31. `anchored` final ranking (dev6 error analysis, before the 150)
- **Found on dev6:** with no judge promotion, the agent's own pool scores below the
  deterministic loop (file MRR + fn MRR 1.00 vs 1.07): up to 6 LLM keyword searches each
  add a list to the RRF and outvote the issue-text search. The judge wins this back (1.15),
  but on several bugs it pushes plausible wrong functions (`NodeNG.__init__`, fastapi
  `docs_src` tutorials) above the right file.
- **Decision:** new combine rule `anchored`: the judge's top 3 picks, then the pool
  re-fused with the issue-text list weighted 2. Without an LLM (deterministic loop) it is
  just the weighted pool. Computed from the same traces, so the judge sees the same
  candidates and no re-run was needed.
- **Alternatives:** `llm_first` (all judge picks first), `rrf`, judge top K for K = 1, 2, 5,
  10, and issue weight 1, 3, 5: within ±0.01 of each other above K = 2; weight 2 is the
  smallest one that recovers the deterministic pool.
- **dev6 (68 bugs), file MRR + fn MRR:** agent-4b 1.149 → 1.164, deterministic 1.071 →
  1.096; both choose `anchored` + `sum3`. Small gains on 68 bugs, so likely partly noise;
  the fresh150 run is the real test.

### D32. Phase 6 outcome and go / no-go (after the single frozen run)
- **Result** ([phase6_results.md](phase6_results.md)): H1 (4b vs deterministic, file MRR)
  +0.055, Holm p = 0.15, not significant; H2 null; H3 (8b vs 4b) −0.055, not significant.
  Against one hybrid_mentions call: deterministic −0.037 (p = 0.029), 4b +0.019 (no
  detectable change). 0 hop rescues in the traces.
- **Decision:** hybrid_mentions is the default answer; the deterministic loop stays as code
  (LLM-free brain, CI test, baseline) but not as a ranking step; qwen3:4b stays as an opt-in
  local mode; qwen3:8b is dropped. Phase 7 puts Claude Code on top of the MCP tools.
- **Alternatives:** make the 4b agent the default (rejected: 59 s per bug for a gain we
  could not establish); re-tune hybrid_mentions back to `sum3` on the 150 (rejected: that
  would be tuning on the benchmark; the 150 are frozen).
- **Why:** a pre-registered test that does not pass is reported as not passing; the cheap
  system that is as good stays in front.
- **Post-hoc ablation of the 5b → p6 static shift:** hybrid +0.059 is the scoring change
  (+0.058 alone); hybrid_mentions −0.018 is the scoring change (−0.022 alone) with D23 at
  +0.001. Recorded, not acted on.

## Phase 7 (WP1): report-time triage

### D33. Traceback frames become seeds (unmeasured)
- **Decision:** `bugtrail triage` parses Python and pytest tracebacks found in the issue (or
  given with `--traceback`). Each frame is mapped to a store function: first by name inside
  the frame's file (nearest definition if the name repeats), then by line range. The file is
  matched by repo path or by import path, so `.../site-packages/requests/api.py` finds
  `src/requests/api.py`. The innermost repo frame adds +1.0 to the function's score (the
  same weight as an exact function mention); other repo frames add +0.5. Test frames are not
  suspects: they go first in "tests to run" (the failing test).
- **Status: unmeasured.** The benchmark numbers (hybrid_mentions, frozen config) do not
  include this bonus, and no benchmark run has scored it. Docs and README say so; it is
  never presented as a result.
- **Why name before line:** the reporter's version and the store's commit differ. On
  psf/requests#6643, `adapters.py line 486` is in another function at the store's commit,
  while `send` is still the right `HTTPAdapter.send`.
- **Alternatives:** line-only (wrong under drift); a separate ranking list fused with RRF
  (more machinery for an input that is either exact or absent).

### D34. The triage output contract: `bugtrail.triage/v1`, exit codes, token budget
- **Decision:** `--json` prints only the result on stdout (library output goes to stderr).
  The JSON Schema is published by `bugtrail describe --json`, and the options listed there
  are read from the argparse parser, so they can't drift. Exit codes: 0 ok, 1 no suspect,
  2 usage, 3 input (empty, unreadable, GitHub fetch failed), 4 store, 5 doctor failed.
  `--budget-tokens N` (4 chars per token) first drops the Mermaid graph, then the
  evidence-path lists, then trims every list (5 → 3 → 1). It sets `truncated`, and sets
  `over_budget` if even the smallest form doesn't fit.
- **Why:** Michael Hunger's "Agent CLI Ergonomics" idea, and the same rules Relate's agent
  mode follows: stable JSON, exit codes an agent can branch on, output it can afford.

### D35. Next actions are templates over the graph, no LLM
- **Tests to run:** a test's score is the sum, over suspects, of 1/rank × edge weight:
  TESTS 1.0, IMPLEMENTS_HOOK 0.5 (tests of the hook partner), CO_CHANGED 0.6 × min(1, n/3).
  Traceback test frames come first. These weights are hand-set; WP3 measures test selection
  on the benchmark under its own pre-registration.
- **Co-change warnings:** production files outside the suspects' files that share at least
  2 commits with the suspects, counted as distinct commits ("7 of the 63 commits that
  touched the suspects"). A single shared commit is not reported.
- **Recent commits:** newest first; authors appear only as the store's 12-hex hash.
- **GitHub issues:** title + body through the REST API, cached in `cache/issues/`. Only
  title, body, number, state and URL are kept (no user names). `GITHUB_TOKEN` is optional.

## Phase 7 (WP2): agent-native Relate integration

### D36. `next_hop`: a graph-walking cursor for Claude Code
- **Decision:** a `next_hop(node, rel, k, offset)` tool. It takes a function/class qname, a
  file path or a commit sha (prefix ok), and returns only the relationships the store has
  around that node, grouped by type and direction, most useful first (TESTS, CALLS,
  CO_CHANGED, IMPLEMENTS_HOOK, MODIFIED, ...). Each group has a templated "why it may
  matter", a total, up to k targets, and a ready `more` call for paging. Targets are valid
  next nodes. Unknown names return the closest names.
- **Source:** Michael Hunger's "Graph-Walking Agent Cursor" in jexp/relate-ideas.
- **Who gets it:** Claude Code (MCP), the CLI and the tests. The local LangGraph agents keep
  their frozen Phase 6 toolset: they were measured with it (D32), and their brains have no
  move that would use a cursor. Adding it would change a measured system without a new
  pre-registration.
- **Alternative:** free-form Cypher for the agent (Relate's own `read_cypher` is still there
  for Claude Code, read-only and `--safe`, but BugTrail's agents never get it).

### D37. MCP setup: two long-lived, read-only servers; no paste hook
- **Decision:** `.mcp.json` starts `bugtrail-mcp` (new tools: `triage`, `next_hop`,
  `tests_for`) and Relate's `relate serve --mcp stdio --read-only --safe`, both on
  `data/bugtrail.rl`. Each server stays up for the whole Claude Code session: the store and
  the embedding model load once (~3 s), then a `triage` call takes ~0.1–0.2 s. In the
  eval, the 1.3–2.9 s per bug came from starting a server per store.
  `bugtrail install-claude` writes or merges `.mcp.json` (absolute `relate` path when it
  isn't on PATH) and runs `relate skill install --agent claude-code`.
- **Skipped: a Claude Code hook that triages a pasted GitHub issue URL.** A
  UserPromptSubmit hook would have to parse URLs out of every prompt and run a 3 s cold
  start on each match. The MCP `triage` tool already takes a URL, and Claude calls it when
  asked. Not robust enough for the value; logged as a possible next step.

## Phase 7 (WP3): test selection

### D40. H1 failed: triage keeps graph-only tests, with the dev6-tuned weights
- **Result (one run on the 150):** fused vs bm25_tests on file_recall@3 +0.003, Holm
  p = 1.00; vector search over tests is the best single system (0.67). Graph edges alone
  lose to it (−0.106, p = 0.003). Full report: `docs/test_selection_results.md`.
- **Decision:** apply the rule fixed before the run: tests to run stay graph-only, and the
  README says text search over tests was as good or better. Triage adopts the measured
  configuration (TESTS 1.0, CO_CHANGED 0.3, hook partners 0) so the product is the system
  that was measured.
- **Why keep graph tests at all:** each comes with its reason (which suspect it tests, via
  which edge). That's explanation, not accuracy, and the README says so.
- **Later changes** to test selection are post-hoc variants, tuned on dev only and labelled.

### D41. Post-hoc "specific tests" for the product (dev6-tuned, labelled, not a result)
- **Problem seen in the demo:** tests reached through hub functions (`requests.api.request`
  is called by most tests) filled the list with unrelated tests.
- **Decision:** `rank_tests` gained opt-in switches (`TestWeights.hub_share`, `specificity`,
  `name_overlap`, `agg`). The product (CLI, bot, browser) uses
  `hub=0.2|spec=0.5|name=0.5|sum` and shows 5 tests with a one-line reason each.
- **Tuning:** on dev6 only (36 variants, `tune-specific`). test_hit@5 was 0.40 vs 0.27 on
  just 15 bugs at test level. It is weak evidence, reported as such, and never run on the
  150. The WP3 systems and their numbers are unchanged: the switches default to off.
- **Traceback weighting (optional item):** skipped. Favouring the deepest library frame
  would need its own dev tuning, and D33 is already unmeasured. Adding a second unmeasured
  knob before submission isn't worth the risk.

## Phase 7 (Tier 2): the bot and the browser

### D38. Browser demo: Relate WASM, graph as JSON, triage ported to JS
- **Decision:** `web/` is a static page. `@relate/relate-wasm` 1.5.0 runs in a worker,
  loads `web/data/graph.json` (exported by `bugtrail.web_export`: structure, docstring
  first lines, embeddings rounded to 4 digits, no function code, authors as hashes), and
  runs the same Cypher as the Python package; JS ports only the glue (mention extraction,
  traceback parsing, ranking arithmetic). Every statement is shown with its timing.
- **Why JSON and not the `.rl` file:** relate-wasm 1.5.0 is in-memory or OPFS only; it
  cannot open a store written by the native engine.
- **Why vectors only for the samples:** no embedding model ships to the browser (size,
  0 € hosting). Samples carry a precomputed query vector and run the full hybrid query;
  pasted text runs BM25 + graph only, and the page says so.
- **Guard:** `web/test/parity.mjs` (CI) checks that JS suspects and tests equal the Python
  answer stored in `samples.json`. Pages deploy is manual, so a fork without Pages enabled
  doesn't get a red workflow.

### D39. GitHub Action bot: index at HEAD per run, comment from graph data only
- **Decision:** a composite action (`action/action.yml`) installs BugTrail with `uv tool
  install`, indexes the checkout at HEAD (`bugtrail index`, cached per commit with
  `actions/cache`), runs `bugtrail triage --format markdown`, writes the comment to the job
  summary and posts it with `gh issue comment`. `bugtrail-triage.yml` runs it on this repo's
  own new issues.
- **Security:** the issue title and body are untrusted. They reach the script through
  environment variables (never `${{ }}` inside `run:`), go to a file, and the comment
  renders graph data only (qnames, paths, commit subjects, all escaped: no pipes, HTML or
  `@` mentions), so nothing a reporter writes is echoed back. Permissions: `contents: read`,
  `issues: write`; no other secret.
- **No LLM, 0 €:** the hosted runner does the CPU embedding (~70 MB model, cached); no
  Ollama in CI. Exit code 1 (no suspect) still comments; ≥ 2 fails the job.
- **Mermaid labels are quoted and drop `#`**, which Mermaid reads as an entity code.

### D42. Browser demo v2: credibility first, then a developer-tool look
- **Real fix on screen.** Benchmark issues and samples show where the actual fix was and
  BugTrail's rank for it, both on the browser graph and in the frozen run.
  - The default sample is psf__requests-1768, from the frozen 150. The issue doesn't name the
    code, and the fix ranks #1 in both places.
  - The old demo issue is labelled as a tuning-split issue.
  - #6643 is kept as an honest miss. Its fix (`HTTPAdapter.request_url`, commit 60389df6)
    is not in the top 10; its file ranks #3.
- **Benchmark tab from the frozen run only.** `benchmark.json` is built from
  `runs/20261203-192417-fresh` (Phase 6 config, hybrid_mentions), and nothing is re-run.
  - The 37 psf/requests bugs also carry their text and query vector, so they can be
    triaged live. The parity test checks that their top 5 equals Python's.
  - The headline metric is labelled precisely: "fixed files in top 5: 75%" means *every*
    file the fix changed is in the top 5 (file_acc@5, 95% CI 67–81%). A partial hit counts
    as a miss.
- **Bot comment preview.** `renderMarkdown` and `mermaid` are JS ports of the Python
  generator, and the parity test compares the full comment text, so the preview is the
  exact output. A small DOM-only Markdown renderer displays it; nothing goes through
  innerHTML.
- **Self-contained.** Relate WASM, cytoscape and the two fonts are vendored by
  `scripts/vendor.mjs`, with their licenses. No runtime CDN; works from GitHub Pages and a
  local static server.
- **Look.**
  - Dark by default, plus a light theme saved in localStorage.
  - Zinc greys with one accent (blue) for actions and links.
  - Fixed semantic colours: issue violet, traceback amber, function teal, test green,
    commit slate.
  - Chips always carry a text label, so colour is never the only cue.
  - Inter and JetBrains Mono; 1px borders, 12px radius, shadows only on hover, 150 ms
    transitions; `prefers-reduced-motion` turns the path animation and the skeleton
    shimmer off.
- **Graph readability.** The next_hop drawer sits beside the graph instead of over it, and
  the graph refits. Crowded rows get diagonal labels. Hovering a node shows its full name.
  Hop results are added to the graph only on request, so the evidence path stays readable.

### D43. Past-fix memory: evidence panel only (pre-registered null), cut at the issue date

- **What.**
  - Commit messages get FULLTEXT and VECTOR indexes in Relate.
  - `#N` refs are parsed from the text only, with no API calls.
  - "Similar past fixes" (issue → similar commit → MODIFIED → function) appears in the
    triage text, JSON, bot comment and browser.
- **Measured once, as ranking seeds, on the frozen 150**
  ([past_fix_memory_results.md](past_fix_memory_results.md)):
  - file MRR +0.006 [−0.008, +0.022], Holm p = 0.58;
  - the covered subgroup (134) shows the same.
  - Positive but not significant: by the pre-registered rule, the seeds stay off
    (`GraphWeights.past_fix = 0`), and the panel is evidence only.
  - The dev choice was fragile (§7.5), and the frozen run agrees.
- **Cut at the issue date.** "Past" means older than the issue whenever its date is known
  (GitHub `created_at`, benchmark `created_at`).
  - A SWE-bench `created_at` is the fix PR's date, not the report's. For
    psf__requests-2153 the issue (#2045) is ten weeks older than the "past fix" the panel
    shows, so that commit was made while the issue was open. The browser labels SWE-bench
    cut dates as "when the fix PR was opened", and the docs say so (found 2026-12-04).
  - Without the cut, an old issue triaged on today's graph sees its own fix: psf__requests-2193's top
    "past fix" was the fix commit.
  - The eval stores need no cut: they stop at the bug's base commit.
- **Bot comment.** It writes `#​N` (with a zero-width space), so posting never
  cross-references old issues. (Only in past-fix subjects: the rest of the comment was not
  escaped. Found and fixed on 2026-12-07, see D44.)
- **Demo examples.** 1768 (search finds it), 2153 (search misses; the panel points at the
  function the fix changed), 6643 (honest miss), then the tuning-set demo.
- **`uvx` from any folder.**
  - The demo store ships inside the wheel (hatch `force-include`, no second copy in git).
  - Outside a clone, the default store falls back to it, with a note on stderr.
  - Caches go to a per-user folder, so nothing is written into the folder you run from.
- **Headline metric.** "At least one fixed file in the top 5: 90% [85, 95]" leads, and the
  strict "all fixed files in the top 5: 75% [67, 81]" sits next to it with both
  definitions. Both are computed from the frozen run; nothing was re-tuned. 40 of the 150
  fixes touch several files.
- **This was the last experiment.** No more ranking work or new metrics.

### D44. Release preparation: judges' walkthrough, browser headline, git-to-graph note

- **JUDGES.md.** A 5-minute path with copy-paste commands, linked first in the README:
  - uvx triage of psf/requests #2045 (SWE-bench psf__requests-2153) with
    `--before 2014-07-30`;
  - three `relate query` statements, including the past-fix path;
  - the browser;
  - Claude Code.

  Every command was run from an empty folder or a fresh clone before it was written down.
- **The browser header and Benchmark tab lead with "at least one fixed file in the top 5:
  90%"**, with the strict 75% next to it, so they match the README badge and the Devpost
  tagline. Both are counted from the frozen rows (135/150 and 112/150).
- **SWE-bench dates are fix-PR dates.**
  - The past-fix card says "when the fix PR was opened" for benchmark samples and "when the
    issue was filed" for GitHub URLs.
  - The 2153 example is described as a commit made while the issue was open.
- **git-to-graph: tried, not used** (`docs/relate_notes.md`):
  - it isn't available on Windows;
  - in WSL it works at file level only after `--since` skips commit 5e6ecdad (timezone
    `+51800`);
  - no metric was computed from it.
- **Bot demo on the fork: public path only** (2026-12-05). The fork is tested right after
  BugTrail goes public, with the short workflow (`action/examples/bugtrail-triage.yml`),
  so no token is ever handed to a workflow. The private-repo workaround
  (`fork-while-private.yml`) stays in `docs/github_action.md` for anyone in that
  situation.
- **Bot comment: every text field is escaped, not only past-fix subjects** (2026-12-07).
  The first real run on the fork showed GitHub linking "keyword #3" in a suspect's reason to
  psf/requests#3 (and "(#7431)" in a recent commit). D43 had escaped `#` only in past-fix
  subjects. `_md` (and `md` in `web/engine.js`) now puts a zero-width space after every `#`
  and `@`, inside `GH-` and inside `github.com`. A test checks that the rendered comment has
  no autolink outside code.
  - **What the first run did upstream.** The two comments created 4 cross-references on
    psf/requests: "github-actions mentioned this issue" on #7425 (twice), #7429, #7460 and
    #7497, all from recent-commit subjects such as "(#7425)". The 15 other numbers in the
    comments (ranks like "keyword #3", and #6994, #7431) left no entry.
  - **Deleting the comments did not remove them.** An earlier note here said it did; that
    was wrong: only #3 and #7431 had been checked, and they never had an entry.
  - **Deleting the source issues did.** Fork issues 1 and 2 were deleted and reopened with
    the same texts as issues 3 and 4. The four timelines then had no entry from the fork,
    and the new comments created none (all 19 numbers checked).
  - Subscribers to those four issues may have been notified of the mentions while they
    existed (17:56 to about 18:49 UTC, under an hour).
- **Rules check (official rules, Nov 27 version)** (2026-12-07).
  - The README comparison names no other entry: it compares categories (crash-time tools,
    agent-memory tools, BugTrail) and makes no claim about any specific project.
  - Brand: no Relate or Neo4j logo or mascot is used or modified (all images are BugTrail
    screenshots and charts; the logo and favicon are BugTrail's own SVG). No text says
    "official", "endorsed" or "certified". Relate is named only to identify what BugTrail
    is built on, and the Devpost text says BugTrail is not a Relate or Neo4j product.
  - `docs/devpost_submission.md` has the three Section 4 lists: Relate capabilities used,
    third-party tools, AI tools used.

### D45. Video scene 5: what the demo graph says about #6643 (2026-12-09)

- **Checked before captioning the Claude Code take.** In the take, Claude says the indexed
  code (commit 3c7baaa) has no leading-slash guard in `HTTPAdapter.request_url`.
  - That is true: `git show 3c7baaa0:src/requests/adapters.py` has no guard.
  - But the store does **not** predate the #6643 fix. Fix 60389df6 (2024-02-21) is an
    ancestor of 3c7baaa0, and the store has MODIFIED edges from both 60389df6 and
    fd628095 to `request_url`. Upstream fd628095 (2026-05-10, "Preserve leading slashes
    in request path_url") removed the guard and changed the #6643 test to check that
    `//v:h` is kept.
- **So the video says neither "the demo graph already contains the fix" nor "it predates the
  fix".** The scene 5 caption claims only what the take shows: triage finds suspects, and
  next_hop walks the Relate graph from the top suspect to `HTTPAdapter.request_url`, the
  function the real fix changed. `docs/demo_script.md` (scene 5 row and check) and
  `docs/claude_code_demo.md` say so.
- **Edit.** The waiting part is sped up 3×, the answer plays at normal speed, and the last
  frame is held 4 s (14.4 s, answer on screen about 9.5 s). The final cut is 1:58 at 1080p.

### D46. A shorter second video replaces the first in the submission (2026-12-11)

- **Why.** The first cut (1:59) read as a feature walkthrough with long captions. The second
  cut (1:50) tells one story in eight scenes: a bug report, where to look, the past fix, Claude
  Code walking the graph, the bot comment, the benchmark, the end card. One short caption
  per scene and the voice re-recorded scene by scene.
- **Same facts.** 90% [85, 95] with the strict 75% on screen, misses listed, the Claude Code
  take labelled as sped up 3× while waiting, and the bot comment labelled as a real comment on
  a psf/requests fork. Only footage of BugTrail, GitHub and Claude Code; no music.
- **Links.** Devpost, the README and `docs/devpost_submission.md` point to the new video,
  <https://www.youtube.com/watch?v=r5ObL7MrFic>. No file in this repo links to the first cut
  any more; it stays online until the relate-ideas PR text is updated to the new link.
- **Re-upload (same day).** The first upload of the second cut had audible microphone hiss.
  ffmpeg's denoisers (afftdn, anlmdn) lowered it by only 3–5 dB, so the voice-over was
  cleaned offline with DeepFilterNet 3 (hiss −50 dB → silence, voice level unchanged, no word
  trimmed) and the cut re-uploaded: <https://www.youtube.com/watch?v=r5ObL7MrFic>.
  DeepFilterNet and faster-whisper (used to check the timing) are listed with the AI tools.
