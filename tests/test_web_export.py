"""Browser-demo export: no code, no personal data, and the constants the JS engine shares."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from bugtrail.ingest.embed import HashEmbedder
from bugtrail.ingest.pipeline import build_store
from bugtrail.web_export import export_graph, meta

FIXTURE = Path(__file__).parent / "fixtures" / "toyrepo"
WEB_GRAPH = Path(__file__).parents[1] / "web" / "data" / "graph.json"


def test_export_has_nodes_rels_and_no_code(tmp_path: Path) -> None:
    db = tmp_path / "toy.rl"
    build_store(FIXTURE, db, "toyrepo", embedder=HashEmbedder())
    g = export_graph(db)
    assert len(g["nodes"]["Function"]) == 39
    assert all("code" not in f for f in g["nodes"]["Function"])
    types = {r["type"] for r in g["rels"] if r["rows"]}
    assert {"CALLS", "TESTS", "CONTAINS", "IMPLEMENTS_HOOK"} <= types
    emb = [f for f in g["nodes"]["Function"] if "embedding" in f]
    assert emb and len(emb[0]["embedding"]) == 384


def test_meta_matches_python_constants() -> None:
    m = meta()
    assert m["rrf_k"] == 60 and "the" in m["stop_words"] and "tests" in m["test_dirs"]
    assert m["file_mode"] in ("max", "sum3", "wtop3")


@pytest.mark.skipif(not WEB_GRAPH.exists(), reason="web export not built")
def test_committed_web_graph_has_no_emails() -> None:
    text = WEB_GRAPH.read_text(encoding="utf-8")
    assert not re.search(r"[\w.+-]+@[\w-]+\.[a-z]{2,}", text)
    g = json.loads(text)
    assert all(re.fullmatch("[0-9a-f]{12}", c["author_hash"]) for c in g["nodes"]["Commit"])
