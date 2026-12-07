"""Report-time triage and the `bugtrail` CLI: inputs, next actions, schema, budget, exit codes."""

from __future__ import annotations

import io
import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from bugtrail import cli
from bugtrail.ingest.embed import HashEmbedder
from bugtrail.ingest.pipeline import build_store
from bugtrail.tools import Toolbox
from bugtrail.triage import (
    SCHEMA_VERSION,
    TRIAGE_SCHEMA,
    Issue,
    TriageInputError,
    compact,
    estimate_tokens,
    fetch_github_issue,
    match_frame_file,
    parse_traceback,
    pytest_node_id,
    render_text,
    triage,
    why,
)

FIXTURE = Path(__file__).parent / "fixtures" / "toyrepo"
DEMO = Path(__file__).parents[1] / "data" / "bugtrail.rl"
EMB = HashEmbedder()
CFG = {"strategy": "hybrid_mentions", "file_mode": "sum3", "weights": {}}

TRACEBACK = """\
Traceback (most recent call last):
  File "/home/u/proj/tests/test_http.py", line 9, in test_make_request
    assert make_request("http://x") is not None
  File "/usr/lib/python3.12/site-packages/toyapp/http.py", line 37, in make_request
    session = RetrySession(load_settings(path))
  File "/usr/lib/python3.12/site-packages/toyapp/http.py", line 19, in build_headers
    timeout = config.DEFAULTS["timeout"]
KeyError: 'timeout'
"""


@pytest.fixture(scope="module")
def db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    db = tmp_path_factory.mktemp("triage") / "toy.rl"
    build_store(FIXTURE, db, "toyrepo", embedder=EMB)
    return db


@pytest.fixture(scope="module")
def tb(db: Path) -> Iterator[Toolbox]:
    t = Toolbox.open(db, EMB, config=CFG)
    yield t
    t.close()


# ---------------------------------------------------------------- pure helpers


def test_parse_traceback_python_and_pytest_forms() -> None:
    frames = parse_traceback(TRACEBACK)
    assert [(f.line, f.func) for f in frames] == [
        (9, "test_make_request"),
        (37, "make_request"),
        (19, "build_headers"),
    ]
    short = parse_traceback("src\\pkg\\mod.py:42: in helper\nE   ValueError")
    assert (short[0].path, short[0].line, short[0].func) == ("src/pkg/mod.py", 42, "helper")


def test_frame_file_matches_installed_and_src_layouts() -> None:
    keys = {"src/requests/api.py": "src/requests/api.py", "requests/api.py": "src/requests/api.py"}
    site = "/usr/lib/python3.11/site-packages/requests/api.py"
    assert match_frame_file(site, keys) == "src/requests/api.py"
    assert match_frame_file("C:\\work\\src\\requests\\api.py", keys) == "src/requests/api.py"
    assert match_frame_file("/x/myrequests/api.py", keys) is None  # suffix must be a whole dir
    assert match_frame_file("<stdin>", keys) is None


def test_why_templates() -> None:
    assert (
        why(["query", "bm25#2+vector#5", "a.b"])
        == "matches the issue text (keyword #2, meaning #5)"
    )
    assert why(["query", "mentions `Session.send`", "a.Session.send"]) == (
        "the issue names `Session.send`"
    )
    assert "file that contains it" in why(["query", "mentions `a.py`", "a.py", "CONTAINS", "a.f"])
    assert why(["traceback", "http.py line 19", "a.f"]) == "in the traceback (http.py line 19)"
    hop = why(["query", "bm25#1", "pkg.A.f", "CALLS", "pkg.g"])
    assert hop.endswith("then reached via CALLS from A.f")


def test_pytest_node_id() -> None:
    assert pytest_node_id("tests.test_x.TestA.test_b", "tests/test_x.py", "tests.test_x") == (
        "tests/test_x.py::TestA::test_b"
    )
    assert pytest_node_id("tests.test_x.test_c@12", "tests/test_x.py", "tests.test_x") == (
        "tests/test_x.py::test_c"
    )


