# Phase 6 results: tool layer, deterministic loop, LangGraph agent (fresh150)

Design and pre-registered hypotheses: [phase6_design.md](phase6_design.md). Decisions
D24–D31: [decisions.md](decisions.md). Store: Relate (one single-file store per bug at its
base commit). Cost: 0.00 EUR (local Ollama only; cap 1 EUR).

**Benchmark.** The 150 bugs (psf/requests, pytest-dev/pytest, pallets/flask) are a **frozen
comparative benchmark**, already scored in Phase 5b. They are not a fresh held-out set any
more: Phase 6 choices were made on dev6 only, but the Phase 5b numbers on these 150 were
known when Phase 6 was designed. One run each, no changes after the runs started.

## 0. Short answer

- **qwen3:4b agent vs deterministic loop (H1, primary):** file MRR +0.055 [+0.010, +0.101],
  34/96/20, sign p = 0.076, Holm p = 0.15: **not significant** under the pre-registered test.
- **No-mention bugs, fn R@10 (H2, primary):** +0.013 [−0.059, +0.087], p = 1.0: no effect.
- **qwen3:8b vs qwen3:4b on no-mention (H3):** fn R@10 −0.055 [−0.150, +0.041], p = 0.13;
  worse on every metric and 1.6× slower.
- **Against plain hybrid_mentions** (one Relate search, no loop): the 4b agent is +0.019
  [−0.021, +0.060] file MRR (no detectable change) at 59 s per bug instead of well under 1 s;
  the deterministic loop is **−0.037 [−0.071, −0.002]**, p = 0.029.
- **Graph navigation:** no trace shows a graph hop moving a gold function up (0 of 150 for
  every agent). No claim that navigation helps ranking is made.

## 1. Pre-registration check

- The frozen configuration (`docs/phase6_design.md` §4 + `data/phase6_frozen.json`) was
  committed as `f767ebd` at 2026-12-03 19:16:23 +01:00 and pushed right after.
- The static run on the 150 started after the push; its run directory
  (`runs/20261203-192417-fresh`) is written at the end of the ~7 min run. The agent run
  directory `runs/p6-fresh` was created at 19:24:27; `runs/p6-fresh-8b` after that run.
- So the configuration was committed before any Phase 6 run on the 150. Nothing in it was
  changed afterwards; all analyses below are post-hoc and labelled as such.

## 2. Agent vs deterministic loop vs hybrid_mentions

Pre-registered report (`run_agent_eval report`, saved as `runs/p6-fresh/final_report.md`).
Frozen choices: deterministic `anchored`/`sum3`, agent-4b `anchored`/`sum3`, agent-8b
`rrf`/`sum3`; 8b only on the no-mention (`no_symbol`) bugs. hybrid_mentions is the static
Phase 6 config (`runs/20261203-192417-fresh`).

**All bugs (n = 150; fn metrics on the 143 with a gold function):**

| System | file_acc@1 | file_acc@5 [95% CI] | file MRR [95% CI] | fn R@10 [95% CI] | fn MRR | s/bug | tool calls/bug | LLM tok/bug |
|---|---|---|---|---|---|---|---|---|
| hybrid_mentions | 0.47 | 0.75 | 0.75 | 0.54 | 0.43 | < 1 | 1 | 0 |
| deterministic | 0.43 | 0.73 [0.66, 0.80] | 0.71 [0.66, 0.77] | 0.54 [0.46, 0.61] | 0.41 | 1.5 | 4.8 | 0 |
| agent-qwen3:4b | 0.49 | 0.77 [0.71, 0.84] | 0.77 [0.71, 0.82] | 0.54 [0.47, 0.62] | 0.49 | 59 | 37.7 | 3,249 |

**Mention bugs (`names_symbol`, n = 79):**

| System | file_acc@1 | file_acc@5 | file MRR | fn R@10 | fn MRR | s/bug | tool calls/bug |
|---|---|---|---|---|---|---|---|
| hybrid_mentions | | 0.86 | 0.88 | 0.71 | | < 1 | 1 |
| deterministic | 0.56 | 0.85 | 0.86 | 0.71 | 0.61 | 2 | 5.5 |
| agent-qwen3:4b | 0.58 | 0.84 | 0.88 | 0.71 | 0.69 | 60 | 37.7 |

**No-mention bugs (`no_symbol`, n = 71):**

