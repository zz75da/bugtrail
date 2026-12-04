# Past-fix memory: results (the one run on the frozen 150)

Pre-registration: [past_fix_memory_design.md](past_fix_memory_design.md). Committed before
any run (`28e69ad`), with amendments before the frozen run (`0e098a7`, §7).

- **Run:** `runs/20261204-134041-pastfix-fresh/` (not committed). Run once, with no re-run.
- **Config:** chosen on dev6 (68 bugs): w = 0.1, C = 5, norm = 0.5
  (`data/past_fix_config.json`).
- **Base:** the frozen `hybrid_mentions` (`data/eval_config_p6.json`).
- **Baseline check:** it reproduces the published frozen numbers exactly: all fixed files
  in top 5 0.747, file MRR 0.751, at least one fixed file in top 5 0.900.
- 0 €, no LLM.

## Outcome: positive but not significant, so "a hint, not a result"

| Pre-registered test (Holm family) | + past fixes minus base [95% CI] | W / T / L | p | p (Holm) |
|---|---|---|---|---|
| **all 150, file MRR** (primary) | **+0.006 [−0.008, +0.022]** | 9 / 138 / 3 | 0.146 | 0.584 |
| all 150, fn recall@10 | +0.005 [+0.000, +0.012] | 3 / 140 / 0 | 0.250 | 0.584 |
| no_symbol (n = 71), file MRR | +0.007 [−0.015, +0.027] | 7 / 62 / 2 | 0.180 | 0.584 |
| no_symbol (n = 71), fn recall@10 | +0.004 [+0.000, +0.011] | 1 / 67 / 0 | 1.000 | 1.000 |

- No confirmatory test passes. By the decision rule (§5), **past fixes stay an evidence
  panel only**: they are shown in triage, the bot comment and the browser, and they are
  never used for ranking.
- `data/eval_config*.json` and the triage default are unchanged.

## Full 150 and the pre-issue-history subgroup (secondary, §7.4)

*Covered* means a gold function has at least one stored commit that modified it, in the
bug's own store (history cut at its base commit). That is 134 of 150 bugs.

| Scope | Metric | hybrid_mentions | + past fixes | Paired diff [95% CI]; W/T/L; sign p |
|---|---|---|---|---|
| all 150 | file MRR | 0.751 [0.696, 0.805] | 0.757 [0.703, 0.811] | +0.006 [−0.008, +0.022]; 9/138/3; 0.146 |
| all 150 | fn recall@10 | 0.537 [0.464, 0.610] | 0.542 [0.469, 0.615] | +0.005 [+0.000, +0.012]; 3/140/0; 0.250 |
| all 150 | at least one fixed file in top 5 | 0.900 [0.847, 0.947] | 0.907 [0.860, 0.953] | +0.007 [+0.000, +0.020]; 1/149/0; 1.000 |
| all 150 | all fixed files in top 5 | 0.747 [0.673, 0.813] | 0.747 [0.673, 0.813] | +0.000; 0/150/0 |
| covered (134) | file MRR | 0.771 [0.713, 0.825] | 0.777 [0.720, 0.830] | +0.006 [−0.010, +0.023]; 8/123/3; 0.227 |
| covered (134) | fn recall@10 | 0.536 [0.461, 0.610] | 0.542 [0.467, 0.615] | +0.006 [+0.000, +0.013]; 3/131/0; 0.250 |
| not covered (16) | file MRR | 0.586 [0.373, 0.792] | 0.596 [0.385, 0.802] | +0.010 [+0.000, +0.031]; 1/15/0; 1.000 |
| not covered (16) | fn recall@10 (n = 9) | 0.556 [0.222, 0.889] | 0.556 [0.222, 0.889] | +0.000; 0/9/0 |

**The covered subgroup is no different from the full set.**

- Almost every bug has some history on its gold function, so "covered" splits off only 16
  bugs.
- What matters is whether a *similar* commit touched the gold function.
- That happens for **58 of 150** bugs (top 5 similar commits). This is a **coverage upper
  bound**: what the panel could point at, not what the ranking achieved.

**Recovery count** (descriptive):

| What changed in the top 10 | Count |
|---|---|
| Bugs where no gold function was in base's top 10 and past fixes brought one in | **0** |
| Bugs where base had a gold function in the top 10 and past fixes lost it | **0** |
| Extra gold functions entering the top 10 (all in bugs that already had one there) | 4 (flask-4074, requests-1713, requests-1776, pytest-5840) |
| Gold functions leaving the top 10 | 1 (flask-4074, swapped for another gold function) |
| Bugs where the best gold function's rank moved within the top 10 | 23 (11 up, 12 down) |

So at this weight the seeds reorder near the top. They rescue no bug that search missed.

**Exploratory only, not a finding.** Function MRR on no_symbol bugs was +0.034 [+0.008,
+0.066], W/T/L 13/51/4, unadjusted p = 0.049.

- It was not a pre-registered confirmatory test.
- It is one of about 30 comparisons in the run's tables, so a p near 0.05 is expected by
  chance.
- On names_symbol bugs the same metric is −0.013 [−0.047, +0.018].

Full tables (every metric × scope): the run's `results.md`.

## Worked example: psf__requests-2153 ("Uncaught socket.timeout during post")

- **The fix** changes `requests.models.Response.iter_content` (in `requests/models.py`).
  The frozen ranking has it nowhere in the top 10; its file ranks #4.
- **In the bug's own store** (history cut at its base commit):
  - the 4th of the 5 most similar older commits is "Handle socket errors in iter_content"
    (9eab9f74, 2014-07-24), which **modified `Response.iter_content`**;
  - so this bug is in the 58-bug coverage upper bound.
- **Dates, checked on 2026-12-04 (after the run):**
  - SWE-bench's `created_at` (2014-07-30) is when the fix PR #2153 was opened. The PR
    says "closes #2045".
  - Issue #2045 was filed on **2014-05-16**, ten weeks before 9eab9f74.
  - So the commit was made while the issue was open, on the function the final fix changed.
    It is in the bug's store because the store stops at the PR's base commit, as SWE-bench
    defines the task. A triager on the day of the report could not have seen it.
  - On the demo graph cut at 2014-05-16 the panel is empty, because that graph's history
    starts on 2014-05-26.
  - **The same holds for the whole run:** the eval stores (and the 58-bug upper bound) can
    contain commits made between a report and its fix PR. The ranking code is in the same
    position (it sees code at the PR's base commit), which is standard for SWE-bench. It
    doesn't change the decision: the seeds stay off either way.
- **The seed weight chosen on dev (0.1) is too small to lift `iter_content` into the top
  10.** The ranking didn't change for this bug.
- **The panel is where it helps.** A reader of the triage sees issue → "Handle socket
  errors in iter_content" → MODIFIED → `Response.iter_content`. The browser demo uses this
  bug as "a case where past fixes found what search missed" (same commit, same function,
  on the demo graph, cut at the fix PR's date, labelled as such).

## Protocol notes

- An exploratory look at frozen-bug coverage on the browser graph happened at 12:06. It
  came after the pre-registration and while the dev tuning ran, and it used a different
  graph (design §7.1). It informed nothing in the run.
- During the run, `pyproject.toml` changed (the demo store now ships in the wheel), and a
  `uv run` rebuilt the editable install.
  - The ranking code was unchanged and already loaded in the running process.
  - `retrieval/past_fixes.py` gained an optional `before` date filter (default off,
    unused by the eval) between the code commit and the run.
- Commit messages were indexed into all 150 eval stores by `prepare`, which re-checked
  every stored sha against the bug's base commit (no leakage).
