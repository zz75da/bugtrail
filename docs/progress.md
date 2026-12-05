# Progress log

## Needs Zobir

Do these in order. Every other item is done and pushed. "All ready by Dec 8 evening" holds
once steps 1–3 are done.

**Tue Dec 8**

1. **Make the repo public and add the topics** (2 min):
   ```powershell
   gh repo edit zz75da/bugtrail --visibility public --accept-visibility-change-consequences
   gh repo edit zz75da/bugtrail --add-topic relate --add-topic relate-neo4j-hackathon
   ```
   Then check that the README badges load, and run JUDGES.md step 1 on the other Windows PC:
   `uvx --from https://github.com/zz75da/bugtrail/archive/refs/heads/main.tar.gz ...`.
   That form needs no Git. While the repo is private, the archive URL returns 404, so it
   can only be tested after this step.
2. **Enable GitHub Pages** (Pages on a free account needs the repo to be public, so do this
   after step 1): Settings → Pages → Source "GitHub Actions", then Actions → "Pages" → Run
   workflow. Check that <https://zz75da.github.io/bugtrail/> loads and that the **Auth from
   URL** sample shows suspect #1.
3. **Switch the bot fork to the public action.** Set the fork up today with the token
   (see "Bot demo on a fork" below). After step 1, change its workflow to
   `uses: zz75da/bugtrail/action@main` and reopen one issue to check. Then remove the
   token, in two places:
   ```powershell
   gh secret delete BUGTRAIL_REPO_TOKEN --repo zz75da/requests
   ```
   and **revoke the token itself**: <https://github.com/settings/personal-access-tokens> →
   `bugtrail-fork-read` → Revoke. Deleting the secret alone leaves the token valid until it
   expires.

**Wed Dec 9**

4. **Record the video** following `docs/demo_script.md`: ≤ 2:00, burned-in captions, upload
   to YouTube (public or unlisted). The ffmpeg command for the captions is in the script.
   - Read the 2153 wording rule in "Checks before upload". The issue was filed on
     2014-05-16, and the "past fix" commit is from 2014-07-24. So say "made while the issue
     was open", never "before the issue".
5. **Open the relate-ideas PR**: follow `docs/relate_ideas_pr.md` (fork jexp/relate-ideas,
   add the entry, open the PR). Add the video link if you have it.
6. **Submit on Devpost**, using `docs/devpost_submission.md`: title, tagline, the text
   sections, the Built-with tags, and the gallery in the listed order. Paste the video link.
   - Editing is allowed until the deadline: "You may edit your submission until the
     deadline" (official rules, Section 4, checked 2026-12-04).
   - **Deadline: 6:00 PM PST, Fri Dec 11** (03:00 Paris on Dec 12). Late entries are not
     accepted. The target stays Dec 9, which leaves two days for edits.
   - Include the "AI tools used" list from `docs/devpost_submission.md`. The rules
     (Sections 3–4) require it.
