"""The committed demo store (data/bugtrail.rl): read-only, every layer, no personal data."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

import pytest
import relate

DEMO = Path(__file__).parents[1] / "data" / "bugtrail.rl"
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")

pytestmark = pytest.mark.skipif(not DEMO.exists(), reason="demo store not built")


@pytest.fixture(scope="module")
def conn() -> Iterator[relate.Connection]:
    with relate.connect(str(DEMO), read_only=True) as c:
        yield c


def test_every_layer_is_present(conn: relate.Connection) -> None:
    rels = {r["t"] for r in conn.execute("MATCH ()-[r]->() RETURN DISTINCT type(r) AS t")}
    assert {"CALLS", "TESTS", "IMPORTS", "MODIFIED", "CO_CHANGED", "CONTAINS"} <= rels
    n = conn.execute(
        "MATCH (f:Function) WHERE f.embedding IS NOT NULL RETURN count(f) AS n"
    ).single()["n"]
    assert n > 100


def test_no_personal_data(conn: relate.Connection) -> None:
    for r in conn.execute("MATCH (c:Commit) RETURN c.message AS m, c.author_hash AS a"):
        assert not EMAIL.search(r["m"])
        assert re.fullmatch("[0-9a-f]{12}", r["a"])


def test_size_under_limit() -> None:
    assert DEMO.stat().st_size < 50e6
