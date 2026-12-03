"""Run one brain on one issue against one store, through the bugtrail MCP server.

uv run python -m bugtrail.agent.run --issue-file data/demo_issue.md                 # qwen3:4b
uv run python -m bugtrail.agent.run --issue-file data/demo_issue.md --brain det     # no LLM

Prints the ranked files and functions (the frozen `anchored` rule + `sum3` files), why each
function was found, and the graph neighbours of the top pick. `--json` dumps the trace.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from bugtrail.agent.graph import Agent, final_functions, mcp_tools
from bugtrail.eval.run_agent_eval import SEARCH_CONFIG, make_brain
from bugtrail.retrieval import Hit, file_ranking

FILE_MODE = "sum3"  # frozen on dev6 (docs/phase6_design.md §4)


async def localize(db: Path, issue: str, brain: str, repo: str = "") -> dict[str, Any]:
    cfg = SEARCH_CONFIG if SEARCH_CONFIG.exists() else None
    async with mcp_tools(db, cfg) as tools:
        trace = await Agent(make_brain(brain), tools).run(repo, issue)
        fns = final_functions(trace)
        top = fns[0][0] if fns else None
        nb = await tools("neighbors", qname=top, k=6) if top else {}
    hits = [Hit(q, f, 1.0 / (i + 1)) for i, (q, f) in enumerate(fns)]
    files = [f for f, _ in file_ranking(hits, FILE_MODE)]
    files += [f for f in trace.get("search_files", []) if f not in files]
    why = {h["qname"]: h.get("why", "") for lst in trace["lists"].values() for h in lst}
    return {
        "files": files[:5],
        "functions": [{"qname": q, "file": f, "why": why.get(q, "")} for q, f in fns[:10]],
        "neighbors_of_top": nb,
        "trace": trace,
    }


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m bugtrail.agent.run")
    ap.add_argument("--db", type=Path, default=Path("data/bugtrail.rl"))
    ap.add_argument("--issue-file", type=Path, required=True)
    ap.add_argument("--brain", default="qwen3:4b", help="det | qwen3:4b | qwen3:8b")
    ap.add_argument("--repo", default="requests")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    issue = args.issue_file.read_text(encoding="utf-8")
    out = asyncio.run(localize(args.db, issue, args.brain, args.repo))
    if args.json:
        print(json.dumps(out, indent=2, default=str))
        return
    t = out["trace"]
    u = t.get("usage", {})
    print(
        f"brain: {args.brain}   {t['seconds']:.0f} s, {t.get('llm_calls', 0)} LLM calls, "
        f"{u.get('tokens_in', 0)}/{u.get('tokens_out', 0)} tokens, "
        f"{len(t.get('tool_calls', []))} tool calls, 0.00 EUR"
    )
    if t.get("symbols") or t.get("keywords"):
        print(f"symbols: {t.get('symbols')}\nkeywords: {t.get('keywords')}")
    print("\nfiles:")
    for i, f in enumerate(out["files"], 1):
        print(f"  {i}. {f}")
    print("\nfunctions:")
    for i, fn in enumerate(out["functions"], 1):
        print(f"  {i:2}. {fn['qname']}  [{fn['why']}]")
    rows = out["neighbors_of_top"].get("neighbors", [])
    if rows:
        print(f"\ngraph neighbours of {out['functions'][0]['qname']}:")
        for r in rows:
            print(f"  {r.get('direction', '')} {r.get('rel', '')} {r.get('other', '')}")


if __name__ == "__main__":
    main()
