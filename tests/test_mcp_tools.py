"""bugtrail-mcp over stdio, as Claude Code sees it: tool list, triage, next_hop, and that one
long-lived server answers many calls without reopening the store."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path

import pytest

from bugtrail.ingest.embed import HashEmbedder
from bugtrail.ingest.pipeline import build_store

FIXTURE = Path(__file__).parent / "fixtures" / "toyrepo"


@pytest.fixture(scope="module")
def db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    db = tmp_path_factory.mktemp("mcp") / "toy.rl"
    build_store(FIXTURE, db, "toyrepo", embedder=HashEmbedder())
    return db


async def _session_calls(db: Path) -> dict:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "bugtrail.mcp_server", "--db", str(db), "--hash-embedder"],
        env=dict(os.environ),
        cwd=str(Path.cwd()),
    )
    out: dict = {}
    async with stdio_client(params) as (read, write), ClientSession(read, write) as s:
        await s.initialize()
        out["tools"] = {t.name for t in (await s.list_tools()).tools}

        async def call(name: str, **kw):
            res = await s.call_tool(name, kw)
            return json.loads(res.content[0].text)

        out["triage"] = await call("triage", issue="`make_request` returns None")
        out["hop"] = await call("next_hop", node=out["triage"]["suspects"][0]["qname"])
        t0 = time.perf_counter()
        for _ in range(10):
            await call("triage", issue="settings timeout headers", budget_tokens=300)
        out["per_call"] = (time.perf_counter() - t0) / 10
    return out


def test_mcp_exposes_triage_and_next_hop(db: Path) -> None:
    out = asyncio.run(_session_calls(db))
    assert {"triage", "next_hop", "tests_for", "explain_path", "co_changed", "graph_stats"} <= (
        out["tools"]
    )
    assert out["triage"]["schema"] == "bugtrail.triage/v1"
    assert out["triage"]["suspects"][0]["qname"] == "toyapp.http.make_request"
    assert out["hop"]["kind"] == "Function" and out["hop"]["edges"]
    # long-lived server: the store is opened once, later calls don't pay for it
    assert out["per_call"] < 1.0
