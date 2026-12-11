## Inspiration

Bug reports arrive before anyone can reproduce them. A maintainer, or a coding agent,
reading a new issue on an unfamiliar codebase asks three questions: where do I start
reading, what do I run, and has this been fixed before? Crash-time tools need a failing run.
I wanted something that starts from the report itself.

## What it does

Paste a GitHub issue, or its URL. BugTrail returns:

- the functions most likely to need the fix, each with the typed graph path that explains
  why (`query -[mentions Session.send]->`, `bm25#2+vector#5`, `traceback -[adapters.py line 486]->`);
- the tests to run, as a ready pytest command;
- the files that usually change with the suspects;
- **similar past fixes**: past commits whose message is like the issue, and the functions
  they modified (issue → commit → function).

No LLM, 0 €. It runs four ways:

- in the browser (Relate WebAssembly, zero install): [zz75da.github.io/bugtrail](https://zz75da.github.io/bugtrail/);
- in Claude Code over MCP (12 tools, including `next_hop`, plus Relate's own read-only
  server);
- as a GitHub Action that comments on new issues;
- as a CLI with stable JSON, exit codes, `describe` and token budgets.

Try it in 5 minutes: [JUDGES.md](https://github.com/zz75da/bugtrail/blob/main/JUDGES.md).

## How I built it

- **Ingest.** Python AST into one Relate single-file store per repository snapshot:
  - functions, classes and files;
  - CALLS, TESTS, IMPLEMENTS_HOOK, IMPORTS and INHERITS edges;
  - git history as Commit-MODIFIED→Function and CO_CHANGED.
  - History is cut at the snapshot's commit, and a leakage test enforces it.
- **Search.** All in Cypher:
  - FULLTEXT and VECTOR indexes (local bge-small embeddings, filter columns);
  - BM25 + vector fused with reciprocal rank fusion in one statement
    (`CALL () { SEARCH … UNION ALL SEARCH … }`);
  - then exact lookups of what the issue names.
- **Past-fix memory.** FULLTEXT + VECTOR indexes over commit messages, then one MODIFIED
  hop.
- **Browser.** The same Cypher on `@relate/relate-wasm` in a web worker. A parity test
  checks, under Node, that the browser ranks like Python on all 37 psf/requests benchmark
  bugs.
- **Agents.** A `next_hop` tool (Michael Hunger's "Graph-Walking Agent Cursor" idea) offers
  only the edges the store has. `relate serve --mcp --read-only` sits next to it in
  `.mcp.json`.

## Measured, honestly

150 SWE-bench issues (requests, pytest, flask), one store per bug at its base commit. The
configs were frozen before each run, with paired tests, confidence intervals and Holm
correction.

- **At least one fixed file in the top 5: 90%** [85, 95]. All fixed files in the top 5:
  75% [67, 81]. 40 of the 150 fixes touch several files.
- **What didn't work** (published):
  - graph expansion doesn't re-rank (file MRR −0.001);
  - a local LLM agent over the same tools isn't better than one search;
  - graph-based test selection didn't beat text search over tests.
  - So the graph's job in BugTrail is explanation and navigation.
- **Past-fix memory:** pre-registered, one run. As ranking seeds it is a hint, not a result
  (file MRR +0.006 [−0.008, +0.022], Holm p = 0.58, not significant), so it ships as an
  evidence panel.
  - For 58 of the 150 bugs, a similar past commit modified a function the fix changed (an
    upper bound).
  - For psf__requests-2153, search misses the fix, but on the benchmark's snapshot the
    panel shows an earlier commit on the same function, made while the issue was open.

## Challenges I ran into

- Making the graph earn its place honestly. Several plausible graph features measured as
  null, and I reported them instead of tuning until something looked good.
- Leakage: building 150+ stores, each cut at its own base commit. An old issue shown on
  today's graph must not see its own fix as a "past fix", so the panel cuts at the issue
  date.
- Keeping the browser and Python bit-for-bit consistent.

## Accomplishments that I'm proud of

- **90% from the issue text alone.** On 150 real issues, at least one fixed file is in the
  top 5, with no LLM and at a cost of 0 €.
- **One Relate graph, four ways to use it.** The CLI, the browser, Claude Code over MCP and
  the GitHub Action all read the same store with the same Cypher. A parity test shows the
  browser ranks exactly like Python on all 37 psf/requests benchmark bugs.
- **It works outside my machine.** The bot triaged real issues on a fork of psf/requests in
  under a minute per run. The 5-minute judge path was tested on a clean Windows PC.
- **Honest numbers.** The evaluations were pre-registered, each configuration was frozen
  before its single run on the 150 bugs, and the results that didn't work are published
  next to the ones that did.

## What I learned

- Relate's hybrid search in a single Cypher statement makes the ranking inspectable.
- A pre-registered null result is more useful to the next person than an unreported "win".

## What's next for BugTrail

- Other languages (tree-sitter).
- Commit bodies and PR descriptions in the past-fix memory.
- Report-dated history for benchmarks. SWE-bench snapshots the repository at the fix PR,
  which can be weeks after the report.

## Relate capabilities used

BugTrail is an independent hackathon entry, not a Relate or Neo4j product. Relate is named
here only to say what it is built on.

- **`relate-db` 1.5.0, embedded in Python:** one single-file store (`.rl`) per repository
  snapshot, with functions, classes, files, commits and their edges. Opened in-process by
  the CLI, the MCP server and the GitHub Action.
- **Cypher (openCypher):** every graph read: suspects, tests, co-changes, past fixes,
  `next_hop`, `explain_path`.
- **FULLTEXT indexes:** BM25 over function names, qualified names, docstrings and the
  identifiers in their code, and over commit messages (`SEARCH … SCORE AS`).
- **VECTOR indexes:** cosine search over local bge-small embeddings of functions and commit
  messages, filtered inside `SEARCH` on `repo` and `is_test`.
- **Hybrid search in one statement:** BM25 and vector results fused with reciprocal rank
  fusion inside a single Cypher query (`CALL () { SEARCH … UNION ALL SEARCH … }`).
- **`relate` CLI:** `relate query --database data/bugtrail.rl` (JUDGES.md step 2) and
  `relate skill install --agent claude-code`.
- **Relate MCP server:** `relate serve --mcp stdio --read-only --safe` in `.mcp.json`, next
  to BugTrail's own MCP server, on the same store.
- **`@relate/relate-wasm` 1.5.0:** the browser demo runs the same Cypher on the same graph
  in a web worker, with no server.

## Third-party tools

All open source or free to use; licenses are in
[NOTICE](https://github.com/zz75da/bugtrail/blob/main/NOTICE). AI tools are listed
separately below.

- **Python and its `ast` module:** parsing code into the graph.
- **Git:** commit history for the MODIFIED and CO_CHANGED edges.
- **fastembed + BAAI/bge-small-en-v1.5:** local CPU embeddings (see AI tools).
- **MCP Python SDK (FastMCP):** BugTrail's MCP server.
- **cytoscape.js; Inter and JetBrains Mono fonts:** the browser graph view and typography.
- **Node.js:** the browser-vs-Python parity test.
- **LangGraph, langchain-ollama, langchain-mcp-adapters:** the optional, off-by-default
  local agent mode.
- **LlamaIndex (core):** a retrieval baseline, in the evaluation only.
- **matplotlib:** the result charts.
- **SWE-bench, SWE-bench Lite and Verified (data):** the 150-issue benchmark.
- **uv, pytest, ruff:** packaging, tests, lint.
- **GitHub Actions (`actions/checkout`, `astral-sh/setup-uv`, `actions/cache`), GitHub
  Pages, GitHub REST API:** CI, the triage bot, hosting the browser demo, fetching an issue
  by URL.
- **Playwright (with Microsoft Edge), ffmpeg:** screenshots and the demo GIF and video
  (development only, not shipped).

## AI tools used

- **Claude Code (Anthropic), development only:** wrote much of the code, tests and docs
  under my direction and review.
- **qwen3:4b via Ollama (local), runtime, optional and off by default:** the opt-in agent
  mode (`python -m bugtrail.agent.run`). Never used by `bugtrail triage`, the browser, the
  MCP tools or the bot.
- **qwen3:8b via Ollama (local), development evaluation only:** compared in the agent
  benchmark, then dropped. Not shipped as a default.
- **bge-small-en-v1.5 via fastembed (local, CPU), runtime:** the embedding model for vector
  search. Not a generative model.
- **DeepFilterNet 3 (local, CPU), demo video only:** removed microphone hiss from my recorded voice-over. The voice and words are mine.
- **faster-whisper base.en (local, CPU), demo video only:** transcribed the cut to check that each voice line sits in its scene. Nothing generated.

**No hosted LLM is called at runtime, and no API key is needed.** Default triage writes its
suspects, "why" sentences and next actions from templates over graph paths.

## Originality and disclosure

- **New work.** There is no pre-existing code. Everything was written from December 2,
  2026, inside the contest period. The git history shows it: the first commit is `c94d51c`,
  on 2026-12-02.
- **AI assistance.**
  - *Building:* I built BugTrail with Claude Code (Anthropic), under my direction and
    review.
  - *Runtime:* there is no hosted LLM. Triage is templates over graph paths, plus a local
    embedding model (bge-small, CPU).
  - An optional, off-by-default agent mode runs a local qwen3 model via Ollama.
  - *Demo video:* my own voice; DeepFilterNet 3 (local) removed the mic hiss, and
    faster-whisper (local) transcribed the cut to check the timing.
- **Open-source libraries.** relate-db, `@relate/relate-wasm`, fastembed, FastMCP,
  LangGraph (optional), cytoscape.js, Inter and JetBrains Mono. Licenses are in NOTICE.
- **Data.**
  - SWE-bench (MIT) for the benchmark.
  - The stores hold third-party code: psf/requests (Apache-2.0) in the committed demo
    store; requests, pytest (MIT) and flask (BSD-3-Clause) in the local evaluation stores.
  - A few public psf/requests issue texts are used as demo inputs.
  - All are listed in NOTICE.
