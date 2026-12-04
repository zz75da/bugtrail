"""Past-fix memory: message parsing and seed bonuses (store-level tests: test_git_history)."""

from __future__ import annotations

from bugtrail.ingest.commit_index import commit_search_text, parse_refs
from bugtrail.retrieval import GraphWeights
from bugtrail.retrieval.past_fixes import PastFix, seed_bonuses


def test_parse_refs_pr_suffix_and_mentions() -> None:
    assert parse_refs("Fix `_encode_files` detection (#7502)") == ([7502], 7502)
    assert parse_refs("A fix for #1979 repeat digest auth") == ([1979], None)
    assert parse_refs("Fixes #12 and #12, see #40 (#41)") == ([12, 40, 41], 41)
    assert parse_refs("no number here; color #fff; a/b#3; &#39;") == ([], None)
    assert parse_refs("") == ([], None)


def test_search_text_splits_identifiers() -> None:
    t = commit_search_text("Fix `_encode_files` for HTTPAdapter")
    assert t.startswith("Fix `_encode_files` for HTTPAdapter")
    assert {"encode", "files", "http", "adapter"} <= set(t.split())


def test_seed_bonuses_keep_strongest_commit_and_normalise() -> None:
    a = PastFix("a" * 40, "", "fix x", 1.0, ["bm25#1"], functions=[("m.f", "m.py")])
    b = PastFix(
        "b" * 40, "", "fix y", 0.8, ["vector#1"], functions=[("m.f", "m.py"), ("m.g", "m.py")]
    )
    out = seed_bonuses([a, b], weight=0.5, norm=0.0)
    assert out["m.f"][0] == 0.5 and out["m.g"][0] == 0.4
    assert out["m.f"][2] == ["query", "similar past fix", "commit aaaaaaaa", "MODIFIED", "m.f"]
    halved = seed_bonuses([b], weight=1.0, norm=1.0)
    assert abs(halved["m.g"][0] - 0.4) < 1e-9  # 0.8 / 2 functions


def test_past_fix_is_off_by_default() -> None:
    assert GraphWeights().past_fix == 0.0  # the frozen configs never set it
