"""History ingestion on a small git repo built in a temp folder, including the leakage test."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import relate

from bugtrail.ingest.ast_parser import parse_sources
from bugtrail.ingest.commit_index import upgrade_store
from bugtrail.ingest.embed import HashEmbedder
from bugtrail.ingest.git_history import (
    assert_no_leakage,
    function_spans,
    hash_email,
    read_history,
    read_tree,
)
from bugtrail.ingest.pipeline import build_store
from bugtrail.retrieval.past_fixes import similar_commits

V1 = """\
def load(path):
    return parse(path)


def parse(text):
    return text


class Store:
    def save(self, x):
        return x
"""

# commit 2: load and parse change together
V2 = V1.replace("return parse(path)", "return parse(path.strip())").replace(
    "    return text\n", "    return text.strip()\n"
)
# commit 3: load and parse change together again -> CO_CHANGED count 2
V3 = V2.replace("path.strip()", "path.strip().lower()").replace(
    "text.strip()", "text.strip().lower()"
)
# commit 4 (after base): the "fix" touches save and adds a function: must never leak
V4 = V3.replace("return x", "return x or None") + "\n\ndef added_after_base():\n    pass\n"


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=T", "-c", "user.email=t@example.com", *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _commit(repo: Path, source: str, message: str) -> str:
    (repo / "app.py").write_text(source, newline="\n")  # no CRLF on Windows
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture(scope="module")
def gitrepo(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, list[str]]:
    repo = tmp_path_factory.mktemp("gitrepo")
    _git(repo, "init", "-q")
    shas = [
        _commit(repo, V1, "initial"),
        _commit(repo, V2, "strip input"),
        _commit(repo, V3, "lowercase input"),
        _commit(repo, V4, "fix save (the future fix)"),
    ]
    return repo, shas


def test_read_tree_is_the_snapshot_at_commit(gitrepo: tuple[Path, list[str]]) -> None:
    repo, shas = gitrepo
    assert read_tree(repo, shas[2]) == {"app.py": V3}


def test_function_spans_include_methods() -> None:
    spans = function_spans(V1, "app.py")
    assert spans == [(1, 2, "app.load"), (5, 6, "app.parse"), (10, 11, "app.Store.save")]


def test_history_maps_hunks_to_functions(gitrepo: tuple[Path, list[str]]) -> None:
    repo, shas = gitrepo
    base = shas[2]
    parsed = parse_sources(read_tree(repo, base))
    h = read_history(repo, base, parsed)
    by_sha = {c.sha: c.functions for c in h.commits}
    assert by_sha[shas[1]] == {"app.load", "app.parse"}
    assert by_sha[shas[2]] == {"app.load", "app.parse"}
    assert by_sha[shas[0]] == {"app.load", "app.parse", "app.Store.save"}  # creation
    assert ("app.load", "app.parse", 3) in h.co_changed


def test_no_leakage_after_base_commit(gitrepo: tuple[Path, list[str]]) -> None:
    """The gold fix (commit 4) must never be in a graph indexed at commit 3."""
    repo, shas = gitrepo
    base, fix = shas[2], shas[3]
    parsed = parse_sources(read_tree(repo, base))
    h = read_history(repo, base, parsed)
    stored = [c.sha for c in h.commits]
    assert fix not in stored
    assert "app.added_after_base" not in parsed.functions
    assert_no_leakage(repo, base, stored)
    with pytest.raises(AssertionError, match="leakage"):
        assert_no_leakage(repo, base, [*stored, fix])


def test_store_end_to_end(gitrepo: tuple[Path, list[str]], tmp_path: Path) -> None:
    repo, shas = gitrepo
    report = build_store(repo, tmp_path / "g.rl", "g", commit=shas[2], embedder=HashEmbedder())
    rels = report.stats["relationships"]
    assert rels["MODIFIED"] == 7 and rels["CO_CHANGED"] == 1
    assert report.stats["nodes"]["Commit"] == 3
    with relate.connect(str(tmp_path / "g.rl"), read_only=True) as c:
        shas_in_store = [r["s"] for r in c.execute("MATCH (c:Commit) RETURN c.sha AS s")]
        assert shas[3] not in shas_in_store
        row = c.execute(
            "MATCH (f:Function {qname: 'app.load'}) "
            "RETURN f.change_count AS n, f.last_modified AS last"
        ).single()
        assert row["n"] == 3 and row["last"].endswith("Z")
        authors = {r["a"] for r in c.execute("MATCH (c:Commit) RETURN c.author_hash AS a")}
        assert authors == {hash_email("t@example.com")}  # no email in the store
        hits = c.execute(
            "MATCH (f:Function) SEARCH f IN (VECTOR INDEX fn_embedding FOR $v "
            "WHERE f.repo = $repo LIMIT 1) SCORE AS s RETURN f.qname AS q",
            {"v": HashEmbedder().embed_query("Store save"), "repo": "g"},
        ).single()
        assert hits["q"] == "app.Store.save"


def test_mass_edits_are_dropped(tmp_path: Path) -> None:
    repo = tmp_path / "mass"
    repo.mkdir()
    _git(repo, "init", "-q")
    many = "".join(f"def f{i}():\n    return {i}\n\n" for i in range(60))
    _commit(repo, many, "create")
    base = _commit(repo, many.replace("return", "return  "), "reformat everything")
    parsed = parse_sources(read_tree(repo, base))
    h = read_history(repo, base, parsed)
    assert h.mass_edits == 2 and h.commits == []


def test_past_fix_memory_never_sees_the_future_fix(
    gitrepo: tuple[Path, list[str]], tmp_path: Path
) -> None:
    """Commit search runs over stored commits only: the fix after base can't be returned,
    and the upgrade step re-checks every stored sha against base_commit."""
    repo, shas = gitrepo
    db = tmp_path / "pf.rl"
    build_store(repo, db, "g", commit=shas[2], embedder=HashEmbedder())
    emb = HashEmbedder()
    assert upgrade_store(db, emb, repo, shas[2]) == 0  # built with the indexes already
    with relate.connect(str(db), read_only=True) as c:
        q = "fix save the future fix"
        found = similar_commits(c, "g", q, 10, vector=emb.embed_query(q))
    assert found and shas[3] not in {f.sha for f in found}
    assert {f.sha for f in found} <= set(shas[:3])
    strip = next(f for f in found if f.message == "strip input")
    assert {q for q, _ in strip.functions} == {"app.load", "app.parse"}
    with pytest.raises(AssertionError, match="leakage"):
        upgrade_store(db, emb, repo, shas[0])  # commits 2 and 3 are not ancestors of commit 1
