# WP3 pre-registration: test selection from a bug report

Written and committed **before any test-selection run on the frozen 150**. The tuning run on
dev6 happens first; its chosen configuration is recorded in §6 and in
`data/test_selection_config.json` in the same commit. After that commit, the 150 are run
once with `uv run python -m bugtrail.eval.test_selection run --split fresh`.

## 1. Question

A bug report arrives. Which existing tests should a maintainer (or coding agent) run first?
Does following graph edges from BugTrail's suspects (TESTS, IMPLEMENTS_HOOK, CO_CHANGED)
find them better than searching the test code with the issue text?

This is the place where the graph is used directly. The edges aren't a re-ranking signal
here: they *are* the answer, because the issue text says little about test names.

## 2. Data and ground truth

- **Bugs:** the frozen comparative benchmark, the same 150 fresh bugs as Phases 5b and 6
  (`data/swebench_fresh.jsonl` minus psf__requests-2466, whose fix touches no indexed
  production file; same rule as `run_eval.evaluate`). One Relate store per bug, at its
  `base_commit`, built in Phase 5b (history cut at base_commit, no leakage).
- **Labels:** `data/swebench_test_labels.jsonl`, downloaded from SWE-bench
  (`bugtrail.eval.test_labels`): FAIL_TO_PASS node ids, the PASS_TO_PASS count, and the test
  files that each instance's `test_patch` modifies or adds. Only ids and paths are kept,
  never test code. The query side (issue text, stores) never reads this file.
- **(a) Test level:** FAIL_TO_PASS tests that already exist at base_commit. A node id
  `path::Class::test[param]` maps to the qname `module.Class.test` (parameters dropped). It
  counts as existing when that test function is in the bug's store. Eligible: bugs with at
  least one such test (**61 of 150**; 358 of 734 FAIL_TO_PASS tests exist).
- **(b) Test-file level:** test files that `test_patch` modifies and that exist at
  base_commit. Eligible: bugs with at least one (**149 of 150**; 1 bug only adds new files).
- These counts come from the labels and stores only. No system had been run on the 150
  when they were computed (`test_selection eligibility`).

## 3. Systems

Every system returns a ranked list of test functions (at most 50). Test files are
aggregated from that list with 1/rank scores and the file mode chosen on dev6, the same
mode for every system.

| System | Input | Method |
|---|---|---|
| `graph_top5` (the current triage "tests to run") | top 5 suspects of hybrid_mentions (`data/eval_config.json`, the Toolbox default) | tests linked by TESTS (weight 1), IMPLEMENTS_HOOK (tests of the hook partner) and CO_CHANGED (× min(1, n/3)); score = Σ over suspects of 1/rank × weight (`triage.rank_tests`) |
| `graph_oracle` | the gold functions (from the fix) | same edges, every gold function weighted 1. Upper bound for the graph given perfect localization |
| `bm25_tests` | issue text | Relate full-text index `fn_text`, test functions only |
| `vector_tests` | issue text | cosine between the issue and each test function's text (bge-small-en-v1.5, the store's model; tests have no stored embeddings, so they are embedded at eval time with the same text recipe) |
| `fused` (**primary**, see §5) | both | RRF (k = 60) of `graph_top5` and `bm25_tests` |
| `name_match` (secondary) | top 5 suspects | test files named after the suspects' files (`x.py` → `test_x.py`, `x_test.py`), in suspect order; files only |

Same k for every system at each cut-off.

## 4. Metrics

- Test level (eligible (a)): recall@5, **@10**, @20 of the existing FAIL_TO_PASS tests.
- File level (eligible (b)): recall@1, **@3**, @5 of the modified test files, and MRR of the
  first one found.
- Coverage: share of bugs where the system returns anything.
- Every mean has a 95% percentile bootstrap CI (10,000 resamples, seed 0).

## 5. Hypotheses (primary, Holm-corrected over H1–H2)

- **Primary metric:** test-file recall@3 on the eligible (b) bugs.
- **H1:** `fused` (graph_top5 + bm25_tests, RRF) vs `bm25_tests`: do graph edges add to
  text search?