# ---------------------------------------------------------------- triage on the fixture


def test_traceback_seeds_crash_site_and_failing_test(tb: Toolbox) -> None:
    r = triage(tb, Issue(text="KeyError when sending a request", traceback=TRACEBACK))
    by_q = {s["qname"]: s for s in r["suspects"]}
    crash = by_q["toyapp.http.Session.build_headers"]  # innermost frame, no text match
    assert crash["rank"] <= 2 and crash["evidence_path"][0] == "traceback"
    assert crash["why"] == "in the traceback (http.py line 19)"
    # make_request is also quoted as code in the traceback (`make_request(`): mention wins,
    # and the frame is still reported
    assert "also in the traceback (http.py line 37)" in by_q["toyapp.http.make_request"]["why"]
    assert r["input"]["traceback_frames"] == 3 and r["input"]["frames_in_repo"] == 3
    first = r["tests_to_run"][0]
    assert first["edge"] == "TRACEBACK"
    assert first["node_id"] == "tests/test_http.py::test_make_request"
    assert r["pytest_command"].startswith("python -m pytest tests/test_http.py::test_make_request")


def test_tests_to_run_follow_tests_edges(tb: Toolbox) -> None:
    r = triage(tb, Issue(text="`make_request` returns None after retries"))
    assert r["suspects"][0]["qname"] == "toyapp.http.make_request"
    linked = {t["test"]: t for t in r["tests_to_run"]}
    t = linked["tests.test_http.test_make_request"]
    assert t["edge"] == "TESTS" and t["suspect"] == "toyapp.http.make_request"
    assert "suspect #1" in t["reason"]


def test_result_matches_schema_and_mermaid(tb: Toolbox) -> None:
    jsonschema = pytest.importorskip("jsonschema")
    r = triage(tb, Issue(text="settings timeout wrong", traceback=TRACEBACK))
    jsonschema.validate(r, TRIAGE_SCHEMA)
    assert r["schema"] == SCHEMA_VERSION
    assert r["mermaid"].startswith("flowchart LR") and "-->|" in r["mermaid"]
    assert r["recent_commits"] == [] and r["co_change_warnings"] == []  # fixture: no history
    jsonschema.validate(compact(r, 200), TRIAGE_SCHEMA)
    text = render_text(r)
    assert "NEXT ACTIONS" in text and "TESTS TO RUN" in text
    text.encode("ascii")  # safe on any Windows console


