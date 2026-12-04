# BugTrail retrieval results: Phase 5b (current, clean)

**Test set:** 150 fresh SWE-bench bugs from psf/requests (37), pytest-dev/pytest (102) and
pallets/flask (11), none of them seen during development. One more bug was skipped because its
fix touches no indexable production file.
- Source: every requests, pytest and flask instance of SWE-bench Verified, Lite and the full
  test set that wasn't in the 23-bug tuning split (decision D19).
- All weights and file-aggregation modes were picked on the tuning split only
  (`data/eval_config.json`), and fresh was run once. Cost: 0 € (`--llm none`).
- Run folder: `runs/20261203-081558-fresh/` (not committed).
- Earlier, smaller results: `docs/results_v1.md` and `docs/results_v2.md` (15 test bugs).

## Phase 6 update (4 Dec 2026): agents on the same 150

Full report: [phase6_results.md](phase6_results.md). The 150 are now a frozen comparative
benchmark (scored here in Phase 5b, then once more in Phase 6 with a pre-registered config).

| System (Phase 6 config) | file_acc@5 | file MRR | fn R@10 | s/bug |
|---|---|---|---|---|
| hybrid_mentions (one Relate search) | 0.75 | 0.75 | 0.54 | < 1 |
| deterministic loop (same tools, no LLM) | 0.73 | 0.71 | 0.54 | 1.5 |
| LangGraph agent, qwen3:4b | 0.77 | 0.77 | 0.54 | 59 |
| LangGraph agent, qwen3:8b (no-mention bugs only, n = 71) | 0.65 | 0.60 | 0.30 | 97 |

- Neither pre-registered primary hypothesis passed (4b vs deterministic: file MRR +0.055,
  Holm p = 0.15). The 4b agent vs hybrid_mentions: +0.019 [−0.021, +0.060], no detectable
  change.
- The agents never used a graph hop to move a gold function up (0 of 150).
- The D23 test-helper bug below is fixed in Phase 6 (`production_only`, D27): neutral to
  slightly positive (hybrid +0.006).

## Phase 7 WP3 (4 Dec 2026): test selection on the same 150

Full report: [test_selection_results.md](test_selection_results.md). **No measured win for
the graph.** Pre-registered main measurement (test-file level, n = 149), H1 graph + BM25
fused vs BM25 over tests, right test file in the top 3: +0.003 [−0.050, +0.057], Holm
p = 1.00; no k (1, 3, 5) or MRR shows a significant difference. Vector search over test
functions was best (0.67 [0.59, 0.74]); graph edges alone reached 0.56 [0.48, 0.64] and were
significantly worse (−0.106, p = 0.003). They beat the "test file named after the function's
file" heuristic by +0.24. Test level (n = 61, secondary): same picture. Tests in
`bugtrail triage` stay graph-based for their explanation, not their accuracy.

## Phase 7 (4 Dec 2026): past-fix memory on the same 150, the last experiment

Full report: [past_fix_memory_results.md](past_fix_memory_results.md). Similar past commits
(FULLTEXT + VECTOR over commit messages, then MODIFIED) were added as seeds to the frozen
`hybrid_mentions`.

- Result on file MRR: **+0.006 [−0.008, +0.022]**, Holm p = 0.58, not significant.
  Pre-issue-history subgroup (134): +0.006 [−0.010, +0.023].
- So past fixes are an evidence panel only. Coverage upper bound: for 58 of 150 bugs, one
  of the 5 most similar past commits modified a gold function.
- Secondary line from the frozen outputs (nothing re-run): **at least one fixed file in
  top 5: 0.90 [0.85, 0.95]**, next to the strict all-fixed-files metric, 0.75 [0.67, 0.81].

![results](img/results_fresh.png)

## Bottom line

1. **Graph edges do not improve ranking.** `hybrid_graph` vs `hybrid_mentions` (the same
   system without edge expansion), paired on the same 150 bugs:
   - file MRR −0.001 [−0.016, +0.013];
   - function Recall@10 +0.011 [−0.012, +0.036], sign test p = 0.45.

   With the tuned weights, only **1 of the 1,500 top-10 hits** gets its best evidence path
   from a CALLS / TESTS / CO_CHANGED / IMPLEMENTS_HOOK edge. The edges barely move the ranking.
2. **The visible gain over hybrid (+0.10 file MRR) is mostly not the graph.** It is
   significant (p < 0.001), but a diagnostic ablation (below) shows it splits into two parts:
   - **file aggregation:** `sum3` instead of `max` gives +0.079 [+0.039, +0.119], p < 0.001;
   - **mention seeds** (exact graph lookup of names in the issue) on top: +0.023
     [−0.005, +0.053], p = 0.06. That's a small, borderline effect.

   Tuning picked `max` for plain hybrid (by a small margin on 23 bugs), which is why hybrid
   looks worse here than `bm25` on file MRR.