- **H2:** `fused` vs `vector_tests`.
- Test: two-sided exact sign test on per-bug paired differences (ties dropped), α = 0.05,
  Holm over H1 and H2. Also reported: mean paired difference with a bootstrap CI, and W/T/L.
- **Secondary (descriptive, no correction):** `graph_top5` vs `bm25_tests` and vs
  `vector_tests` (file recall@3: the graph alone); `fused` and `graph_top5` vs `bm25_tests`
  on test hit@10 (eligible (a)); `graph_top5` vs `name_match`; `graph_oracle` vs
  `graph_top5`.
- Test level also reports **hit@10** (at least one existing FAIL_TO_PASS test in the top
  10), because recall@k is capped at k/n when a bug has n ≫ k failing tests (one dev6 bug
  has 762).
- Whatever the outcome, the results are written up in `docs/test_selection_results.md` and
  `docs/results.md`, including a loss or a null.

**Why the primary system changed before the run (dev6 only, never the 150).** The first
draft of this file had `graph_top5` as the primary system. On dev6 (40 bugs at file level)
it lost slightly to `bm25_tests` (file recall@3 0.45 vs 0.50, sign p = 1.0), while `fused`
reached 0.69 (+0.19 over BM25, W/T/L 10/29/1). The graph links tests the issue's words
don't reach, and text search finds tests the graph has no edge to: they are
complementary. The question worth testing on the 150 is therefore whether the graph adds
to text search, not whether it replaces it. This change was made after looking at dev6,
which is what the tuning set is for, and before any test-selection run on the 150.

**Product rule, fixed now:** if H1 passes, `bugtrail triage` builds "tests to run" from
the fused list (graph + BM25 over tests). If it doesn't, triage keeps graph-only tests and
the README reports that text search was as good.

## 6. Tuning (dev6 only)

- **Set:** dev6 (marshmallow, astroid, fastapi). FastAPI's 28 dev6 bugs come from
  SWE-bench's train split, which has no `test_patch` or FAIL_TO_PASS labels, so in practice
  tuning uses the 40 marshmallow + astroid bugs with a modified test file.
- **Grid (16 variants):** CO_CHANGED weight ∈ {0, 0.3, 0.6, 1.0} × IMPLEMENTS_HOOK weight
  ∈ {0, 0.5} × file mode ∈ {max, sum3}; TESTS weight fixed at 1.
- **Rule:** highest `graph_top5` file recall@3; ties go to test recall@10, then to the
  variant with fewer non-zero weights.
- The baselines have nothing to tune except the file mode, which is shared with the graph
  systems.
- **Chosen configuration** (`data/test_selection_config.json`): CO_CHANGED weight **0.3**,
  IMPLEMENTS_HOOK weight **0** (no effect on dev6's repos: the simplicity rule drops it),
  file mode **sum3**; dev6 graph_top5 file recall@3 = 0.448.

### dev6 numbers (68 bugs; (a) 15, (b) 40), chosen configuration

| System | test_hit@10 | file_recall@1 | file_recall@3 | file_recall@5 | returns tests |
|---|---|---|---|---|---|
| graph_oracle | 0.20 | 0.20 | 0.33 | 0.33 | 0.49 |
| graph_top5 | 0.27 | 0.22 | 0.45 | 0.53 | 0.87 |
| bm25_tests | 0.53 | 0.29 | 0.50 | 0.70 | 1.00 |
| vector_tests | 0.53 | 0.24 | 0.49 | 0.58 | 1.00 |
| fused | 0.73 | 0.24 | 0.69 | 0.78 | 1.00 |
| name_match | 0.00 | 0.17 | 0.20 | 0.20 | 0.31 |

The oracle is *below* graph_top5 on dev6: half of the gold functions have no linked test at
all (it returns tests on 49% of bugs), while the top-5 suspects include better-tested
callers.

## 7. What would change our mind

- If `bm25_tests` or `vector_tests` beat `graph_top5`, the README says text search picks
  tests better from the issue alone, and `tests to run` in triage gets a text fallback.
- If `graph_oracle` is high but `graph_top5` isn't, the graph's test links are right and
  localization is the bottleneck: the claim becomes "given the right function, the graph
  finds its tests".
