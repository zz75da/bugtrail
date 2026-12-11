# Devpost submission (draft)

The text to paste into Devpost's "About the project" box is
[devpost_story.md](devpost_story.md) (tables turned into lists, first person). This file
keeps the internal notes: rules, judging weights, tags and the gallery order.

From the official rules (<https://relate.devpost.com/rules>, checked by hand on
2026-12-04):

- **Deadline:** 6:00 PM PST, Friday, December 11, 2026 (03:00 Paris on Dec 12). Late
  entries are not accepted.
- **Editing:** "You may edit your submission until the deadline" (Section 4). Our target
  for submitting stays **Dec 9**, with edits possible until the deadline.
- **AI use (Sections 3–4):** describe any significant AI use **and** list the AI tools
  explicitly. See "AI tools used" below.
- **Judging weights:**

  | Criterion | Weight | Where BugTrail shows it |
  |---|---|---|
  | Relate & connected context | 30 | One Relate store for code, tests and history. FULLTEXT + VECTOR + RRF in one Cypher statement, commit-message indexes, `relate serve --mcp`, Relate WASM in the browser |
  | Functionality | 25 | CLI, browser, MCP (Claude Code) and GitHub Action all work; JUDGES.md runs each in a minute |
  | Usefulness | 20 | Starts from the bug report: suspects, tests to run, co-changes, past fixes. 90% of 150 real issues have a fixed file in the top 5 |
  | Documentation & reproducibility | 15 | JUDGES.md, pre-registered protocols, frozen configs, parity tests, NOTICE |
  | Creativity | 10 | Report-time triage; the `next_hop` graph cursor; evidence paths instead of opaque scores |

**Title:** BugTrail

**Tagline:** Report-time bug triage on a Relate graph. At least one fixed file in the top 5
for 90% of 150 real issues, from the issue text alone.

**Links:**
- Repo: https://github.com/zz75da/bugtrail
- Browser demo: https://zz75da.github.io/bugtrail/
- Video (1:50): https://www.youtube.com/watch?v=r5ObL7MrFic

## Inspiration

Bug reports arrive before anyone can reproduce them. A maintainer, or a coding agent,
reading a new issue on an unfamiliar codebase asks three questions: where do I start
reading, what do I run, and has this been fixed before? Crash-time tools need a failing run.
We wanted something that starts from the report itself.

## What it does

Paste a GitHub issue, or its URL. BugTrail returns:

- the functions most likely to need the fix, each with the typed graph path that explains
  why (`query -[mentions Session.send]->`, `bm25#2+vector#5`, `traceback -[adapters.py line
  486]->`);
- the tests to run, as a ready pytest command;
- the files that usually change with the suspects;
- **similar past fixes**: past commits whose message is like the issue, and the functions
  they modified (issue → commit → function).

No LLM, 0 €. It runs four ways:

- in the browser (Relate WebAssembly, zero install);
- in Claude Code over MCP (12 tools, including `next_hop`, plus Relate's own read-only
  server);
- as a GitHub Action that comments on new issues;
- as a CLI with stable JSON, exit codes, `describe` and token budgets.

## How we built it

- **Ingest.** Python AST into one Relate single-file store per repo snapshot:
  - functions, classes and files;
  - CALLS, TESTS, IMPLEMENTS_HOOK, IMPORTS and INHERITS edges;
  - git history as Commit-MODIFIED→Function and CO_CHANGED.

  History is cut at the snapshot's commit, and a leakage test enforces it.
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
configs were frozen before each run, with paired tests, CIs and Holm correction.

- **At least one fixed file in the top 5: 90%** [85, 95]. All fixed files in the top 5:
  75% [67, 81]. 40 of the 150 fixes touch several files.
- **What didn't work** (published):
  - graph expansion doesn't re-rank (file MRR −0.001);
  - a local LLM agent over the same tools isn't better than one search;
  - graph-based test selection didn't beat text search over tests.
  So the graph's job in BugTrail is explanation and navigation.
- **Past-fix memory:** pre-registered, one run: as ranking seeds it is a hint, not a result (file MRR +0.006
[−0.008, +0.022], not significant), so it ships as an evidence panel. For 58 of 150 bugs,
a similar past commit modified a function the fix changed (an upper bound). For psf__requests-2153,
search misses the fix, but on the benchmark's snapshot the panel shows an earlier commit on
the same function, made while the issue was open.

## Challenges

- Making the graph earn its place honestly. Several plausible graph features measured as
  null, and we reported them instead of tuning until something looked good.
- Leakage: building 150+ stores, each cut at its own base commit. An old issue shown on
  today's graph must not see its own fix as a "past fix", so the panel cuts at the issue
  date.
- Keeping the browser and Python bit-for-bit consistent.

## What we learned

- Relate's hybrid search in a single Cypher statement makes the ranking inspectable.
- A pre-registered null result is more useful to the next person than an unreported
  "win".

## What's next

- Other languages (tree-sitter).
- Commit bodies and PR descriptions in the past-fix memory.
- Report-dated history for benchmarks. SWE-bench snapshots the repo at the fix PR, which can
  be weeks after the report.

## Built with (Devpost tags)

**Final list (17 tags, Devpost allows 25).** Enter them one at a time in the "Built with"
field, pressing Enter after each:

`relate` · `relate-db` · `relate-wasm` · `cypher` · `python` · `javascript` ·
`webassembly` · `mcp` · `claude-code` · `fastembed` · `cytoscape.js` · `github-actions` ·
`github-pages` · `swe-bench` · `uv` · `ollama` · `langgraph`

The last two are for the optional local agent mode.

## Relate capabilities used (rules, Section 4)

