# Past-fix memory: design and pre-registration

Status: **pre-registered**. This file was committed before any past-fix ranking was run on
any split. The commit that adds it is the timestamp. Results go to
`docs/past_fix_memory_results.md`. This file is not edited after the dev tuning starts,
except to append the "Deviations" section at the end.

Inspiration: RepoMem (ICLR 2026) reports that memory over a repository's commit history
improves code localization. Here the same idea is built natively on Relate (full-text and
vector indexes over `Commit` nodes, then one `MODIFIED` hop) and measured under the frozen
benchmark's rules.

## 1. What is built

- **Commit indexes.** The existing `Commit` nodes get:
  - `search_text`: the message, plus identifiers split into words;
  - `embedding`: bge-small, the same local model as for functions;
  - `refs`: issue/PR numbers written in the message;
  - `pr`: the trailing `(#N)` of a merge-button title, when there is one.

  Relate gets `FULLTEXT INDEX commit_text` and `VECTOR INDEX commit_embedding`. Only
  messages already in the store are indexed: history is cut at `base_commit`, and the
  upgrade re-runs `assert_no_leakage` on every stored sha. The message is the subject line
  (as stored since Phase 2, at most 300 characters). Bodies are not re-read.
- **Issue/PR links.**
  - They are parsed from the message text only, with no API calls.
  - `#N` is shown as a link to `github.com/<owner>/<repo>/issues/N`. GitHub redirects
    issue numbers to PRs, so the page doesn't have to say which of the two it is.
  - Nothing is linked when the message has no number.
- **Past fixes** (`past_fixes(issue)`):
  1. Hybrid RRF search over the commit indexes, in one Cypher statement. This is the same
     fusion as for functions: BM25 + cosine, `1 / (60 + rank)`.
  2. Take the top C commits.
  3. One `MODIFIED` hop to the production functions they changed.
  4. Each result keeps its path: issue → similar commit → function.
- **Evidence panel, always on.** "Similar past fixes" appears in the triage text, JSON
  (`past_fixes`), the bot comment and the browser. It does not change the ranking.
- **Optional seed source** (the measured part).
  - Each function a similar commit modified gets a seed bonus
    `w · s_c / n_c^β`, where:
    - `s_c` is the commit's RRF score divided by the best commit's;
    - `n_c` is the number of production functions the commit modified;
    - when several commits modify the function, the strongest single contribution is kept
      (max), and its path explains the hit.
  - The bonus is added on top of `hybrid_mentions` exactly like a mention seed:
    `GraphWeights.past_fix = w`, `past_fix_commits = C`, `past_fix_norm = β`.
  - With `w = 0` (the default), nothing runs, and `hybrid_mentions` is byte-for-byte the
    frozen system.

