"""The BugTrail localization agent: one LangGraph StateGraph, two brains.

    search -> analyze -> lookup -> pool -> judge -> (follow-up? -> lookup -> pool -> judge) -> end

- `RuleBrain` = the deterministic loop (baseline): symbols are the names quoted in the issue,
  the judge keeps the retrieval order. No model, 0 tokens.
- `LLMBrain` = the same graph with a local model making the two decisions: turn the issue into
  likely symbols and search keywords, then rank the evidence (and ask for one follow-up
  search at most).

Both brains call the same tools, through the bugtrail MCP server in the eval (`mcp_tools`),
or in-process in unit tests (`local_tools`). The agent never writes Cypher: `run_cypher`
is not in its toolset. Tool steps are capped (MAX_TOOL_STEPS).
"""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Protocol, TypedDict

from langgraph.graph import END, START, StateGraph

from bugtrail.agent import prompts as P
from bugtrail.llm.providers import JsonLLM, Usage
from bugtrail.retrieval.mentions import extract_mentions

ToolCall = Callable[..., Awaitable[dict[str, Any]]]
POOL_SIZE = 15
MAX_SYMBOLS = 6
MAX_KEYWORDS = 6
MAX_TOOL_STEPS = 8  # LLM-chosen lookups (find_symbol / search_code); context fetches excluded
RRF_K = 60
GRAPH_RECURSION_LIMIT = 12  # 9 node visits at most (one follow-up loop)


