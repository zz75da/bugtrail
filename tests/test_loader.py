"""Loading the fixture repo into a Relate store."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
import relate

from bugtrail.ingest.__main__ import main as ingest_main
from bugtrail.ingest.ast_parser import ParsedRepo, parse_repo
from bugtrail.ingest.loader import graph_stats, load

FIXTURE = Path(__file__).parent / "fixtures" / "toyrepo"


@pytest.fixture(scope="module")
def parsed() -> ParsedRepo:
    return parse_repo(FIXTURE)


@pytest.fixture(scope="module")
def store(tmp_path_factory: pytest.TempPathFactory, parsed: ParsedRepo) -> Path:
    path = tmp_path_factory.mktemp("load") / "toy.rl"
    with relate.connect(str(path)) as conn:
        load(conn, parsed, repo="toyrepo", commit="abc123")
    return path


@pytest.fixture
def conn(store: Path) -> Iterator[relate.Connection]:
    with relate.connect(str(store), read_only=True) as c:
        yield c


def test_counts_match_parser(conn: relate.Connection, parsed: ParsedRepo) -> None:
    stats = graph_stats(conn)
    assert stats["nodes"] == {
        "Class": len(parsed.classes),
        "File": len(parsed.files),
        "Function": len(parsed.functions),
        "Repo": 1,
    }
    rels = stats["relationships"]
    assert rels["CALLS"] == len(parsed.calls)
    assert rels["TESTS"] == len(parsed.tests)
    assert rels["IMPORTS"] == len(parsed.imports)
    assert rels["INHERITS"] == len(parsed.inherits)
    assert rels["CONTAINS"] == len(parsed.functions) + len(parsed.classes)


def test_reload_is_idempotent(tmp_path: Path, parsed: ParsedRepo) -> None:
    path = tmp_path / "twice.rl"
    with relate.connect(str(path)) as c:
        load(c, parsed, repo="toyrepo")
        first = graph_stats(c)
        load(c, parsed, repo="toyrepo")
        assert graph_stats(c) == first


def test_fulltext_finds_word_inside_identifier(conn: relate.Connection) -> None:
    # Phase 1 finding: `load` did not match `load_settings`. search_text fixes it.
    rows = conn.execute(
        "MATCH (f:Function) SEARCH f IN (FULLTEXT INDEX fn_text FOR $q LIMIT 5) SCORE AS s "
        "RETURN f.qname AS qname ORDER BY s DESC",
        {"q": "load"},
    ).fetchall()
    assert "toyapp.config.load_settings" in [r["qname"] for r in rows]


def test_path_from_test_to_callee(conn: relate.Connection) -> None:
    row = conn.execute(
        "MATCH p = (t:Function {qname: $t})-[:TESTS]->(:Function)-[:CALLS]->(g:Function) "
        "WHERE g.qname = $g RETURN [n IN nodes(p) | n.name] AS names",
        {"t": "tests.test_config.test_load_settings_empty_file", "g": "toyapp.config.parse_ini"},
    ).single()
    assert row["names"] == ["test_load_settings_empty_file", "load_settings", "parse_ini"]


def test_edge_properties_are_stored(conn: relate.Connection) -> None:
    row = conn.execute(
        "MATCH (:Function {name: 'test_build_headers'})-[r:TESTS]->(f) "
        "RETURN r.via AS via, r.confidence AS c, f.qname AS f"
    ).single()
    assert row.data() == {"via": "name", "c": 0.5, "f": "toyapp.http.Session.build_headers"}


def test_file_rollup(conn: relate.Connection) -> None:
    row = conn.execute(
        "MATCH (f:File {path: 'toyapp/config.py'})-[:CONTAINS]->(fn:Function) RETURN count(fn) AS n"
    ).single()
    assert row["n"] == 5


def test_cli_rebuilds_store(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db = tmp_path / "cli.rl"
    args = [str(FIXTURE), "--db", str(db), "--name", "toyrepo", "--no-embed"]
    ingest_main(args)
    ingest_main(args)  # rebuild, no dupes
    out = capsys.readouterr().out
    assert "Function" in out and "CALLS" in out
    with relate.connect(str(db), read_only=True) as c:
        assert graph_stats(c)["nodes"]["Function"] == 39
        assert graph_stats(c)["relationships"]["IMPLEMENTS_HOOK"] == 1


# ---- (b) re-ingest replaces the repo's slice


def test_reload_drops_stale_nodes(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "m.py").write_text("def kept():\n    gone()\n\ndef gone():\n    pass\n")
    path = tmp_path / "stale.rl"
    with relate.connect(str(path)) as c:
        load(c, parse_repo(src), repo="r")
        (src / "m.py").write_text("def kept():\n    pass\n")
        load(c, parse_repo(src), repo="r")
        names = [row["q"] for row in c.execute("MATCH (f:Function) RETURN f.qname AS q")]
        assert names == ["m.kept"]
        assert "CALLS" not in graph_stats(c)["relationships"]
        assert graph_stats(c)["nodes"]["Repo"] == 1
