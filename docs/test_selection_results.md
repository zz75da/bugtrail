# Test selection results (WP3, frozen 150, one run)

Design pre-registered in [test_selection_design.md](test_selection_design.md) (commit
`3ceebd9`), with weights tuned on dev6 only (`data/test_selection_config.json`:
`co=0.3|hook=0.0|sum3`). The 150 were run once on 4 Dec 2026
(`runs/20261204-094419-testsel-fresh/`, not committed). 0 €.

**Question:** given only the issue, which tests should a developer run? Ground truth comes
from the SWE-bench fix: the FAIL_TO_PASS tests (test level, 61 bugs whose failing tests
already exist in the store) and the test files the fix modified or added (test-file level,
149 bugs).

| System | test_hit@10 | test_recall@10 | file_recall@3 [95% CI] | file_recall@5 | file MRR |
|---|---|---|---|---|---|
| graph_top5 (TESTS/CO_CHANGED edges of the top-5 suspects) | 0.25 | 0.16 | 0.56 [0.48, 0.64] | 0.58 | 0.51 |
| bm25_tests (issue text vs test functions) | 0.34 | 0.19 | 0.64 [0.56, 0.71] | 0.71 | 0.60 |
| vector_tests (embedding of the issue vs tests) | **0.44** | **0.26** | **0.67** [0.59, 0.74] | 0.72 | **0.65** |
| fused (RRF of graph_top5 + bm25_tests) | 0.34 | 0.21 | 0.64 [0.56, 0.72] | **0.75** | 0.62 |
| graph_oracle (graph edges of the *gold* functions) | 0.31 | 0.24 | 0.40 [0.32, 0.48] | 0.40 | 0.40 |
| name_match (test name contains a suspect's name) | 0.00 | 0.00 | 0.32 [0.25, 0.40] | 0.32 | 0.31 |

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

## Reproduce

```powershell
uv run python -m bugtrail.eval.test_labels                       # FAIL_TO_PASS labels
uv run python -m bugtrail.eval.test_selection tune                # dev6 only; writes the config
uv run python -m bugtrail.eval.test_selection run --split fresh   # the one fresh run
```