| System | file_acc@1 | file_acc@5 | file MRR | fn R@10 | fn MRR | s/bug | tool calls/bug |
|---|---|---|---|---|---|---|---|
| hybrid_mentions | | 0.62 | 0.61 | 0.34 | | < 1 | 1 |
| deterministic | 0.28 | 0.61 | 0.55 | 0.34 | 0.20 | 1 | 3.9 |
| agent-qwen3:4b | 0.38 | 0.70 | 0.65 | 0.35 | 0.27 | 58 | 37.8 |
| agent-qwen3:8b (think off) | 0.32 | 0.65 | 0.60 | 0.30 | 0.22 | 97 | 37.9 |

(hybrid_mentions blanks: not in the split report of the static run; its paired numbers are
in §2.2.)

### 2.1 Pre-registered hypotheses

| Hyp. | comparison | scope | metric | n | diff [95% CI] | W/T/L | sign p | Holm p |
|---|---|---|---|---|---|---|---|---|
| H1 (primary) | 4b − deterministic | all | file MRR | 150 | +0.055 [+0.010, +0.101] | 34/96/20 | 0.076 | 0.152 |
| H2 (primary) | 4b − deterministic | no_symbol | fn R@10 | 68 | +0.013 [−0.059, +0.087] | 5/58/5 | 1.000 | 1.000 |
| H3 | 8b − 4b | no_symbol | fn R@10 | 68 | −0.055 [−0.150, +0.041] | 7/46/15 | 0.134 | |

The bootstrap CI for H1 excludes 0 but the pre-registered test is the sign test with Holm
correction, and that is not significant. Reported as: **a possible file-level gain of the 4b
agent over the deterministic loop, not established.**

**H4 ablation (file mode, deterministic, n = 150):** `sum3` 0.714, `wtop3` 0.691, `max`
0.690. wtop3 − sum3 = −0.023 [−0.043, −0.006], 1/136/13, p = 0.0018. The dev6 choice of
`sum3` for the agent held on the 150.

### 2.2 Paired against hybrid_mentions (post-hoc)

| System | scope | metric | n | diff vs hybrid_mentions [95% CI] | W/T/L | sign p |
|---|---|---|---|---|---|---|
| deterministic | all | file MRR | 150 | −0.037 [−0.071, −0.002] | 16/102/32 | 0.029 |
| deterministic | all | fn R@10 | 143 | +0.000 | 0/143/0 | 1.000 |
| agent-4b | all | file MRR | 150 | +0.019 [−0.021, +0.060] | 28/97/25 | 0.78 |
| agent-4b | all | file_acc@5 | 150 | +0.027 [−0.020, +0.073] | 8/138/4 | 0.39 |
| agent-4b | all | fn R@10 | 143 | +0.006 [−0.033, +0.045] | 7/129/7 | 1.000 |
| agent-4b | no_symbol | file MRR | 71 | +0.041 [−0.032, +0.114] | 20/32/19 | 1.000 |
| agent-4b | no_symbol | file_acc@5 | 71 | +0.085 [+0.000, +0.169] | 8/61/2 | 0.11 |
| agent-4b | no_symbol | fn R@10 | 68 | +0.013 [−0.059, +0.087] | 5/58/5 | 1.000 |
| agent-8b | no_symbol | file MRR | 71 | −0.007 [−0.076, +0.064] | 16/34/21 | 0.51 |
| agent-8b | no_symbol | fn R@10 | 68 | −0.042 [−0.107, +0.023] | 3/54/11 | 0.057 |

- The deterministic loop finds exactly the same gold functions as hybrid_mentions (fn R@10
  identical on all 143 bugs) but ranks files worse. Likely cause (not tested): it re-fuses
  the same Relate results with rank-only RRF and so drops the score gaps hybrid_mentions
  uses for files.
- The 4b agent's only borderline signal is on no-mention bugs at file level (file_acc@5
  +0.085, lower CI bound 0.000). Function recall does not move.

### 2.3 Per-bug change vs hybrid_mentions (post-hoc)

