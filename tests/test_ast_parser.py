"""AST extraction on the fixture repo: every resolution rule has at least one case here."""

from __future__ import annotations

from pathlib import Path

import pytest

from bugtrail.ingest.ast_parser import (
    CallEdge,
    ParsedRepo,
    TestEdge,
    callee_expr,
    is_test_file,
    module_name,
    parse_repo,
    split_identifier,
)

FIXTURE = Path(__file__).parent / "fixtures" / "toyrepo"


@pytest.fixture(scope="module")
def repo() -> ParsedRepo:
    return parse_repo(FIXTURE)


def calls(repo: ParsedRepo) -> dict[tuple[str, str], float]:
    return {(e.src, e.dst): e.confidence for e in repo.calls}


# ---- helpers


@pytest.mark.parametrize(
    ("name", "words"),
    [
        ("load_settings", ["load", "settings"]),
        ("parseINI", ["parse", "ini"]),
        ("HTTPAdapter", ["http", "adapter"]),
        ("_send", ["send"]),
        ("utf8_decode", ["utf", "8", "decode"]),
    ],
)
def test_split_identifier(name: str, words: list[str]) -> None:
    assert split_identifier(name) == words


@pytest.mark.parametrize(
    ("path", "module"),
    [
        ("pkg/mod.py", "pkg.mod"),
        ("pkg/__init__.py", "pkg"),
        ("src/_pytest/python_api.py", "_pytest.python_api"),
    ],
)
def test_module_name(path: str, module: str) -> None:
    assert module_name(path) == module


def test_is_test_file() -> None:
    assert is_test_file("tests/test_x.py")
    assert is_test_file("testing/python/raises.py")
    assert not is_test_file("toyapp/config.py")


def test_callee_expr() -> None:
    import ast

    def expr(src: str) -> str | None:
        return callee_expr(ast.parse(src).body[0].value.func)  # type: ignore[attr-defined]

    assert expr("f()") == "f"
    assert expr("a.b.c()") == "a.b.c"
    assert expr("super().m()") == "super().m"
    assert expr("g().m()") == "?.m"


# ---- nodes


def test_functions_have_exact_line_ranges(repo: ParsedRepo) -> None:
    fn = repo.functions["toyapp.config.parse_ini"]
    assert (fn.lineno, fn.end_lineno) == (17, 24)
    assert fn.signature == "parse_ini(text)"
    assert fn.doc == "Parse INI text into sections."


def test_nested_function_is_folded_into_parent(repo: ParsedRepo) -> None:
    assert "toyapp.config.parse_ini._clean" not in repo.functions
    # _clean() calls strip_comment(): the edge belongs to parse_ini
    assert ("toyapp.config.parse_ini", "toyapp.config.strip_comment") in calls(repo)


def test_methods_are_qualified_by_class(repo: ParsedRepo) -> None:
    assert repo.functions["toyapp.http.Session._send"].class_qname == "toyapp.http.Session"
    assert repo.classes["toyapp.http.Session"].methods["request"] == "toyapp.http.Session.request"


def test_test_detection(repo: ParsedRepo) -> None:
    assert repo.functions["tests.test_config.TestSplit.test_split_sections"].is_test
    assert not repo.functions["toyapp.config.load_settings"].is_test


def test_search_text_splits_identifiers(repo: ParsedRepo) -> None:
    text = repo.functions["toyapp.config.load_settings"].search_text
    assert text.startswith("load settings")
    assert " def " not in f" {text} "  # Python keywords are dropped


# ---- call resolution rules


