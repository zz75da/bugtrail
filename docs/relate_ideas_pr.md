# PR for jexp/relate-ideas

The repo is a Relate markdown vault: each idea is a file in `Project/` (frontmatter =
properties, wikilink lists = relationships), and the README lists it under a category. The
other "built" PRs add `Project/<name>.md` and one README line, so this one does the same.
Every wikilink target below was checked to exist (2026-12-09).

## Steps (all in the browser)

1. Fork https://github.com/jexp/relate-ideas (keep "Copy the main branch only" ticked).
2. In the fork: **Add file → Create new file**, name it `Project/bugtrail.md`, paste the
   file below. Commit to a **new branch** `add-bugtrail`.
3. On that branch, edit `README.md`: in **Software & Code Intelligence**, after the
   **Code Graph** item (the one ending "Graphicle — which already has a RelateDB port.*"),
   paste the README line below. Commit to the same branch.
4. **Contribute → Open pull request** (base `jexp/relate-ideas` `main`), with the title and
   body below.

## `Project/bugtrail.md`

```markdown
---
type: Project
name: bugtrail
IN_CATEGORY:
  - "[[Category/Tooling & Developer UX]]"
RELATED_IDEA:
  - kind: implements
    reason: a next_hop MCP tool that lists only the edges the store has, with why each may matter; the agent picks one and calls it again
    target: "[[Project/the-graph-walking-agent-cursor]]"
  - kind: implements
    reason: stable JSON schema, describe, exit codes and --budget-tokens on the triage CLI
    target: "[[Project/agent-cli-ergonomics]]"
  - kind: complements
    reason: the same code graph (functions, calls, tests, git history), queried from the bug report instead of from a function
    target: "[[Project/code-graph]]"
USES_TECH:
  - "[[Technology/Cypher]]"
  - "[[Technology/MCP]]"
  - "[[Technology/Python]]"
  - "[[Technology/RelateDB]]"
  - "[[Technology/WASM]]"
---

# BugTrail: Report-Time Bug Triage

> Before anyone can reproduce a bug, BugTrail tells you where to look, and shows you why.

**Built:** [github.com/zz75da/bugtrail](https://github.com/zz75da/bugtrail)
· [live in the browser](https://zz75da.github.io/bugtrail/) (RelateDB WASM)
· [2-minute video](https://www.youtube.com/watch?v=r5ObL7MrFic)

## What

Paste a GitHub issue, or its URL. BugTrail returns the functions most likely to need the
fix, each with the graph path that explains why, the tests to run, the files that usually
change with them, and similar past fixes from the repo's own history. Crash-time tools
need a failing run; this starts from the report.

Code, tests and git history are one graph: `(:Function)`, `CALLS`, `TESTS`, `(:Commit)`,
`MODIFIED`, `CO_CHANGED`. One Cypher statement fuses a FULLTEXT and a VECTOR search with
RRF, then looks up what the issue names. Past fixes come from full-text and vector indexes
over commit messages. No LLM, no API key.

It runs four ways on the same store: a CLI, a GitHub Action that comments on new issues,
an MCP server for coding agents (with Relate's own read-only MCP server next to it), and a
zero-install browser demo where the whole triage runs in RelateDB WASM.

Measured on 150 real SWE-bench issues, pre-registered, one frozen run: at least one fixed
file in the top 5 for 90% [85, 95], all fixed files for 75% [67, 81]. The nulls are
published too: graph edges explain results but didn't improve ranking, and past fixes
were a hint, not a result (Holm p = 0.58), so they're shown as evidence and never re-rank.

## Why RelateDB

Each repo snapshot is one `.rl` file: the CLI, the MCP servers and the Action open it
in-process, with nothing to deploy, and judges can query the committed store with the
Relate CLI. Hybrid search is plain Cypher (`CALL () { SEARCH … UNION ALL SEARCH … }`), so
the ranking can be read and replayed in the browser, where a parity test checks that the
WASM engine ranks like Python. `relate serve --mcp stdio --read-only --safe` gives agents
raw read access beside BugTrail's own tools, on the same store.
```

## README line

Paste after the Code Graph item in **Software & Code Intelligence**:

```markdown
- **[BugTrail](Project/bugtrail.md)** *(built: [repo](https://github.com/zz75da/bugtrail), [live](https://zz75da.github.io/bugtrail/))*: report-time bug triage
  on a code + tests + git-history graph: from the issue text, suspect functions with the path that explains each, tests to run,
  co-changes and similar past fixes. A `next_hop` MCP tool walks the graph. Measured on 150 SWE-bench issues.
```

## PR title

```
Add BugTrail (built): report-time bug triage on a Relate graph
```

## PR body

```
BugTrail starts from the bug report. Paste a GitHub issue and it returns the suspect functions, each with the graph path that explains why, plus the tests to run, the files that usually change with them, and similar past fixes from the repo's own history.

Built on Relate (embedded Python + WASM):
- hybrid FULLTEXT + VECTOR search fused with RRF in a single Cypher statement;
- a code + tests + git-history graph in a single-file store;
- `relate serve --mcp stdio --read-only --safe` next to its own MCP server;
- a zero-install browser demo on `@relate/relate-wasm`.

It implements two ideas from this vault: the Graph-Walking Agent Cursor (a `next_hop` MCP tool that offers only the edges the store has) and Agent CLI Ergonomics (stable JSON schema, `describe`, exit codes, `--budget-tokens`).

Measured on 150 SWE-bench issues with pre-registration: at least one fixed file in the top 5 for 90% of them. The nulls are published too.

This PR adds `Project/bugtrail.md` and one line under Software & Code Intelligence. All wikilinks point to existing files.

Repo: https://github.com/zz75da/bugtrail
Demo: https://zz75da.github.io/bugtrail/
Video: https://www.youtube.com/watch?v=r5ObL7MrFic
```
