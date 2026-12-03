"""bugtrail-mcp: the BugTrail tool layer as an MCP server (FastMCP).

uv run python -m bugtrail.mcp_server --db data/bugtrail.rl                  # stdio
uv run python -m bugtrail.mcp_server --db data/bugtrail.rl --transport http --port 8000

One server = one read-only store. The eval starts one server per bug (its base_commit store);
Claude Code starts it through `.mcp.json`. `run_cypher` is exposed for humans and Claude
Code, but the BugTrail agents never load it (`AGENT_TOOLS`).
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from bugtrail.tools import MAX_K, Toolbox

AGENT_TOOLS = (
    "search_code",
    "find_symbol",
    "neighbors",
    "trace_test",
    "co_changed",
    "get_code",
    "explain_path",
    "graph_stats",
)


def build_server(tb: Toolbox, host: str = "127.0.0.1", port: int = 8000) -> FastMCP:
    mcp = FastMCP(
        "bugtrail",
        instructions=(
            "Bug localization over a code graph (functions, calls, tests, git co-changes) "
            f"of the repository '{tb.repo}'. Start with search_code(issue text); use "
            "find_symbol for names, neighbors / co_changed / trace_test to follow the graph, "
            "get_code to read a function, explain_path to justify a link."
        ),
        host=host,
        port=port,
    )

    @mcp.tool()
    def search_code(query: str, k: int = MAX_K) -> dict[str, Any]:
        """Rank production functions and files for a natural-language query or issue text.
        Each function comes with `why`: the evidence path that ranked it."""
        return tb.search_code(query, k)

    @mcp.tool()
    def find_symbol(name: str, k: int = 5) -> dict[str, Any]:
        """Find functions by (qualified) name, e.g. `load_settings` or `Session.request`.
        Returns the closest names when nothing matches."""
        return tb.find_symbol(name, k)

    @mcp.tool()
    def neighbors(
        qname: str, rel_types: list[str] | None = None, depth: int = 1, k: int = MAX_K
    ) -> dict[str, Any]:
        """Functions linked to `qname` (both directions) by CALLS, TESTS, CO_CHANGED,
        IMPLEMENTS_HOOK, HAS_METHOD or INHERITS, up to 2 hops."""
        return tb.neighbors(qname, rel_types, depth, k)

    @mcp.tool()
    def trace_test(test_qname: str, k: int = MAX_K) -> dict[str, Any]:
        """Production functions a test exercises, most recently changed first."""
        return tb.trace_test(test_qname, k)

    @mcp.tool()
    def co_changed(qname: str, k: int = MAX_K) -> dict[str, Any]:
        """Functions that changed together with `qname` in past commits."""
        return tb.co_changed(qname, k)

    @mcp.tool()
    def get_code(qname: str, max_lines: int = 40) -> dict[str, Any]:
        """Signature, docstring, file, line numbers and the first lines (<= 40) of a function."""
        return tb.get_code(qname, max_lines)

    @mcp.tool()
    def explain_path(from_qname: str, to_qname: str) -> dict[str, Any]:
        """Shortest typed path between two functions (<= 4 hops), as text and Mermaid."""
        return tb.explain_path(from_qname, to_qname)

    @mcp.tool()
    def graph_stats() -> dict[str, Any]:
        """Node and relationship counts of the store."""
        return tb.graph_stats()

    @mcp.tool()
    def run_cypher(query: str, limit: int = 50) -> dict[str, Any]:
        """Read-only Cypher against the store (writes refused, <= 50 rows)."""
        return tb.run_cypher(query, limit)

    return mcp


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m bugtrail.mcp_server")
    ap.add_argument("--db", default=os.environ.get("BUGTRAIL_DB", "data/bugtrail.rl"))
    ap.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument(
        "--config",
        help="JSON {strategy, file_mode, weights} for search_code (default: tuned eval config)",
    )
    ap.add_argument("--hash-embedder", action="store_true", help="tests only: no model download")
    args = ap.parse_args(argv)
    if args.hash_embedder:
        from bugtrail.ingest.embed import HashEmbedder

        emb: Any = HashEmbedder()
    else:
        from bugtrail.ingest.embed import FastEmbedder

        emb = FastEmbedder()
    kw: dict[str, Any] = {}
    if args.config:
        kw["config"] = json.loads(Path(args.config).read_text(encoding="utf-8"))
    # stdio: stdout IS the protocol channel. Load the embedding model now, with anything it
    # prints sent to stderr: a lazy load inside a tool call wrote to stdout and hung the client.
    with contextlib.redirect_stdout(sys.stderr):
        if hasattr(emb, "_encoder"):
            list(emb._encoder().embed(["warm-up"]))  # load even when queries are cached
    tb = Toolbox.open(args.db, emb, **kw)
    server = build_server(tb, args.host, args.port)
    server.run("streamable-http" if args.transport == "http" else "stdio")


if __name__ == "__main__":
    main()