@pytest.mark.parametrize(
    ("src", "dst", "conf"),
    [
        # bare name, same module
        ("toyapp.config.load_settings", "toyapp.config.parse_ini", 1.0),
        # self.method()
        ("toyapp.http.Session.request", "toyapp.http.Session.build_headers", 1.0),
        # super().method()
        ("toyapp.http.RetrySession.request", "toyapp.http.Session.request", 1.0),
        # class call -> inherited __init__
        ("toyapp.http.make_request", "toyapp.http.Session.__init__", 1.0),
        # `import toyapp.models as models; models.Response(...)`
        ("toyapp.http.Session.request", "toyapp.models.Response.__init__", 1.0),
        # `from toyapp.config import load_settings`
        ("toyapp.http.make_request", "toyapp.config.load_settings", 1.0),
        # re-export: `from toyapp import make_request` (defined in toyapp.http)
        ("tests.test_http.test_make_request", "toyapp.http.make_request", 1.0),
        # module alias: `from toyapp import config as cfg; cfg.split_sections()`
        ("tests.test_config.TestSplit.test_split_sections", "toyapp.config.split_sections", 1.0),
        # unknown receiver, 2 candidates -> name-only
        ("toyapp.http.make_request", "toyapp.models.Response.render", 0.5),
        ("toyapp.http.make_request", "toyapp.models.Report.render", 0.5),
        # `session = RetrySession(...)` types the receiver: exact, no ambiguity
        ("toyapp.http.make_request", "toyapp.http.RetrySession.request", 1.0),
        # parameter annotation `session: Session`
        ("tests.test_http.test_typed_fixture", "toyapp.http.Session.request", 1.0),
        # local instance `s = Session({})`
        ("tests.test_http.test_local_instance", "toyapp.http.Session.request", 1.0),
    ],
)
def test_call_resolution(repo: ParsedRepo, src: str, dst: str, conf: float) -> None:
    assert calls(repo)[(src, dst)] == conf


def test_typed_receiver_removes_name_only_guesses(repo: ParsedRepo) -> None:
    c = calls(repo)
    # without types, `session.request()` would also link to the other `request` method
    assert ("toyapp.http.make_request", "toyapp.http.Session.request") not in c
    assert ("tests.test_http.test_typed_fixture", "toyapp.http.RetrySession.request") not in c
    # `tmp: Path` is an external type: `tmp.json()` must not guess Response.json
    assert ("tests.test_http.test_typed_fixture", "toyapp.models.Response.json") not in c


def test_builtins_and_generic_methods_make_no_edges(repo: ParsedRepo) -> None:
    targets = {dst for (_, dst) in calls(repo)}
    assert all(t in repo.functions for t in targets)
    # `fh.read()` in read_text is a generic method name: no edge
    assert not any(src == "toyapp.config.read_text" for (src, _) in calls(repo))


def test_inherits(repo: ParsedRepo) -> None:
    assert ("toyapp.http.RetrySession", "toyapp.http.Session") in repo.inherits


# ---- (a) duplicate definitions: edges reach every emitted key, not only the first


def test_duplicate_definitions_in_fixture(repo: ParsedRepo) -> None:
    assert {"toyapp.compat.to_text", "toyapp.compat.to_text@12"} <= set(repo.functions)
    assert repo.functions["toyapp.compat.to_text@12"].defkey == "toyapp.compat.to_text"
    c = calls(repo)
    assert c[("toyapp.compat.show", "toyapp.compat.to_text")] == 1.0
    assert c[("toyapp.compat.show", "toyapp.compat.to_text@12")] == 1.0


def test_inherits_reaches_every_definition_of_the_base(repo: ParsedRepo) -> None:
    assert ("toyapp.compat.StrictCodec", "toyapp.compat.Codec") in repo.inherits
    assert ("toyapp.compat.StrictCodec", "toyapp.compat.Codec@24") in repo.inherits


def test_tests_edges_reach_duplicates(repo: ParsedRepo) -> None:
    dsts = {e.dst for e in repo.tests if e.src == "tests.test_compat.test_to_text"}
    assert dsts == {"toyapp.compat.to_text", "toyapp.compat.to_text@12"}


def test_every_edge_endpoint_is_an_emitted_key(repo: ParsedRepo) -> None:
    for e in [*repo.calls, *repo.tests]:
        assert e.src in repo.functions and e.dst in repo.functions
    for s, d in repo.inherits:
        assert s in repo.classes and d in repo.classes


# ---- (c) relative imports and test folders without __init__.py


@pytest.mark.parametrize(
    ("src", "dst"),
    [
        # `from .. import config` inside toyapp/sub/__init__.py
        ("toyapp.sub.load", "toyapp.config.load_settings"),
        # `from .fmt import pretty` inside an __init__.py
        ("toyapp.sub.load_pretty", "toyapp.sub.fmt.pretty"),
        # `from ..config import parse_ini` two levels down
        ("toyapp.sub.fmt.pretty", "toyapp.config.parse_ini"),
        # `from .. import models; models.Response(...)`
        ("toyapp.sub.fmt.wrap", "toyapp.models.Response.__init__"),
        # `from helpers import make_session` in tests/ (no __init__.py: rootless import)
        ("tests.test_compat.test_with_helper", "tests.helpers.make_session"),
    ],
)
def test_relative_and_rootless_imports(repo: ParsedRepo, src: str, dst: str) -> None:
    assert calls(repo)[(src, dst)] == 1.0


