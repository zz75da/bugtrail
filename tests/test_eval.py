"""Eval harness: gold extraction, metrics checked by hand, splits, budget guard."""

from __future__ import annotations

from pathlib import Path

import pytest

from bugtrail.eval.gold import changed_old_lines, normalize
from bugtrail.eval.metrics import (
    acc_at_k,
    aggregate,
    instance_metrics,
    question_type,
    recall_at_k,
    reciprocal_rank,
)
from bugtrail.eval.swebench import assign_splits, load_instances
from bugtrail.llm.budget import BudgetExceeded, BudgetGuard

PATCH = """\
diff --git a/pkg/mod.py b/pkg/mod.py
--- a/pkg/mod.py
+++ b/pkg/mod.py
@@ -10,7 +10,7 @@ def first():
     context = 1
     context = 2
     context = 3
-    old_line = 13
+    new_line = 13
     context = 5
     context = 6
     context = 7
@@ -40,0 +41,2 @@ def second():
+    added = 1
+    added = 2
diff --git a/CHANGELOG.rst b/CHANGELOG.rst
new file mode 100644
--- /dev/null
+++ b/CHANGELOG.rst
@@ -0,0 +1 @@
+note
"""


def test_changed_old_lines_ignores_context_and_new_files() -> None:
    # line 13 removed; the insertion after old line 40 is attributed to line 40
    assert changed_old_lines(PATCH) == {"pkg/mod.py": [13, 40]}


def test_gold_for_maps_patch_to_base_functions(tmp_path: Path) -> None:
    import subprocess

    from bugtrail.eval.gold import gold_for

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(tmp_path), "-c", "user.name=T", "-c", "user.email=t@x", *args],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    git("init", "-q")
    (tmp_path / "pkg").mkdir()
    src = "def a():\n    return 1\n\n\nclass K:\n    def b(self):\n        return 2\n"
    (tmp_path / "pkg" / "m.py").write_text(src, newline="\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_m.py").write_text("def test_b():\n    pass\n", newline="\n")
    git("add", "-A")
    git("commit", "-q", "-m", "base")
    base = git("rev-parse", "HEAD")
    patch = (
        "diff --git a/pkg/m.py b/pkg/m.py\n--- a/pkg/m.py\n+++ b/pkg/m.py\n"
        "@@ -5,3 +5,3 @@ class K:\n     def b(self):\n-        return 2\n+        return 3\n"
        "diff --git a/tests/test_m.py b/tests/test_m.py\n--- a/tests/test_m.py\n"
        "+++ b/tests/test_m.py\n@@ -2 +2 @@\n-    pass\n+    assert 1\n"
    )
    g = gold_for(tmp_path, base, patch)
    assert g.files == ["pkg/m.py"]  # test files are never gold
    assert g.functions == ["pkg.m.K.b"]  # context line 5 (`def b`) is not what makes it gold


def test_normalize_drops_line_suffixes() -> None:
    assert normalize("m.C@5.f@12") == "m.C.f"


def test_metrics_by_hand() -> None:
    ranked = ["a.py", "b.py", "c.py"]
    assert acc_at_k(ranked, ["b.py"], 1) == 0.0
    assert acc_at_k(ranked, ["b.py"], 5) == 1.0
    assert acc_at_k(ranked, ["b.py", "z.py"], 5) == 0.0  # all gold files must be found
    assert reciprocal_rank(ranked, ["c.py"]) == pytest.approx(1 / 3)
    assert reciprocal_rank(ranked, ["z.py"]) == 0.0
    assert recall_at_k(["f", "g", "h"], ["g", "x"], 2) == 0.5


def test_instance_metrics_and_aggregate() -> None:
    m1 = instance_metrics(["a.py", "b.py"], ["m.f@3", "m.g"], ["b.py"], ["m.f"])
    assert m1["file_acc@1"] == 0.0 and m1["file_mrr"] == 0.5
    assert m1["fn_recall@5"] == 1.0 and m1["fn_mrr"] == 1.0  # m.f@3 counts as m.f
    m2 = instance_metrics(["b.py"], ["m.x"], ["b.py"], [])  # no gold function
    assert m2["fn_mrr"] is None
    agg = aggregate([m1, m2])
    assert agg["file_mrr"] == pytest.approx(0.75)
    assert agg["fn_mrr"] == 1.0  # m2 excluded, not counted as 0
    assert agg["n"] == 2


def test_question_type() -> None:
    assert (
        question_type("iter_content returns str", ["requests.models.Response.iter_content"])
        == "explicit"
    )
    assert (
        question_type("decoding is wrong", ["requests.models.Response.iter_content"]) == "implicit"
    )
    assert question_type("we send it", ["x.Adapter.send"]) == "implicit"  # generic name


def test_splits_are_stratified_and_deterministic() -> None:
    ids = {"r1": [f"r1-{i}" for i in range(6)], "r2": [f"r2-{i}" for i in range(17)]}
    s = assign_splits(ids)
    assert s == assign_splits(ids)
    assert sum(v == "dev" for k, v in s.items() if k.startswith("r1")) == 2
    assert sum(v == "dev" for k, v in s.items() if k.startswith("r2")) == 6


def test_committed_subset() -> None:
    insts = load_instances()
    assert len(insts) == 23
    assert {i.split for i in insts} == {"dev", "test"}
    assert sum(i.split == "dev" for i in insts) == 8
    assert all(len(i.base_commit) == 40 for i in insts)


def test_budget_guard_refuses_past_cap(tmp_path: Path) -> None:
    g = BudgetGuard(cap_eur=0.10, log=tmp_path / "costs.jsonl")
    assert g.spent() == 0.0
    g.record("anthropic", "haiku", 1000, 100, 0.08)
    g.check(0.01)
    with pytest.raises(BudgetExceeded):
        g.check(0.05)
    assert "0.0800" in g.summary()
