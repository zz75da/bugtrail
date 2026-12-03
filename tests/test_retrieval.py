"""The four retrieval strategies on the fixture store (hash embedder: no model download)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
import relate

from bugtrail.ingest.embed import HashEmbedder
from bugtrail.ingest.pipeline import build_store
from bugtrail.retrieval import (
    STRATEGIES,
    BM25Retriever,
    GraphExpandRetriever,
    GraphWeights,
    Hit,
    HybridRetriever,
    VectorRetriever,
    file_ranking,
    make_retriever,
)
from bugtrail.retrieval.bm25 import sanitize
from bugtrail.retrieval.hybrid import RRF_K

FIXTURE = Path(__file__).parent / "fixtures" / "toyrepo"
EMB = HashEmbedder()


@pytest.fixture(scope="module")
def conn(tmp_path_factory: pytest.TempPathFactory) -> Iterator[relate.Connection]:
    db = tmp_path_factory.mktemp("ret") / "toy.rl"
    build_store(FIXTURE, db, "toyrepo", embedder=EMB)
    with relate.connect(str(db), read_only=True) as c:
        yield c


def test_sanitize_survives_raw_issue_text() -> None:
    raw = 'Error: load_settings("x") fails [section] ~ !x AND or NOT "a b" {k} parseINI'
    q = sanitize(raw)
    assert "load_settings" in q and "load" in q and "settings" in q and "ini" in q
    assert all(c.isalnum() or c in " _" for c in q)
    assert " and " not in f" {q} " and "AND" not in q  # stop word / operator dropped


def test_bm25_does_not_crash_on_raw_text(conn: relate.Connection) -> None:
    hits = BM25Retriever(conn, "toyrepo").retrieve('Error: parse_ini("[a]") -> {} ~!', 5)
    assert hits and hits[0].qname == "toyapp.config.parse_ini"


def test_bm25_finds_word_inside_identifier_and_skips_tests(conn: relate.Connection) -> None:
    hits = BM25Retriever(conn, "toyrepo").retrieve("settings file crash", 10)
    assert hits[0].qname == "toyapp.config.load_settings"
    assert not any(h.qname.rpartition(".")[2].startswith("test") for h in hits)
    assert hits[0].evidence_path == ["query", "bm25#1", "toyapp.config.load_settings"]


def test_vector_returns_production_code_only(conn: relate.Connection) -> None:
    hits = VectorRetriever(conn, "toyrepo", EMB).retrieve("split sections lines", 5)
    assert hits[0].qname == "toyapp.config.split_sections"
    assert not any(h.qname.rpartition(".")[2].startswith("test") for h in hits)


def test_hybrid_rrf_matches_python(conn: relate.Connection) -> None:
    """Cross-check the Cypher RRF against RRF computed by hand from the two lists."""
    q, depth = "parse ini text sections", 50
    h = HybridRetriever(conn, "toyrepo", EMB, depth=depth)
    bm = [x.qname for x in BM25Retriever(conn, "toyrepo").retrieve(q, depth)]
    ve = [x.qname for x in VectorRetriever(conn, "toyrepo", EMB).retrieve(q, depth)]
    expected: dict[str, float] = {}
    for lst in (bm, ve):
        for rank, name in enumerate(lst, 1):
            expected[name] = expected.get(name, 0.0) + 1.0 / (RRF_K + rank)
    got = {x.qname: x.score for x in h.retrieve(q, 100)}
    assert got.keys() == expected.keys()
    for name, score in expected.items():
        assert got[name] == pytest.approx(score)


ONE_SEED = GraphWeights(seeds=1)  # only the top match is a seed: the rest must come via edges


def test_graph_expansion_follows_tests_edge(conn: relate.Connection) -> None:
    # words only found in a comment of tests.test_http.test_typed_fixture
    # 2 seeds: vector always returns a rank-1 hit, even with no shared word, and it ties with
    # the BM25 rank-1 hit under RRF
    r = GraphExpandRetriever(conn, "toyrepo", EMB, GraphWeights(seeds=2))
    hits = r.retrieve("annotation receiver exact", 10)
    by_q = {h.qname: h for h in hits}
    assert by_q["toyapp.http.Session.request"].evidence_path == [
        "query",
        "bm25#1",
        "tests.test_http.test_typed_fixture",
        "TESTS",
        "toyapp.http.Session.request",
    ]
    assert not any(h.qname.rpartition(".")[2].startswith("test") for h in hits)


def test_graph_expansion_reaches_callee_and_second_hop(conn: relate.Connection) -> None:
    # words only found in make_request's docstring
    r = GraphExpandRetriever(conn, "toyrepo", EMB, ONE_SEED)
    by_q = {h.qname: h for h in r.retrieve("loaded disk", 20)}
    assert by_q["toyapp.http.RetrySession.request"].evidence_path[-2:] == [
        "CALLS",
        "toyapp.http.RetrySession.request",
    ]
    # make_request -> load_settings -> parse_ini: two hops
    assert by_q["toyapp.config.parse_ini"].evidence_path[2:] == [
        "toyapp.http.make_request",
        "CALLS",
        "toyapp.config.load_settings",
        "CALLS",
        "toyapp.config.parse_ini",
    ]
    assert by_q["toyapp.config.parse_ini"].score < by_q["toyapp.config.load_settings"].score


def test_extract_mentions() -> None:
    from bugtrail.retrieval.mentions import extract_mentions

    m = extract_mentions(
        "In requests/sessions.py `Session.request` calls builtin_str(method); see "
        "_pytest.pathlib and https://github.com/x/y.py. Also get( and render() are generic."
    )
    assert m.paths[0] == "requests/sessions.py"
    assert "_pytest.pathlib" in m.paths
    assert {"Session.request", "builtin_str", "_pytest.pathlib"} <= set(m.symbols)
    assert not any("github" in p for p in m.paths)  # URLs are not file mentions
    assert "render" not in m.symbols  # plain words, even when called, need to look like code


def test_mentions_resolve_to_graph_nodes(conn: relate.Connection) -> None:
    from bugtrail.retrieval.mentions import resolve_mentions

    hits = resolve_mentions(conn, "toyrepo", "crash in toyapp/config.py when `split_sections` runs")
    fns = {h.qname for h in hits if h.kind == "function"}
    files = {h.file for h in hits if h.kind == "file"}
    assert fns == {"toyapp.config.split_sections"}
    assert files == {"toyapp/config.py"}
    # ambiguous mentions are dropped: `__init__.py` names 2 files in the fixture
    assert resolve_mentions(conn, "toyrepo", "see __init__.py") == []


def test_mention_seed_explains_with_file_path(conn: relate.Connection) -> None:
    r = GraphExpandRetriever(conn, "toyrepo", EMB, GraphWeights(seeds=1, expand=False))
    hits = r.retrieve("wrong output in toyapp/config.py", 20)
    via_mention = [h for h in hits if h.evidence_path[1] == "mentions `toyapp/config.py`"]
    # every config.py function except the single text seed is explained by the mention
    assert len(via_mention) == 4
    assert all(h.file == "toyapp/config.py" for h in via_mention)
    assert via_mention[0].evidence_path[2:4] == ["toyapp/config.py", "CONTAINS"]


def test_hook_edge_reaches_implementation(conn: relate.Connection) -> None:
    # the spec's docstring matches; only IMPLEMENTS_HOOK leads to the plugin implementation
    r = GraphExpandRetriever(conn, "toyrepo", EMB, GraphWeights(seeds=1))
    by_q = {h.qname: h for h in r.retrieve("register command line options", 20)}
    assert by_q["toyapp.plugin.toy_addoption"].evidence_path[-2:] == [
        "<-IMPLEMENTS_HOOK",
        "toyapp.plugin.toy_addoption",
    ]


def test_every_strategy_returns_hits_with_paths(conn: relate.Connection) -> None:
    for name in STRATEGIES:
        hits = make_retriever(name, conn, "toyrepo", EMB).retrieve("settings parse", 5)
        assert 0 < len(hits) <= 5, name
        assert all(h.evidence_path and h.evidence_path[0] == "query" for h in hits), name
        assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True), name


def test_llamaindex_adapter_and_evaluator(conn: relate.Connection) -> None:
    from llama_index.core.evaluation import RetrieverEvaluator

    from bugtrail.retrieval.llamaindex_adapter import BugTrailRetriever

    inner = BM25Retriever(conn, "toyrepo")
    li = BugTrailRetriever(inner, k=5)
    nodes = li.retrieve("settings file crash")
    assert nodes[0].node.node_id == "toyapp.config.load_settings"
    assert nodes[0].node.metadata["evidence_path"][0] == "query"

    files = BugTrailRetriever(inner, k=3, level="file").retrieve("settings file crash")
    assert files[0].node.node_id == "toyapp/config.py"

    # hit rate / MRR from LlamaIndex == the same values computed by hand
    ev = RetrieverEvaluator.from_metric_names(["hit_rate", "mrr"], retriever=li)
    ranked = [h.qname for h in inner.retrieve("settings file crash", 5)]
    expected = ranked[2]  # the 3rd hit: MRR must be 1/3
    res = ev.evaluate(query="settings file crash", expected_ids=[expected])
    assert res.metric_vals_dict == {"hit_rate": 1.0, "mrr": pytest.approx(1 / 3)}


def test_explain() -> None:
    h = Hit("b", "f.py", 1.0, ["query", "bm25#1", "a", "CALLS", "b"])
    assert h.explain() == "query -[bm25#1]-> a -[CALLS]-> b"


def test_file_ranking() -> None:
    hits = [Hit("a", "x.py", 0.9), Hit("b", "y.py", 0.5), Hit("c", "y.py", 0.5)]
    assert file_ranking(hits, "max") == [("x.py", 0.9), ("y.py", 0.5)]
    assert file_ranking(hits, "sum3") == [("y.py", 1.0), ("x.py", 0.9)]
    # wtop3: 0.5 + 0.5/2 = 0.75 < 0.9
    assert file_ranking(hits, "wtop3") == [("x.py", 0.9), ("y.py", 0.75)]


def test_production_only_drops_test_file_helpers(conn: relate.Connection) -> None:
    from bugtrail.ingest.ast_parser import is_test_file

    # tests/helpers.py holds non-test helpers: returnable before D23, never after
    plain = make_retriever("bm25", conn, "toyrepo", EMB)
    prod = make_retriever("bm25", conn, "toyrepo", EMB, production_only=True)
    q = "make session"  # tests/helpers.py::make_session
    assert any(is_test_file(h.file) for h in plain.retrieve(q, 50))
    hits = prod.retrieve(q, 5)
    assert hits and not any(is_test_file(h.file) for h in hits)
