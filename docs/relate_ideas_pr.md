# Draft PR for jexp/relate-ideas

Opening it is on the to-do list at the top of `docs/progress.md`. Steps:

1. Fork https://github.com/jexp/relate-ideas.
2. Add the entry below under the closest category. The list has no bug/issue category; the
   best fits are "Developer tools / code intelligence" or the built-projects section,
   whichever exists at the time.
3. Add one screenshot (`docs/img/web_workspace_light.png`) or the video link.
4. Open the PR with the title and body below.

**PR title:** Add BugTrail: report-time bug triage on a Relate graph (built)

**PR body:**

> BugTrail starts from the bug report. Paste a GitHub issue and it returns the suspect
> functions, each with the graph path that explains why, plus the tests to run, the files
> that usually change with them, and similar past fixes from the repo's own history. It is
> built on Relate (embedded Python + WASM):
>
> - hybrid full-text + vector search fused with RRF in a single Cypher statement;
> - a code + tests + git-history graph in a single-file store;
> - `relate serve --mcp --read-only` next to its own MCP server;
> - a zero-install browser demo on `@relate/relate-wasm`.
>
> It implements two ideas from this list:
>
> - the **Graph-Walking Agent Cursor**, as a `next_hop` MCP tool that offers only the edges
>   the store has;
> - **Agent CLI Ergonomics**: stable JSON schema, `describe`, exit codes,
>   `--budget-tokens`.
>
> It is measured on 150 SWE-bench issues with pre-registration: at least one fixed file in the
> top 5 for 90% of them. The nulls are published too (graph re-ranking, past-fix seeds).
> Notes on Relate itself, including a git-to-graph repro, are in `docs/relate_notes.md`.
> Repo: https://github.com/zz75da/bugtrail. Demo: https://zz75da.github.io/bugtrail/
> Video (2 min): https://www.youtube.com/watch?v=ubrMLwkIJhk

**Entry text for the list:**

```markdown
- **[BugTrail](https://github.com/zz75da/bugtrail)** (built): report-time bug triage. A GitHub issue in; suspect functions with evidence paths, tests to run, co-change warnings and similar past fixes out. Hybrid FULLTEXT + VECTOR search with RRF in one Cypher statement, a `next_hop` MCP tool (Graph-Walking Agent Cursor), Relate's read-only MCP server, and a WASM browser demo. Measured on 150 SWE-bench issues. [Demo](https://zz75da.github.io/bugtrail/) · [Video](https://www.youtube.com/watch?v=ubrMLwkIJhk)
```
