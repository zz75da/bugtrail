# Claude Code + BugTrail: the demo

Claude Code is the agent. BugTrail gives it two MCP servers on the same read-only Relate store
(`data/bugtrail.rl`, psf/requests at a pinned commit):

| Server | Started by | Tools |
|---|---|---|
| `bugtrail` | `uv run bugtrail-mcp --db data/bugtrail.rl` | `triage`, `next_hop`, `tests_for`, `explain_path`, `co_changed`, `get_code`, `search_code`, `find_symbol`, `neighbors`, `trace_test`, `graph_stats`, `run_cypher` (read-only) |
| `relate` | `relate serve --mcp stdio --database data/bugtrail.rl --read-only --safe` | `read_cypher`, `get_schema` (Relate's own server) |

Both are long-lived. Claude Code starts each server once per session, so the store and the
embedding model load once (about 3 s) and every later `triage` call takes about 0.1–0.2 s.

## Setup (zero to one command)

The repo ships a `.mcp.json`, so opening Claude Code in the clone is enough when `uv` and
`relate` are on PATH. Otherwise:

```powershell
uv sync
uv run bugtrail doctor          # Python, Relate package + CLI, store, model
uv run bugtrail install-claude  # writes .mcp.json (absolute relate path if needed) + Relate skill
```

Restart Claude Code in the repo folder and approve the two project servers when asked
(`/mcp` lists them).

## Script (what to type, what should happen)

### 1. Triage a real issue

> Triage https://github.com/psf/requests/issues/6643 with bugtrail. What should I read first,
> and which tests should I run?

Expected: Claude calls `bugtrail.triage` with the URL. The answer lists `requests.api.request`
and `requests.api.get` (named in the issue and in the traceback), `HTTPAdapter.send` (the
innermost repo frame of the traceback), the pytest command, and the files that usually
change with these. Each suspect comes with its evidence path.

The traceback bonus behind `HTTPAdapter.send` is a product feature, not a measured result
(decision D33).

Seen in a real run: Claude walked down from the wrappers to `HTTPAdapter.request_url`, and
`tests_for` found `test_request_url_handles_leading_path_separators`, whose docstring cites
#6643. That test exists because the demo store is a snapshot taken **after** #6643 was
fixed (commit 60389df6, 2024). Since then, upstream commit fd628095 (May 2026, "Preserve
leading slashes in request path_url") removed the guard and turned that test around: it now
checks that `//v:h` is kept. So the indexed `request_url` has no leading-slash guard, and
Claude may say so; both commits are MODIFIED edges of `HTTPAdapter.request_url` in the
store. On the day an issue is reported, its regression test doesn't exist yet. So triage
deliberately doesn't match issue numbers in docstrings: that would only work in hindsight.
The 150-bug benchmark avoids this by indexing each repository at the bug's base commit.

### 2. Walk the graph instead of guessing

> Use next_hop to explore from HTTPAdapter.send. Is there a test that covers it, and what
> changed together with it?

Expected: `next_hop("requests.adapters.HTTPAdapter.send")` returns the groups that exist
(CALLS out, CO_CHANGED, MODIFIED commits, its class, its file), each with why it may
matter. Claude then picks a target (for example a CO_CHANGED partner) and calls `next_hop`
on it. Every move is an edge the store offered; Claude writes no Cypher.

### 3. Justify a link

> Explain the path between requests.api.request and HTTPAdapter.send.

Expected: `explain_path` returns the shortest typed path and a Mermaid diagram. On the demo
store it is a single history edge, `requests.api.request <-[CO_CHANGED]-
requests.adapters.HTTPAdapter.send`: the two functions changed in the same commits
(3 times), a link the call graph alone doesn't show directly.

### 4. Ask Relate directly (its own MCP server)

> With the relate server, show the 5 most-changed non-test functions.

Expected: `relate.get_schema`, then `relate.read_cypher`, for example:

```cypher
MATCH (c:Commit)-[:MODIFIED]->(f:Function) WHERE f.is_test = false
RETURN f.qname, f.file, count(DISTINCT c) AS commits
ORDER BY commits DESC LIMIT 5
```

On the demo store: `HTTPAdapter.send` 35, `SessionRedirectMixin.resolve_redirects` 31,
`PreparedRequest.prepare_url` 27, `PreparedRequest.prepare_body` 25, `Session.request` 25.
Functions that no commit in the indexed history touched have no `change_count`.

Writes are refused (`--read-only`), and `--safe` refuses risky statement shapes.

## Why a `next_hop` tool

This is Michael Hunger's "Graph-Walking Agent Cursor" idea from
[jexp/relate-ideas](https://github.com/jexp/relate-ideas). The agent can only follow edges
the store actually has, so it can't hallucinate a relationship or write an expensive query.
Each step costs a few hundred tokens (k targets per group, paging with `rel` + `offset`).

## Notes

- The local LangGraph agent (qwen3:4b, opt-in) keeps its frozen Phase 6 toolset; `next_hop` is
  for Claude Code (D36).
- No LLM runs inside BugTrail: every "why" is a template over the graph. The only model is
  the local embedding model (bge-small-en-v1.5, CPU). Cost: 0 EUR.
