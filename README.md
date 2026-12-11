# BugTrail

> **Judges: start with [JUDGES.md](JUDGES.md)**, a 5-minute walkthrough with copy-paste
> commands (uvx, the Relate CLI, the browser, Claude Code).

[![CI](https://github.com/zz75da/bugtrail/actions/workflows/ci.yml/badge.svg)](https://github.com/zz75da/bugtrail/actions/workflows/ci.yml)
[![At least one fixed file in top 5: 90% of 150 real issues](https://img.shields.io/badge/at%20least%20one%20fixed%20file%20in%20top%205-90%25%20of%20150%20real%20issues-2ea44f)](#results)

**BugTrail starts from the bug report.** Before anyone has reproduced a bug, paste the
GitHub issue (or its URL) and BugTrail returns:

- the functions most likely to need the fix, each with the graph path that explains why;
- the tests to run;
- the files that usually change with them;
- similar past fixes from the repo's own history.

Everything comes out of one Relate store: code, tests and git history, searched with
full-text + vector + graph in Cypher. No LLM, 0 €. It runs in your browser, in Claude
Code (MCP), as a GitHub Action bot on new issues, and as a CLI.

**At least one fixed file in the top 5 for 90% (CI 85–95%) of 150 real issues.** That is
on SWE-bench, with a pre-registered protocol, from the issue text alone. On the stricter
measure, *all* fixed files in the top 5, the figure is 75% (see [Results](#results)). What
didn't work is reported too.

![BugTrail in the browser: a benchmark issue, its suspects with the real fix at #1, the evidence path, similar past fixes, the Benchmark tab](docs/img/bugtrail_demo.gif)

Built for the Relate by Neo4j Hackathon (December 2026). **Demo video (2 min):** <https://www.youtube.com/watch?v=r5ObL7MrFic>

## Try it

**1 click: in the browser.** No install and no server: Relate's WebAssembly engine runs in a
web worker on psf/requests.

- Pages: <https://zz75da.github.io/bugtrail/>
- Locally: `uv run python -m http.server 8080 --directory web`, then open
  <http://localhost:8080>.

Pick a sample:

- **Auth from URL**: search finds the fix at #1.
- **Socket timeout**: search misses the fix. A similar earlier commit, made while the issue
  was open, changed the very function the fix changed.
- **#6643**: an honest miss.

**3 commands: clone and triage** (Windows PowerShell; the same on macOS/Linux):

```powershell
git clone https://github.com/zz75da/bugtrail
cd bugtrail
uv run bugtrail triage https://github.com/psf/requests/issues/6643
```

Needs [uv](https://docs.astral.sh/uv/) and [Git](https://git-scm.com/) (on Windows:
`winget install --id Git.Git -e`). The first run downloads the local embedding model (about
70 MB). The demo store `data/bugtrail.rl` (psf/requests) is committed.

**Versions used:** relate-db 1.5.0 (pinned in `pyproject.toml`), the Relate CLI v1.5.0
(`relate --version`), `@relate/relate-wasm` 1.5.0 (vendored in `web/vendor/relate-wasm/`)
and Python 3.12 (3.11 or later works; uv installs it if needed).

**No API key, no paid service.** Triage, the browser demo, the MCP server and the GitHub
Action use no LLM; the only model is the local embedding model BAAI/bge-small-en-v1.5
(fastembed, CPU). Two optional extras use a model you bring yourself:

- **Claude Code** (provider Anthropic): sign in with your own Claude account when `claude`
  starts. BugTrail stores no key.
- **Agent mode** (off by default, `python -m bugtrail.agent.run`): the local model qwen3:4b
  through [Ollama](https://ollama.com) (`ollama pull qwen3:4b`). No key; nothing leaves your
  machine.

**No Git? 1 command:**

```powershell
uvx --from https://github.com/zz75da/bugtrail/archive/refs/heads/main.tar.gz bugtrail triage https://github.com/psf/requests/issues/6643
```

It builds BugTrail from GitHub's source archive and uses the demo store shipped inside the
package. On Windows, if uv stops with "failed to rename file ... Access is denied (os error
5)", antivirus is scanning a freshly unpacked package: run the command again.

<details><summary>Example output (shortened)</summary>

```text
BugTrail triage  repo=requests  input=https://github.com/psf/requests/issues/6643  (0.232 s, no LLM)
issue: Leading slash in uri followed by column fails
traceback: 9 frames, 5 in repo

NEXT ACTIONS
  1. Read requests.api.request (src/requests/api.py:24): matches the issue text (keyword #3, meaning #8); also in the traceback (api.py line 59).
  2. Run: python -m pytest tests/test_requests.py::TestRequests::test_unicode_method_name tests/test_testserver.py::TestTestServer::test_basic_response ...
  3. Check the last change to the suspects: e511bc7277 2026-05-13 Fix mutability issues with headers input types (#7431)
  4. A fix may also need src/requests/models.py: it changed in 12 of the 94 commits that touched the suspects.

SUSPECTS
  1. requests.api.request  (src/requests/api.py:24)
     why: matches the issue text (keyword #3, meaning #8); also in the traceback (api.py line 59)
     path: query -[bm25#3+vector#8]-> requests.api.request
  ...
  3. requests.adapters.HTTPAdapter.send  (src/requests/adapters.py:634)
     why: in the traceback (adapters.py line 486)
     path: traceback -[adapters.py line 486]-> requests.adapters.HTTPAdapter.send
  ...

SIMILAR PAST FIXES (similar commit message: evidence, not a cause)
  8023a01dba 2018-07-05 Fix assumed hostname when using a 'file' URI scheme adapter
      issue -> 8023a01d -> MODIFIED should_bypass_proxies
  ...
```

</details>

**On your own Python repo** (no clone of BugTrail needed; Git is needed for the repo's
history):

```powershell
uvx --from https://github.com/zz75da/bugtrail/archive/refs/heads/main.tar.gz bugtrail index . --db .bugtrail/store.rl
uvx --from https://github.com/zz75da/bugtrail/archive/refs/heads/main.tar.gz bugtrail triage --db .bugtrail/store.rl --issue-file bug.md
```

Other formats: `--format json` (stable schema `bugtrail.triage/v1`, listed by
`bugtrail describe`), `--format markdown` (the bot comment) and `--format mermaid`.
`--budget-tokens 600` gives compact output for agents. `bugtrail doctor` checks the
setup. Exit codes are documented in `bugtrail describe`.

## Use case

Bug reports arrive before anyone can reproduce them. A maintainer, or a coding agent such as
Claude Code, reading a new issue on an unfamiliar codebase asks: where do I start, what do I
run, and has something like this been fixed before? BugTrail answers at **report time**,
from the issue text (plus a traceback if the reporter pasted one). It needs no failing run.

## How BugTrail uses Relate

```mermaid
flowchart LR
  Repo -->|HAS_FILE| File
  File -->|CONTAINS| Class
  File -->|CONTAINS| Function
  File -->|IMPORTS| File
  Class -->|HAS_METHOD| Function
  Class -->|INHERITS| Class
  Function -->|CALLS| Function
  Function -->|"TESTS (test → code)"| Function
  Function -->|IMPLEMENTS_HOOK| Function
  Function ---|"CO_CHANGED {count}"| Function
  Commit -->|MODIFIED| Function
```

| Relate feature | What BugTrail does with it | Why |
|---|---|---|
| Embedded Python package (`relate-db` 1.5), single-file store | One `.rl` per repo snapshot; `data/bugtrail.rl` is committed | Judges and agents open the same file the CLI and MCP servers use; nothing to deploy. The benchmark and the Action build one `.rl` per repo snapshot the same way |
| Explicit transactions, `UNWIND $rows` + `MERGE` on unique constraints | Ingest is one transaction, replacing the repo's slice | Re-indexing is idempotent; a crash never leaves a half store |
| `FULLTEXT INDEX` (functions, commit messages) | BM25 over names, split identifiers, docstrings, code | Issues quote identifiers and error words |
| `VECTOR INDEX` with filter columns `WITH [f.repo, f.is_test]` | Cosine over local bge-small embeddings | Issues that describe behaviour without naming code |
| Hybrid search **in one Cypher statement** (`CALL () { SEARCH … UNION ALL SEARCH … }` + RRF) | Fused ranking, then one exact-match pass for names the issue mentions | One round trip; the ranking is plain Cypher you can read in the browser |
| Graph traversal | Evidence paths, tests to run, co-change warnings, `next_hop`, `explain_path` | The graph explains and navigates (see Results: it doesn't re-rank) |
| Git history as a graph (`Commit`-`MODIFIED`→`Function`, `CO_CHANGED`) | Recent commits, "usually changes with", past-fix memory | History is cut at the bug's base commit: no leakage (tested) |
| `relate serve --mcp stdio --read-only --safe` | Second MCP server in `.mcp.json`, next to ours | Claude Code can ask Relate directly, read-only |
| Relate skill (`relate skill install --agent claude-code`) | Installed by `bugtrail install-claude` | The agent knows Relate's Cypher dialect |
| `@relate/relate-wasm` | The whole triage runs in a browser worker, same Cypher as Python | Zero-install demo; a parity test checks the browser ranks like Python |
| `relate clone` | Compacts a store after a big load (75 MB → 19 MB on pytest) | Small committed stores |

The `next_hop` tool follows Michael Hunger's "Graph-Walking Agent Cursor" idea from
[jexp/relate-ideas](https://github.com/jexp/relate-ideas). Given a node, it returns only the
edges the store actually has, grouped, with why each one might matter, so an agent walks
the graph instead of writing free-form Cypher. The CLI follows the same list's "Agent CLI
Ergonomics": stable JSON, `describe`, exit codes, token budgets.

**Inspect the store yourself** (Relate CLI):

```powershell
relate query --database data/bugtrail.rl "MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n"
relate query --database data/bugtrail.rl "MATCH (t:Function)-[:TESTS]->(f:Function {name: 'send'}) RETURN t.qname, f.qname LIMIT 5"
relate query --database data/bugtrail.rl "MATCH (a:Function)-[r:CO_CHANGED]-(b:Function) RETURN a.qname, b.qname, r.count ORDER BY r.count DESC LIMIT 5"
relate query --database data/bugtrail.rl "MATCH (c:Commit) SEARCH c IN (FULLTEXT INDEX commit_text FOR 'proxy auth' LIMIT 5) SCORE AS s MATCH (c)-[:MODIFIED]->(f) RETURN c.message, f.qname, s"
```

**Why a single-file store**: the result is something you can open and check (not
`:memory:`), and one file is easier to ship and verify than a directory store.

## Results

150 SWE-bench bugs (psf/requests 37, pytest 102, flask 11), one Relate store per bug at its
base commit, history cut there. The evaluation config was frozen before each run (decisions
in [docs/decisions.md](docs/decisions.md)). No LLM; 0 €.

| System (frozen Phase 6 run) | At least one fixed file in top 5 | All fixed files in top 5 | File MRR | Fn recall@10 | s/bug |
|---|---|---|---|---|---|
| **hybrid_mentions** (one Relate search: BM25 + vector + issue mentions) | **0.90** [0.85, 0.95] | **0.75** [0.67, 0.81] | 0.75 | 0.54 | < 1 |
| LangGraph agent, local qwen3:4b, same tools over MCP | – | 0.77 | 0.77 | 0.54 | 59 |

- **At least one fixed file in top 5**: at least one file the real fix changed is among
  the 5 files BugTrail ranks first. It is computed from the frozen run's outputs, with
  nothing re-run or re-tuned.
- **All fixed files in top 5** (`file_acc@5`, the metric pre-registered for the benchmark):
  *every* file the fix changed must be in the top 5. The two differ because **40 of the
  150 fixes touch several files**.
- 95% bootstrap CIs, 10,000 resamples.
- Latency: about 0.1–0.2 s per triage once the embedding model is loaded (CLI and MCP);
  0.5–1.3 s in the browser.

### Similar past fixes: a hint, not a result

Inspired by RepoMem (ICLR 2026), BugTrail indexes commit messages (FULLTEXT + VECTOR in
Relate) and follows `MODIFIED` from the most similar past commits to the functions they
changed.

**Measured** (pre-registered, tuned on 68 dev bugs, one run on the frozen 150), as seeds
added to the ranking:

- file MRR **+0.006 [−0.008, +0.022]**, Holm p = 0.58; fn recall@10 +0.005;
- on the 134 bugs whose fixed functions have pre-issue history: +0.006 [−0.010, +0.023].

Positive but not significant. The seeds rescued **0** bugs whose fix search had missed (and
lost none), so past fixes ship as an **evidence panel only** and never change the ranking. Its reach is real but narrow: for 58 of 150 bugs, one of the 5 most similar
past commits modified a function the real fix changed. That is an upper bound, not a
result.

The worked example is SWE-bench psf__requests-2153 ("Uncaught socket.timeout during post"):

- search misses the fix;
- on the benchmark's snapshot (the repo when the fix PR was opened, 2014-07-30), the panel
  shows "Handle socket errors in iter_content", six days older than the PR, which modified
  `Response.iter_content`, the function the fix changed.
- To be exact about time: the GitHub issue (#2045) was filed on 2014-05-16, ten weeks
  *before* that commit. So it is an earlier commit on the same function, made while the
  issue was open, not something a triager could have seen on the day of the report.
  SWE-bench dates a bug by its fix PR, and every BugTrail number uses that snapshot.

Report: [docs/past_fix_memory_results.md](docs/past_fix_memory_results.md).

### What didn't work (measured, reported)

- **Graph edges don't improve ranking.** Expanding the search hits along
  CALLS/TESTS/CO_CHANGED edges vs not doing it, on the same 150 bugs: file MRR −0.001
  [−0.016, +0.013]. Only 1 of 1,500 top-10 hits got its best path from an edge.
- **A local LLM agent doesn't beat one search.** qwen3:4b over the same MCP tools: file MRR
  +0.019 [−0.021, +0.060], 60× slower. It never used a graph hop to move a gold function
  up (0 of 150). The agent stays opt-in.
- **Test selection: no measured win for the graph.** Pre-registered, test-file level, n =
  149. Graph + text fused vs text search over tests, right test file in the top 3: +0.003,
  p = 1.00. Graph edges alone were worse than vector search over tests (−0.11, p = 0.003).
  Tests to run are still listed from graph edges, for their reason ("tests
  `get_auth_from_url`, suspect #1").
- **Past-fix seeds don't measurably re-rank** (file MRR +0.006, not significant; above).
- The traceback bonus (frames as seeds) is **not measured** by any number here (D33).

**So the graph's job in BugTrail is explanation and navigation, not ranking:**

- every suspect carries a typed path (``query -[mentions `Session.send`]->``, `bm25#2`,
  `CO_CHANGED`, `similar past fix → MODIFIED`);
- the tests, co-changes, past fixes and `next_hop` answer the follow-up questions.

Details: [docs/results.md](docs/results.md), [docs/phase6_results.md](docs/phase6_results.md),
[docs/test_selection_results.md](docs/test_selection_results.md),
[docs/past_fix_memory_results.md](docs/past_fix_memory_results.md). The protocol is in
[docs/past_fix_memory_design.md](docs/past_fix_memory_design.md) and the other
`*_design.md` files: dev-set tuning, one run on the frozen 150, paired tests, Holm
correction.

## How BugTrail compares

Different kinds of tools serve different moments in a bug's life. This compares
categories, not specific projects.

| | Crash-time tools | Agent-memory tools | **BugTrail** |
|---|---|---|---|
| Start from | A stack trace or runtime data from a failing run | What a coding agent saw in earlier sessions | **The bug report text** (plus a traceback if one is pasted) |
| Answer | Where did this crash come from? | What did the agent already look at? | Where should I start reading, what should I run, what changed with it, what was fixed before? |
| Need | A run that reproduces the bug | Earlier agent sessions | The issue text and the repository |

BugTrail starts from the bug report, before anyone has reproduced the bug. Once someone
can reproduce it, a crash-time tool has more to work with.

## Claude Code (MCP) and the GitHub Action bot

**Claude Code.** `.mcp.json` starts two long-lived servers on `data/bugtrail.rl`:

- `bugtrail` (12 tools: `triage`, `next_hop`, `explain_path`, `tests_for`, `co_changed`,
  …);
- Relate's own read-only server.

Open Claude Code in the clone and ask "Triage https://github.com/psf/requests/issues/6643
with bugtrail". Setup and a script: [docs/claude_code_demo.md](docs/claude_code_demo.md).
`uv run bugtrail install-claude` writes `.mcp.json` and installs the Relate skill.

**GitHub Action.** On a new issue, the bot indexes the repo and comments with next actions,
suspects, tests, co-changes, similar past fixes and the evidence graph. No LLM and no
secret beyond `GITHUB_TOKEN`. The comment never echoes the issue text, and `@` / `#N` are
neutralised. See [docs/github_action.md](docs/github_action.md); the browser's "Bot
comment" tab shows the exact comment for any issue.

## Cost

0.00 € end to end: local embeddings (fastembed, CPU), no API calls in triage. The optional
agent ran on a local Ollama model. `BudgetGuard` caps any paid call at 1 € (never reached).

## AI assistance, data and licenses

### Prior work

None. BugTrail was started on 2026-12-02, inside the contest period (first commit c94d51c);
only open-source libraries and public data are reused, listed below and in NOTICE.

- **Built during the contest.** There is no pre-existing code. Everything in this
  repository was written from December 2, 2026, inside the submission period. The git
  history shows it: the first commit is `c94d51c`, on 2026-12-02.
- **AI assistance (disclosure).**
  - *Building:* BugTrail was built with Claude Code (Anthropic), which wrote much of the
    code, tests and docs under the author's direction and review.
  - *Runtime:* the shipped product uses no LLM. Suspects, "why" sentences and next actions
    are templates over graph paths. The only model is a local embedding model (bge-small,
    CPU).
  - *Optional agent mode* (off by default, `python -m bugtrail.agent.run`) runs qwen3:4b
    locally through Ollama. qwen3:8b was used only in the Phase 6 evaluation. No hosted LLM
    is called.
  - *Demo video:* the voice-over is my own recording; DeepFilterNet 3 (local) removed the
    microphone hiss, and faster-whisper (local) transcribed the cut to check the timing.
- **Open-source libraries.** relate-db and `@relate/relate-wasm`, fastembed, FastMCP,
  LangGraph (optional agent), cytoscape.js and the Inter / JetBrains Mono fonts. All are
  listed with their licenses in [NOTICE](NOTICE) and `pyproject.toml`.
- **Licenses.** BugTrail is Apache-2.0. [NOTICE](NOTICE) lists third-party material:
  - Relate WASM (Apache-2.0), cytoscape (MIT) and the fonts (OFL-1.1), vendored in
    `web/vendor/`;
  - the SWE-bench data (MIT): benchmark issues, base commits and gold patches;
  - third-party code inside the stores: the demo store holds psf/requests (Apache-2.0);
    the evaluation stores, built locally and not committed, hold requests, pytest (MIT) and
    flask (BSD-3-Clause), plus marshmallow, astroid and fastapi for the dev set;
  - a few public psf/requests issue texts, used as demo inputs.
- **Personal data.** None stored: commit authors are a hash of their email, and the
  browser keeps fetched issues in memory only.
- **Relate feedback.** What we found while building is written up, with repros, in
  [docs/relate_notes.md](docs/relate_notes.md):
  - store compaction from Python;
  - the `relate info` path argument;
  - an agent-feedback hint;
  - git-to-graph stopping on one malformed commit date in psf/requests.

## Limitations and next steps

- Python repositories only (AST parser). Function-level history is matched by name, so
  renamed functions lose their older history.
- History is the last 1,000 commits touching `.py` files. Commit messages are subject lines
  only.
- The browser graph is a newer psf/requests than each benchmark bug's commit, so live
  ranks can differ from the frozen ones. The page says which one it shows.
- SWE-bench dates a bug by its fix PR and snapshots the repo at that PR's base commit. The
  report itself can be older: for psf__requests-2153 it is ten weeks older. So the
  benchmark's history, and the past fixes shown for benchmark bugs, can include work done
  after the report. A GitHub issue URL is cut at the issue's own date.
- **Relate's git-to-graph extension: tried, not used** (details in
  [docs/relate_notes.md](docs/relate_notes.md)).
  - It isn't available on Windows.
  - In WSL it imports psf/requests at file level (4,138 commits in 1.9 s), but only after
    skipping one malformed 2011 commit date.
  - BugTrail needs function-level history, a cut at each bug's base commit, and hashed
    authors, so it keeps its own ingestion.
- Next:
  - other languages (tree-sitter);
  - commit bodies and PR descriptions in the past-fix memory.

**Related work** (context, not comparable numbers): LocAgent and ARISE (graph-guided code
localization), RepoMem (ICLR 2026: commit-history memory for code localization), which
inspired the past-fix memory.
