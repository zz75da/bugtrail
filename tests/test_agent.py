"""Agent graph with fake brains (no model), in-process tools and through the MCP server."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from bugtrail.agent.graph import (
    Agent,
    LLMBrain,
    RuleBrain,
    final_functions,
    local_tools,
    mcp_tools,
    rrf,
)
from bugtrail.ingest.embed import HashEmbedder
from bugtrail.ingest.pipeline import build_store
from bugtrail.llm.providers import Usage
from bugtrail.tools import Toolbox

FIXTURE = Path(__file__).parent / "fixtures" / "toyrepo"
EMB = HashEmbedder()
CFG = {"strategy": "hybrid_mentions", "file_mode": "sum3", "weights": {}}
ISSUE = "Calling `load_settings` on a missing file crashes instead of returning defaults."


@pytest.fixture(scope="module")
def db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    db = tmp_path_factory.mktemp("agent") / "toy.rl"
    build_store(FIXTURE, db, "toyrepo", embedder=EMB)
    return db


class FakeLLM:
    """Scripted answers in place of Ollama; records what the agent asked."""

    model, think = "fake", False

    def __init__(self, answers: list[dict[str, Any]]) -> None:
        self.answers, self.prompts = list(answers), []

    async def ask(self, system: str, user: str, schema: dict) -> tuple[dict, Usage]:
        self.prompts.append(user)
        return self.answers.pop(0), Usage(100, 10, 0.1)


def run(agent: Agent) -> dict[str, Any]:
    return asyncio.run(agent.run("toyrepo", ISSUE))


def test_rrf_fuses_lists() -> None:
    a = [{"qname": "x", "file": "f"}, {"qname": "y", "file": "f"}]
    b = [{"qname": "y", "file": "f"}]
    assert [h["qname"] for h in rrf({"a": a, "b": b})] == ["y", "x"]


def test_deterministic_loop_uses_quoted_symbol(db: Path) -> None:
    tb = Toolbox.open(db, EMB, config=CFG)
    trace = run(Agent(RuleBrain(), local_tools(tb)))
    tb.close()
    assert trace["symbols"] == ["load_settings"]
    assert "symbol:load_settings" in trace["lists"]
    assert trace["pool_order"][0] == "toyapp.config.load_settings"
    assert trace.get("llm_calls", 0) == 0 and trace["rounds"] == 1
    assert [t["tool"] for t in trace["tool_calls"]] == ["search_code", "find_symbol"]


def test_llm_agent_judges_and_follows_up_once(db: Path) -> None:
    tb = Toolbox.open(db, EMB, config=CFG)
    fake = FakeLLM(
        [
            {"symbols": ["parse_ini", "nope_xyz"], "keywords": ["read settings file"]},
            {"ranking": [1, 99, 0, 1], "followup": "retry session request"},
            {"ranking": [0], "followup": "should be ignored"},
        ]
    )
    trace = run(Agent(LLMBrain(fake), local_tools(tb)))  # type: ignore[arg-type]
    tb.close()
    assert trace["rounds"] == 2 and trace["llm_calls"] == 3  # one follow-up, then stop
    assert trace["usage"]["tokens_in"] == 300
    assert "query:retry session request" in trace["lists"]
    assert "symbol:nope_xyz" not in trace["lists"]  # unknown symbol: no list, no crash
    # judge prompt carries graph evidence for the candidates
    assert "found via: query" in fake.prompts[1] and "called by:" in fake.prompts[1]
    # invalid / duplicate indices dropped
    assert len(trace["llm_ranking"]) == 1
    assert trace["tool_steps"] <= 8


def test_final_functions_rules() -> None:
    trace = {
        "lists": {"a": [{"qname": q, "file": f"{q}.py"} for q in "abcd"]},
        "pool_order": ["a", "b", "c", "d"],
        "llm_ranking": ["c"],
    }
    assert [q for q, _ in final_functions(trace, "llm_first")] == ["c", "a", "b", "d"]
    assert [q for q, _ in final_functions(trace, "rrf")][0] == "c"
    assert final_functions({**trace, "llm_ranking": []}, "rrf")[0] == ("a", "a.py")


def test_anchored_rule_weights_issue_list_and_caps_judge() -> None:
    h = lambda q: {"qname": q, "file": f"{q}.py"}  # noqa: E731
    trace = {
        # x is 1st and 2nd in two keyword lists; i is 1st in the issue list (weight 2): i wins
        "lists": {
            "issue": [h("i"), h("j")],
            "query:k1": [h("x")],
            "query:k2": [h("y"), h("x")],
        },
        "pool_order": ["x", "i", "y", "j"],
        "llm_ranking": ["z", "j", "y", "x"],
        "llm_calls": 2,
    }
    # judge top 3 (z is unknown, dropped first), then the issue-weighted pool
    assert [q for q, _ in final_functions(trace, "anchored")] == ["j", "y", "x", "i"]
    # no LLM call (deterministic loop): no promoted picks, just the weighted pool
    det = {**trace, "llm_calls": 0}
    assert [q for q, _ in final_functions(det, "anchored")][0] == "i"


def test_agent_through_mcp_server(db: Path) -> None:
    async def go() -> dict[str, Any]:
        async with mcp_tools(db, hash_embedder=True) as tools:
            stats = await tools("graph_stats")
            assert stats["nodes"]["Function"] == 39
            return await Agent(RuleBrain(), tools).run("toyrepo", ISSUE)

    trace = asyncio.run(go())
    assert trace["pool_order"][0] == "toyapp.config.load_settings"


def test_analysis_sources_tell_keyword_from_followup() -> None:
    from bugtrail.eval.agent_analysis import _sources

    h = lambda q: {"qname": q, "file": "x.py"}  # noqa: E731
    trace = {
        "keywords": ["kw"],
        "lists": {
            "issue": [h("m.a")],
            "symbol:b": [h("m.b")],
            "query:kw": [h("m.c")],
            "query:follow up": [h("m.c"), h("m.d")],
        },
    }
    assert _sources(trace, {"m.c"}) == ["LLM keyword search", "follow-up query"]
    assert _sources(trace, {"m.b", "m.a"}) == ["issue search", "symbol lookup"]
    assert _sources(trace, {"m.z"}) == []