Frozen things that do not change: `data/eval_config.json`, `data/eval_config_p6.json`
(the frozen benchmark's config),
the published runs and their numbers, and the triage default ranking (unless the decision
rule in §5 says otherwise, and then only through a new config file).

## 2. Hypothesis

**H1.** Adding past-fix seeds to `hybrid_mentions` improves **file MRR** (primary) and
**fn R@10** (secondary) on the frozen 150. The improvement is expected to be largest on
`no_symbol` bugs, where the issue names no gold function, class, file or module. There,
mention seeds give nothing, and a similar past fix is the only extra signal.

H0: no difference (paired, same bugs).

## 3. Tuning: dev6 only

- **Split:** `dev6` (68 bugs from repos disjoint from the frozen split; Phase 6 dev set).
  The frozen `fresh` split is not opened for tuning.
- **Base:** `hybrid_mentions` exactly as in the frozen run `runs/20261203-192417-fresh`
  (`data/eval_config_p6.json`): file mode `wtop3`, `mention_fn = 0.5`,
  `mention_file = 0.3`, no expansion, production code only.
- **Grid (24 variants + baseline):**
  - `w` in {0.1, 0.25, 0.5, 1.0};
  - `C` in {3, 5, 10};
  - `β` in {0, 0.5}.
- **Objective:** file MRR + fn MRR (the objective of every earlier tuning). Ties go to the
  smaller `w`, then the smaller `C`, then the smaller `β`.
- **Output:** the chosen values are written to `data/past_fix_config.json`, which is
  committed before the fresh run.
- If no variant beats the baseline on dev6, the best variant is still run once on the 150,
  so the result is reported either way.

## 4. The one run on the frozen 150

- **Command:** `uv run python -m bugtrail.eval.past_fix run`.
- **Variants:**
  - `hybrid_mentions` (frozen config): it must reproduce the frozen numbers
    (file_acc@5 0.7467); otherwise the run is invalid and the reason is reported;
  - `hybrid_mentions + past_fix` (the dev6 choice).
- Run **once**, with no re-run after looking at results. If a crash forces a re-run, the
  results doc says so.
- **Metrics:** file MRR, fn R@10, file_acc@5, and the share of bugs with at least one fixed
  file in the top 5.
- **Statistics:**
  - 95% bootstrap CIs (10,000 resamples, seed fixed);
  - paired differences with bootstrap CIs, wins/ties/losses and a two-sided sign test.
- **Scopes:** all scored bugs, and `no_symbol` / `names_symbol`.
- **Multiple tests:** the four confirmatory tests (file MRR and fn R@10 × {all,
  no_symbol}) are Holm-corrected. Everything else is descriptive.

## 5. Decision rule (fixed now)

- **Win:** the Holm-adjusted p < 0.05 and the paired CI excludes 0, for file MRR on all
  bugs, with a positive difference.
  - The past-fix seeds then become the triage default through
    `data/past_fix_config.json`.
  - Published Phase 6 numbers stay as they are, and the README reports the new run as a
    separate row.
- **Subset-only win:** the only significant win is on the `no_symbol` subset. The README
  says exactly that, and the default does not change.
- **Otherwise:** "no measured win" is written plainly, and past fixes stay an evidence
  panel only (shown, never used for ranking).

Whatever the outcome, the results doc reports every number above, including losses.

## 6. Known limits (stated before the run)

- Subject lines only. Bodies often carry the reasoning but are not stored.
- The vector index is an exact cosine scan in Relate 1.5: fine at about 1,000 commits per
  store.
- Commits that touched more than 50 functions were never stored (mass edits, Phase 2). A
  past fix of that size cannot be found.
- Similar past commits are evidence, not causes. The panel says "similar", never "related
  to this bug".

## 7. Amendments, before the frozen-150 run (2026-12-04, after the dev6 tuning)

Nothing below changes the hypothesis, the grid, the dev6 choice, the confirmatory tests or
the decision rule. It adds secondary analyses and records what was looked at, and when.

### 7.1 Timeline (from `git log` and file times)

| Time (CET) | Event |
|---|---|
| 11:15 | Store probe: commit counts and `#N` refs in three stores (the demo store, one requests eval store, one pytest eval store). No ranking, no gold function. |
| 11:16 | This design doc committed (`28e69ad`). |
| 12:03 | Code committed (`9c3712b`); dev6 tuning started (grid as in §3). |
| 12:06 | **Exploratory look at frozen-150 bugs** on the browser's demo graph (§7.3). |
| 12:16 | dev6 tuning finished: `data/past_fix_config.json`. |

- **The exploratory look came after the pre-registration and after the tuning started.**
  It used the frozen bugs' gold functions, but on a different graph, the demo store (a
  2026 psf/requests), not the per-bug eval stores.
- It could not influence the tuning: dev6 only, grid fixed in §3. It is labelled
  exploratory, and none of its numbers is a result.

### 7.2 dev6 choice

- w = 0.1, C = 5, β = 0.5.
- dev6 objective (file MRR + fn MRR): 1.211 against 1.179 for the baseline.
- That is a small dev gain on 68 bugs, chosen from 24 variants, so some of it is expected to
  be selection noise.

### 7.3 Exploratory: coverage on the browser graph (an upper bound, not a result)

On the demo graph, with commits older than each issue's creation date, 18 of the 37
psf/requests benchmark bugs have any pre-issue commit at all. For 9 of these 18, one of the
3 most similar commits modified a function the real fix changed.

- This is a **coverage upper bound**: the most the panel could point at, if a reader
  followed the right commit. It is not a ranking result.
