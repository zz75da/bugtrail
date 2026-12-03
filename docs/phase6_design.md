# Phase 6 design: MCP tool layer, deterministic loop, LangGraph agent

Status: **PROPOSAL** (Dec 3). The "Frozen configuration" section is filled in from the dev set
and committed **before** the single run on the 150 fresh bugs (amendment D). Nothing changes
after that run.

## 1. Architecture

```
            Claude Code ──stdio──┐
                                 ▼
 issue ─► agent (LangGraph) ─► bugtrail-mcp (FastMCP, one read-only Relate store)
          │  same graph,         tools: search_code · find_symbol · neighbors · co_changed
          │  two "brains"               trace_test · get_code · explain_path · graph_stats
          │                             run_cypher (read-only, row-capped; NOT given to agents)
          ├─ rules  = deterministic loop (baseline, 0 LLM calls)
          └─ Ollama = qwen3:4b / qwen3:8b (local, 0 €)
```

- **Tool layer** (`src/bugtrail/tools.py`): plain functions over a Relate connection. Every
  result is capped (k ≤ 10 by default, max 30 for internal pool building, paths ≤ 2 hops,
  code ≤ 40 lines). An unknown qname returns the closest matches instead of an error.
- **MCP server** (`src/bugtrail/mcp_server/server.py`): FastMCP wraps the tool layer. Stdio
  (Claude Code via `.mcp.json`) and streamable HTTP (Phase 7 deploy). `--db` selects the store,
  so the eval starts one server per bug, on that bug's `base_commit` store.
- **Agent** (`src/bugtrail/agent/graph.py`): one LangGraph `StateGraph`. Both agents load
  the same tools from the same MCP server through `langchain-mcp-adapters`. They differ
  only in the two decision nodes:

| Node | Deterministic loop (baseline) | LLM agent |
|---|---|---|
| `search` | `search_code(issue, k=20)` | same |
| `analyze` | symbols = names quoted in the issue (regex, D16); no extra keywords | LLM: issue → ≤ 6 likely symbols + ≤ 6 search keywords (JSON schema) |
| `lookup` | `find_symbol` per symbol; `search_code(keywords)` if any | same tools |
| `pool` | RRF of the lists → top 15 candidates; `neighbors` of each (callers, tests) for context | same |
| `judge` | keep pool order | LLM: rank candidate numbers (≤ 10) + optional follow-up query |
| loop | none | ≤ 1 follow-up query (→ `lookup` → `pool` → `judge`); hard cap 8 tool steps |
| `finalize` | functions → files (file mode) | combine LLM ranking with pool order (rule chosen on dev) |

  "Task 3's deterministic loop" is read as the rule-based version of this graph. It is the
  baseline that isolates the LLM's contribution: same tools, same pool, no model.
- **LLM job** (amendment B): turn the issue into likely symbols and keywords, and judge the
  evidence. It never writes Cypher and never sees `run_cypher`. Outputs are tiny JSON (names
  and candidate numbers), because on this laptop's GTX 1650 Ti (4 GB) qwen3:4b generates
  about 5 tokens/s.
- **Traces:** every step, tool call, token count and wall-clock time go to
  `runs/agent_traces.jsonl`. **Budget:** `BudgetGuard` cap raised to 1 €; local models cost 0.

## 2. Experimental design

**Sets.**
| Set | Bugs | Use |
|---|---|---|
| **dev6** (new) | 60–80 from small Python repos not in the 150: marshmallow, astroid (SWE-bench `dev` split), fastapi, then GitPython if needed (SWE-bench `train` split). SWE-bench test-split bugs of requests/pytest/flask are all used already. | all choices: prompts, pool size, combine rule, file mode, D23 fix check |
| tune23 | the 23 Phase 5 bugs | secondary check only |
| **fresh150** (frozen) | Phase 5b clean set | one run, after the design is committed |

**Systems on fresh150 (one run):**
- the static strategies (bm25, vector, hybrid, hybrid_mentions, hybrid_graph) with the frozen
  config;
- the deterministic loop;
- the agent with qwen3:4b on all 150;
- the agent with qwen3:8b on the 71 `no_symbol` bugs.

**Hypotheses** (paired tests on the same bugs; exact sign test plus bootstrap CI of the
difference):
- **H1** (primary): agent-4b beats the deterministic loop on file MRR, all 150 bugs.
- **H2** (primary): agent-4b beats the deterministic loop on function Recall@10, `no_symbol`
  bugs (n = 71), where the static methods are weakest.
- **H3** (secondary): agent-8b beats agent-4b on function Recall@10, `no_symbol` bugs.
- **H4** (ablation, secondary): file aggregation weighted top-3 (weights 1, ½, ¼) vs
  `sum3` vs `max`, for the deterministic loop.
- Primary hypotheses use Holm correction over H1–H2 at α = 0.05. Everything else is
  descriptive.
- Also reported: cost (0 €), tokens, latency per bug, tool calls per bug, and how often the
  LLM's top pick was outside the retrieval top 3 and right (or wrong).