| System | metric | scope | n | improved | degraded | unchanged |
|---|---|---|---|---|---|---|
| deterministic | file MRR | names_symbol | 79 | 4 | 9 | 66 |
| deterministic | file MRR | no_symbol | 71 | 12 | 23 | 36 |
| deterministic | fn R@10 | names_symbol | 75 | 0 | 0 | 75 |
| deterministic | fn R@10 | no_symbol | 68 | 0 | 0 | 68 |
| agent-4b | file MRR | names_symbol | 79 | 8 | 6 | 65 |
| agent-4b | file MRR | no_symbol | 71 | 20 | 19 | 32 |
| agent-4b | fn R@10 | names_symbol | 75 | 2 | 2 | 71 |
| agent-4b | fn R@10 | no_symbol | 68 | 5 | 5 | 58 |
| agent-8b | file MRR | no_symbol | 71 | 16 | 21 | 34 |
| agent-8b | fn R@10 | no_symbol | 68 | 3 | 11 | 54 |

On no-mention bugs the 4b agent changes the file ranking on more than half the bugs (39 of
71), almost evenly in both directions. It reshuffles more than it fixes.

### 2.4 Rescue analysis (post-hoc, from the traces)

hybrid_mentions has **no gold function in its top 10 on 44 bugs**.

| System | bugs in scope | gold function brought into the top 10 | found by |
|---|---|---|---|
| deterministic | 44 | 0 | |
| agent-qwen3:4b | 44 | 5 | LLM keyword search 4, symbol lookup 1 |
| agent-qwen3:8b (no-mention only) | 34 | 2 | LLM keyword search 1, symbol lookup 1 |

None of these rescues came from a graph hop: in each, the gold function was in a search
list the LLM asked for (a keyword query or a symbol name).

**The 34 bugs where the gold function is 1 hop from a hybrid_mentions top-3 hit** (§4):

| System | bugs | best gold rank up / down / same (capped at 10) | rescued by following the hop |
|---|---|---|---|
| deterministic | 34 | 0 / 0 / 34 | 0 |
| agent-qwen3:4b | 34 | 15 / 11 / 8 | **0** |
| agent-qwen3:8b | 12 (no-mention) | 5 / 6 / 1 | **0** |

How "following the hop" was checked: the judge sees each candidate's callers and tests
(from `neighbors`), but neighbours never enter the candidate pool themselves; the only way
the agent can act on a hop is a follow-up query that names the neighbour. A rescue by hop
is counted when a follow-up query names the gold function **and** the gold function is a
CALLS neighbour of a judged candidate. This happened **0 times**. The 4b agent's 15 "up"
moves come from its keyword lists and the judge's re-ordering, and are offset by 11 "down".

**So the traces do not show graph navigation helping.** The agent reads the graph (37.7
tool calls per bug, 30 of them `get_code` / `neighbors`) but does not use it to move a gold
function up.

### 2.5 Time per bug: LLM vs Relate vs the rest

| System | s/bug (median) | LLM s | Relate s (est.) | rest s | LLM calls | tool calls | Relate queries |
|---|---|---|---|---|---|---|---|
| deterministic | 1.5 (1.0) | 0.0 | 0.06 | 1.4 | 0 | 4.8 | 8 |
| agent-qwen3:4b | 59.1 (59.0) | 56.1 | 0.12 | 2.9 | 2.0 | 37.7 | 56 |
| agent-qwen3:8b | 96.8 (95.9) | 95.4 | 0.12 | 1.3 | 2.0 | 37.9 | 55 |

- **LLM** time is measured per call (Ollama, local GPU). It is 95–99% of the agent's time.
- **Relate** time is estimated by replaying the recorded tool calls of 20 bugs per system
  in-process with a counting wrapper around the Relate connection
  (`agent_analysis --replay 20`). Per call: `search_code` 27–56 ms (95–97% of it inside
  Relate: BM25 + vector + fusion), `find_symbol` 4–8 ms, `get_code` 0.2 ms, `neighbors`
  0.6 ms (2 Relate queries).
- **Rest** = total − LLM − Relate: MCP transport (stdio JSON-RPC to `bugtrail-mcp`),
  opening the bug's store, query embedding, Python. Not split further. Over MCP the
  deterministic loop's 4.8 calls take 1.5 s; the same calls in-process take ~0.09 s.

Relate is not the bottleneck for any configuration: ~0.1 s per bug.

## 3. Static strategies: Phase 6 config vs the Phase 5b config, same 150 bugs

Phase 6 static config (`data/eval_config_p6.json`, tuned on dev6, with the D23
`production_only` filter):

