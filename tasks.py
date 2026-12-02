"""Project tasks. Run with `uv run invoke <task>` (works the same in PowerShell and bash)."""

from invoke import Context, task


@task
def lint(c: Context) -> None:
    """Lint and check formatting."""
    c.run("ruff check .")
    c.run("ruff format --check .")


@task
def fmt(c: Context) -> None:
    """Auto-format and fix lint issues."""
    c.run("ruff format .")
    c.run("ruff check --fix .")


@task
def test(c: Context) -> None:
    """Run the test suite."""
    c.run("pytest -q")


@task
def spike(c: Context, db: str = "cache/spike.rl") -> None:
    """Phase 1 spike: toy graph, vector + full-text indexes, RRF, traversal."""
    c.run(f"python spikes/relate_spike.py --db {db}")


@task
def ingest(c: Context, repo: str = "tests/fixtures/toyrepo", db: str = "", name: str = "") -> None:
    """Parse a repo with the AST and load it into a Relate store, then print graph stats."""
    from pathlib import Path

    name = name or Path(repo).resolve().name
    db = db or f"cache/{name}.rl"
    c.run(f'python -m bugtrail.ingest "{repo}" --db "{db}" --name "{name}"')


@task(pre=[lint, test])
def check(c: Context) -> None:
    """Everything that must pass before a commit."""
