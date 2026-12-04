"""Demo store and cache locations outside a clone (`uvx --from git+... bugtrail ...`)."""

from __future__ import annotations

from pathlib import Path

import pytest

from bugtrail import paths


def test_default_store_falls_back_to_the_bundled_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bundled = tmp_path / "pkg" / "demo" / "bugtrail.rl"
    bundled.parent.mkdir(parents=True)
    bundled.write_bytes(b"x")
    monkeypatch.setattr(paths, "_BUNDLED", bundled)
    monkeypatch.delenv("BUGTRAIL_DB", raising=False)
    monkeypatch.chdir(tmp_path)  # no data/bugtrail.rl here
    assert paths.resolve_store(paths.DEMO_DB) == str(bundled)
    assert "demo store shipped with the package" in capsys.readouterr().err
    assert paths.resolve_store("other.rl") == "other.rl"  # an explicit store is never replaced
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "bugtrail.rl").write_bytes(b"x")
    assert paths.resolve_store(paths.DEMO_DB) == paths.DEMO_DB  # in a clone: the repo's store


def test_cache_dir_is_local_in_a_clone_and_per_user_elsewhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("BUGTRAIL_CACHE", raising=False)
    monkeypatch.chdir(tmp_path)
    assert paths.default_cache_dir().name == "bugtrail"  # nothing written into the cwd
    (tmp_path / "cache").mkdir()
    assert paths.default_cache_dir() == Path("cache")
    monkeypatch.setenv("BUGTRAIL_CACHE", str(tmp_path / "c"))
    assert paths.default_cache_dir() == tmp_path / "c"
