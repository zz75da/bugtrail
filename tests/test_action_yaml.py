"""The GitHub Action and workflows must be valid YAML with the expected shape.

An unquoted ': ' inside a description once made action.yml unloadable on GitHub runners
while every local test passed.
"""

from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[1]


def _load(rel: str) -> dict:
    return yaml.safe_load((ROOT / rel).read_text(encoding="utf-8"))


def test_action_manifest_loads():
    a = _load("action/action.yml")
    assert a["runs"]["using"] == "composite"
    for name, spec in a["inputs"].items():
        assert isinstance(spec, dict), name
        assert isinstance(spec["description"], str), name
    assert all("shell" in s for s in a["runs"]["steps"] if "run" in s)


WORKFLOWS = sorted(
    p.relative_to(ROOT).as_posix()
    for p in [
        *(ROOT / ".github/workflows").glob("*.yml"),
        *(ROOT / "action/examples").glob("*.yml"),
    ]
)


@pytest.mark.parametrize("wf", WORKFLOWS)
def test_workflows_load(wf):
    w = _load(wf)
    assert w["jobs"], wf


def test_fork_example_keeps_checkouts_apart():
    steps = _load("action/examples/fork-while-private.yml")["jobs"]["triage"]["steps"]
    target, src, action = steps
    assert target["with"]["path"] == "target" and target["with"]["fetch-depth"] == 0
    assert src["with"]["path"] == "bugtrail-src"
    assert action["uses"] == "./bugtrail-src/action"
    assert action["with"]["repo-path"] == "target"
