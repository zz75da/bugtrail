# Test selection results (WP3, frozen 150, one run)

Design pre-registered in [test_selection_design.md](test_selection_design.md) (commit
`3ceebd9`), with weights tuned on dev6 only (`data/test_selection_config.json`:
`co=0.3|hook=0.0|sum3`). The 150 were run once on 4 Dec 2026
(`runs/20261204-094419-testsel-fresh/`, not committed). 0 €.

**Question:** given only the issue, which tests should a developer run? Ground truth comes
from the SWE-bench fix:
- **(b) test-file level, the pre-registered main measurement** (n = 149 of the 150; one bug
  only adds new test files): the test files the fix modified.
- **(a) test level, secondary** (n = 61): the FAIL_TO_PASS tests that already exist in the
  store before the fix.

**Bottom line: no measured win for the graph.** At the test-file level, graph + text fused
is indistinguishable from text search alone at every k, and graph edges alone are
significantly *worse* than text search over tests.

Systems: `graph_top5` = TESTS/CO_CHANGED edges of the top-5 suspects; `bm25_tests` / `vector_tests`
= issue text vs test functions (keywords / embeddings); `fused` = RRF of graph_top5 +
bm25_tests; `graph_oracle` = graph edges of the *gold* functions (an upper bound for edges);
`name_match` = test file named after a suspect's file.

### (b) Test-file level, n = 149 (main) — mean [95% bootstrap CI]

| System | file_recall@1 | file_recall@3 | file_recall@5 | file MRR |
|---|---|---|---|---|
| graph_top5 | 0.42 [0.35, 0.50] | 0.56 [0.48, 0.64] | 0.58 [0.51, 0.66] | 0.51 [0.44, 0.59] |
| bm25_tests | 0.46 [0.38, 0.54] | 0.64 [0.56, 0.71] | 0.71 [0.64, 0.78] | 0.60 [0.53, 0.66] |
| vector_tests | **0.53** [0.45, 0.61] | **0.67** [0.59, 0.74] | 0.72 [0.65, 0.79] | **0.65** [0.58, 0.72] |
| fused | 0.49 [0.41, 0.57] | 0.64 [0.56, 0.72] | **0.75** [0.67, 0.81] | 0.62 [0.55, 0.68] |
| graph_oracle | 0.37 [0.29, 0.45] | 0.40 [0.32, 0.48] | 0.40 [0.32, 0.48] | 0.40 [0.32, 0.48] |
| name_match | 0.25 [0.18, 0.32] | 0.32 [0.25, 0.40] | 0.32 [0.25, 0.40] | 0.31 [0.24, 0.38] |

Paired vs the text baselines (difference [95% CI], sign test; only H1/H2 below are
confirmatory, the rest is uncorrected):

| Comparison | @1 | @3 | @5 | MRR |
|---|---|---|---|---|
| fused − bm25_tests | +0.028 [−0.036, +0.095], p 0.57 | +0.003 [−0.050, +0.057], p 1.00 | +0.034 [−0.013, +0.081], p 0.18 | +0.019 [−0.024, +0.064], p 0.46 |
| fused − vector_tests | −0.039 [−0.101, +0.022], p 0.23 | −0.027 [−0.091, +0.037], p 0.33 | +0.027 [−0.034, +0.087], p 0.52 | −0.033 [−0.081, +0.014], p 0.90 |
| graph_top5 − bm25_tests | −0.039 [−0.113, +0.034], p 0.30 | −0.076 [−0.157, +0.003], p 0.09 | **−0.130** [−0.214, −0.046], p 0.002 | **−0.082** [−0.146, −0.017], p 0.007 |
| graph_top5 − vector_tests | **−0.106** [−0.170, −0.044], p 0.001 | **−0.106** [−0.178, −0.036], p 0.003 | **−0.136** [−0.214, −0.062], p < 0.001 | **−0.134** [−0.190, −0.080], p < 0.001 |

### (a) Test level, n = 61 (secondary)

