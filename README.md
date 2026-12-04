# BugTrail

Graph-native bug localization on a single-file Relate store. Given a bug report, BugTrail
ranks the files and functions most likely to need the fix, and shows the path of
relationships that explains why. Built for the Relate by Neo4j Hackathon.

> Skeleton (Phase 6). Sections marked TODO are filled in Phases 7–9.

## 1. Use case

- **Who:** a developer, or a coding agent such as Claude Code, landing on an unfamiliar
  Python codebase with a bug report.
- **Problem:** where to start reading. BugTrail returns the likely files and functions,
  each with the evidence path that led there.

![BugTrail in the browser: a benchmark issue, its suspects and the real fix at #1, the evidence path, a neighbour walk, the Benchmark tab](docs/img/bugtrail_demo.gif)

**Try it in your browser** (no install, no server: Relate's WebAssembly engine in a web
worker): `uv run python -m http.server 8080 --directory web`, then open
http://localhost:8080. See [web/README.md](web/README.md).

| Workspace (light) | Workspace (dark) |
|---|---|
| ![workspace, light theme](docs/img/web_workspace_light.png) | ![workspace, dark theme](docs/img/web_workspace_dark.png) |
| **Evidence graph + next_hop drawer** | **Under the hood: every Cypher statement** |
| ![graph with the neighbours drawer](docs/img/web_graph_light.png) | ![Cypher log](docs/img/web_under_the_hood_dark.png) |
| **Benchmark: all 150 frozen results, misses included** | **The GitHub Action's comment, previewed** |
| ![benchmark tab](docs/img/web_benchmark_light.png) | ![bot comment preview](docs/img/web_bot_comment_light.png) |

## 2. How it uses Relate

- Graph model: `Repo`, `File`, `Class`, `Function`, `Commit` nodes; `CALLS`, `TESTS`,
  `CO_CHANGED`, `IMPLEMENTS_HOOK`, `HAS_METHOD`, `INHERITS` relationships.
  TODO: Mermaid diagram.
- Search: full-text (BM25), vector index (local fastembed embeddings), hybrid fusion in
  Cypher, graph expansion. TODO: list the 4 index/search features precisely.
- MCP: our `bugtrail-mcp` server (9 high-level tools) plus Relate's own read-only MCP
  server, both registered in `.mcp.json`.
- What the relationships are for (measured, see Results): ranking gains come from text
  search and mentions; the graph is used to **explain** a result and to **navigate** from
  where search lands to the code that needs the fix. Example (psf__requests-2193): search
  ranks `HTTPAdapter.get_connection` 2nd, the fix is in `HTTPAdapter.send`, and the path
  is `get_connection -[CO_CHANGED]- send`. TODO: final README example.

## 3. Mode and why

Single-file store (`data/bugtrail.rl`): portable, committed, opened read-only by judges.
Not in-memory (nothing to inspect afterwards), not a directory store (one file is easier to
ship and verify). TODO: expand.

## 4. Setup and run

TODO: Windows PowerShell and macOS/Linux; `uv sync`; `invoke demo`; zero-cost path first:

```powershell
uv sync
uv run bugtrail doctor                                                  # environment check
uv run bugtrail triage https://github.com/psf/requests/issues/6643      # GitHub issue URL
uv run bugtrail triage --issue-file data/demo_issue.md --json           # bugtrail.triage/v1
uv run bugtrail triage --issue-file bug.md --traceback crash.txt --budget-tokens 600
uv run bugtrail describe                                                # commands, exit codes, schema
```

`triage` returns next actions: suspects (each with its evidence path and a one-line why),
tests to run, recent commits on the suspects, and files that usually change with them.
Traceback frames are used as extra seeds; **this traceback bonus is not part of any
measured result below** (decision D33).
**Test selection: no measured win for the graph.** On the 150-bug benchmark (pre-registered,
test-file level, n = 149), graph + text fused was no better than text search over tests
(right test file in the top 3: +0.003, p = 1.00). Graph edges alone did significantly worse
than vector search over tests (−0.11, p = 0.003)
([test_selection_results.md](docs/test_selection_results.md)). Tests to run are still built
from graph edges, for their explanation ("tests `get_auth_from_url`, suspect #1"); the
graph's role is explanation and next actions, not ranking.

Opt-in local agent (Phase 6, not the default):

```powershell
uv run python -m bugtrail.agent.run --issue-file data/demo_issue.md --brain det     # no LLM
uv run python -m bugtrail.agent.run --issue-file data/demo_issue.md --brain qwen3:4b  # local Ollama
```

## 5. Where the data lives

`data/bugtrail.rl` (psf/requests at a pinned commit, every layer). TODO: `relate` CLI
inspection and example Cypher queries.

## 6. Results

150 SWE-bench bugs from requests, pytest and flask, one Relate store per bug at its base
commit, a frozen comparative benchmark (configs pre-registered before each run):

| System | file_acc@5 | file MRR | fn R@10 | s/bug |
|---|---|---|---|---|
| hybrid_mentions (one Relate search: BM25 + vector + issue mentions) | 0.75 | 0.75 | 0.54 | < 1 |
| LangGraph agent, local qwen3:4b, same tools over MCP | 0.77 | 0.77 | 0.54 | 59 |

- The agent's gain over one search is not established (file MRR +0.019 [−0.021, +0.060]),
  so hybrid_mentions is the default and the agent is opt-in.
- Graph edges do not improve ranking (Phase 5b and 6); the graph is used to explain results
  and to navigate from them.

Details: [docs/results.md](docs/results.md), [docs/phase6_results.md](docs/phase6_results.md).
TODO: chart.

## 7. Using it from Claude Code (MCP)

TODO (Phase 7). `.mcp.json` registers `bugtrail` and `relate`.

## 8. Infrastructure as Code

TODO (Phase 8): what Terraform deploys, cost, destroy command.

## 9. Cost report

0.00 EUR so far: local embeddings and local Ollama models only (`BudgetGuard`, cap 1 EUR).
TODO: final figure from `runs/costs.jsonl`.

## 10. Limitations, next steps, related work

TODO. Related work (context only, not comparable): LocAgent, ARISE.
