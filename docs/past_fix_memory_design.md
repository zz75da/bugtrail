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