| System | test_hit@5 | test_hit@10 | test_recall@10 |
|---|---|---|---|
| graph_top5 | 0.20 [0.10, 0.30] | 0.25 [0.15, 0.36] | 0.16 [0.08, 0.24] |
| bm25_tests | 0.26 [0.15, 0.38] | 0.34 [0.23, 0.46] | 0.19 [0.10, 0.28] |
| vector_tests | **0.38** [0.26, 0.49] | **0.44** [0.33, 0.57] | **0.26** [0.17, 0.36] |
| fused | 0.25 [0.15, 0.36] | 0.34 [0.23, 0.46] | 0.21 [0.12, 0.31] |
| graph_oracle | 0.31 [0.20, 0.43] | 0.31 [0.20, 0.43] | 0.24 [0.14, 0.35] |

- fused − bm25_tests: test_hit@10 +0.000 [−0.098, +0.082], p 1.00.
- graph_top5 − vector_tests: test_hit@10 −0.197 [−0.328, −0.066], p 0.012; test_hit@5
  −0.180, p 0.013.
- name_match picks files, not tests, so it has no test-level score.

Reproduce these tables from the saved rows (nothing re-run):
`uv run python -m bugtrail.eval.test_selection detail runs/20261204-094419-testsel-fresh`.

## Pre-registered hypotheses (paired, Holm-corrected)

- **H1 (primary), fused vs bm25_tests, file_recall@3: +0.003 [−0.050, +0.057], W/T/L
  10/129/10, Holm p = 1.00. Not supported.** Adding the graph to text search changed
  nothing on the 150.
- **H2, fused vs vector_tests: −0.027 [−0.091, +0.037], Holm p = 0.65. Not supported.**

On dev6, H1 was +0.19 (p = 0.02). It did not replicate: dev6 was small (68 bugs at test-file
level, tuned on), and the fresh split is dominated by pytest, whose tests are reached as
well by their text as by edges.

## Secondary (no correction)

- graph_top5 vs vector_tests, file_recall@3: −0.106 [−0.178, −0.036], p = 0.003. **Text
  search over tests beats graph edges alone.**
- graph_top5 vs bm25_tests: −0.076 [−0.157, +0.003], p = 0.09.
- graph_top5 vs name_match: +0.239 [+0.134, +0.346], p < 0.001. Edges beat the naive
  "test name contains the function name" heuristic by a wide margin.
- graph_oracle vs graph_top5: −0.164, p < 0.001. Even the gold functions' own TESTS edges
  reach the right test file for only 40% of bugs: our TESTS edges (call-based) miss many
  of the tests that actually check a fix, and the oracle returns tests for only 59% of bugs.

## What this means for the product

- **Pre-registered rule applied:** H1 failed, so `bugtrail triage` keeps graph-only tests to
  run, now with the tuned weights (CO_CHANGED 0.3, hook partners 0), and the README says
  plainly that text search over tests was as good or better.
- The graph's tests are still *explained* ("tests `HTTPAdapter.send` (suspect #3)"), which
  text search can't do; that's the reason to keep them, not accuracy.
- Like the Phase 5b retrieval result, the measured win of the graph is explanation and
  navigation, not ranking.
- Any later change to test selection (for example dropping tests reached only through hub
  functions) is a **post-hoc variant**: tuned on dev only and labelled as such, never a
  replacement of these numbers.

## Post-hoc variant: "specific tests" (D41, dev6 only, not measured on the 150)

After this run, the product's tests to run changed (decision D41). They now:
- drop suspects that more than 20% of all tests cover (hubs such as `requests.api.request`);
- divide a TESTS edge by √(tests covering the suspect);
- add a bonus when the test's name shares words with the issue;
- show 5 tests.

It was tuned on dev6 only (`data/test_selection_specific.json`, 36 variants):
- test_hit@5: 0.40 vs 0.27 for the measured config;
- file_recall@3: 0.50 vs 0.45.

The test-level part of dev6 is only **15 bugs** (6 hits vs 4), and file level 40, so this is
weak evidence and **not a result**. It isn't run on the 150: that would be a second look at
the test set.

## Reproduce

```powershell
uv run python -m bugtrail.eval.test_labels                       # FAIL_TO_PASS labels
uv run python -m bugtrail.eval.test_selection tune                # dev6 only; writes the config
uv run python -m bugtrail.eval.test_selection run --split fresh   # the one fresh run
```