7. Optional: send the Relate feedback drafts (`docs/relate_notes.md` → "Feedback to send",
   #1–#4) with `relate agent-feedback`, after reviewing them.

**Your call (not blocking):** psf__requests-2153 is still the featured "past fix" example.
On 2026-12-04 I found that its issue (#2045) is ten weeks older than the commit the panel
shows. SWE-bench dates a bug by its fix PR. All the docs and the browser now say so. If you
would rather feature a bug whose similar commit predates the report itself, say so: it
would mean checking GitHub issue dates for the 58 covered bugs. That is not a ranking
experiment.

### Pre-publication checklist (checked 2026-12-04)

| Check | Result |
|---|---|
| ruff check + format | clean |
| pytest | 178 passed (including the YAML checks for the action and workflows) |
| Devpost rules (checked by hand) | edits allowed until the deadline (Section 4); deadline 6 PM PST Dec 11; AI-tools list included; official judging weights used |
| `npm test --prefix web` (parity) | 3 samples + 37/37 bench bugs, same top 5 and same past fixes; bot comment equal |
| CI on GitHub | green |
| The triage Action on GitHub runners | First run **failed**: `action.yml` wasn't valid YAML (an unquoted `: `). Fixed, with a test added. The re-run passed (run 47344389459): it commented on a temporary issue in this repo, then the issue was deleted |
| Fresh clone in an empty temp folder, README "3 commands" | OK (first run 26 s, including the model download) |
| `.mcp.json` from the fresh clone | `relate serve --mcp stdio --read-only --safe` lists `read_cypher` and `get_schema`; `bugtrail-mcp` lists 12 tools |
| `bugtrail doctor` in the fresh clone | all required checks pass |
| JUDGES.md uvx command (`git+https`) from an empty folder | OK, bundled store, nothing written to the folder, past fix 9eab9f74 shown |
| uvx **without Git** (found on a clean Windows 10 PC: `git+https` fails with "Git executable not found") | JUDGES and README now use the GitHub archive URL. Tested with Git removed from PATH: a GitHub-style `main.tar.gz` (17 MB) served over HTTP builds and runs, with the bundled store and the past fix shown |
| uvx on the same PC after installing Git: "failed to rename file ... Access is denied (os error 5)" while caching `pywin32==312` (pulled in by `mcp` on Windows) | Not a BugTrail bug: a Windows file lock, usually antivirus scanning the freshly unpacked wheel. Rerunning resumes from the cache. JUDGES and README now say so |
| JUDGES step 4 on this PC: `install-claude` OK, but it reformatted the committed `.mcp.json` (a diff in a judge's clone), and `claude` was "not recognized" (only the VS Code extension is installed) | `install-claude` now rewrites `.mcp.json` only on a real change (test added; the clean clone stays clean). JUDGES step 4: how to install the `claude` command or use the VS Code extension; steps 1–3 need no account, step 4 does |
| JUDGES step 4 prompts in the `claude` CLI on this PC | **Verified 2026-12-05**: both servers connected; triage + next_hop, then `tests_for` found the #6643 regression test; `relate.read_cypher` gave the 5 most-changed functions (now listed in claude_code_demo.md, with why triage ignores issue numbers in docstrings) |
| JUDGES step 1 on a clean Windows 10 PC (Git installed, repo still private) | **Verified 2026-12-05**: the second run built, then printed SUSPECTS, TESTS TO RUN and the past fix 9eab9f74 |
| JUDGES.md Relate CLI queries a–c | outputs match the "Expected" lines |
| Relative links and anchors in the 27 tracked .md files | 0 broken |
| External links | all 200, except the repo, CI badge and Pages URLs: 404 until steps 1–2 |
| Secrets (tokens, keys) and emails in tracked files | none |
| Name, local paths, `private/` in tracked files | none (only "Needs Zobir" here) |
| Licenses | Apache-2.0 (LICENSE, pyproject). NOTICE covers vendored code, data, issue texts and the wheel's store copy. No GPL dependencies (certifi MPL-2.0 unmodified; pillow's FreeType is FTL/GPL dual) |
| GIF size | 2.5 MB (< 3 MB); MP4 0.9 MB |

### Bot demo on a fork: do it today (Dec 4), before the repo is public

A fork of psf/requests is public, and it can't load an action from a private repository.
So until Dec 8 the fork checks BugTrail out with a read-only token
(`action/examples/fork-while-private.yml`). About 15 minutes. Run the commands in
PowerShell, one at a time, from the bugtrail clone.

1. **Fork:** on <https://github.com/psf/requests>, click **Fork** (the defaults are fine).
   Or:
   ```powershell
   gh repo fork psf/requests --clone=false
   ```
2. **Enable Issues on the fork** (forks have them off): `zz75da/requests` → Settings →
   General → Features → tick **Issues**.
3. **Enable Actions on the fork:** go to the **Actions** tab and click "I understand my
   workflows, go ahead and enable them".
   - Settings → Actions → General → Actions permissions: "Allow all actions and reusable
     workflows".
   - The workflow sets `issues: write` itself, so "Workflow permissions" can stay
     read-only.
   - Optional: in the Actions tab, disable psf's own workflows (`...` → Disable workflow)
     so they don't run when you push.
4. **Make the read-only token:**
   - Open <https://github.com/settings/personal-access-tokens/new>.
   - Name `bugtrail-fork-read`, expiration 7 days, resource owner `zz75da`.
   - Repository access: Only select repositories → `zz75da/bugtrail`.
   - Permissions → Repository → **Contents: Read-only** (Metadata read-only is added
     automatically).
   - Generate it and copy the token.
5. **Store it as a secret on the fork** (it prompts for the value; paste it):
   ```powershell
   gh secret set BUGTRAIL_REPO_TOKEN --repo zz75da/requests
   ```
6. **Add the workflow to the fork's `main` branch:**
   ```powershell
   gh repo clone zz75da/requests $env:TEMP\requests-fork
   ```
   ```powershell
   New-Item -ItemType Directory -Force $env:TEMP\requests-fork\.github\workflows
   ```
   ```powershell
   Copy-Item action\examples\fork-while-private.yml $env:TEMP\requests-fork\.github\workflows\bugtrail-triage.yml
   ```
   ```powershell
   git -C $env:TEMP\requests-fork add .github/workflows/bugtrail-triage.yml
   ```
   ```powershell
   git -C $env:TEMP\requests-fork commit -m "Add BugTrail triage bot"
   ```
   ```powershell
   git -C $env:TEMP\requests-fork push origin main
   ```
7. **Open the two test issues.** Both texts were checked: no @mentions, `#N` references or
   GitHub links, so nobody upstream is notified and nothing links back to psf/requests.
   ```powershell
   gh issue view 6643 --repo psf/requests --json body --jq .body | Out-File -Encoding utf8 $env:TEMP\i6643.md
   ```
   ```powershell
   gh issue create --repo zz75da/requests --title "Leading slash in uri followed by column fails" --body-file $env:TEMP\i6643.md
   ```
   ```powershell
   gh issue create --repo zz75da/requests --title "Session.resolve_redirects copies the original request for all subsequent requests, can cause incorrect method selection" --body-file data\demo_issue.md
   ```
   (The second body repeats its title on the first line; that's harmless.)
8. **Check the bot:**
   - Actions tab → "BugTrail triage" runs once per issue. The first run takes about 3–4
     minutes (install, indexing requests with its history, model download); the second
     reuses the cache.
   - Each issue gets a comment with next actions, suspects, the pytest command, co-changes
     and similar past fixes.
   - To re-run: close and reopen the issue.
9. **Screenshot** each comment into `docs/img/bot_comment_1.png` and
   `docs/img/bot_comment_2.png`, and keep the tab for the video.

**On Dec 8, after making BugTrail public:**

- replace the fork's workflow with the short one in `docs/github_action.md`
  (`uses: zz75da/bugtrail/action@main`);
- delete the `BUGTRAIL_REPO_TOKEN` secret, **and** revoke the token itself in GitHub
  settings (Settings → Developer settings → Fine-grained tokens → `bugtrail-fork-read` →
  Revoke);
- reopen one issue to check that the public path works too.

If a run fails, send me the run URL (or the output of
`gh run view <id> --repo zz75da/requests --log-failed`).
- Optional: set `GITHUB_TOKEN` (a fine-grained token with no permissions is enough) to lift
  the GitHub API limit from 60 to 5,000 requests/hour for `bugtrail triage <issue URL>`:
  `$env:GITHUB_TOKEN = "<token>"` (PowerShell) or `export GITHUB_TOKEN=<token>`.

<!-- SUMMARY: rewritten at the end of each autonomous session -->
## Summary (latest: release preparation, 4 Dec 2026)

**State: feature-complete and frozen. No more experiments.**

- **Headline (frozen run, 150 SWE-bench issues):**
  - at least one fixed file in the top 5: 90% [85, 95];
  - all fixed files in the top 5: 75% [67, 81];
  - 40 of the 150 fixes touch several files.
- **Past-fix memory (D43):** pre-registered, one run.
  - Result: a hint, not a result. File MRR +0.006 [−0.008, +0.022], Holm p = 0.58. 0 bugs
    rescued, 0 lost.
  - It ships as an evidence panel in triage, the bot and the browser. The no_symbol
    fn_mrr p = 0.049 is exploratory only.
- **Done in this session:**
  - `JUDGES.md`, a 5-minute walkthrough, linked first in the README;
  - `triage --before`;
  - the git-to-graph note: tried in WSL, file-level, it stops on a malformed 2011 date in
    psf/requests, feedback #4 drafted, no metric;
  - the browser header and Benchmark tab lead with 90%, with the strict 75% next to it;
  - demo script v2 (problem first, five scenes, burned-in captions);
  - Devpost tags and the gallery list;
  - NOTICE additions;
  - refreshed GIF and screenshots;
  - the release audit (checklist above).
- **Correction found during the walkthrough.**
  - SWE-bench's `created_at` is the fix PR's date. For psf__requests-2153, the issue
    (#2045, 2014-05-16) is older than the "past fix" commit (2014-07-24).
  - The README, results, decisions, Devpost and demo script now say "made while the issue
    was open".
  - The browser labels SWE-bench cut dates as "when the fix PR was opened".
  - A README limitation covers the general point: benchmark snapshots can include work done
    after the report.

172 tests green, ruff clean, parity OK. 0.00 € spent.

## Previous summary (Phase 7 WP1, 4 Dec 2026)

**Plan for Phases 7–9** (your adjustments on Dec 4): WP1 → WP3 (test selection, the last
chance for a measured graph win) → WP2 (MCP, long-lived servers) → Tier 2. Submit by
Dec 9 evening if all goes well. The demo leads with hybrid_mentions + graph explanation +
next actions, with Claude Code as the agent over MCP; qwen3:4b stays opt-in (D32).

**WP1 done: `bugtrail triage`, `describe`, `doctor`** (D33–D35):
- Input: issue text, a GitHub issue URL (cached), a file, stdin, and/or `--traceback`.
- Output = next actions: suspects with evidence path + templated "why", tests to run with
  the pytest command, recent commits, co-change warnings, Mermaid. Text, JSON
  (`bugtrail.triage/v1`) or Mermaid; `--budget-tokens N` for agents.
- Traceback frames as seeds (D33) are **unmeasured**: not in any benchmark number.
- Real issue psf/requests#6643 on the demo store: 5 of 9 frames mapped through
  `site-packages/requests/...` → `src/requests/...`; the crash-site `HTTPAdapter.send` comes
  in at #3. 0.1–0.2 s per triage once the embedding model is loaded.

**WP3 done, null result (D40):** fused graph + BM25 test selection did not beat BM25 over
tests on the 150 (H1 +0.003, p = 1.00); vector search over tests was best. Triage keeps
graph tests for their explanation, with the measured weights.

**WP2 (MCP + Claude Code), WP5 (browser on Relate WASM), WP4 (GitHub Action bot) done.**

**Browser demo v2 done (D41, D42).** What's new:
- the real fix and its rank on screen;
- a Benchmark tab with all 150 frozen results, misses included;
- a bot comment preview, checked for parity with Python;
- a GitHub URL input;
- the animated evidence path;
- dark and light themes, with everything vendored (no CDN);
- a GIF and screenshots in `docs/img/`.

The tests to run come from the post-hoc D41 variant, dev6-tuned only.

Next: the README rewrite and the submission material (Section 4).

163 tests green, ruff clean. Web parity: 3 samples + 37 benchmark bugs + the bot comment.
0.00 € spent.

## Previous summary (Phase 6, 4 Dec 2026)

**Phase 6 go / no-go** (details: `docs/phase6_results.md` §5, D32):
- **Deterministic loop: keep the code, not as a ranking step.** Same gold functions as one
  hybrid_mentions call (fn R@10 identical on all 143 bugs), worse files: file MRR −0.037
  [−0.071, −0.002], p = 0.029. It stays as the LLM-free brain, the CI test of the tool layer
  and MCP server, and the agent's baseline.
- **qwen3:4b: keep, opt-in only.** Best raw numbers (file MRR 0.77, file_acc@5 0.77), but
  vs hybrid_mentions +0.019 [−0.021, +0.060], no detectable change; fn recall unchanged;
  59 s per bug, 95% of it LLM time.
- **qwen3:8b: drop.** Worse than 4b on all no-mention metrics (fn R@10 −0.055) and 97 s
  per bug.
- **Phase 7 (from Dec 5):** hybrid_mentions + graph tools over MCP, Claude Code as the agent;
  the graph's role is explanation and navigation.

**Done in Phase 6:**
- Tool layer (`bugtrail.tools`), `bugtrail-mcp` server (FastMCP, Relate stores read-only),
  LangGraph agent with a rule brain and an Ollama brain, dev6 set (D24–D30).
- `anchored` final ranking from the dev6 error analysis (D31); frozen config committed as
  `f767ebd` before any run on the 150 (verified with git log).
- One frozen run on the 150 (det + 4b on all, 8b on the 71 no-mention bugs), the
  pre-registered report with Holm correction, and post-hoc analyses: paired vs
  hybrid_mentions, rescue from traces, per-bug change, time split with a Relate query
  replay (`eval/agent_analysis.py`), static 5b → p6 comparison with each change ablated
  (`eval/compare_runs.py`).
- README skeleton, demo runner `python -m bugtrail.agent.run`, `data/demo_issue.md`.

127 tests green, ruff clean. 0.00 € spent (cap 1 €).

**Results on the frozen comparative benchmark (150 bugs, already scored in Phase 5b):**
- H1 (4b vs deterministic, file MRR): +0.055 [+0.010, +0.101], sign p = 0.076, Holm 0.15:
  not significant. H2 (no-mention fn R@10): +0.013, p = 1.0. H3 (8b vs 4b): −0.055, p = 0.13.
- Rescue: of the 44 bugs where hybrid_mentions has no gold function in its top 10, 4b brings
  5 in (LLM keyword search 4, symbol lookup 1), 8b 2 of 34, deterministic 0.
- **Graph navigation: 0 hop rescues** in any trace, including the 34 "gold is 1 hop from the
  top 3" bugs. No claim that navigation helps ranking.
- Time: LLM 56 s (4b) / 95 s (8b) per bug; Relate ~0.1 s per bug (55 queries); MCP transport
  and store opening 1.3–2.9 s.
- Static shift vs Phase 5b: hybrid +0.059 is the scoring change (+0.058 alone, D23 +0.006);
  hybrid_mentions −0.018 is no detectable change (CI includes 0, p = 0.83).

**What's weak:**
- No-mention issues are still at fn R@10 ≈ 0.34 for every system; the small local agents
  don't fix it.
- MCP overhead (~1.4 s for 5 calls) dominates the no-LLM path; not yet split into
  store opening vs transport.
- The 150 are now used twice; any new claim needs a new pre-registration or a new set.

**Decisions for you to review:** D24–D32 (D30: 8b with thinking off; D31: `anchored`;
D32: go / no-go).

**Relate feedback drafts** (not sent): `docs/relate_notes.md` → "Feedback to send".

**Study guide:** `private/BugTrail_Study_Guide.docx` regenerated with a Phase 6 section
(`private/` is git-ignored).

---

## Phase 1: setup + Relate spike (commit `c94d51c`)

Done before this log existed. See `docs/relate_notes.md`.

## Phase 2: AST ingestion (commit `10cfbd4` + follow-ups)

### Done
- Review point (a): every parsed object carries its emitted key (`qname`, possibly `qname@lineno`)
  and its `defkey` (the name code uses). `CALLS`, `INHERITS` and `TESTS` reach every
  definition of a duplicated name. Fixture: `toyapp/compat.py` (functions and classes defined
  in `if/else`). Tests: `test_duplicate_definitions_in_fixture`,
  `test_inherits_reaches_every_definition_of_the_base`, `test_tests_edges_reach_duplicates`,
  `test_every_edge_endpoint_is_an_emitted_key`, `test_methods_of_duplicate_classes`.
- Review point (b): `load()` deletes the repo's slice first (D2). Test: `test_reload_drops_stale_nodes`.
- Review point (c): multi-level `..` imports, relative imports inside `__init__.py`, and a
  `tests/` folder without `__init__.py` importing a sibling helper (D3). Fixture:
  `toyapp/sub/{__init__,fmt}.py`, `tests/helpers.py`, `tests/test_compat.py`. Tests:
  `test_relative_and_rootless_imports` (5 cases), `test_rootless_import_makes_file_edge`,
  `test_rootless_rewrite_leaves_stdlib_alone`.
- `parse_sources({path: source})` added so later phases parse from git blobs (D4).

### Numbers
| Repo (HEAD) | Functions | CALLS | Name-only CALLS | TESTS | Duplicate defs | Parse |
|---|---|---|---|---|---|---|
| psf/requests | 638 | 955 | 9% (was 10%) | 724 | 20 | 1.3 s |
| pytest-dev/pytest | 6,078 | 15,916 | 31% (was 36%) | 14,095 | 72 | 11.9 s |

Tests: 69 passed. Ruff clean.

### Open questions
- Methods of a duplicated *class* (`C@5.m`) only get name-only edges (D1 known gap).

### What you learned
- **Emitted key vs lookup key.** A node key must be unique (`f@12`), but code refers to `f`.
  Keeping both on each object (`qname`, `defkey`) and expanding at edge time is the clean way
  to resolve "which `f`?" without guessing.
- **Idempotent loads come from delete-then-write, not from MERGE alone.** MERGE never removes
  anything, so a deleted function would survive forever. Deleting the slice in the same
  transaction gives "store = f(code)", which is what reproducibility needs.
- **Python's import system depends on `sys.path`, not only on files.** pytest puts test
  folders on `sys.path`, so `from helpers import x` works there. A static analyzer has to
  model the common case explicitly.
- **Accept sources, not folders.** A pure function over `{path: text}` can be fed from disk,
  from git blobs or from a test string: one parser, three uses.

## Phase 3: git history + embeddings

### Done
- `ingest/git_history.py`: snapshot at a commit from git blobs (`read_tree`, no checkout);
  `git log -p -U0 --raw` before `base_commit`, hunks mapped to functions through each commit's
  own file version, matched to the snapshot by `defkey` (D5); mass-edit filter (D6);
  `Commit {sha, date (UTC), message, author_hash}`, `MODIFIED`, `CO_CHANGED {count}`, plus
  `Function.change_count` / `last_modified`.
- Leakage: `assert_no_leakage` (ancestor check, D7), called on every build.
  **Leakage test:** `test_no_leakage_after_base_commit` builds a 4-commit repo where commit 4 is
  the "future fix" and checks it, and the function it adds, never reach a graph built at commit 3.
- `ingest/embed.py`: fastembed `BAAI/bge-small-en-v1.5` (384 d, model cached in
  `cache/fastembed`), SQLite cache, BGE query prefix; `HashEmbedder` for tests (D8).
- Vector index `fn_embedding` (`WITH [f.repo, f.is_test]`), stored with `vector(..., 384, FLOAT32)`.
- `ingest/pipeline.build_store()` (one call: parse → history → embed → load → compact, D9).
  CLI: `uv run python -m bugtrail.ingest <repo> --db <x.rl> --commit <rev> [--no-embed]`.

### Numbers (HEAD, 1,000-commit window)
| Repo | Commits kept / walked | Mass edits dropped | MODIFIED | CO_CHANGED | Embedded | History | Embed (cold) | Store |
|---|---|---|---|---|---|---|---|---|
| requests | 603 / 1000 | 4 | 1,465 | 278 | ~250 prod fns | 9.9 s | 12 s | 2.3 MB |
| pytest | 892 / 1000 | 14 | 4,013 | 898 | 2,385 | 29 s | ~170 s | 18.7 MB (75 MB before compaction) |

Tests: 85 passed. Ruff clean.

### Open questions
- Renamed/moved files lose their older history (`--no-renames`). Following renames would need
  mapping old paths to new modules; not worth it yet.
- Store bloat before `relate clone` (Relate feedback draft #2).

### What you learned
- **Leakage is structural first, tested second.** `git log <base>` can only see ancestors, so
  the fix commit is unreachable by construction; the ancestor check and the "future fix" test
  make sure no later refactor breaks that guarantee silently.
- **Line numbers drift, names don't.** A hunk's line numbers are only meaningful in *that
  commit's* version of the file, so we parse that version and carry the function *name* forward.
- **Big commits are noise.** One formatter run "co-changes" every function with every other.
  A per-commit cap turns co-change from noise into signal.
- **CPU embedding cost is about tokens.** Attention cost grows with length: cutting texts to 600
  chars tripled throughput; sorting by length reduces padding waste in each batch; caching by
  content hash makes re-indexing other commits nearly free.

## Phase 4: retrievers 1–4 + LlamaIndex adapter

### Done
- `retrieval/base.py`: `Hit(qname, file, score, evidence_path)` + `explain()`; `file_ranking`
  (`max` / `sum3`).
- `bm25.py`: Relate full-text; raw issue text **sanitized** (word tokens, identifiers split,
  stop words dropped, ≤ 200 terms) so tracebacks and code can't break the parser.
- `vector.py`: Relate vector index, filtered on `repo` inside `SEARCH`.
- `hybrid.py`: RRF in one Cypher query (`CALL () { ... UNION ALL ... }`), each list 50 deep.
- `graph_expand.py` (`hybrid_graph`): 30 hybrid seeds (tests allowed as seeds), 2-hop
  propagation over `CALLS` (both ways), `TESTS`, `CO_CHANGED`, weight / sqrt(degree), decay 0.5
  on hop 2; the strongest contribution chain is the hit's `evidence_path`. Tests never returned.
- `llamaindex_adapter.py`: `BugTrailRetriever(BaseRetriever)`, function or file level.
- Tests: `tests/test_retrieval.py` (11), incl. Cypher RRF == Python RRF, a TESTS-edge path, a
  2-hop CALLS path, and LlamaIndex `RetrieverEvaluator` MRR == hand-computed 1/3.

### Numbers (requests @ HEAD, one proxy/redirect issue, warm)
bm25 19 ms · hybrid 31 ms · hybrid_graph 57 ms · vector ~1.4 s on the first call (model load),
then ~tens of ms. Example evidence path:
`query -[bm25#7+vector#4]-> requests.auth.HTTPProxyAuth.__call__ -[CALLS]-> requests.auth._basic_auth_str`.

### Open questions
- Hubs (`Session.request`) climb in `hybrid_graph`: weights to tune on the dev split (Phase 5).
- Vector always returns k hits, even unrelated ones; under RRF its rank 1 ties with BM25's rank 1.

### What you learned
- **Sanitize, don't escape.** A query parser has many special characters; keeping only word
  tokens is simpler and provably safe, and BM25 ignores punctuation anyway.
- **RRF fuses ranks because scores don't share a scale.** BM25 7.6 vs cosine 0.88 can't be
  added; 1/(60+rank) can.
- **Graph expansion = personalized PageRank, lite.** Seeds get mass from the query; mass flows
  along typed edges with weights and decays with distance; dividing by sqrt(degree) stops hubs
  from collecting everything.
- **Explainability for free.** Keeping the argmax contribution per node gives each answer a
  concrete chain (query → test → function → callee) instead of an opaque score.

## Phase 5: eval harness

### Done
- `data/swebench_subset.jsonl` (committed): 23 SWE-bench Lite instances (requests 6, pytest 17),
  from the HF datasets-server API, no new dependency (D10). Split 8 dev / 15 test (D11).
- `eval/gold.py`: gold = changed lines only, mapped to functions at `base_commit` (D12).
- `eval/stores.py`: one store per `(repo, base_commit)` in `cache/stores/`, history cut there.
- `eval/metrics.py`: file Acc@1/@5, function Recall@5/@10, MRR; question-type split.
- `eval/run_eval.py`: `tune` (dev grid → `data/eval_config.json`) and `run` (→
  `runs/<ts>/metrics.json`, `results.md`, `chart.png`, `instances.jsonl`). LlamaIndex
  `RetrieverEvaluator` MRR is cross-checked against ours on every query (asserts equality).
- `llm/budget.py`: BudgetGuard (cap 0.50 €, `runs/costs.jsonl`); total printed after each run.
- `docs/error_analysis.md` (3 failures), `docs/results.md` (v2) + `docs/results_v1.md`.
- Demo store `data/bugtrail.rl` committed: requests @ `3c7baaa0`, 2.3 MB, every layer,
  tested for no personal data (`tests/test_demo_store.py`).
- New invoke tasks: `clone`, `demo-store`, `eval-prepare`, `tune`, `evaluate`.

### Numbers (test split, n = 15, 0 €)
| Strategy | File Acc@1 | File Acc@5 | File MRR | Fn Recall@10 | Fn MRR | v1 File MRR |
|---|---|---|---|---|---|---|
| bm25 | 0.47 | 0.67 | 0.56 | 0.43 | 0.38 | 0.59 |
| vector | 0.47 | 0.80 | 0.64 | 0.57 | 0.28 | 0.64 |
| hybrid | 0.47 | 0.87 | 0.63 | **0.68** | 0.32 | 0.63 |
| hybrid_graph | 0.47 | 0.87 | **0.65** | 0.61 | **0.37** | 0.68 |

- Hybrid beats each single method on File Acc@5 (0.87 vs 0.67 / 0.80): fusion clearly helps.
- `hybrid_graph` vs `hybrid`: within noise on test; **below hybrid on dev** for every weight.
  No gold function in any top 10 was reached through an edge (error analysis). The graph's
  current value is explanation, not ranking.
- Explicit-symbol issues (3): bm25 is perfect (1.00 everywhere). Implicit (12): vector/hybrid
  File Acc@5 0.83 vs bm25 0.58.
- Store builds: ~20 s per pytest commit once embeddings are cached (first one ~150 s).

### Open questions
- n = 15 is too small to separate strategies; adding pallets/flask (or more repos) is the
  cheapest way to tighter conclusions.
- Graph edges that the failures ask for: hook implementations (`pytest_*` → hookspec), file
  paths quoted in issues → `File` node seeds, traceback frames → functions. Not built.
- Long functions dilute BM25 once fully indexed (pytest-6116): chunk-level documents.

### What you learned
- **Never tune on test, and say so when you peek.** The dev/test split protects the claim; a
  fix found by looking at test failures is reported as v2 next to the pre-registered v1.
- **Small benchmarks are noisy.** With 15 queries, one hit is 0.067. Report n, and don't
  call a 0.02 difference a win.
- **Error analysis beats tuning.** Three failures revealed an indexing bug (truncation leaking
  into the index) and two missing edge types; no weight grid would have found them.
- **Cross-check metrics with an independent implementation.** LlamaIndex's MRR equals ours on
  every query, so the numbers aren't an artifact of our own code.

## Phase 5b: make the graph earn its place

### Done
- **Mention seeds** (D16, `retrieval/mentions.py`). File paths, dotted modules or symbols,
  calls and backticked names in the issue are looked up exactly in the graph and added as
  seeds before propagation. Precision rules: at most 3 functions per symbol, exactly 1 file
  per path, code-looking identifiers only. The evidence path names the mention.
  Tests: `test_extract_mentions`, `test_mentions_resolve_to_graph_nodes`,
  `test_mention_seed_explains_with_file_path`.
- **`hybrid_mentions` ablation strategy** (D17): mention seeds without edge expansion.
- **`IMPLEMENTS_HOOK` edges** (D18): plugin function → hookspec of the same name. Fixture
  `toyapp/hookspec.py` + `toyapp/plugin.py`. Tests: `test_hook_implementation_links_to_spec`,
  `test_hook_edge_reaches_implementation`, loader count. pytest stores: 183 edges.
- **D13 narrowed:** `packages/` is skipped only when it vendors urllib3/chardet.
  Test: `test_vendored_rule_is_narrow`.
- **Bigger, clean eval** (D19, D20, D21):
  - 151 fresh bugs (requests 38, pytest 102, flask 11) from Verified, Lite and full SWE-bench;
    the old 23 are the tune split.
  - 174 stores built.
  - Bootstrap CIs, paired differences with W/T/L and an exact sign test.
  - `names_symbol` / `no_symbol` split; per-source tag.
- Tuned on the tune split only (62 variants), ran fresh once, plus a diagnostic ablation of
  file mode vs mentions (`eval/ablate_mode.py`).
- `docs/results.md` rewritten around the fresh result; the old v2 page is now
  `docs/results_v2.md`. Demo store rebuilt.
- Study guide: `private/` confirmed git-ignored; `docx` installed there; Phase 5b section
  added; `.docx` regenerated.

### Numbers (fresh, n = 150, 0 €)
| Strategy | File Acc@5 [95% CI] | File MRR [95% CI] | Fn Recall@10 [95% CI] |
|---|---|---|---|
| bm25 | 0.71 [0.64, 0.79] | 0.71 [0.65, 0.76] | 0.55 [0.48, 0.62] |
| hybrid | 0.74 [0.67, 0.81] | 0.67 [0.61, 0.72] | 0.51 [0.44, 0.59] |
| hybrid_mentions | 0.74 [0.67, 0.81] | 0.77 [0.71, 0.82] | 0.54 [0.47, 0.61] |
| hybrid_graph | 0.74 [0.67, 0.81] | 0.77 [0.71, 0.82] | 0.55 [0.48, 0.62] |

Paired comparisons:
- **Edges only** (hybrid_graph vs hybrid_mentions): file MRR −0.001 [−0.016, +0.013].
- **Graph vs hybrid:** file MRR +0.101, p < 0.001. Of that, the file mode accounts for
  +0.079 and mentions for +0.023 (p = 0.06).
- Only 1 of the 1,500 top-10 hits gets its best evidence path from an edge.

Tests: 108 passed. Ruff clean.

### Open questions
- **Test-file helpers are returnable** (D23): 7% of hybrid's top-5 file slots. This is the
  first fix for the next phase, on the tune split, with fresh re-run as v2.
- `no_symbol` issues (47%): Fn Recall@10 is about 0.3 for every strategy. Nothing in static
  retrieval fixes this; it's the case for the agent.
- Should hybrid's file mode be `sum3`? It's better on fresh by +0.079, but switching after
  seeing fresh is peeking. It should be decided on tune with a "prefer the robust option on
  small margins" rule, then re-run as v2.
- `relate` still isn't found from my PowerShell tool after your restart (`relate --version`:
  "not recognized"). The code falls back to the LOCALAPPDATA path, so nothing broke.

### What you learned
- **Ablate before you celebrate.** hybrid_graph beat hybrid by +0.10 MRR with p < 0.001. Yet
  the ablation shows the graph's edges contribute ~0 and a file-aggregation setting
  contributes most. The comparison that answers "does the graph help?" is graph vs the same
  system without edges, not graph vs the baseline.
- **Paired tests see what overlapping CIs hide.** Every strategy's file MRR CI is about ±0.06,
  yet paired differences of +0.08 come out at p < 0.001: per-bug pairing removes the "hard bug"
  variance.
- **Small tuning sets pick fragile settings.** `max` vs `sum3` was decided by a small margin
  on 23 bugs and turned out to be the largest effect on 150.
- **A graph can still be the product.** Ranking is a text problem when issues name things.
  The graph's job is to answer the next questions: callers, tests, history, hooks.

---

## Phase 6: MCP tools, deterministic loop, LangGraph agent

### Done
- **Tool layer + MCP** (D25, D27, D28): `bugtrail.tools.Toolbox` (`search_code`,
  `find_symbol`, `get_code`, `neighbors`, `trace_test`, `co_changed`, `explain_path`,
  `graph_stats`) over read-only Relate stores; `bugtrail-mcp` (FastMCP, stdio) exposes the
  same tools. D23 fixed as the `production_only` query filter.
- **Agent** (`bugtrail.agent.graph`): LangGraph `search → analyze → lookup → pool → judge`,
  one follow-up allowed. `RuleBrain` (deterministic loop) and `LLMBrain` (Ollama, JSON-schema
  outputs, D26). Same tools for both, through MCP.
- **dev6** (D24): 68 bugs from SWE-bench dev/train, used for all tuning; final ranking rules
  and file modes chosen offline from traces (D29, D31).
- **Pre-registration:** `docs/phase6_design.md` §4 + `data/phase6_frozen.json`, committed as
  `f767ebd` before any run on the 150.
- **Runs on the 150:** static strategies with the p6 config; det + 4b on all 150; 8b on the
  71 no-mention bugs. Two post-hoc static ablation runs (5b scoring + D23; p6 scoring
  without D23).
- **Analysis tools:** `eval/compare_runs.py` (paired run-vs-run), `eval/agent_analysis.py`
  (rescue, per-bug change, time split, Relate replay), Holm correction in `eval/stats.py`.
- Demo runner `python -m bugtrail.agent.run`, README skeleton.
- Tests: `test_anchored_rule_weights_issue_list_and_caps_judge`,
  `test_analysis_sources_tell_keyword_from_followup`, `test_holm_by_hand`,
  `test_compare_runs_pairs_by_bug_and_variant`, plus the tool / MCP / agent tests.

### Numbers (frozen comparative benchmark, n = 150, 0 €)
| System | file_acc@5 | file MRR | fn R@10 | s/bug | tool calls/bug |
|---|---|---|---|---|---|
| hybrid_mentions | 0.75 | 0.75 | 0.54 | < 1 | 1 |
| deterministic | 0.73 | 0.71 | 0.54 | 1.5 | 4.8 |
| agent-qwen3:4b | 0.77 | 0.77 | 0.54 | 59 | 37.7 |
| agent-qwen3:8b (no-mention, n = 71) | 0.65 | 0.60 | 0.30 | 97 | 37.9 |

No-mention only: hybrid_mentions 0.62 / 0.61 / 0.34, deterministic 0.61 / 0.55 / 0.34,
4b 0.70 / 0.65 / 0.35.

Tests: 127 passed. Ruff clean.

### Open questions
- Would Claude (Phase 7, over MCP) use the graph tools to move a gold function up? The 34
  one-hop bugs are the natural check; needs a new pre-registration.
- Where do the ~1.4 s of MCP overhead go (store opening vs stdio transport)?
- dev6-tuned scoring helped hybrid (+0.058) but not hybrid_mentions (−0.022): is a tuning
  set from other repositories the right one?

### What you learned
- **Pre-register, then report what the test says.** The bootstrap CI for H1 excludes 0;
  the pre-registered sign test with Holm correction does not pass. The pre-registered one
  is the result.
- **Compare against the cheapest strong system, not only the planned baseline.** The 4b
  agent beats the deterministic loop, but the loop itself is worse than one
  hybrid_mentions call; against that, the agent's gain disappears.
- **Check the mechanism in the traces.** "The agent navigates the graph" sounds plausible;
  the traces show it reads neighbours on every bug and uses a hop to rescue a gold function
  on none.
- **Measure where time goes before optimising.** Relate is ~0.1 s of a 59 s agent run; the
  LLM is 95%, and on the no-LLM path MCP overhead is 15× the Relate time.

---

## Phase 7 WP1: report-time triage CLI

### Done
- `src/bugtrail/triage.py`: input gathering (text, GitHub URL with cache, traceback
  parsing for Python and pytest formats), frame → function mapping (import path aware,
  name before line, D33), suspects from the frozen hybrid_mentions ranking + frame bonus,
  tests to run (TESTS / IMPLEMENTS_HOOK / CO_CHANGED + traceback test frames, D35), recent
  commits, co-change warnings, Mermaid evidence graph, next actions, JSON Schema, token
  budget compaction, ASCII text report.
- `src/bugtrail/cli.py`: `bugtrail triage | describe | doctor`, exit codes 0–5 (D34);
  `[project.scripts]` adds `bugtrail` and `bugtrail-mcp`; `python -m bugtrail` works too.
- `Toolbox.retriever()`: the one place the configured ranking is built (search_code and
  triage share it).
- `tests/test_triage.py` (18 tests): traceback forms, site-packages/src matching,
  why templates, pytest node ids, crash-site seeding + failing test first, TESTS-edge tests,
  JSON Schema validation (full and compacted), budget levels, GitHub fetch cached once with
  no user names, CLI stdout purity, stdin + `--traceback`, every exit code, `describe`
  completeness, `doctor`, and commits/co-change on the demo store.

### Numbers
- Triage on the demo store: 0.11–0.18 s once the embedding model is loaded (model load
  ~3 s, once per process). This is why WP2 keeps a long-lived server per store.
- psf/requests#6643: 9 frames, 5 in the repo; suspects `api.request`, `api.get`,
  `HTTPAdapter.send` (innermost frame), `Session.request`, `Session.send`.

### Open questions
- Hub functions (`Session.request`) bring many commits, so co-change warnings lean towards
  the files that hubs touch. Fine for now; revisit if the demo looks noisy.
- Test-ranking weights are hand-set (D35); WP3 measures test selection properly.

### What you learned
- **Line numbers drift, names don't (again).** Tracebacks come from the reporter's version,
  the store is at another commit: map frames by name first, by line second.
- **Installed path ≠ repo path.** `site-packages/requests/api.py` is `src/requests/api.py`
  in a src-layout repo; the module name links the two.
- **An agent-facing CLI is a contract.** Clean stdout, a published schema, stable exit
  codes and a token budget let an agent branch and pay for exactly what it reads.

---

## Phase 7 WP2: Claude Code over MCP (commit `c3d25b8`)

### Done
- MCP tools `triage`, `next_hop` (D36) and `tests_for`; `bugtrail install-claude` writes or
  merges `.mcp.json` with two long-lived read-only servers (D37).
- `docs/claude_code_demo.md`: the scripted Claude Code session.

### What you learned
- **The cold start is the server, not the query.** ~3 s to open the store and load the
  model, ~0.1–0.2 s per triage afterwards: keep the server up.

---

## Phase 7 WP5: browser demo on Relate WASM (commit `bf5e66d`)

### Done
- `web/`: static page, Relate WASM in a worker, triage + `next_hop` as Cypher, every
  statement logged; cytoscape evidence graph that grows on click (D38).
- `bugtrail.web_export`, Node parity test in CI, manual Pages workflow.

### Numbers
- Graph load into WASM ~3–4 s (1.8 MB JSON); triage 0.5–0.9 s in the browser. JS and
  Python return the same suspects and tests on both samples.

### What you learned
- **WASM Relate is the same engine, not the same storage.** FULLTEXT and VECTOR SEARCH work,
  but there's no `.rl` loader, so the graph ships as JSON and is rebuilt on load.

---

## Phase 7 WP4: GitHub Action triage bot

### Done
- `bugtrail triage --format markdown`: a GitHub comment (next actions, suspects table,
  pytest block, co-change list, collapsed commits and Mermaid graph); never echoes the
  issue text; escapes pipes, HTML and `@` mentions.
- `bugtrail index <repo>`: builds a store from a checkout (used by the action).
- `action/action.yml` (composite) + `.github/workflows/bugtrail-triage.yml` (dogfooding) +
  `docs/github_action.md` (copy-paste workflow, inputs, security). D39.
- Tests: markdown never echoes the issue, cell escaping, `index` argument forwarding and
  error exit code, `describe` lists `index`.

### Numbers
- Local run of the action's steps on psf/requests: `bugtrail index` ~45 s (git history
  ~33 s), 2.3 MB store; the markdown triage of the demo issue rendered correctly.

### Open questions
- The live demo on a fork of psf/requests is under "Needs Zobir".

---

## Phase 7 WP3: test selection, measured once on the 150

### Done
- Pre-registration (`3ceebd9`), dev6 tuning, one run on the frozen 150
  (`docs/test_selection_results.md`), D40. Triage now uses the measured weights; the web
  data was re-exported and JS/Python parity still holds.

### Numbers
- H1 fused vs bm25_tests (file_recall@3): +0.003, Holm p = 1.00: **not supported**.
- vector_tests 0.67, bm25_tests 0.64, fused 0.64, graph_top5 0.56, name_match 0.32.

### What you learned
- **A dev-split win of +0.19 can vanish.** 68 tuning bugs, mostly one repo, then 150 fresh:
  the pre-registration is what makes the null result clean instead of a buried one.
- **Call-based TESTS edges miss many real tests.** Even the gold functions' own edges find
  the right test file for only 40% of bugs.

---

## Browser demo v2 (D41, D42)

### Done
- **Credibility:**
  - "Where the real fix was" on every benchmark issue and sample.
  - A default demo issue from the frozen 150 whose fix ranks #1; #6643 kept as an honest
    miss.
  - The headline metric labelled precisely ("fixed files in top 5").
- **Tests to run:** hub filter, specificity and name overlap. Post-hoc, dev6-tuned, 5 tests
  with a reason each (D41, `tune-specific`). WP3 systems unchanged.
- **Redesign:**
  - Sticky top bar with the logo, a benchmark badge, the commit pill, a theme toggle and a
    GitHub link.
  - Two-pane workspace; suspect cards with path chips and copy buttons; graph with a
    legend, tooltips and a next_hop drawer.
  - Seven tabs: Next actions, Tests to run, Recent commits, Changes with these, Bot
    comment, Benchmark, Under the hood (highlighted Cypher with row and time pills, plus a
    console).
  - Skeleton loading, empty and error states, keyboard shortcuts.
- **Features:**
  - Benchmark tab (150 rows, filters, search; requests rows open in the triage view).
  - Live GitHub issue fetch (rate limits handled, memory only).
  - Bot comment preview (JS port, parity-checked).
  - Animated evidence path (300 ms per hop, skippable, reduced-motion aware).
  - "Copy prompt for Claude Code".
- **Self-contained:** Relate WASM, cytoscape and the fonts are vendored.
- **Deliverables in `docs/img/`:** workspace (light and dark), graph with the drawer, Under
  the hood, Benchmark and bot comment screenshots at 1440×900 (2×), the 1024-wide layout,
  and `bugtrail_demo.gif`.
- `test_selection detail`: CIs and paired tables from the saved WP3 rows.

### Numbers
- In the browser (headless Edge): triage 0.2–0.4 s; graph load ~3 s.
- Parity: 37/37 benchmark requests bugs give the same top 5; the bot markdown is identical.
- dev6 (post-hoc D41): test_hit@5 0.40 vs 0.27 on 15 bugs (weak evidence).

### Open questions
- The traceback-depth weighting (optional item) was skipped: it would be another unmeasured
  knob (D41).
- Pasted text runs full-text only in the browser (no embedding model).