- #2153 is the clearest case. The frozen ranking did not have the fixed function in its top
  10. The most similar older commit, "Handle socket errors in iter_content", 6 days before
  the issue, modified `Response.iter_content`, the function the fix changed.

**Why only 18 of 37.** This is a limit of our ingestion, and it is stated as one.

- **Window.** The history is the most recent 1,000 commits that touch `.py` files, walked
  back from the snapshot (`DEFAULT_MAX_COMMITS`). For the demo store, that window starts on
  2014-05-26; requests has 3,131 such commits up to the demo commit.
- **What is kept.** 603 commits are kept: they touch at least one function of the
  snapshot, and at most 50 functions.
- **Bugs filed before 2014-05-26** (19 of 37) therefore have no earlier commit in this
  graph.
- **Renames.** Functions are matched by module, class and name, so a function renamed or
  moved since then loses its older history.
- **Message linking does not matter for coverage.** The search uses the message text, and
  `#N` refs are display only.
- **Eval stores differ.** The per-bug eval stores do not have this problem in the same
  way: each one walks 1,000 commits back from that bug's own `base_commit`, so every
  frozen bug has history. Whether that history touches the gold functions is §7.4.

### 7.4 Secondary analyses added before the run

1. **History-covered subgroup.** A bug is *covered* if, in its own eval store (history cut
   at its `base_commit`), at least one gold function has one or more stored commits that
   MODIFIED it (`change_count > 0`). This is decided from the store and the gold patch
   only, before any ranking.
   - For the covered bugs and for their complement: levels with 95% bootstrap CIs, and
     paired differences (CI, W/T/L, sign test) for file MRR and fn R@10.
   - These are **secondary**: unadjusted p, outside the Holm family of §4, which stays the
     four pre-registered tests.
2. **Coverage upper bound on the eval stores.** The share of bugs where one of the top C
   similar commits (C from the dev6 choice) modified a gold function. It is reported as an
   upper bound, not as a result.
3. **The full 150 stays the headline.** The subgroup is reported next to it, never
   instead of it.

### 7.5 dev6 size, sensitivity and how fragile the choice is

**dev6 is 68 bugs**, not 6: "6" is the phase number. The bugs come from 3 repos disjoint
from the frozen split: marshmallow, astroid and fastapi (`data/swebench_dev6.jsonl`).
(Corrected during the frozen run: this sentence first said "6 repos". It was a typo, and
nothing else changed.)

- 60 of the 68 are history-covered (§7.4), so no larger dev set with more pre-issue history
  exists to re-tune on.
- The gain on dev6 rests on few bugs: file MRR W/T/L 6/62/0 against the baseline. Most bugs
  don't move.

Sensitivity: dev objective minus the baseline (1.1794); rows C, columns w.

| norm = 0 | w 0.1 | 0.25 | 0.5 | 1.0 |
|---|---|---|---|---|
| C 3 | −0.013 | −0.064 | −0.055 | −0.137 |
| C 5 | +0.011 | −0.008 | +0.018 | −0.041 |
| C 10 | −0.023 | −0.042 | −0.037 | −0.106 |

| norm = 0.5 | w 0.1 | 0.25 | 0.5 | 1.0 |
|---|---|---|---|---|
| C 3 | −0.002 | −0.029 | −0.050 | −0.097 |
| C 5 | **+0.032** | +0.010 | +0.030 | −0.020 |
| C 10 | +0.023 | +0.020 | +0.014 | −0.025 |

**Choice rule (amended, decided on dev6 only).** Use the centre of a stable plateau, not the
single best point.

- Each point is scored by the mean over itself and its axis-neighbours in the grid (w, C,
  norm).
- The smoothed best is w = 0.1, C = 5, norm = 0.5 (+0.015 smoothed, +0.032 raw), the same
  point the §3 rule picked. Next are (0.1, 10, 0.5) at +0.013 and (0.25, 5, 0.5) at +0.009.
- The plateau is norm = 0.5, C ≥ 5, w ≤ 0.5.

**Fragility.** Stated before the run:

- C = 3 and w = 1.0 hurt in every cell, and norm = 0 is mostly negative.
- The dev gain is about one percentage point of file MRR (+0.015), made by 6 bugs.
- A null result on the frozen 150 is a likely outcome.