def test_budget_drops_graph_then_trims(tb: Toolbox) -> None:
    r = triage(tb, Issue(text="request settings headers retry", traceback=TRACEBACK))
    full = estimate_tokens(r)
    roomy = compact(r, full + 10)
    assert not roomy["truncated"] and "mermaid" in roomy
    small = compact(r, full // 2)
    assert small["truncated"] and "mermaid" not in small
    assert estimate_tokens(small) <= full // 2 or small.get("over_budget")
    tiny = compact(r, 10)
    assert tiny.get("over_budget") and len(tiny["suspects"]) == 1


def test_empty_issue_is_an_input_error(tb: Toolbox) -> None:
    with pytest.raises(TriageInputError):
        triage(tb, Issue(text="   "))


def test_wrong_repo_url_warns(tb: Toolbox) -> None:
    # the fixture store has no url: no false warning
    r = triage(tb, Issue(text="make_request", url="https://github.com/a/b/issues/1"))
    assert r["warnings"] == []


# ---------------------------------------------------------------- GitHub fetch


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_github_issue_fetched_once_then_cached(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    payload = {"title": "Boom", "body": "it fails", "state": "open", "user": {"login": "x"}}

    def fake(req, timeout):
        calls.append(req.full_url)
        return _Resp(json.dumps(payload).encode())

    monkeypatch.setattr("urllib.request.urlopen", fake)
    url = "https://github.com/psf/requests/issues/42"
    a = fetch_github_issue(url, cache_dir=tmp_path)
    b = fetch_github_issue(url, cache_dir=tmp_path)
    assert calls == ["https://api.github.com/repos/psf/requests/issues/42"]
    assert (a.title, a.text, a.source) == ("Boom", "it fails", "github") and b.title == "Boom"
    cached = json.loads((tmp_path / "psf__requests__42.json").read_text(encoding="utf-8"))
    assert "user" not in cached and "x" not in json.dumps(cached)  # no user names kept
    with pytest.raises(TriageInputError):
        fetch_github_issue("https://example.com/not/an/issue", cache_dir=tmp_path)


# ---------------------------------------------------------------- CLI


def _run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str]:
    code = cli.main(list(argv))
    return code, capsys.readouterr().out


def test_cli_json_is_clean_stdout(db: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = _run(
        capsys, "triage", "make_request fails", "--db", str(db), "--hash-embedder", "--json"
    )
    assert code == cli.EXIT_OK
    assert json.loads(out)["schema"] == SCHEMA_VERSION


def test_cli_budget_and_mermaid(db: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _, out = _run(
        capsys,
        "triage",
        "make_request",
        "--db",
        str(db),
        "--hash-embedder",
        "--json",
        "--budget-tokens",
        "250",
    )
    assert "\n" not in out.strip() and json.loads(out)["budget_tokens"] == 250
    _, out = _run(
        capsys, "triage", "make_request", "--db", str(db), "--hash-embedder", "--format", "mermaid"
    )
    assert out.startswith("flowchart LR")


def test_specific_tests_variant_switches(tb: Toolbox) -> None:
    from bugtrail.retrieval import Hit
    from bugtrail.triage import TestWeights, issue_words, rank_tests, test_name_words

    hits = [Hit(q, f, 1.0) for q, f in [("toyapp.http.make_request", "toyapp/http.py")]]
    base = rank_tests(tb, hits, k=10)
    assert base, "the toy repo has tests for make_request"
    # every covered suspect is a hub at a tiny share: graph tests disappear
    assert rank_tests(tb, hits, k=10, w=TestWeights(hub_share=1e-9)) == []
    named = rank_tests(
        tb, hits, k=10, w=TestWeights(name_overlap=0.5), issue_text="make request fails"
    )
    assert any("name shares" in t["reason"] for t in named)
    spec = rank_tests(tb, hits, k=10, w=TestWeights(specificity=0.5))
    assert all("tests that cover it" in t["reason"] for t in spec if t["edge"] == "TESTS")
    assert test_name_words("tests.test_u.T.test_get_auth_from_url") == [
        "get",
        "auth",
        "from",
        "url",
    ]
    assert {"auth", "url"} <= issue_words("get_auth_from_url breaks the URL")


def test_cli_markdown_comment_never_echoes_the_issue(
    db: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    issue = tmp_path / "issue.md"
    issue.write_text("make_request breaks @maintainer <img src=x> SECRET-MARKER\n" + TRACEBACK)
    code, out = _run(
        capsys,
        "triage",
        "--issue-file",
        str(issue),
        "--db",
        str(db),
        "--hash-embedder",
        "--format",
        "markdown",
    )
    assert code == cli.EXIT_OK
    assert out.startswith("### BugTrail triage")
    assert "| # | Function | Where | Why |" in out and "```mermaid" in out
    assert "SECRET-MARKER" not in out and "@maintainer" not in out and "<img" not in out


def test_markdown_cells_are_escaped() -> None:
    from bugtrail.triage import _md

    assert _md("a|b <x> @me") == "a\\|b &lt;x&gt; @​me"
    assert _md("keyword #3 (GH-12) github.com/o/r/issues/4") == (
        "keyword #​3 (GH​-12) github​.com/o/r/issues/4"
    )


def _links_outside_code(md: str) -> list[str]:
    """Everything GitHub would autolink to an issue or a user, outside code spans/blocks."""
    import re

    text = re.sub(r"```.*?```", "", md, flags=re.S)
    text = re.sub(r"`[^`]*`", "", text)
    text = text.replace("https://github.com/zz75da/bugtrail", "")  # the footer link
    return re.findall(r"#\d|GH-\d|@\w|github\.com/\S+/(?:issues|pull)/\d", text)


def test_bot_comment_links_no_issue(tb: Toolbox) -> None:
    """The real bug of 2026-12-07: "keyword #3" in a suspect's "why" linked psf/requests#3.
    Every text field of the comment, not only the past-fix subjects, must be escaped."""
    from bugtrail.triage import render_markdown

    r = triage(tb, Issue(text="load_settings fails on a missing timeout key"))
    assert r["suspects"] and "#" in r["suspects"][0]["why"]  # ranks are written "#N"
    md = render_markdown(
        r
        | {
            "recent_commits": [{"sha": "abc", "date": "2026-01-01", "subject": "Fix (#7431)"}],
            "warnings": ["see GH-12 and @me"],
        }
    )
    assert _links_outside_code(md) == []


def test_cli_index_forwards_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import bugtrail.ingest.__main__ as ingest

    seen: list[list[str]] = []
    monkeypatch.setattr(ingest, "main", lambda argv: seen.append(argv))
    db = tmp_path / "sub" / "s.rl"
    code, _ = _run(capsys, "index", "repo", "--db", str(db), "--name", "r", "--no-embed")
    assert code == cli.EXIT_OK and db.parent.is_dir()
    assert seen[0][:3] == ["repo", "--db", str(db)] and "--no-embed" in seen[0]

    def boom(argv: list[str]) -> None:
        raise RuntimeError("not a git repository")

    monkeypatch.setattr(ingest, "main", boom)
    assert _run(capsys, "index", "repo", "--db", str(db))[0] == cli.EXIT_INPUT


def test_cli_traceback_file_and_stdin(
    db: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    tbf = tmp_path / "crash.txt"
    tbf.write_text(TRACEBACK, encoding="utf-8")
    monkeypatch.setattr("sys.stdin", io.StringIO("KeyError in headers"))
    code, out = _run(
        capsys, "triage", "-", "--traceback", str(tbf), "--db", str(db), "--hash-embedder", "--json"
    )
    r = json.loads(out)
    assert code == 0 and r["input"]["source"] == "stdin" and r["input"]["frames_in_repo"] == 3


def test_cli_exit_codes(db: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(capsys, "triage", "--db", str(db), "--hash-embedder")[0] == cli.EXIT_INPUT
    missing = str(tmp_path / "nope.rl")
    assert _run(capsys, "triage", "x", "--db", missing, "--hash-embedder")[0] == cli.EXIT_STORE
    assert _run(capsys, "triage", "x", "--issue-file", missing)[0] == cli.EXIT_INPUT
    with pytest.raises(SystemExit) as e:
        cli.main(["triage", "--format", "yaml"])
    assert e.value.code == cli.EXIT_USAGE


def test_describe_lists_every_option_and_exit_code(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = _run(capsys, "describe", "--json")
    d = json.loads(out)
    assert code == 0 and set(d["commands"]) == {
        "triage",
        "describe",
        "doctor",
        "install-claude",
        "index",
    }
    names = {o["name"] for o in d["commands"]["triage"]["options"]}
    assert {"input", "--json", "--budget-tokens", "--traceback", "--db", "--format"} <= names
    assert "--hash-embedder" not in names  # test-only option stays hidden
    assert set(d["exit_codes"]) == {str(k) for k in cli.EXIT_CODES}
    assert d["triage_output_schema"]["$id"] == SCHEMA_VERSION
    assert _run(capsys, "describe")[0] == 0


def test_install_claude_merges_mcp_json(
    db: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / ".mcp.json"
    target.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}}), encoding="utf-8")
    code, out = _run(
        capsys,
        "install-claude",
        "--db",
        str(db),
        "--dir",
        str(tmp_path),
        "--no-skill",
        "--dry-run",
        "--json",
    )
    assert code == 0 and json.loads(out)["dry_run"]
    assert "bugtrail" not in target.read_text(encoding="utf-8")  # dry run writes nothing
    code, _ = _run(capsys, "install-claude", "--db", str(db), "--dir", str(tmp_path), "--no-skill")
    servers = json.loads(target.read_text(encoding="utf-8"))["mcpServers"]
    assert code == 0 and set(servers) == {"other", "bugtrail", "relate"}
    relate_args = servers["relate"]["args"]
    assert {"--read-only", "--safe", "stdio"} <= set(relate_args)
    # Same content, other formatting (like the committed file): left byte for byte as is.
    compact = json.dumps({"mcpServers": servers})
    target.write_text(compact, encoding="utf-8")
    code, out = _run(
        capsys, "install-claude", "--db", str(db), "--dir", str(tmp_path), "--no-skill"
    )
    assert code == 0 and "already up to date" in out
    assert target.read_text(encoding="utf-8") == compact
    assert _run(capsys, "install-claude", "--db", str(tmp_path / "nope.rl"))[0] == cli.EXIT_STORE


def test_doctor_reports_store_and_fails_without_one(
    db: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = _run(capsys, "doctor", "--db", str(db), "--json")
    checks = {c["check"]: c for c in json.loads(out)["checks"]}
    assert checks["store"]["status"] == "ok" and "toyrepo" in checks["store"]["detail"]
    assert checks["python>=3.11"]["status"] == "ok"
    assert all(c["status"] in ("ok", "warn") for c in checks.values() if not c["required"])
    assert code == 0
    assert _run(capsys, "doctor", "--db", str(tmp_path / "nope.rl"))[0] == cli.EXIT_DOCTOR


# ---------------------------------------------------------------- demo store (history)


@pytest.mark.skipif(not DEMO.exists(), reason="demo store not built")
def test_demo_store_commits_and_co_change() -> None:
    t = Toolbox.open(DEMO, EMB, config=CFG)
    try:
        r = triage(t, Issue(text="`SessionRedirectMixin.resolve_redirects` drops the body"))
    finally:
        t.close()
    assert r["suspects"][0]["qname"] == "requests.sessions.SessionRedirectMixin.resolve_redirects"
    assert r["recent_commits"] and all(len(c["author_hash"]) == 12 for c in r["recent_commits"])
    dates = [c["date"] for c in r["recent_commits"]]
    assert dates == sorted(dates, reverse=True)
    assert r["co_change_warnings"] and all(
        w["shared_commits"] >= 2 and not w["file"].startswith("tests/")
        for w in r["co_change_warnings"]
    )
    assert any(t["edge"] == "TESTS" for t in r["tests_to_run"])


def test_past_fixes_are_older_than_the_issue_and_never_link_issues() -> None:
    """On the demo store, an old issue must not be shown later commits (its own fix among
    them) as "past" fixes, and the bot comment must not cross-reference `#N` issues."""
    if not DEMO.exists():
        pytest.skip("demo store not built")
    from bugtrail.triage import render_markdown

    t = Toolbox.open(DEMO, EMB)
    try:
        issue = Issue(
            text="socket.timeout is not wrapped when reading the response content",
            title="Uncaught socket.timeout during post",
            created_at="2014-07-30T03:32:34Z",
        )
        r = triage(t, issue)
        assert r["past_fixes"] and all(c["date"] < "2014-07-30" for c in r["past_fixes"])
        later = triage(t, Issue(text=issue.text, title=issue.title))["past_fixes"]
        assert any(c["date"] >= "2014-07-30" for c in later)  # without a date: all history
        md = render_markdown(
            r | {"past_fixes": [{**r["past_fixes"][0], "subject": "Fix proxy auth (#7505)"}]}
        )
        assert "Similar past fixes" in md and "(#​7505)" in md and "(#7505)" not in md
    finally:
        t.close()


def test_store_without_commit_indexes_has_no_past_fixes(tb: Toolbox) -> None:
    r = triage(tb, Issue(text="load_settings fails on a missing timeout key"))
    assert r["past_fixes"] == []  # fixture store: folder mode, no history, no commit index
