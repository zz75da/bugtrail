# BugTrail in 5 minutes (for judges)

Each step is copy-paste. Windows PowerShell first; macOS/Linux lines are given where they
differ. Steps 1–3 need no API key, account or money: no LLM runs, and the only model is a
local embedding model (bge-small, CPU). Step 4 uses Claude Code, so it needs an Anthropic
account.

| Step | Time | What you see |
|---|---|---|
| [0. Install uv and Relate](#0-install-uv-and-relate-once) | 1 min | two single-binary installers |
| [1. Triage a real issue with uvx](#1-triage-a-real-issue-with-uvx) | 1 min | suspects, tests to run, a similar past fix |
| [2. Open the store with the Relate CLI](#2-open-the-store-with-the-relate-cli) | 1 min | 3 Cypher queries, including the past-fix path |
| [3. The browser demo](#3-the-browser-demo) | 1 min | Relate in WebAssembly, no install |
| [4. From Claude Code](#4-from-claude-code) | 1 min | two MCP servers on the same store |

## 0. Install uv and Relate (once)

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
powershell -ExecutionPolicy ByPass -c "irm https://relatedb.ai/install.ps1 | iex"
```

macOS/Linux:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
curl -sSfL https://relatedb.ai/install.sh | bash
```

Open a new terminal afterwards, so both are on PATH. Relate is only needed for steps 2 and 4.

Step 1 needs no Git. Steps 2 and 4 clone the repo, so they need [Git](https://git-scm.com/).
It is often missing on Windows; install it with `winget install --id Git.Git -e`, then open
a new terminal.

## 1. Triage a real issue with uvx

The issue is psf/requests #2045, "Uncaught socket.timeout during post". It is
SWE-bench `psf__requests-2153`, one of the 150 benchmark bugs.

```powershell
uvx --from https://github.com/zz75da/bugtrail/archive/refs/heads/main.tar.gz bugtrail triage https://github.com/psf/requests/issues/2045 --before 2014-07-30
```

- **No Git needed:** uv downloads GitHub's source archive (about 17 MB) and builds it. If
  Git is installed, `uvx --from git+https://github.com/zz75da/bugtrail ...` does the same.
  Without Git, that form stops with "Git executable not found".
- **Windows, "failed to rename file ... Access is denied (os error 5)":** antivirus is
  scanning a package uv has just unpacked into its cache. Run the same command again; uv
  keeps what it already downloaded. If it repeats, close other terminals that run uv, run
  `uv cache clean`, then retry.
- **First run:** about 2 minutes, because uv builds BugTrail and downloads the embedding model
  (about 70 MB). Later runs take a few seconds.
- **Which graph:** BugTrail ships a demo graph of psf/requests inside the package and uses it
  from any folder. It notes that on stderr and writes nothing into your folder.
- **Why `--before 2014-07-30`:** "Similar past fixes" only shows commits older than this
  date.
  - It is the date of the fix PR (#2153), which is also the date SWE-bench uses.
  - Without the flag, BugTrail cuts at the issue's own date (2014-05-16). The demo graph's
    history starts on 2014-05-26, so that section would be empty.
  - Only that section is cut. The demo graph is today's psf/requests, so RECENT COMMITS and
    USUALLY CHANGES WITH THESE show 2023–2026 commits. The benchmark instead indexes each
    bug at its own base commit.

What to look for in the output:

- **SUSPECTS.** Each suspect comes with a `path:` line: the evidence, such as
  `query -[bm25#4+vector#7]->` or a traceback frame. For this bug, search does **not** find
  the real fix (`Response.iter_content`) in the top 5. That is a miss, shown as one.
- **TESTS TO RUN.** A ready `pytest` command.
- **SIMILAR PAST FIXES.** `9eab9f7415 2014-07-24 Handle socket errors in iter_content`, with
  `issue -> 9eab9f74 -> MODIFIED Response.iter_content`. That is the function the real fix
  changed.
  - This commit was made while the issue was open, ten weeks after it was filed.
  - So it shows what the panel is for (an earlier change to the same code), not a forecast.
  - Measured as a ranking signal, past fixes were not significant (Holm p = 0.58). They are
    evidence only: [past_fix_memory_results.md](docs/past_fix_memory_results.md).

Try `--format json` (stable schema, `bugtrail describe`) or `--format markdown` (the GitHub
bot's comment).

## 2. Open the store with the Relate CLI

The store is one file, `data/bugtrail.rl`, committed in the repo:

```powershell
git clone https://github.com/zz75da/bugtrail
cd bugtrail
```

**a. What is in the graph:**

```powershell
relate query --database data/bugtrail.rl "MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n ORDER BY n DESC"
```

Expected: 638 `Function`, 603 `Commit`, 78 `Class`, 37 `File`, 1 `Repo`.

**b. The tests that cover the function the fix changed** (TESTS edges come from the AST):

```powershell
relate query --database data/bugtrail.rl "MATCH (t:Function)-[:TESTS]->(f:Function {qname: 'requests.models.Response.iter_content'}) RETURN t.qname AS test"
```

Expected: 4 tests, including `test_iter_content_wraps_exceptions`.

**c. The past-fix path:** full-text search over commit messages, cut at a date, then one
MODIFIED hop:

```powershell
relate query --database data/bugtrail.rl "MATCH (c:Commit) SEARCH c IN (FULLTEXT INDEX commit_text FOR 'socket timeout exception' LIMIT 20) SCORE AS s WITH c, s WHERE c.date < '2014-07-30' MATCH (c)-[:MODIFIED]->(f:Function) RETURN substring(c.sha, 0, 8) AS sha, substring(c.date, 0, 10) AS date, f.qname AS modified, round(s, 2) AS score ORDER BY score DESC LIMIT 8"
```

Expected: `9eab9f74`, `2014-07-24`, `requests.models.Response.iter_content`.

- The `@910` and `@914` rows are the nested `generate` definitions inside it.
- BugTrail's own query fuses this with a VECTOR index over the same messages (RRF, in one
  statement). See `Q_COMMITS_HYBRID` in
  [past_fixes.py](src/bugtrail/retrieval/past_fixes.py).

The same queries work in `relate` without arguments (the interactive shell). The commands
are the same in bash and zsh.

## 3. The browser demo

Open <https://zz75da.github.io/bugtrail/>. Nothing is installed and there is no server:
`@relate/relate-wasm` runs the same Cypher in a web worker.

Without Pages, from the clone:

```powershell
uv run python -m http.server 8080 --directory web
```

Then open <http://localhost:8080>.

1. Click **Auth from URL**. The fix, `get_auth_from_url`, is suspect #1. Click a node to see
   `next_hop`: only the edges the store really has.
2. Click **Socket timeout (past fix)**. This is the bug from step 1:
   - the red bar shows the fix is not in the top 5;
   - **Similar past fixes** shows the same commit and the "changed the fixed function"
     badge;
   - the card states the date cut and that it is the fix PR's date.
3. Open the **Benchmark** tab: the 37 psf/requests bugs of the 150, misses included.
   - Any row re-runs live in the browser.
   - A parity test checks that the browser ranks like Python on all 37 bugs.
4. Open **Under the hood**: every Cypher statement that ran, with rows and timings.

## 4. From Claude Code

In the clone, the repo's `.mcp.json` starts two servers on the same store:

- `bugtrail`: 12 tools, including `triage`, `next_hop` and `explain_path`;
- `relate`: Relate's own server, `relate serve --mcp stdio --read-only --safe`.

```powershell
uv run bugtrail install-claude
claude
```

`install-claude` writes the absolute `relate` path into `.mcp.json` if `relate` is not on
PATH (otherwise it leaves the file as committed), and installs the Relate skill
(`relate skill install --agent claude-code`). Approve the two project servers when asked.
`/mcp` lists them.

- **`claude` not recognized:** the terminal command isn't installed. Either install it
  (`irm https://claude.ai/install.ps1 | iex`; macOS/Linux:
  `curl -fsSL https://claude.ai/install.sh | bash`) and open a new terminal, or skip the
  `claude` line and use the Claude Code extension in VS Code: open the cloned folder, then
  open a new Claude Code session there. It reads the same `.mcp.json`.
- Claude Code needs an Anthropic account. This step is optional; steps 1–3 need none.

Then ask:

> Triage https://github.com/psf/requests/issues/6643 with bugtrail, then use next_hop from
> the top suspect. Is there a test that covers it?

Then, using Relate's own server:

> With the relate server, show the 5 most-changed non-test functions.

More prompts and the expected answers: [docs/claude_code_demo.md](docs/claude_code_demo.md).

## By judging criterion

| Criterion | Where to look |
|---|---|
| Relate & connected context | Step 2 (one store: code, tests, history, commit-message indexes), the hybrid query in `Q_COMMITS_HYBRID`, step 4 (`relate serve --mcp`), step 3 (Relate WASM) |
| Functionality | Steps 1–4, each about a minute; the GitHub Action in [docs/github_action.md](docs/github_action.md) |
| Usefulness | Step 1's output (suspects, tests to run, co-changes, past fixes) and the Benchmark tab |
| Documentation & reproducibility | This file, [docs/results.md](docs/results.md), the pre-registered `*_design.md` files, `npm test --prefix web` |
| Creativity | Report-time triage, `next_hop`, evidence paths on every suspect |

## Where the claims are checked

| Claim | Evidence |
|---|---|
| At least one fixed file in the top 5: 90% [85, 95] of 150 issues. All fixed files: 75% [67, 81]. | [docs/results.md](docs/results.md), pre-registered and frozen |
| What didn't work (graph re-ranking, a local LLM agent, graph test selection) | README "What didn't work", [docs/decisions.md](docs/decisions.md) |
| Past fixes: a hint, not a result | [docs/past_fix_memory_results.md](docs/past_fix_memory_results.md) |
| No leakage from the future | `tests/test_git_history.py`; history is cut at each bug's base commit |
| Browser = Python | `npm test --prefix web` (parity on 37 bugs) |