3. **So the graph's value in BugTrail is explanation, not ranking.**
   - Every hit carries a typed evidence path. For example:
     ``query -[mentions `_validate_key`]-> flask.cli._validate_key`` or
     `query -[bm25#2+vector#27]-> ...`.
   - The graph answers the follow-up questions a developer asks after the ranking: who calls
     this, which tests cover it, what changed with it recently, which plugin implements this
     hook. That's the main graph story going into Phase 6 (MCP tools and the agent).
4. Fused retrieval is solid: **all** fixed files are in the top 5 for **74%** of fresh bugs
   [67%, 81%] (`file_acc@5`, strict: 40 of the 150 fixes touch several files). In the
   frozen Phase 6 run, at least one fixed file is in the top 5 for 90% [85%, 95%]. Most of
   the remaining gap is in issues that don't name the code (below).

## Main table (fresh split, n = 150)

| Strategy | file_acc@1 | file_acc@5 | file_mrr | fn_recall@5 | fn_recall@10 | fn_mrr | latency (ms) | LLM tokens | €/query |
|---|---|---|---|---|---|---|---|---|---|
| bm25 | 0.40 | 0.71 | 0.71 | 0.41 | 0.55 | 0.39 | 107 | 0 | 0.00 |
| vector | 0.44 | 0.65 | 0.69 | 0.34 | 0.43 | 0.36 | 134 | 0 | 0.00 |
| hybrid | 0.39 | 0.74 | 0.67 | 0.38 | 0.51 | 0.41 | 125 | 0 | 0.00 |
| hybrid_mentions | 0.50 | 0.74 | 0.77 | 0.42 | 0.54 | 0.41 | 235 | 0 | 0.00 |
| hybrid_graph | 0.50 | 0.74 | 0.77 | 0.44 | 0.55 | 0.43 | 317 | 0 | 0.00 |

File modes (picked on tune): `max` for hybrid, `sum3` for all the others.
`hybrid_graph` weights: alpha 0.5, combine `max`, mention_fn 1.0, mention_file 0.3.

### 95% bootstrap confidence intervals (percentile, 10,000 resamples)

| Strategy | file_acc@5 | file_mrr | fn_recall@10 |
|---|---|---|---|
| bm25 | 0.71 [0.64, 0.79] | 0.71 [0.65, 0.76] | 0.55 [0.48, 0.62] |
| vector | 0.65 [0.57, 0.73] | 0.69 [0.63, 0.75] | 0.43 [0.36, 0.50] |
| hybrid | 0.74 [0.67, 0.81] | 0.67 [0.61, 0.72] | 0.51 [0.44, 0.59] |
| hybrid_mentions | 0.74 [0.67, 0.81] | 0.77 [0.71, 0.82] | 0.54 [0.47, 0.61] |
| hybrid_graph | 0.74 [0.67, 0.81] | 0.77 [0.71, 0.82] | 0.55 [0.48, 0.62] |

### Paired comparisons (same 150 bugs; difference = second minus first)

| Comparison | metric | mean diff [95% CI] | W / T / L | sign test p |
|---|---|---|---|---|
| hybrid_graph vs hybrid | file_mrr | +0.101 [+0.058, +0.145] | 53 / 84 / 13 | < 0.001 |
| hybrid_graph vs hybrid | file_acc@5 | +0.000 [−0.033, +0.040] | 4 / 142 / 4 | 1.00 |
| hybrid_graph vs hybrid | fn_recall@10 | +0.039 [+0.003, +0.078] | 12 / 127 / 4 | 0.077 |
| hybrid_mentions vs hybrid | file_mrr | +0.102 [+0.059, +0.147] | 49 / 86 / 15 | < 0.001 |
| hybrid_mentions vs hybrid | fn_recall@10 | +0.027 [−0.002, +0.061] | 9 / 130 / 4 | 0.27 |
| **hybrid_graph vs hybrid_mentions** (edges only) | file_mrr | −0.001 [−0.016, +0.013] | 7 / 138 / 5 | 0.77 |
| **hybrid_graph vs hybrid_mentions** (edges only) | file_acc@5 | +0.000 | 0 / 150 / 0 | 1.00 |
| **hybrid_graph vs hybrid_mentions** (edges only) | fn_recall@10 | +0.011 [−0.012, +0.036] | 5 / 136 / 2 | 0.45 |

Fn Recall@10 is paired over the 143 bugs whose fix changes at least one existing function.
The table per question type is in the run's `results.md`; the next section summarizes it.

