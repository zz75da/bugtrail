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


REPOS = {
    "requests": "https://github.com/psf/requests.git",
    "pytest": "https://github.com/pytest-dev/pytest.git",
    "flask": "https://github.com/pallets/flask.git",
}
# The committed demo store: psf/requests at a pinned commit, with history and embeddings.
DEMO_REPO, DEMO_COMMIT = "requests", "3c7baaa0"


@task
def clone(c: Context) -> None:
    """Clone the benchmark repos into cache/repos (full history: needed for git ingestion)."""
    from pathlib import Path

    for name, url in REPOS.items():
        if not Path(f"cache/repos/{name}/.git").exists():
            c.run(f"git clone {url} cache/repos/{name}")


@task(pre=[clone])
def demo_store(c: Context) -> None:
    """Rebuild the committed demo store data/bugtrail.rl (requests @ pinned commit)."""
    c.run(
        f"python -m bugtrail.ingest cache/repos/{DEMO_REPO} --db data/bugtrail.rl "
        f"--name {DEMO_REPO} --commit {DEMO_COMMIT} --url https://github.com/psf/requests"
    )


@task(pre=[clone])
def eval_prepare(c: Context) -> None:
    """Build one store per SWE-bench instance at its base_commit (cache/stores)."""
    c.run("python -m bugtrail.eval.stores all")


@task
def tune(c: Context) -> None:
    """Grid on the dev split; writes data/eval_config.json."""
    c.run("python -m bugtrail.eval.run_eval tune")


@task
def evaluate(c: Context, split: str = "test") -> None:
    """Evaluate the 4 retrieval strategies (--llm none, 0 EUR); writes runs/<timestamp>/."""
    c.run(f"python -m bugtrail.eval.run_eval run --split {split}")


@task(pre=[lint, test])
def check(c: Context) -> None:
    """Everything that must pass before a commit."""