# ---------------------------------------------------------------- tools
@asynccontextmanager
async def mcp_tools(
    db: str | Path, config: str | Path | None = None, hash_embedder: bool = False
) -> AsyncIterator[ToolCall]:
    """Start `bugtrail-mcp` on one store (stdio) and load its tools with
    langchain-mcp-adapters, i.e. exactly what any MCP client sees."""
    from langchain_mcp_adapters.tools import load_mcp_tools
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    from bugtrail.mcp_server.server import AGENT_TOOLS

    args = ["-m", "bugtrail.mcp_server", "--db", str(db)]
    if config:
        args += ["--config", str(config)]
    if hash_embedder:
        args.append("--hash-embedder")
    params = StdioServerParameters(
        command=sys.executable, args=args, env=dict(os.environ), cwd=str(Path.cwd())
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        tools = {t.name: t for t in await load_mcp_tools(session) if t.name in AGENT_TOOLS}

        async def call(tool: str, /, **kwargs: Any) -> dict[str, Any]:
            return _as_dict(await tools[tool].ainvoke(kwargs))

        yield call


def local_tools(tb: Any) -> ToolCall:
    """In-process tools over a `Toolbox` (unit tests: no subprocess)."""

    async def call(tool: str, /, **kwargs: Any) -> dict[str, Any]:
        return getattr(tb, tool)(**kwargs)

    return call


def _as_dict(result: Any) -> dict[str, Any]:
    """MCP tool results arrive as text content blocks holding JSON."""
    if isinstance(result, dict):
        return result
    if isinstance(result, tuple):  # (content, artifact)
        result = result[0]
    if isinstance(result, list):
        result = "".join(
            b.get("text", "") if isinstance(b, dict) else getattr(b, "text", str(b)) for b in result
        )
    try:
        out = json.loads(result)
    except (TypeError, json.JSONDecodeError):
        return {"error": f"unparsable tool result: {str(result)[:200]}"}
    return out if isinstance(out, dict) else {"result": out}


# ---------------------------------------------------------------- brains
class Brain(Protocol):
    name: str

    async def analyze(
        self, repo: str, issue: str, files: list[str]
    ) -> tuple[list[str], list[str], Usage]: ...

    async def judge(
        self, repo: str, issue: str, candidates: list[dict[str, Any]], can_follow_up: bool
    ) -> tuple[list[int], str, Usage]: ...


class RuleBrain:
    """Deterministic loop: regex mentions as symbols, retrieval order as the verdict."""

    name = "deterministic"

    async def analyze(
        self, repo: str, issue: str, files: list[str]
    ) -> tuple[list[str], list[str], Usage]:
        return extract_mentions(issue).symbols[:MAX_SYMBOLS], [], Usage()

    async def judge(
        self, repo: str, issue: str, candidates: list[dict[str, Any]], can_follow_up: bool
    ) -> tuple[list[int], str, Usage]:
        return list(range(len(candidates))), "", Usage()


class LLMBrain:
    def __init__(self, llm: JsonLLM) -> None:
        self.llm = llm
        self.name = f"agent-{llm.model}" + ("-think" if llm.think else "")

    async def analyze(
        self, repo: str, issue: str, files: list[str]
    ) -> tuple[list[str], list[str], Usage]:
        data, u = await self.llm.ask(
            P.ANALYZE_SYSTEM.format(repo=repo),
            P.ANALYZE_USER.format(issue=P.clip_issue(issue), files="\n".join(files) or "-"),
            P.ANALYZE_SCHEMA,
        )
        symbols = _clean_list(data.get("symbols"), MAX_SYMBOLS)
        keywords = _clean_list(data.get("keywords"), MAX_KEYWORDS)
        return symbols, keywords, u

    async def judge(
        self, repo: str, issue: str, candidates: list[dict[str, Any]], can_follow_up: bool
    ) -> tuple[list[int], str, Usage]:
        note = "" if can_follow_up else '\nNo more searches are possible: set "followup" to "".'
        data, u = await self.llm.ask(
            P.JUDGE_SYSTEM.format(repo=repo),
            P.JUDGE_USER.format(
                issue=P.clip_issue(issue),
                candidates="\n\n".join(render_candidate(i, c) for i, c in enumerate(candidates)),
                followup_note=note,
            ),
            P.JUDGE_SCHEMA,
        )
        raw = data.get("ranking") if isinstance(data.get("ranking"), list) else []
        ranking = list(
            dict.fromkeys(i for i in raw if isinstance(i, int) and 0 <= i < len(candidates))
        )
        follow = data.get("followup") if isinstance(data.get("followup"), str) else ""
        return ranking, (follow.strip() if can_follow_up else ""), u


def _clean_list(v: Any, n: int) -> list[str]:
    if not isinstance(v, list):
        return []
    out = [s.strip().strip("`") for s in v if isinstance(s, str) and s.strip()]
    return list(dict.fromkeys(out))[:n]


def render_candidate(i: int, c: dict[str, Any]) -> str:
    """What the judge sees: identity, docs, first lines, and graph context."""
    lines = [f"[{i}] {c['qname']}  ({c['file']})"]
    if c.get("signature"):
        lines.append(f"    signature: {c['signature']}")
    if c.get("doc"):
        lines.append(f"    doc: {c['doc'].strip().splitlines()[0][:160]}")
    if c.get("code"):
        body = [ln for ln in c["code"].splitlines()[1:7] if ln.strip()]
        lines += [f"    | {ln[:120]}" for ln in body]
    if c.get("callers"):
        lines.append(f"    called by: {', '.join(c['callers'][:3])}")
    if c.get("tests"):
        lines.append(f"    tested by: {', '.join(c['tests'][:2])}")
    lines.append(f"    found via: {c['why']}")
    return "\n".join(lines)


# ---------------------------------------------------------------- state + nodes
class State(TypedDict, total=False):
    repo: str
    issue: str
    lists: dict[str, list[dict[str, Any]]]  # name -> ranked [{qname, file, why}]
    search_files: list[str]
    symbols: list[str]
    keywords: list[str]
    queries_done: list[str]
    candidates: list[dict[str, Any]]
    pool_order: list[str]
    llm_ranking: list[str]
    followup: str
    rounds: int
    tool_steps: int
    tool_calls: list[dict[str, Any]]
    usage: dict[str, float]
    llm_calls: int


def rrf(lists: dict[str, list[dict[str, Any]]], k: int = RRF_K) -> list[dict[str, Any]]:
    """Reciprocal rank fusion of several ranked lists of functions (first `why` kept)."""
    score: dict[str, float] = {}
    first: dict[str, dict[str, Any]] = {}
    for name in sorted(lists):
        for rank, h in enumerate(lists[name], 1):
            score[h["qname"]] = score.get(h["qname"], 0.0) + 1.0 / (k + rank)
            first.setdefault(h["qname"], h)
    order = sorted(score, key=lambda q: (-score[q], q))
    return [first[q] for q in order]


class Agent:
    def __init__(self, brain: Brain, tools: ToolCall) -> None:
        self.brain, self.tools = brain, tools
        self.graph = self._build()

    async def _tool(
        self, s: State, tool: str, /, counted: bool = True, **kw: Any
    ) -> dict[str, Any]:
        t = time.perf_counter()
        out = await self.tools(tool, **kw)
        s.setdefault("tool_calls", []).append(
            {"tool": tool, "args": kw, "ms": round((time.perf_counter() - t) * 1000, 1)}
        )
        if counted:
            s["tool_steps"] = s.get("tool_steps", 0) + 1
        return out

    def _use(self, s: State, u: Usage) -> None:
        us = s.setdefault("usage", {"tokens_in": 0, "tokens_out": 0, "llm_seconds": 0.0})
        us["tokens_in"] += u.tokens_in
        us["tokens_out"] += u.tokens_out
        us["llm_seconds"] = round(us["llm_seconds"] + u.seconds, 2)
        if u.tokens_in or u.tokens_out:
            s["llm_calls"] = s.get("llm_calls", 0) + 1

    # nodes return the full updated state (small dicts; keeps the code obvious)
    async def search(self, s: State) -> State:
        out = await self._tool(s, "search_code", query=s["issue"], k=10)
        s["lists"] = {"issue": out.get("functions", [])}
        s["search_files"] = [f["path"] for f in out.get("files", [])][:5]
        return s

    async def analyze(self, s: State) -> State:
        symbols, keywords, u = await self.brain.analyze(s["repo"], s["issue"], s["search_files"])
        self._use(s, u)
        s["symbols"], s["keywords"] = symbols, keywords
        return s

    async def lookup(self, s: State) -> State:
        lists = s["lists"]
        queries = [s["followup"]] if s.get("followup") else s.get("keywords", [])
        if not s.get("followup"):
            for sym in s.get("symbols", []):
                if s.get("tool_steps", 0) >= MAX_TOOL_STEPS:
                    break
                out = await self._tool(s, "find_symbol", name=sym, k=3)
                found = [
                    {**m, "why": f"query -[names `{sym}`]-> {m['qname']}"}
                    for m in out.get("matches", [])
                    if not m.get("is_test")
                ]
                if found:
                    lists[f"symbol:{sym}"] = found
        for q in queries:
            if s.get("tool_steps", 0) >= MAX_TOOL_STEPS or q in s.get("queries_done", []):
                continue
            out = await self._tool(s, "search_code", query=q, k=10)
            s.setdefault("queries_done", []).append(q)
            lists[f"query:{q}"] = [
                {**h, "why": f"query -[search `{q}`]-> {h['qname']}"}
                for h in out.get("functions", [])
            ]
        s["followup"] = ""
        return s

    async def pool(self, s: State) -> State:
        fused = rrf(s["lists"])
        s["pool_order"] = [h["qname"] for h in fused]
        known = {c["qname"]: c for c in s.get("candidates", [])}
        cands = []
        for h in fused[:POOL_SIZE]:
            c = known.get(h["qname"]) or await self._context(s, h)
            cands.append(c)
        s["candidates"] = cands
        return s

    async def _context(self, s: State, h: dict[str, Any]) -> dict[str, Any]:
        """Evidence for the judge: code head + graph neighbours (not counted as steps)."""
        c = {"qname": h["qname"], "file": h["file"], "why": h.get("why", "")}
        if isinstance(self.brain, RuleBrain):  # the rule judge doesn't read evidence
            return c
        code = await self._tool(s, "get_code", counted=False, qname=h["qname"], max_lines=8)
        c.update({k: code.get(k) for k in ("signature", "doc", "code")})
        nb = await self._tool(
            s, "neighbors", counted=False, qname=h["qname"], rel_types=["CALLS", "TESTS"], k=6
        )
        ns = nb.get("neighbors", [])
        c["callers"] = [n["other"] for n in ns if n["rel"] == "CALLS" and n["direction"] == "in"]
        c["tests"] = [n["other"] for n in ns if n["rel"] == "TESTS" and n["direction"] == "in"]
        return c

    async def judge(self, s: State) -> State:
        can_follow = s.get("rounds", 0) == 0 and s.get("tool_steps", 0) < MAX_TOOL_STEPS
        ranking, follow, u = await self.brain.judge(
            s["repo"], s["issue"], s["candidates"], can_follow
        )
        self._use(s, u)
        s["llm_ranking"] = [s["candidates"][i]["qname"] for i in ranking]
        s["followup"] = follow
        s["rounds"] = s.get("rounds", 0) + 1
        return s

    @staticmethod
    def _after_judge(s: State) -> str:
        return "lookup" if s.get("followup") else END

    def _build(self):  # noqa: ANN202
        g = StateGraph(State)
        for name in ("search", "analyze", "lookup", "pool", "judge"):
            g.add_node(name, getattr(self, name))
        g.add_edge(START, "search")
        g.add_edge("search", "analyze")
        g.add_edge("analyze", "lookup")
        g.add_edge("lookup", "pool")
        g.add_edge("pool", "judge")
        g.add_conditional_edges("judge", self._after_judge, ["lookup", END])
        return g.compile()

    async def run(self, repo: str, issue: str) -> dict[str, Any]:
        t = time.perf_counter()
        s = await self.graph.ainvoke(
            {"repo": repo, "issue": issue}, {"recursion_limit": GRAPH_RECURSION_LIMIT}
        )
        s["seconds"] = round(time.perf_counter() - t, 2)
        return dict(s)


# ---------------------------------------------------------------- final ranking
COMBINE_RULES = ("llm_first", "rrf", "anchored")
ANCHOR_TOP = 3  # `anchored`: judge picks promoted
ISSUE_WEIGHT = 2.0  # `anchored`: weight of the issue-text search list in the re-fused pool


def anchored_pool(lists: dict[str, list[dict[str, Any]]]) -> list[str]:
    """Pool re-fused with the issue-text list counted `ISSUE_WEIGHT` times (D31): the extra
    LLM keyword lists add recall but should not outvote the issue itself."""
    score: dict[str, float] = {}
    for name in sorted(lists):
        w = ISSUE_WEIGHT if name == "issue" else 1.0
        for rank, h in enumerate(lists[name], 1):
            score[h["qname"]] = score.get(h["qname"], 0.0) + w / (RRF_K + rank)
    return sorted(score, key=lambda q: (-score[q], q))


def final_functions(trace: dict[str, Any], rule: str = "anchored") -> list[tuple[str, str]]:
    """Ranked (qname, file) from a trace. `llm_first`: the judge's picks, then the rest of
    the pool in fused order. `rrf`: RRF of the judge's order and the pool order (an LLM pick
    moves up without discarding the retrieval evidence). `anchored`: the judge's top
    `ANCHOR_TOP` picks (none when no LLM was called), then the issue-weighted pool."""
    files = {}
    for lst in trace.get("lists", {}).values():
        for h in lst:
            files.setdefault(h["qname"], h["file"])
    pool = trace.get("pool_order", [])
    llm = [q for q in trace.get("llm_ranking", []) if q in files]
    if rule == "llm_first":
        order = list(dict.fromkeys([*llm, *pool]))
    elif rule == "anchored":
        picks = llm[:ANCHOR_TOP] if trace.get("llm_calls", 0) else []
        order = list(dict.fromkeys([*picks, *anchored_pool(trace.get("lists", {}))]))
    elif rule == "rrf":
        score: dict[str, float] = {}
        for lst in (pool, llm):
            for r, q in enumerate(lst, 1):
                score[q] = score.get(q, 0.0) + 1.0 / (RRF_K + r)
        order = sorted(score, key=lambda q: (-score[q], pool.index(q) if q in pool else 1e9))
    else:
        raise ValueError(f"unknown combine rule {rule!r}")
    return [(q, files[q]) for q in order]