def test_rootless_import_makes_file_edge(repo: ParsedRepo) -> None:
    assert ("tests/test_compat.py", "tests/helpers.py") in repo.imports
    assert ("toyapp/sub/fmt.py", "toyapp/config.py") in repo.imports


def test_rootless_rewrite_leaves_stdlib_alone(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("import os\nfrom json import loads\n")
    imports = parse_repo(tmp_path).files["tests/test_a.py"].imports
    assert imports == {"os": "os", "loads": "json.loads"}


def test_parse_sources_matches_parse_repo(repo: ParsedRepo) -> None:
    from bugtrail.ingest.ast_parser import iter_python_files, parse_sources

    sources = {p.relative_to(FIXTURE).as_posix(): p.read_text() for p in iter_python_files(FIXTURE)}
    again = parse_sources(sources)
    assert again.calls == repo.calls and again.tests == repo.tests


def test_imports_are_file_to_file(repo: ParsedRepo) -> None:
    assert ("toyapp/http.py", "toyapp/models.py") in repo.imports
    assert ("toyapp/http.py", "toyapp/config.py") in repo.imports  # relative import
    assert all(s != d for s, d in repo.imports)


def test_tests_edges_by_call_and_by_name(repo: ParsedRepo) -> None:
    tests = set(repo.tests)
    assert (
        TestEdge(
            "tests.test_config.test_load_settings_empty_file",
            "toyapp.config.load_settings",
            "call",
            1.0,
        )
        in tests
    )
    assert (
        TestEdge(
            "tests.test_http.test_build_headers", "toyapp.http.Session.build_headers", "name", 0.5
        )
        in tests
    )


def test_unparsable_file_is_skipped(tmp_path: Path) -> None:
    (tmp_path / "ok.py").write_text("def f():\n    g()\n\ndef g():\n    pass\n")
    (tmp_path / "py2.py").write_text("print 'hello'\n")
    r = parse_repo(tmp_path)
    assert r.skipped == ["py2.py"]
    assert r.calls == [CallEdge("ok.f", "ok.g", 1.0)]


def test_duplicate_qnames_get_line_suffix(tmp_path: Path) -> None:
    (tmp_path / "m.py").write_text(
        "import sys\nif sys.version_info > (3,):\n    def f(): pass\nelse:\n    def f(): pass\n"
    )
    assert set(parse_repo(tmp_path).functions) == {"m.f", "m.f@5"}


def test_hook_implementation_links_to_spec(repo: ParsedRepo) -> None:
    assert repo.hooks == [("toyapp.plugin.toy_addoption", "toyapp.hookspec.toy_addoption")]
    # no static caller: the hook edge is its only link
    assert not any(e.dst == "toyapp.plugin.toy_addoption" for e in repo.calls)


def test_vendored_rule_is_narrow() -> None:
    from bugtrail.ingest.ast_parser import drop_vendored, is_indexed_path

    paths = [
        "requests/packages/urllib3/poolmanager.py",
        "requests/packages/chardet/__init__.py",
        "requests/packages/__init__.py",
        "requests/sessions.py",
        "myproj/packages/core.py",  # a project's own `packages/`: kept
        "src/pip/_vendor/rich/text.py",
    ]
    kept = [p for p in drop_vendored(paths) if is_indexed_path(p)]
    assert kept == ["requests/sessions.py", "myproj/packages/core.py"]


def test_search_text_covers_code_past_the_stored_cut(tmp_path: Path) -> None:
    body = "".join(f"    filler_{i} = {i}\n" for i in range(200))  # well past 1,500 chars
    (tmp_path / "m.py").write_text(f"def long():\n{body}    builtin_str(method)\n")
    fn = parse_repo(tmp_path).functions["m.long"]
    assert "builtin_str" not in fn.code  # display copy is truncated...
    assert "builtin str" in fn.search_text  # ...but the full-text index sees everything


def test_methods_of_duplicate_classes(tmp_path: Path) -> None:
    (tmp_path / "m.py").write_text(
        "try:\n"
        "    class C:\n"
        "        def m(self): pass\n"
        "except ImportError:\n"
        "    class C:\n"
        "        def m(self): pass\n"
        "def use():\n"
        "    C()\n"
    )
    r = parse_repo(tmp_path)
    assert set(r.classes) == {"m.C", "m.C@5"}
    assert r.classes["m.C@5"].methods == {"m": "m.C@5.m"}
