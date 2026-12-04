"""WP3 test selection: ground-truth mapping, metrics, fusion, and the systems on the fixture."""

from __future__ import annotations

import math
from collections.abc import Iterator
from pathlib import Path

import pytest

from bugtrail.eval.test_labels import patch_files
from bugtrail.eval.test_selection import (
    bm25_tests,
    files_from_tests,
    first_hit_rr,
    graph_tests,
    ground_truth,
    name_match_files,
    node_to_qname,
    recall_at,
    rrf,
    vector_tests,
)
from bugtrail.ingest.embed import HashEmbedder
from bugtrail.ingest.pipeline import build_store
from bugtrail.retrieval import Hit
from bugtrail.tools import Toolbox
from bugtrail.triage import TestWeights

FIXTURE = Path(__file__).parent / "fixtures" / "toyrepo"
EMB = HashEmbedder()
CFG = {"strategy": "hybrid_mentions", "file_mode": "sum3", "weights": {}}


@pytest.fixture(scope="module")
def tb(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Toolbox]:
    db = tmp_path_factory.mktemp("testsel") / "toy.rl"
    build_store(FIXTURE, db, "toyrepo", embedder=EMB)
    t = Toolbox.open(db, EMB, config=CFG)
    yield t
    t.close()


def test_patch_files_split_modified_and_added() -> None:
    patch = (
        "diff --git a/tests/test_a.py b/tests/test_a.py\n--- a/tests/test_a.py\n"
        "+++ b/tests/test_a.py\n@@ -1 +1 @@\n-x\n+y\n"
        "diff --git a/tests/test_new.py b/tests/test_new.py\nnew file mode 100644\n"
        "--- /dev/null\n+++ b/tests/test_new.py\n@@ -0,0 +1 @@\n+z\n"
    )
    assert patch_files(patch) == (["tests/test_a.py"], ["tests/test_new.py"])


def test_node_to_qname() -> None:
    mods = {"testing/test_x.py": "testing.test_x"}
    assert node_to_qname("testing/test_x.py::TestA::test_b[1-2]", mods) == (
        "testing.test_x.TestA.test_b"
    )
    assert node_to_qname("testing/test_x.py::test_c", mods) == "testing.test_x.test_c"
    assert node_to_qname("other/test_y.py::test_d", mods) is None


def test_ground_truth_keeps_existing_tests_and_files(tb: Toolbox) -> None:
    label = {
        "fail_to_pass": ["tests/test_http.py::test_make_request", "tests/test_http.py::test_new"],
        "test_files_modified": ["tests/test_http.py", "toyapp/http.py", "tests/test_gone.py"],
        "test_files_added": ["tests/test_added.py"],
    }
    gt = ground_truth(tb.conn, tb.repo, label)
    assert gt["f2p_existing"] == ["tests.test_http.test_make_request"]
    assert gt["test_files"] == ["tests/test_http.py"]  # production + missing files dropped
    assert gt["f2p_total"] == 2 and gt["test_files_added"] == 1


def test_metrics_helpers() -> None:
    assert recall_at(["a", "b", "c"], ["c", "d"], 3) == 0.5
    assert recall_at(["a"], ["a"], 1) == 1.0
    assert math.isnan(recall_at(["a"], [], 3))
    assert first_hit_rr(["x", "y", "z"], ["z"]) == pytest.approx(1 / 3)
    assert first_hit_rr(["x"], ["z"]) == 0.0


def test_files_from_tests_and_rrf() -> None:
    tests = [("t1", "f1", 1.0), ("t2", "f2", 0.9), ("t3", "f2", 0.8)]
    assert files_from_tests(tests, "max") == ["f1", "f2"]
    assert files_from_tests(tests, "sum3") == ["f2", "f1"]
    fused = rrf([("a", "fa", 9), ("b", "fb", 8)], [("b", "fb", 1), ("c", "fc", 0)])
    assert [q for q, _, _ in fused][0] == "b"


def test_systems_on_fixture(tb: Toolbox) -> None:
    suspects = [Hit("toyapp.http.make_request", "toyapp/http.py", 1.0)]
    g = graph_tests(tb, suspects, TestWeights())
    assert ("tests.test_http.test_make_request", "tests/test_http.py") in {(q, f) for q, f, _ in g}
    b = bm25_tests(tb, "make request")
    assert b and all(f.startswith("tests/") for _, f, _ in b)
    v = vector_tests(tb, "typed fixture session request")
    assert v and all(f.startswith("tests/") for _, f, _ in v)
    assert name_match_files(tb, suspects) == ["tests/test_http.py"]