| Strategy | file_acc@1 | file_acc@5 | file MRR | fn R@5 | fn R@10 | fn MRR |
|---|---|---|---|---|---|---|
| bm25 | 0.41 | 0.71 | 0.71 | 0.41 | 0.55 | 0.40 |
| vector | 0.44 | 0.64 | 0.69 | 0.34 | 0.43 | 0.37 |
| hybrid | 0.45 | 0.76 | 0.73 | 0.39 | 0.52 | 0.42 |
| hybrid_mentions | 0.47 | 0.75 | 0.75 | 0.42 | 0.54 | 0.43 |
| hybrid_graph | 0.47 | 0.75 | 0.75 | 0.43 | 0.54 | 0.44 |

Paired difference Phase 6 minus Phase 5b (`565a683` config, `runs/20261203-081558-fresh`),
file MRR, bootstrap 95% CI, exact sign test (full table:
[phase6_compare_5b.md](phase6_compare_5b.md)):

| Strategy | 5b | p6 | p6 − 5b [95% CI] | W/T/L | sign p | reading |
|---|---|---|---|---|---|---|
| bm25 | 0.708 | 0.709 | +0.001 [−0.005, +0.010] | 7/139/4 | 0.55 | no change |
| vector | 0.692 | 0.694 | +0.001 [−0.001, +0.004] | 8/139/3 | 0.23 | no change |
| hybrid | 0.666 | 0.725 | **+0.059 [+0.020, +0.099]** | 46/89/15 | < 0.001 | gain |
| hybrid_mentions | 0.769 | 0.751 | −0.018 [−0.039, +0.002] | 10/128/12 | 0.83 | no detectable change (CI includes 0, p = 0.83) |
| hybrid_graph | 0.768 | 0.753 | −0.015 [−0.037, +0.007] | 10/129/11 | 1.00 | no detectable change |

file_acc@5 and fn R@10 move by ≤ 0.02 for every strategy.

**What changed between the two configs:**
1. *Scoring* (re-tuned on dev6): file mode hybrid `max` → `wtop3`, hybrid_mentions `sum3`
   → `wtop3` with mention_fn 1.0 → 0.5, hybrid_graph `sum3` → `wtop3` with alpha 0.5 → 0.25.
2. *D23 filter* (`production_only`): hits in test files are dropped.

**Each change alone** (two extra static runs on the same 150, after the GPU runs; analysis
only, nothing re-tuned):
- *D23 alone* = 5b scoring + `production_only` (`runs/20261204-005741-fresh`);
- *scoring alone* = p6 scoring without `production_only` (`runs/20261204-010530-fresh`).

| Strategy | total p6 − 5b | scoring alone | D23 alone |
|---|---|---|---|
| bm25 | +0.001 | +0.000 (identical) | +0.001 [−0.005, +0.010] |
| vector | +0.001 | +0.000 (identical) | +0.001 [−0.001, +0.004] |
| hybrid | +0.059 [+0.020, +0.099] | **+0.058 [+0.019, +0.097]**, 44/91/15 | +0.006 [+0.001, +0.014], 10/140/0 |
| hybrid_mentions | −0.018 [−0.039, +0.002] | −0.022 [−0.044, −0.001], 5/132/13, p = 0.10 | +0.001 [+0.000, +0.002] |
| hybrid_graph | −0.015 [−0.037, +0.007] | −0.019 [−0.043, +0.003], p = 0.12 | +0.002 [+0.000, +0.003] |

