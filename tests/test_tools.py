"""Tool layer on the fixture store: caps, closest-match fallback, read-only Cypher."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from bugtrail.ingest.embed import HashEmbedder
from bugtrail.ingest.pipeline import build_store
from bugtrail.tools import MAX_CODE_LINES, MAX_K, Toolbox

FIXTURE = Path(__file__).parent / "fixtures" / "toyrepo"
EMB = HashEmbedder()
CFG = {"strategy": "hybrid_mentions", "file_mode": "sum3", "weights": {}}


@pytest.fixture(scope="module")
def db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    db = tmp_path_factory.mktemp("tools") / "toy.rl"
    build_store(FIXTURE, db, "toyrepo", embedder=EMB)
    return db


@pytest.fixture(scope="module")
def tb(db: Path) -> Iterator[Toolbox]:
    t = Toolbox.open(db, EMB, config=CFG)
    yield t
    t.close()


def test_repo_name_read_from_store(tb: Toolbox) -> None:
    assert tb.repo == "toyrepo"


def test_search_code_is_capped_and_production_only(tb: Toolbox) -> None:
    out = tb.search_code("settings request retry", k=100)
    assert 0 < len(out["functions"]) <= MAX_K
    assert all(not f["file"].startswith("tests/") for f in out["functions"])
    assert all(f["why"].startswith("query") for f in out["functions"])
    assert out["files"]


def test_find_symbol_exact_suffix_and_closest(tb: Toolbox) -> None:
    out = tb.find_symbol("load_settings")
    assert out["matches"][0]["qname"] == "toyapp.config.load_settings"
    assert tb.find_symbol("`config.load_settings()`")["total"] == 1
    miss = tb.find_symbol("load_setings")
    assert miss["matches"] == [] and "toyapp.config.load_settings" in miss["closest"]


def test_neighbors_both_directions_and_unknown(tb: Toolbox) -> None:
    out = tb.neighbors("toyapp.config.load_settings", ["CALLS"])
    got = {(n["other"], n["direction"]) for n in out["neighbors"]}
    assert ("toyapp.config.parse_ini", "out") in got
    assert ("toyapp.http.make_request", "in") in got
    two = tb.neighbors("toyapp.http.make_request", ["CALLS"], depth=5)  # capped at 2
    assert max(n["hop"] for n in two["neighbors"]) == 2
    bad = tb.neighbors("toyapp.config.load_setting")
    assert "error" in bad and "toyapp.config.load_settings" in bad["closest"]


def test_trace_test_and_co_changed_shapes(tb: Toolbox) -> None:
    out = tb.trace_test("tests.test_http.test_typed_fixture")
    assert "toyapp.http.Session.request" in {r["qname"] for r in out["exercises"]}
    assert tb.co_changed("toyapp.config.load_settings")["co_changed"] == []  # no git history


def test_get_code_caps_lines(tb: Toolbox) -> None:
    out = tb.get_code("toyapp.config.load_settings", max_lines=1000)
    assert out["code"].startswith("def load_settings")
    assert len(out["code"].splitlines()) <= MAX_CODE_LINES


def test_explain_path_text_and_mermaid(tb: Toolbox) -> None:
    out = tb.explain_path("toyapp.http.make_request", "toyapp.config.parse_ini")
    assert out["found"] and out["hops"] == 2
    assert out["text"] == (
        "toyapp.http.make_request -[CALLS]-> toyapp.config.load_settings "
        "-[CALLS]-> toyapp.config.parse_ini"
    )
    assert out["mermaid"].startswith("flowchart LR") and "-->|CALLS|" in out["mermaid"]


def test_graph_stats(tb: Toolbox) -> None:
    s = tb.graph_stats()
    assert s["nodes"]["Function"] == 39 and s["relationships"]["IMPLEMENTS_HOOK"] == 1


def test_next_hop_offers_only_existing_edges(tb: Toolbox) -> None:
    out = tb.next_hop("toyapp.config.load_settings")
    assert out["kind"] == "Function"
    groups = {(e["rel"], e["direction"]): e for e in out["edges"]}
    callees = {t["id"] for t in groups[("CALLS", "out")]["targets"]}
    assert "toyapp.config.parse_ini" in callees
    assert ("CALLS", "in") in groups and groups[("CALLS", "in")]["why"].startswith("caller")
    assert ("CONTAINS", "in") in groups  # its file
    assert all(e["total"] >= len(e["targets"]) for e in out["edges"])
    # walk: a target id is a valid next node
    nxt = tb.next_hop(groups[("CONTAINS", "in")]["targets"][0]["id"], rel="CONTAINS")
    assert nxt["kind"] == "File" and {e["rel"] for e in nxt["edges"]} == {"CONTAINS"}
    assert "closest" in tb.next_hop("toyapp.config.load_setting")


def test_next_hop_pages_with_offset(tb: Toolbox) -> None:
    full = tb.next_hop("toyapp/http.py", rel="CONTAINS:out", k=10)["edges"][0]
    first = tb.next_hop("toyapp/http.py", rel="CONTAINS:out", k=2)["edges"][0]
    assert "more" in first and len(first["targets"]) == 2
    second = tb.next_hop("toyapp/http.py", rel="CONTAINS:out", k=2, offset=2)["edges"][0]
    ids = [t["id"] for t in first["targets"] + second["targets"]]
    assert ids == [t["id"] for t in full["targets"]][:4]


def test_tests_for_and_triage_tool(tb: Toolbox) -> None:
    out = tb.tests_for("toyapp.http.make_request")
    assert "tests.test_http.test_make_request" in {t["test"] for t in out["tests"]}
    assert "error" in tb.tests_for("nope.nope")
    r = tb.triage("`make_request` returns None", budget_tokens=400)
    assert r["suspects"][0]["qname"] == "toyapp.http.make_request" and r["truncated"]
    assert "error" in tb.triage("  ")


def test_run_cypher_read_only_and_capped(tb: Toolbox) -> None:
    assert "error" in tb.run_cypher("MATCH (f:Function) SET f.name = 'x'")
    assert "error" in tb.run_cypher("CREATE (n:X)")
    out = tb.run_cypher("MATCH (f:Function) RETURN f.qname AS q", limit=1000)
    assert len(out["rows"]) <= 50
    assert "error" in tb.run_cypher("THIS IS NOT CYPHER")