### Diagnostic ablation: file aggregation vs mentions (run after the fresh run)

`src/bugtrail/eval/ablate_mode.py`. This only explains the table above: nothing was re-tuned
and no config changed.

| Comparison | file_mrr | file_acc@1 |
|---|---|---|
| hybrid `sum3` vs hybrid `max` | +0.079 [+0.039, +0.119], p < 0.001 | +0.073 [+0.013, +0.133], p = 0.035 |
| hybrid_mentions `sum3` vs hybrid `sum3` | +0.023 [−0.005, +0.053], p = 0.061 | +0.040 [+0.000, +0.080], p = 0.11 |
| hybrid_mentions `max` vs hybrid `max` | −0.009 [−0.048, +0.030], p = 1.00 | −0.027 [−0.080, +0.027], p = 0.45 |

Mention seeds help only when file scores add up over several functions (`sum3`). With `max`
they don't help. A likely reason, not verified: under `max` one strong mention seed in a
*wrong* file ranks that file first, while `sum3` needs several hits to agree.

## By question type: does the issue name the code?

`names_symbol` means the issue text contains a distinctive gold function name, its class, the
gold file's name or its dotted module (D21). Values are means with 95% CIs.

| Strategy | type | n | file_acc@5 | file_mrr | fn_recall@10 |
|---|---|---|---|---|---|
| bm25 | names_symbol | 79 | 0.81 [0.72, 0.90] | 0.86 [0.80, 0.92] | 0.80 [0.72, 0.87] |
| bm25 | no_symbol | 71 | 0.61 [0.49, 0.72] | 0.54 [0.45, 0.62] | 0.27 [0.18, 0.37] |
| hybrid | names_symbol | 79 | 0.85 [0.76, 0.92] | 0.79 [0.72, 0.86] | 0.70 [0.61, 0.79] |
| hybrid | no_symbol | 71 | 0.62 [0.51, 0.73] | 0.53 [0.44, 0.61] | 0.31 [0.22, 0.41] |
| hybrid_graph | names_symbol | 79 | 0.86 [0.78, 0.94] | 0.90 [0.84, 0.95] | 0.73 [0.65, 0.82] |
| hybrid_graph | no_symbol | 71 | 0.61 [0.49, 0.72] | 0.62 [0.53, 0.71] | 0.35 [0.26, 0.46] |

- When the issue names the code, every strategy does well. bm25 alone reaches 0.80 Fn Recall@10.
- When it doesn't, function recall drops to about 0.3 for every strategy, and the graph
  doesn't rescue it. This is where an agent that reads code and follows the graph (Phase 6)
  has room to help.

## By repo and source (mean, no CI: small groups)

| Group | n | hybrid acc@5 / MRR | hybrid_graph acc@5 / MRR | bm25 acc@5 / MRR |
|---|---|---|---|---|
| requests | 37 | 0.81 / 0.66 | 0.81 / 0.82 | 0.81 / 0.66 |
| pytest | 102 | 0.70 / 0.66 | 0.71 / 0.74 | 0.68 / 0.71 |
| flask (not in tune at all) | 11 | 0.91 / 0.75 | 0.82 / 0.88 | 0.73 / 0.84 |
| Verified + Lite | 28 | 0.89 / 0.65 | 0.93 / 0.78 | 0.89 / 0.72 |
| full SWE-bench only | 122 | 0.70 / 0.67 | 0.70 / 0.76 | 0.67 / 0.71 |

The curated Verified/Lite bugs are easier, as expected (clearer issues). Flask, a repo that
was never tuned on, behaves like the others.

## Known issue found in this run (not fixed, by protocol)

- **The bug:** functions in test files that aren't tests themselves (fixtures, helpers such
  as `tests/test_apps/cliapp/factory.py::create_app`) have `is_test = false`, so they can be
  returned.
- **Why it matters:** gold never contains a test file, so these hits are pure noise. Share of
  top-5 file slots: hybrid 7.1% (44 bugs), hybrid_graph 4.9%, bm25 2.1%.
- **Why not fixed here:** fixing it now would mean changing the system after looking at the
  clean set, which is the D15 situation. It's logged as the first item for the next phase,
  where it will be fixed and measured on the tuning split, with fresh re-run and labelled v2.

## Reproduce

```
uv run invoke eval-prepare                              # clones + 174 stores at base_commit
uv run python -m bugtrail.eval.run_eval tune             # tune split -> data/eval_config.json
uv run python -m bugtrail.eval.run_eval run --split fresh
uv run python -m bugtrail.eval.ablate_mode               # diagnostic only
```
