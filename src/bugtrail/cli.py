"""`bugtrail`: the command line. Built for people and for coding agents.

bugtrail triage "Session.send ignores the timeout ..."          # issue text
bugtrail triage https://github.com/psf/requests/issues/4723    # GitHub issue (cached)
bugtrail triage --issue-file bug.md --traceback crash.txt --json
bugtrail triage - --budget-tokens 600 < bug.md                  # stdin, compact for an agent
bugtrail describe --json                                        # commands, exit codes, schema
bugtrail doctor                                                 # environment check

Contract for agents: `--json` output follows `bugtrail.triage/v1` (`bugtrail describe`),
nothing but the result goes to stdout, and the exit codes below are stable.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.metadata
import json
import os
import platform
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any

from bugtrail.triage import (
    GITHUB_ISSUE,
    SCHEMA_VERSION,
    TRIAGE_SCHEMA,
    Issue,
    TriageInputError,
    compact,
    fetch_github_issue,
    render_markdown,
    render_text,
    triage,
)

EXIT_CODES = {
    0: "success",
    1: "triage ran but found no suspect",
    2: "usage error (bad arguments)",
    3: "input error: empty input, unreadable file, or the GitHub issue could not be fetched",
    4: "store error: the Relate store is missing or cannot be opened",
    5: "doctor: a required check failed",
}
EXIT_OK, EXIT_EMPTY, EXIT_USAGE, EXIT_INPUT, EXIT_STORE, EXIT_DOCTOR = range(6)
DEFAULT_DB = os.environ.get("BUGTRAIL_DB", "data/bugtrail.rl")


def _version() -> str:
    try:
        return importlib.metadata.version("bugtrail")
    except importlib.metadata.PackageNotFoundError:
        return "0+unknown"


# ---------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="bugtrail",
        description="Report-time bug triage over a Relate code graph (no LLM, 0 EUR).",
    )
    ap.add_argument("--version", action="version", version=f"bugtrail {_version()}")
    sub = ap.add_subparsers(dest="command", required=True, metavar="COMMAND")

    t = sub.add_parser(
        "triage",
        help="suspects, tests to run, recent commits and co-change warnings for a bug report",
        description="Triage a bug report before anyone reproduces it.",
    )
    t.add_argument(
        "input",
        nargs="*",
        help="issue text, a GitHub issue URL, a file path, or '-' for stdin (combined)",
    )
    t.add_argument("--issue-file", type=Path, help="read the issue text from this file")
    t.add_argument("--traceback", help="file holding a Python traceback ('-' for stdin)")
    t.add_argument("--db", default=DEFAULT_DB, help=f"Relate store (default {DEFAULT_DB})")
    t.add_argument("-k", type=int, default=5, help="number of suspects (default 5, max 10)")
    t.add_argument("--tests", type=int, default=5, help="number of tests to run (default 5)")
    fmt = t.add_mutually_exclusive_group()
    fmt.add_argument(
        "--format",
        choices=["text", "json", "mermaid", "markdown"],
        default="text",
        help="output format (markdown: a GitHub comment)",
    )
    fmt.add_argument("--json", action="store_true", help="same as --format json")
    t.add_argument(
        "--budget-tokens",
        type=int,
        metavar="N",
        help="compact the result to about N tokens (drops the graph, then trims lists)",
    )
    t.add_argument("--refresh", action="store_true", help="re-fetch a cached GitHub issue")
    t.add_argument(
        "--before",
        metavar="DATE",
        help="similar past fixes only from commits older than DATE (YYYY-MM-DD); "
        "default: the GitHub issue's creation date, else no cut",
    )
    t.add_argument("--hash-embedder", action="store_true", help=argparse.SUPPRESS)

    d = sub.add_parser("describe", help="commands, options, exit codes and the triage JSON schema")
    d.add_argument("--json", action="store_true", help="machine-readable output")

    ix = sub.add_parser(
        "index",
        help="build a Relate store from a git repository (code, tests, history, embeddings)",
    )
    ix.add_argument("repo", help="path to a git checkout of a Python project")
    ix.add_argument("--db", required=True, help="store to create, e.g. .bugtrail/store.rl")
    ix.add_argument("--name", help="repo name in the graph (default: folder name)")
    ix.add_argument("--url", default="", help="repo URL, e.g. https://github.com/psf/requests")
    ix.add_argument("--commit", default="HEAD", help="revision to index (default HEAD)")
    ix.add_argument("--no-embed", action="store_true", help="skip embeddings (no vector search)")

    ic = sub.add_parser(
        "install-claude",
        help="set up Claude Code: .mcp.json (bugtrail + Relate MCP servers) and the Relate skill",
    )
    ic.add_argument("--db", default=DEFAULT_DB, help=f"Relate store (default {DEFAULT_DB})")
    ic.add_argument("--dir", type=Path, default=Path("."), help="project folder for .mcp.json")
    ic.add_argument("--no-skill", action="store_true", help="don't install the Relate skill")
    ic.add_argument("--dry-run", action="store_true", help="print what would be written")
    ic.add_argument("--json", action="store_true", help="machine-readable output")

    doc = sub.add_parser("doctor", help="check Python, Relate (package + CLI), store, Ollama")
    doc.add_argument("--db", default=DEFAULT_DB, help=f"Relate store (default {DEFAULT_DB})")
    doc.add_argument("--json", action="store_true", help="machine-readable output")
    return ap


# ---------------------------------------------------------------- triage


def _read(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        raise TriageInputError(f"cannot read {path}: {e}") from e


def gather_issue(args: argparse.Namespace) -> Issue:
    """Combine positional inputs, --issue-file and --traceback into one Issue."""
    issue = Issue(text="", source="text")
    texts: list[str] = []
    for item in args.input:
        if GITHUB_ISSUE.match(item):
            if issue.url:
                raise TriageInputError("give at most one GitHub issue URL")
            gh = fetch_github_issue(item, refresh=args.refresh)
            issue.url, issue.title, issue.source = gh.url, gh.title, "github"
            issue.created_at = gh.created_at
            texts.append(gh.text)
        elif item == "-":
            texts.append(_read("-"))
            issue.source = "stdin" if issue.source == "text" else issue.source
        elif len(item) < 260 and "\n" not in item and Path(item).is_file():
            texts.append(_read(item))
            issue.source = "file" if issue.source == "text" else issue.source
        else:
            texts.append(item)
    if args.issue_file:
        texts.append(_read(str(args.issue_file)))
        issue.source = "file" if issue.source == "text" else issue.source
    if args.traceback:
        issue.traceback = _read(args.traceback)
    if getattr(args, "before", None):
        issue.created_at = args.before
    issue.text = "\n\n".join(t for t in texts if t.strip())
    if not issue.full_text.strip():
        raise TriageInputError("empty issue: give text, a GitHub issue URL or a traceback")
    return issue


def _open_toolbox(db: str, hash_embedder: bool):
    from bugtrail.tools import Toolbox

    if not Path(db).exists():
        raise FileNotFoundError(f"store not found: {db} (run from the repo root, or --db)")
    if hash_embedder:
        from bugtrail.ingest.embed import HashEmbedder

        emb: Any = HashEmbedder()
    else:
        from bugtrail.ingest.embed import FastEmbedder

        emb = FastEmbedder()
    return Toolbox.open(db, emb)


def cmd_triage(args: argparse.Namespace) -> int:
    try:
        issue = gather_issue(args)
    except TriageInputError as e:
        print(f"bugtrail: input error: {e}", file=sys.stderr)
        return EXIT_INPUT
    # stdout is the result channel: anything a library prints goes to stderr
    with contextlib.redirect_stdout(sys.stderr):
        try:
            tb = _open_toolbox(args.db, args.hash_embedder)
        except Exception as e:  # noqa: BLE001 (any open failure is a store error)
            print(f"bugtrail: store error: {e}", file=sys.stderr)
            return EXIT_STORE
        try:
            result = triage(tb, issue, k=max(1, min(args.k, 10)), k_tests=max(0, args.tests))
        except TriageInputError as e:
            print(f"bugtrail: input error: {e}", file=sys.stderr)
            return EXIT_INPUT
        finally:
            tb.close()
    if args.budget_tokens:
        result = compact(result, args.budget_tokens)
    fmt = "json" if args.json else args.format
    if fmt == "json":
        indent = None if args.budget_tokens else 2
        sep = (",", ":") if args.budget_tokens else None
        print(json.dumps(result, indent=indent, separators=sep, ensure_ascii=False))
    elif fmt == "mermaid":
        print(result.get("mermaid") or compact(result, 10**9).get("mermaid", ""))
    elif fmt == "markdown":
        print(render_markdown(result))
    else:
        print(render_text(result))
    return EXIT_OK if result["suspects"] else EXIT_EMPTY


# ---------------------------------------------------------------- describe


def describe() -> dict[str, Any]:
    """Every command with its options (read from the parser, so it can't drift)."""
    ap = build_parser()
    sub = next(a for a in ap._actions if isinstance(a, argparse._SubParsersAction))
    helps = {c.dest: c.help for c in sub._choices_actions}
    commands = {}
    for name, p in sub.choices.items():
        opts = []
        for a in p._actions:
            if isinstance(a, argparse._HelpAction) or a.help == argparse.SUPPRESS:
                continue
            opts.append(
                {
                    "name": a.option_strings[0] if a.option_strings else a.dest,
                    "aliases": a.option_strings[1:],
                    "positional": not a.option_strings,
                    "takes_value": a.nargs != 0,
                    "default": (str(a.default) if isinstance(a.default, Path) else a.default)
                    if a.default not in (None, False)
                    else None,
                    "choices": list(a.choices) if a.choices else None,
                    "help": a.help,
                }
            )
        commands[name] = {
            "help": helps.get(name),
            "usage": p.format_usage().strip(),
            "options": opts,
        }
    return {
        "name": "bugtrail",
        "version": _version(),
        "output_schema_version": SCHEMA_VERSION,
        "commands": commands,
        "exit_codes": {str(k): v for k, v in EXIT_CODES.items()},
        "environment": {
            "BUGTRAIL_DB": "default store path (data/bugtrail.rl)",
            "BUGTRAIL_CACHE": "cache folder: embedding model, embeddings, fetched issues",
            "GITHUB_TOKEN": "optional: raises the GitHub API limit from 60 to 5,000 requests/h",
        },
        "triage_output_schema": TRIAGE_SCHEMA,
    }


def cmd_describe(args: argparse.Namespace) -> int:
    d = describe()
    if args.json:
        print(json.dumps(d, indent=2))
        return EXIT_OK
    print(f"bugtrail {d['version']}  (triage JSON schema: {d['output_schema_version']})\n")
    for name, c in d["commands"].items():
        print(f"{name}: {c['help']}\n  {c['usage']}")
        for o in c["options"]:
            dflt = f" (default {o['default']})" if o["default"] is not None else ""
            print(f"    {o['name']:<16} {o['help']}{dflt}")
        print()
    print("exit codes:")
    for k, v in d["exit_codes"].items():
        print(f"  {k}  {v}")
    print("\nfull JSON schema: bugtrail describe --json")
    return EXIT_OK


# ---------------------------------------------------------------- doctor


def _check(name: str, required: bool, fn) -> dict[str, Any]:
    try:
        ok, detail = fn()
    except Exception as e:  # noqa: BLE001 (a failing check reports, never crashes)
        ok, detail = False, f"{type(e).__name__}: {e}"
    status = "ok" if ok else ("fail" if required else "warn")
    return {"check": name, "required": required, "status": status, "detail": detail}


def doctor(db: str) -> list[dict[str, Any]]:
    from bugtrail.ingest.embed import DEFAULT_CACHE_DIR
    from bugtrail.ingest.pipeline import relate_cli

    def py():
        v = sys.version_info
        return v >= (3, 11), f"Python {platform.python_version()} ({sys.executable})"

    def relate_pkg():
        import relate  # noqa: F401

        return True, f"relate-db {importlib.metadata.version('relate-db')}"

    def relate_bin():
        cli = relate_cli()
        if not cli:
            return False, (
                "relate CLI not found: needed for the `relate` MCP server in .mcp.json and "
                "store compaction. Install: https://relate.neo4j.com"
            )
        out = subprocess.run([cli, "--version"], capture_output=True, text=True, timeout=10)
        first = (out.stdout.strip() or out.stderr.strip() or "?").splitlines()[0]
        return out.returncode == 0, f"{first} ({cli})"

    def store():
        import relate

        p = Path(db)
        if not p.exists():
            return False, f"{db} not found (run from the repo root, or pass --db)"
        with relate.connect(str(p), read_only=True) as conn:
            repo = next(iter(conn.execute("MATCH (r:Repo) RETURN r.name AS n, r.commit AS c")))
            n = conn.execute("MATCH (f:Function) RETURN count(f) AS n").single()["n"]
        size = p.stat().st_size / 1e6
        return n > 0, f"{db}: {repo['n']} @ {repo['c']}, {n} functions, {size:.1f} MB"

    def model():
        d = DEFAULT_CACHE_DIR / "fastembed"
        found = d.exists() and any("bge-small" in x.name.lower() for x in d.iterdir())
        if found:
            return True, f"bge-small-en-v1.5 cached in {d}"
        return False, f"not cached yet: the first triage downloads it (~70 MB) into {d}"

    def git():
        g = shutil.which("git")
        return bool(g), g or "git not found: needed only to build new stores"

    def ollama():
        host = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
        with urllib.request.urlopen(f"{host}/api/tags", timeout=1.5) as r:
            models = [m["name"] for m in json.load(r).get("models", [])]
        return True, f"{host}: {', '.join(models) or 'no models'} (only for the opt-in agent)"

    def token():
        if os.environ.get("GITHUB_TOKEN"):
            return True, "GITHUB_TOKEN set (5,000 GitHub API requests/hour)"
        return False, "GITHUB_TOKEN not set: GitHub issue URLs limited to 60 requests/hour"

    return [
        _check("python>=3.11", True, py),
        _check("relate package", True, relate_pkg),
        _check("store", True, store),
        _check("relate CLI", False, relate_bin),
        _check("embedding model", False, model),
        _check("git", False, git),
        _check("ollama", False, ollama),
        _check("GITHUB_TOKEN", False, token),
    ]


def cmd_doctor(args: argparse.Namespace) -> int:
    checks = doctor(args.db)
    failed = any(c["status"] == "fail" for c in checks)
    if args.json:
        print(json.dumps({"ok": not failed, "checks": checks}, indent=2))
    else:
        for c in checks:
            print(f"  [{c['status'].upper():>4}] {c['check']:<16} {c['detail']}")
        print("\nall required checks passed" if not failed else "\na required check FAILED")
    return EXIT_DOCTOR if failed else EXIT_OK


# ---------------------------------------------------------------- index


def cmd_index(args: argparse.Namespace) -> int:
    from bugtrail.ingest.__main__ import main as ingest_main

    argv = [args.repo, "--db", args.db, "--commit", args.commit, "--url", args.url]
    if args.name:
        argv += ["--name", args.name]
    if args.no_embed:
        argv.append("--no-embed")
    Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    try:
        ingest_main(argv)
    except Exception as e:  # noqa: BLE001 (report, with the stable exit code)
        print(f"bugtrail: input error: cannot index {args.repo}: {e}", file=sys.stderr)
        return EXIT_INPUT
    return EXIT_OK


# ---------------------------------------------------------------- install-claude


def mcp_servers(db: str, relate_bin: str | None, project: Path) -> dict[str, Any]:
    """The two MCP servers Claude Code should start: BugTrail's tools and Relate's own
    read-only, safe-mode Cypher server, both on the same store. Paths are relative to the
    project when the store lives inside it (the file can be committed), absolute otherwise."""
    dbp = Path(db).resolve()
    try:
        db_arg = dbp.relative_to(project.resolve()).as_posix()
    except ValueError:
        db_arg = str(dbp)
    if (project / "pyproject.toml").exists() and shutil.which("uv"):
        bugtrail = {"command": "uv", "args": ["run", "bugtrail-mcp", "--db", db_arg]}
    else:
        bugtrail = {
            "command": sys.executable,
            "args": ["-m", "bugtrail.mcp_server", "--db", db_arg],
        }
    relate = relate_bin if relate_bin and not shutil.which("relate") else "relate"
    return {
        "bugtrail": bugtrail,
        "relate": {
            "command": relate,
            "args": ["serve", "--mcp", "stdio", "--database", db_arg, "--read-only", "--safe"],
        },
    }


def cmd_install_claude(args: argparse.Namespace) -> int:
    from bugtrail.ingest.pipeline import relate_cli

    if not Path(args.db).exists():
        print(f"bugtrail: store error: {args.db} not found", file=sys.stderr)
        return EXIT_STORE
    cli = relate_cli()
    target = args.dir / ".mcp.json"
    current: dict[str, Any] = {}
    if target.exists():
        current = json.loads(target.read_text(encoding="utf-8") or "{}")
    servers = {**current.get("mcpServers", {}), **mcp_servers(args.db, cli, args.dir)}
    new = {**current, "mcpServers": servers}
    # Rewrite only on a real change, so a fresh clone (whose committed .mcp.json is already
    # right) is not left with a formatting-only diff.
    write = new != current
    steps = [
        f"{'write' if write else 'keep (already up to date)'} {target} "
        f"(servers: {', '.join(servers)})"
    ]
    skill = None
    if not args.no_skill:
        skill = [cli, "skill", "install", "--agent", "claude-code"] if cli else None
        steps.append(
            "relate skill install --agent claude-code"
            if cli
            else "skip Relate skill: relate CLI not found (see bugtrail doctor)"
        )
    if not args.dry_run:
        if write:
            target.write_text(json.dumps(new, indent=2) + "\n", encoding="utf-8", newline="\n")
        if skill:
            out = subprocess.run(skill, capture_output=True, text=True, timeout=60)
            lines = (out.stdout or out.stderr).strip().splitlines()
            steps.append(f"relate: {lines[-1] if lines else 'skill installed'}")
    if args.json:
        print(json.dumps({"dry_run": args.dry_run, "steps": steps, "mcp": new}, indent=2))
    else:
        print(("Would do:" if args.dry_run else "Done:") + "".join(f"\n  - {s}" for s in steps))
        print(
            "\nRestart Claude Code in this folder, then ask: "
            '"Triage https://github.com/psf/requests/issues/6643 with bugtrail"'
        )
    return EXIT_OK


# ---------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    with contextlib.suppress(AttributeError, ValueError):  # Windows consoles: never crash on
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # a non-ASCII issue title
    args = build_parser().parse_args(argv)
    if getattr(args, "db", None) and args.command != "index":
        from bugtrail.paths import resolve_store

        args.db = resolve_store(args.db, quiet=getattr(args, "json", False))
    handlers = {
        "triage": cmd_triage,
        "describe": cmd_describe,
        "doctor": cmd_doctor,
        "install-claude": cmd_install_claude,
        "index": cmd_index,
    }
    return handlers[args.command](args)


def entry() -> None:
    sys.exit(main())


if __name__ == "__main__":
    entry()