- **hybrid +0.06 is the scoring change** (`max` → `wtop3` file aggregation, the same lesson
  as Phase 5b's `max` vs `sum3`). D23 adds a small, consistent +0.006 (no bug got worse).
- **hybrid_mentions −0.02 is also the scoring change** (`sum3` → `wtop3` and a lower mention
  weight, picked on dev6). Alone it is −0.022 with the bootstrap CI just below 0 but a sign
  test p = 0.10; with D23 on top, the total is no detectable change (CI includes 0,
  p = 0.83). D23 itself is neutral-to-positive: it never degrades a bug's file MRR on the
  three hybrids, and on bm25 / vector it moves a handful of bugs both ways (net +0.001).
- The dev6 tuning did not transfer to the mention-aware strategies: it was chosen on dev6
  bugs from other repositories, and the frozen benchmark prefers the Phase 5b `sum3`.
  Not acted on (no re-tuning on the 150).

## 4. Role of the graph: explanation and navigation, not ranking

Graph edges for ranking are closed (Phase 5b: hybrid_graph vs hybrid_mentions −0.001 file
MRR; Phase 6: +0.002 [−0.011, +0.016], 7/139/4). No more work on them.

What the graph is for in BugTrail:
- **Explanation.** Each result carries the path that produced it, and `explain_path`
  returns the typed path between two functions (text + Mermaid).
- **Navigation for a reader or an agent.** `neighbors`, `trace_test`, `co_changed` let a
  developer or an agent (ours, or Claude Code over MCP in Phase 7) step from where search
  lands to adjacent code. §2.4 shows our small local agents did not turn that into better
  rankings; whether a stronger agent does is a Phase 7 question, not a result.

How close the gold function is to search results on the 150 (hybrid_mentions, typed edges
CALLS / TESTS / CO_CHANGED / IMPLEMENTS_HOOK, undirected, ≤ 2 hops from any top-3 hit):

| Bugs with a gold function (143) | n |
|---|---|
| gold function already ranked 1st | 44 |
| not 1st, but 1 hop from a top-3 hit | 34 |
| not 1st, 2 hops from a top-3 hit | 20 |
| not within 2 hops | 45 |

One hop is a short, explainable step; two hops from three seeds already reach a large
neighbourhood, so reachability alone is not a ranking signal (consistent with the null
ranking result).

**Evidence-path examples (base-commit Relate stores, history before the fix only):**

All three are no-mention bugs where hybrid_mentions does **not** have the gold function
anywhere in its top 10:

1. *psf__requests-2193*. Search ranks `HTTPAdapter.get_connection` 2nd; the fix is in
   `HTTPAdapter.send`, which history says changes together with it (one hop):
   `requests.adapters.HTTPAdapter.get_connection -[CO_CHANGED]- requests.adapters.HTTPAdapter.send`.
2. *pytest-dev__pytest-11041*. Search ranks `AssertionRewriter.variable` 3rd; one of the
   gold functions, `visit_BoolOp`, calls it (one hop):
   `_pytest.assertion.rewrite.AssertionRewriter.visit_BoolOp -[CALLS]-> _pytest.assertion.rewrite.AssertionRewriter.variable`.
3. *psf__requests-1921*. From `Session.__init__` (2nd) to the gold `merge_setting` in two
   typed hops, history then call graph:
   `requests.sessions.Session.__init__ -[CO_CHANGED]- requests.utils.to_key_val_list <-[CALLS]- requests.sessions.merge_setting`.

These show what the graph adds for a reader: a short, typed reason to open the next
function. They do not show that a ranker or our agents can pick that neighbour out of the
rest (§2.4: 0 hop rescues).

(CO_CHANGED edges come only from commits before each bug's base commit: Phase 3 leakage
guard.)

## 5. Go / no-go

- **Deterministic loop: no-go as a ranking step.** It finds the same functions as one
  hybrid_mentions call and ranks files worse (−0.037, p = 0.029). Keep the code: it is the
  agent graph with an LLM-free brain, the CI test for the tool layer and MCP server, and the
  baseline the agent is measured against. The no-LLM default answer is hybrid_mentions.
- **qwen3:4b agent: keep as an opt-in local mode, not the default.** Best raw numbers
  (file MRR 0.77, file_acc@5 0.77; on no-mention bugs file_acc@5 0.70 vs 0.62), but no
  difference vs hybrid_mentions is established, fn recall is unchanged, and it costs ~59 s
  per bug on a laptop GPU.
- **qwen3:8b: drop.** Worse than 4b on every no-mention metric (fn R@10 −0.055) and 1.6×
  slower, with thinking already off (D30).
- **Phase 7:** serve hybrid_mentions + the graph tools over MCP and let Claude Code be the
  agent; the graph's role is explanation and navigation, measured by use, not by MRR.

## 6. Open questions

- Would a stronger model (Claude via MCP) use `neighbors` / `co_changed` to move a gold
  function up? The 34 one-hop bugs are the natural test set; it would need a new
  pre-registration because the 150 are now used twice.
- Why does the deterministic loop lose file MRR against the same Relate results? Probably
  RRF over ranks drops score gaps; checkable on dev6 only.
- MCP overhead (~1.4 s for 5 calls) dominates the no-LLM path: store opening per bug or
  transport? Matters for Phase 7 latency.
- The dev6-tuned scoring transferred to hybrid (+0.058) but not to hybrid_mentions
  (−0.022). dev6 comes from other repositories; a per-repo tuning set may be needed.
