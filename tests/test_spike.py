"""Tests for the Phase 1 Relate spike. They pin down Relate behavior we rely on later."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
import relate
import relate_spike as s

TEST_FN = "tests.test_config.test_load_settings_empty_file"


@pytest.fixture(scope="module")
def store(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("spike") / "spike.rl"
    with relate.connect(str(path)) as conn:
        s.build(conn)
    return path


@pytest.fixture
def conn(store: Path) -> Iterator[relate.Connection]:
    with relate.connect(str(store), read_only=True) as c:
        yield c


def test_store_persists_after_close(conn: relate.Connection) -> None:
    assert conn.execute("MATCH (n:Function) RETURN count(n) AS n").single()["n"] == 8
    assert conn.execute("MATCH ()-[r]->() RETURN count(r) AS n").single()["n"] == 7


def test_bm25_ranks_test_first(conn: relate.Connection) -> None:
    hits = s.bm25(conn, s.DEMO_QUERY)
    assert hits[0]["qname"] == TEST_FN
    scores = [h["score"] for h in hits]
    assert scores == sorted(scores, reverse=True)


def test_vector_scores_are_rebounded_cosine(conn: relate.Connection) -> None:
    hits = s.vector(conn, s.DEMO_VECTOR)
    assert hits[0]["qname"] == "app.config.parse_ini"
    assert all(0.0 <= h["score"] <= 1.0 for h in hits)  # Relate maps cosine to [0, 1]


def test_hybrid_matches_rrf_computed_by_hand(conn: relate.Connection) -> None:
    bm = [h["qname"] for h in s.bm25(conn, s.DEMO_QUERY)]
    vec = [h["qname"] for h in s.vector(conn, s.DEMO_VECTOR)]
    expected = s.rrf_by_hand(bm, vec)
    got = s.hybrid(conn, s.DEMO_QUERY, s.DEMO_VECTOR)
    assert [h["qname"] for h in got] == sorted(expected, key=lambda q: (-expected[q], q))[:5]
    for h in got:
        assert h["rrf"] == pytest.approx(expected[h["qname"]])


def test_rrf_value_by_hand() -> None:
    # load_settings: rank 2 in BM25, rank 3 in vector -> 1/62 + 1/63
    scores = s.rrf_by_hand(["a", "load_settings"], ["b", "c", "load_settings"])
    assert scores["load_settings"] == pytest.approx(1 / 62 + 1 / 63)
    assert scores["load_settings"] == pytest.approx(0.032002048)


def test_two_hop_traversal_keeps_the_path(conn: relate.Connection) -> None:
    rows = s.traverse(conn, TEST_FN)
    assert {"qname": "app.config.parse_ini", "hops": 2, "rels": ["TESTS", "CALLS"]} in rows


def test_read_only_rejects_writes(conn: relate.Connection) -> None:
    with pytest.raises(relate.Error):
        conn.execute("CREATE (:Oops)")


# --- Gotchas that later phases must handle. If Relate changes, these tests tell us.


def test_fulltext_does_not_split_identifiers_on_underscore(conn: relate.Connection) -> None:
    assert s.bm25(conn, "load") == []  # 'load_settings' is one token
    assert s.bm25(conn, "load_settings")[0]["qname"] == "app.config.load_settings"


@pytest.mark.parametrize("raw", ["parse_ini(", "[section]", "Error: settings", '"settings file"'])
def test_raw_issue_text_breaks_fulltext_parser(conn: relate.Connection, raw: str) -> None:
    with pytest.raises(relate.Error):
        s.bm25(conn, raw)


def _relate_cli() -> str | None:
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "relate" / "relate.exe"
    return shutil.which("relate") or (str(local) if local.exists() else None)


@pytest.mark.skipif(_relate_cli() is None, reason="relate CLI not installed")
def test_cli_gives_same_hybrid_ranking(store: Path) -> None:
    cmd = [
        _relate_cli(),
        "query",
        s.HYBRID_RRF,
        "--database",
        str(store),
        "--read-only",
        "--mode",
        "jsonl",
        "--param",
        f"q={s.DEMO_QUERY}",
        "--param",
        "k=5",
        "--param",
        f"repo={s.REPO}",
        "--param",
        f"v={json.dumps(s.DEMO_VECTOR)}",
    ]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
    cli_rows = [json.loads(line) for line in out.splitlines() if line.strip()]
    with relate.connect(str(store), read_only=True) as c:
        py_rows = s.hybrid(c, s.DEMO_QUERY, s.DEMO_VECTOR)
    assert [r["qname"] for r in cli_rows] == [r["qname"] for r in py_rows]
    assert [r["rrf"] for r in cli_rows] == pytest.approx([r["rrf"] for r in py_rows])