Relate is named here only to say what BugTrail is built on. BugTrail is an independent
hackathon entry, not a Relate or Neo4j product.

| Capability | How BugTrail uses it |
|---|---|
| `relate-db` 1.5.0, embedded in Python | One single-file store (`.rl`) per repository snapshot: functions, classes, files, commits and their edges. Opened in-process by the CLI, the MCP server and the GitHub Action |
| Cypher (openCypher) | Every graph read: suspects, tests, co-changes, past fixes, `next_hop`, `explain_path` |
| FULLTEXT indexes | BM25 over function names, qualified names, docstrings and the identifiers in their code, and over commit messages (`SEARCH … SCORE AS`) |
| VECTOR indexes | Cosine search over local bge-small embeddings of functions and commit messages, filtered inside `SEARCH` on `repo` and `is_test` |
| Hybrid search in one statement | BM25 and vector results fused with reciprocal rank fusion inside a single Cypher query (`CALL () { SEARCH … UNION ALL SEARCH … }`) |
| `relate` CLI | `relate query --database data/bugtrail.rl` (JUDGES.md step 2); `relate skill install --agent claude-code` |
| Relate MCP server | `relate serve --mcp stdio --read-only --safe` in `.mcp.json`, next to BugTrail's own MCP server, on the same store |
| `@relate/relate-wasm` 1.5.0 | The browser demo runs the same Cypher on the same graph in a web worker, with no server |

## Third-party tools (rules, Section 4)

All open source or free to use; licenses in NOTICE. AI tools are listed separately below.

| Tool | Role |
|---|---|
| Python, `ast` (standard library) | Parsing code into the graph |
| Git | Commit history for the MODIFIED and CO_CHANGED edges |
| fastembed + BAAI/bge-small-en-v1.5 | Local CPU embeddings (see AI tools) |
| MCP Python SDK (FastMCP) | BugTrail's MCP server |
| cytoscape.js; Inter and JetBrains Mono fonts | Browser graph view and typography |
| Node.js | The browser-vs-Python parity test |
| LangGraph, langchain-ollama, langchain-mcp-adapters | Optional, off-by-default local agent mode |
| LlamaIndex (core) | A retrieval baseline in the evaluation only |
| matplotlib | Result charts in `docs/img/` |
| SWE-bench, SWE-bench Lite and Verified (data) | The 150-issue benchmark |
| uv, pytest, ruff | Packaging, tests, lint |
| GitHub Actions (`actions/checkout`, `astral-sh/setup-uv`, `actions/cache`), GitHub Pages, GitHub REST API | CI, the triage bot, the browser demo's hosting, fetching an issue by URL |
| Playwright (with Microsoft Edge), ffmpeg | Screenshots and the demo GIF/video (development only, not shipped) |

## AI tools used (required by the rules, Sections 3–4)

| Tool | Where | Role |
|---|---|---|
| Claude Code (Anthropic) | Development only | Wrote much of the code, tests and docs under the author's direction and review |
| qwen3:4b via Ollama (local) | Runtime, optional, off by default | The opt-in agent mode (`python -m bugtrail.agent.run`). Never used by `bugtrail triage`, the browser, the MCP tools or the bot |
| qwen3:8b via Ollama (local) | Development evaluation only | Compared in the Phase 6 agent benchmark, then dropped. Not shipped as a default |
| bge-small-en-v1.5 via fastembed (local, CPU) | Runtime | Embedding model for vector search. Not a generative model |
| DeepFilterNet 3 (local, CPU) | Demo video only | Removed microphone hiss from my recorded voice-over. The voice and words are mine |
| faster-whisper base.en (local, CPU) | Demo video only | Transcribed the cut to check each voice line sits in its scene. Nothing generated |

**No hosted LLM is called at runtime.** Default triage writes its suspects, "why" sentences
and next actions from templates over graph paths.

## Originality and disclosure (paste into the description)

- **New work.** There is no pre-existing code. Everything was written from December 2,
  2026, inside the submission period. The git history shows it: the first commit is
  `c94d51c`, on 2026-12-02.
- **AI assistance.**
  - *Building:* BugTrail was built with Claude Code (Anthropic), under my direction and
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
  - All listed in NOTICE.

## Gallery (upload in this order)

Devpost shows the first image as the thumbnail and recommends 3:2. Upload all 8 from
`docs/img/devpost/`, in file-name order. Images 1–7 are 3:2 copies, padded with each
image's own background, nothing cropped (the bot comment is cut below its Suspects table);
8 is the demo GIF as is (ratio 1.6). All are under 5 MB.

| # | File | Caption |
|---|---|---|
| 1 | `web_workspace_light.png` | Paste a bug report: suspects, each with its evidence path, and the real fix at #1 (psf__requests-1768). Relate runs in the browser. |
| 2 | `web_past_fixes_light.png` | Similar past fixes: issue → similar commit → MODIFIED → function. For psf__requests-2153, it's the function the final fix changed. |
| 3 | `web_graph_light.png` | The evidence graph and next_hop: you can walk only the edges the store has. |
| 4 | `web_benchmark_light.png` | 150 SWE-bench issues, frozen run, misses included. At least one fixed file in the top 5: 90%; all fixed files: 75%. |
| 5 | `bot_comment_1.png` | The GitHub Action's real comment in a psf/requests fork (issue 6643's text): suspects, reasons, pytest command, co-changes. 0.6 s, no LLM. |
| 6 | `web_under_the_hood_light.png` | Under the hood: every Cypher statement that ran, with rows and timings. |
| 7 | `web_workspace_dark.png` | Dark theme. |
| 8 | `bugtrail_demo.gif` | A 20-second walkthrough. |

The video link goes in the "Video demo link" field, not in the gallery.
