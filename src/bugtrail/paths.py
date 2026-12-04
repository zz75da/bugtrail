"""Where the demo store and the caches live, inside the repo or from an installed package.

In a clone, everything stays relative to the repo root (`data/bugtrail.rl`, `cache/`). From
an installed package (e.g. `uvx --from git+https://github.com/zz75da/bugtrail bugtrail ...`
run in any folder), the demo store is the copy shipped inside the wheel and the caches go
to a per-user folder, so nothing is written into the folder you run it from.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

DEMO_DB = "data/bugtrail.rl"  # the committed psf/requests demo store, relative to the repo
_BUNDLED = Path(__file__).parent / "demo" / "bugtrail.rl"  # added to the wheel at build time


def bundled_store() -> Path | None:
    return _BUNDLED if _BUNDLED.is_file() else None


def resolve_store(db: str, quiet: bool = False) -> str:
    """`db` unless it is the default demo path and that file isn't here: then the demo store
    shipped with the package, with a one-line note on stderr."""
    if db != DEMO_DB or Path(db).exists() or os.environ.get("BUGTRAIL_DB"):
        return db
    bundled = bundled_store()
    if bundled is None:
        return db  # the caller reports "store not found"
    if not quiet:
        print(
            f"bugtrail: {DEMO_DB} not found here; using the demo store shipped with the "
            f"package (psf/requests): {bundled}",
            file=sys.stderr,
        )
    return str(bundled)


def default_cache_dir() -> Path:
    """`BUGTRAIL_CACHE`, else `cache/` in a BugTrail clone, else a per-user cache folder."""
    env = os.environ.get("BUGTRAIL_CACHE")
    if env:
        return Path(env)
    if Path(DEMO_DB).exists() or Path("cache").is_dir():
        return Path("cache")
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return base / "bugtrail"