**Choices made on dev6 only:**
- file mode for each system (max / sum3 / weighted-top-3);
- the combine rule for the LLM ranking: `llm_first` (judged candidates first, the rest in pool
  order) vs `rrf` (RRF of the LLM order and the pool order). Both are computed from the same
  traces, so this costs no extra LLM calls;
- the D23 fix (test-file helpers not returnable), checked on dev6 and tune23.

The prompt is iterated on at most 2 rounds on dev6.

**Timebox (amendment E):** if late, cut the 8b run first, then the weighted-top-3 ablation.

## 3. File-level plan

| File | Content |
|---|---|
| `src/bugtrail/tools.py` | tool functions + caps + closest-match fallback |
| `src/bugtrail/mcp_server/{__init__,__main__,server}.py` | FastMCP server, `--db`, `--transport stdio|http` |
| `.mcp.json` | `bugtrail-mcp` + Relate's own `relate serve --mcp stdio --read-only` |
| `src/bugtrail/llm/providers.py` | Ollama chat with JSON schema, token accounting; anthropic/gemini stubs behind `BudgetGuard` |
| `src/bugtrail/agent/{graph,prompts,run}.py` | StateGraph, prompts, runner (MCP client per store) |
| `src/bugtrail/eval/swebench.py` | `dev6` split download (`data/swebench_dev6.jsonl`) |
| `src/bugtrail/eval/run_agent_eval.py` | agent / deterministic eval, traces, offline combine/file-mode choice |
| `src/bugtrail/retrieval/base.py` | weighted-top-3 file mode |
| `src/bugtrail/ingest/ast_parser.py` | D23: functions in test files never returnable |
| `tests/test_tools.py`, `tests/test_mcp.py`, `tests/test_agent.py` | tool caps, closest match, MCP round-trip on the toy store, agent graph with a fake LLM |
| `docs/phase6_design.md` | this file + frozen config (committed before the 150 run) |
| `docs/results.md`, `decisions.md`, `progress.md` | results, decisions, log |

## 4. Frozen configuration

Frozen on 2026-12-03 from dev6 (68 bugs) only, and committed before any fresh150 run.
Machine-readable copy: `data/phase6_frozen.json` (read by `run_agent_eval report`).

**Static strategies:** `data/eval_config_p6.json` (grid on dev6 with `production_only`).
File modes: bm25 and vector `sum3`; hybrid, hybrid_mentions, hybrid_graph `wtop3`.
hybrid_mentions: mention_fn 0.5, mention_file 0.3. hybrid_graph: the same, plus alpha 0.25,
combine `max`.

**Tool layer (both brains):** `search_code` = hybrid_mentions with the weights above, test
files filtered out (D27); `data/agent_search_config.json`. Caps: k ≤ 10, code ≤ 40 lines,
depth ≤ 2, ≤ 8 LLM-chosen lookups, one follow-up round, pool of 15.

**Agent LLM settings:** Ollama, temperature 0, seed 0, `num_ctx` 4096, `num_predict` 200,
JSON-schema output; prompts in `src/bugtrail/agent/prompts.py` as committed (no prompt
iteration was needed: the dev6 errors were in the final ranking, not the LLM output).
qwen3:8b runs with thinking off (D30).

**Final ranking (D31), chosen on dev6 by file MRR + fn MRR:**

| System | combine rule | file mode | dev6 objective |
|---|---|---|---|
| deterministic | `anchored` (issue-weighted pool) | `sum3` | 1.096 |
| agent-qwen3:4b | `anchored` (judge top 3, then issue-weighted pool) | `sum3` | 1.164 |
| agent-qwen3:8b | `rrf` (judge order fused with pool order) | `sum3` | 0.817 (31 no_symbol bugs) |

The 8b pick follows the same procedure (best objective per system). Note for H3: on dev6
`anchored` gave the 8b a higher fn Recall@10 (0.38 vs 0.36) but a lower objective (0.795);
the procedure is kept, not the metric-specific best. For reference, agent-4b on the same 31
bugs: objective 0.773, fn R@10 0.31.

**Hypotheses (unchanged from §2):** H1 and H2 primary, Holm over the two, α = 0.05,
two-sided exact sign test (ties dropped) plus a bootstrap CI of the mean paired difference.
H3 secondary. H4 = file-mode ablation for the deterministic loop (`max`, `sum3` vs `wtop3`,
same traces).

**Run order on fresh150 (one run each, no changes after):**
1. `run_eval run --split fresh --config data/eval_config_p6.json` (static strategies);
2. `run_agent_eval run --split fresh --brains det,qwen3:4b --out runs/p6-fresh`;
3. `run_agent_eval run --split fresh --brains qwen3:8b --qtype no_symbol --out runs/p6-fresh-8b`
   (cut first if Dec 4 is at risk);
4. `run_agent_eval report --runs runs/p6-fresh runs/p6-fresh-8b --frozen data/phase6_frozen.json`.

**dev6 reference numbers** (not evidence for the hypotheses):

| System (dev6, 68 bugs) | file_acc@5 | file MRR | fn R@10 | fn MRR |
|---|---|---|---|---|
| deterministic, anchored/sum3 | 0.68 | 0.68 | 0.45 | 0.42 |
| agent-qwen3:4b, anchored/sum3 | 0.68 | 0.72 | 0.45 | 0.45 |
