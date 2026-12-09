# Relate notes (verified, not guessed)

Everything here was checked by running code against the versions below
(`spikes/relate_spike.py`, `tests/test_spike.py`), plus `relate agent-context`, the
Relate skill bundle (`relate skill install --agent claude-code`) and relatedb.ai/docs
("Verified against relate 1.5.0").

## Pinned versions

| Component | Version | How to check |
|---|---|---|
| Relate CLI | **1.5.0** (windows, x86_64, Apache 2.0 binary) | `relate --version --json` |
| relate-db (Python, PyPI) | **1.5.0** | `uv run python -c "import relate; print(relate.__version__)"` |
| Python | **3.12.12** (project requires >= 3.11) | `uv run python --version` |
| uv | 0.12.1 | `uv --version` |
| OS used for verification | Windows 11 (PowerShell 7) | |

`relate-db` is pinned with `==1.5.0` in `pyproject.toml` so the store format and
query behavior match the CLI judges will install.

Install on Windows: `irm https://relatedb.ai/install.ps1 | iex` installs to
`%LOCALAPPDATA%\Programs\relate\relate.exe` and adds it to the user PATH (open a new
terminal afterwards). It needs the Windows OpenSSH Client (present here: OpenSSH 9.5p2).
To upgrade on Windows, rerun the installer (`relate upgrade` can't replace a running exe).

## Python package vs CLI: same syntax, same results

The spike's four queries (BM25, vector, RRF hybrid, 2-hop traversal) were run through
both `relate-db` and `relate query --read-only` on the same `.rl` file.
**Same rows, same order, same scores** (to float precision). No syntax difference found.
`test_cli_gives_same_hybrid_ranking` keeps checking this (skipped when the CLI is absent).

Parameter passing differs only in mechanics:

| | Python | CLI |
|---|---|---|
| String | `{"q": "settings file crash"}` | `--param "q=settings file crash"` (bare words are strings) |
| Integer | `{"k": 5}` | `--param k=5` (parsed as JSON) |
| List / vector | `{"v": [0.1, ...]}` | `--param "v=[0.1, ...]"` works, although `--help` says "JSON scalar"; or `--fetch-params v=vec.json` for long vectors |
| Read-only | `relate.connect(path, read_only=True)` | `--read-only` |

## Differences from the master prompt's cheat sheet

| Cheat sheet said | Reality in 1.5.0 | Impact |
|---|---|---|
| `with relate.connect(...) as conn` | Works. `relate.connect` also usable without `with`; call `close()` | none |
| `conn.execute(...).single()` / `.fetchall()` | Works. Rows are `Record` dicts; `.data()` gives plain dicts | none |
| Vector index = ANN | **Exact scan** with a top-k heap. HNSW keys are accepted but ignored | Exact results, cost linear in #functions. Fine for repos of a few thousand functions |
| Cosine score | **Rebounded to [0, 1]** (1 = same direction, 0.5 = orthogonal), not raw cosine | Don't threshold on raw-cosine intuitions |
| Store with `vector(row.emb, 384, FLOAT32)` | Plain lists are also searchable. A list of the **wrong length is silently skipped** by SEARCH; `vector(...)` fails loudly instead | Keep `vector(..., 384, FLOAT32)` as a guard |
| RRF via `CALL () { ... UNION ALL ... }` | Works. Rank each branch with `ORDER BY score DESC` + `collect` + `UNWIND range(...)` | Implemented in `HYBRID_RRF`, verified against a Python RRF |
| `COMBINE ... USING WRRF` | Exists only as preview (`RELATE_PREVIEW=hybrid-search`) | Not used (preview features may change) |

## Full-text gotchas (important for BugTrail)

1. **Identifiers are not split on `_`**. `load` does not match `load_settings`; dots do split
   (`app.config.x` matches `config`). Code search needs a separate indexed property with
   identifiers split into words (`load_settings` -> `load settings`, `parseINI` -> `parse ini`).
   Planned for Phase 2 (`f.search_text`).
2. **Raw issue text breaks the parser.** Errors seen:
   `grouping parentheses are not supported` (`foo(`), `range brackets are not supported`
   (`[x]`, `{x}`), `a ':' field prefix needs a term after it` (`Error: ...`),
   `a literal term the analyzer reads as several is a phrase, which is not supported`
   (`"a b"`), `a '!' clause modifier is not supported`, `a '~'/'^' suffix needs a term`.
   Backslash escapes work (`\[section\]`), but the robust approach is to **sanitize, not
   escape**: extract `[A-Za-z0-9_]+` tokens, lowercase `AND/OR/NOT`, join with spaces,
   cap the clause count (max 1024). Planned for `retrieval/bm25.py`.
3. Operators `AND`/`OR`/`NOT` only when uppercase; lowercase `and` is a plain term.
4. Wildcards `*` and `?` work (`load*`). No phrases, no stemming, no stop words by default
   (default analyzer `standard-no-stop-words`).
5. BM25 scores are not normalized and only comparable within one search.
6. `LIMIT` is mandatory inside `SEARCH`; full-text `SEARCH` takes no `WHERE` (filter after).
   Vector `WHERE` only on properties declared in `WITH [...]`; equality, IN, ranges, `AND`.

## Other verified behavior

- `.rl` single file: created on first `connect`, persists after close (test reopens it).
- `read_only=True` rejects writes with `WriteOnReadOnlyAccessDatabase`. Unlimited readers;
  one writer process. A `.rl` held by a writer can't be opened read-only (locked).
- Indexes can be created after the data is loaded; existing nodes are indexed.
- Connections are thread-affine: use a connection only on the thread that opened it.
  (Relevant for Streamlit and the MCP server in Phase 6/7.)

## Relate's git-to-graph extension: tried, not used

`relate run git-to-graph` (v0.14.0) imports commits and **file-level** `CO_CHANGED` and
`TOUCHED`. It's not installed by default (`relate extension install git-to-graph`).

**Tried on 2026-12-04**, on the psf/requests checkout BugTrail ingests:

- **Windows:** not available. `relate extension install git-to-graph` answers "the extension
  channel serves macOS and Linux only; this host is windows/x86_64".
- **WSL Ubuntu** (Relate 1.5.0 from `install.sh`): the install works.
  - **Full import:** it fails before writing anything: `git returned an invalid author
    date: 2011-09-08T02:38:50+518:00`. Commit `5e6ecdad` ("Typo in documentation", 2011)
    has the raw timezone `+51800`. Git accepts it, so one odd commit stops the whole
    import. (BugTrail's own ingestion reads the same history without trouble.)
  - **With `--since 2011-10-01`:** it works in 1.9 s and writes a 4.7 MB store:
    - 4,138 `Commit`, 757 `Person` and 445 `File` nodes;
    - 7,042 `TOUCHED`, 6,507 `CO_CHANGED` and 4,138 `AUTHORED` relationships;
    - its own `commit_subject` full-text index. That is close to BugTrail's past-fix
      memory, but over subjects only and without vectors.

BugTrail keeps its own history ingestion because it needs:

- function-level `MODIFIED` and `CO_CHANGED`. Suspects are functions; the extension
  stops at files.
- a cut at an exact `base_commit` ancestry. The extension cuts by date (`--until`), and
  the leakage test needs ancestry.
- hashed author emails. The extension stores `Person {email, name}` in clear.
- Windows. Our main test platform can't install the extension.

No metric was computed from the extension's store. It is a file-level option for
macOS/Linux users, not part of BugTrail.

## Bulk load performance (Phase 2, measured)

One explicit transaction (`conn.autocommit = False` ... `commit()`), `UNWIND $rows` batches of
1,000, `MERGE` on uniquely-constrained keys:

| Repo | Functions | Relationships | Parse (AST) | Load into Relate | Store size |
|---|---|---|---|---|---|
| psf/requests (HEAD) | 638 | ~2,400 | 1.1 s | 0.3 s | 1.9 MB |
| pytest-dev/pytest (HEAD) | 6,078 | ~33,000 | 10.4 s | 2.6 s | 21.0 MB |

Loading is not the bottleneck; Python parsing is. Re-running `load` on the same store is a
no-op (tested), thanks to `MERGE` + unique constraints.

## Local environment notes

- In the VS Code-integrated PowerShell started before the install, `relate` is not on `PATH`
  (the installer updates the *user* PATH; already-running hosts keep the old one). Calling
  `& "$env:LOCALAPPDATA\Programs\relate\relate.exe"` works. Not a Relate bug.
- `MATCH (n) WHERE n.repo = $repo DETACH DELETE n` (label-less match, property filter) works
  inside an explicit transaction (Phase 2 follow-up, `test_reload_drops_stale_nodes`).

## Store size after a large load (Phase 3, measured)

| Store | Right after build | After `relate clone` |
|---|---|---|
| pytest @ HEAD (6,078 functions, 2,385 embeddings, history) | 75.1 MB | 18.7 MB |
| requests @ HEAD | 16.5 MB | 2.3 MB |

`relate info --database cache/pytest.rl` shows `wal segments past checkpoint: 1` both before and
after; reopening read-write and closing (`flush()` + `close()`) does not shrink the file.
`relate clone SRC DEST` rewrites it compactly in ~1.4 s with identical counts. Workaround in
`pipeline.compact_store()`. Note: `relate info` takes `--database PATH`, not a positional path.

Minimal repro (PowerShell):
```powershell
uv run python -m bugtrail.ingest cache/repos/pytest --db cache/p.rl --commit HEAD  # 75 MB w/o compaction
relate info --database cache/p.rl          # total bytes ~75e6
relate clone cache/p.rl cache/p2.rl        # ~19e6, same node/relationship counts
```

## Feedback to send

**Sent 2026-12-10** with `relate agent-feedback` (Relate 1.5.0, Windows), after the grant
(`relate feedback enable`, 30 days). Items 2, 3 and 4 were sent and confirmed by the sink.
Item 1 was dropped: the hint it quotes could not be re-checked. Notes from sending:

- The local content policy refused two first drafts: a store file name (`data_filename`)
  and a commit hash / repo name (`identifier`). They were resent in generic words.
- A grant made in PowerShell was not seen by `relate` run from Git Bash on the same PC
  (`not_enabled`); from PowerShell it worked.
- Item 3 was softened: the `info` error now prints the `--database` usage line.

The drafts as first written:

2. **No way to compact a `.rl` bundle from Python, and no hint that it's needed.** Draft:
   "After one large write transaction (~47k relationships, 2.4k 384-dim vectors), a `.rl`
   bundle stays at 75 MB; `relate clone` produces an identical 18.7 MB store. Closing the
   connection doesn't shrink it. Could closing checkpoint+truncate, or could the Python package
   expose `clone`/`compact`? A note in the docs about bundle growth would also help."
3. **`relate info <path>` positional is rejected** ("unexpected argument to info"), while
   `relate query` accepts a path-first form. Minor: accept a positional path, or mention
   `--database` in the error.

1. **`feedback status` is not a subcommand** (seen in Phase 1). Draft: "`relate agent-feedback`
   suggests checking the status of a report, but there is no `status` subcommand; an agent
   following the hint gets an unknown-command error. Either add it or drop the hint."
   *(Exact wording of the hint to be re-checked before sending.)*

4. **git-to-graph aborts on one malformed author timezone.** Draft: "On psf/requests,
   `relate run git-to-graph` (0.14.0, Linux) exits with `git returned an invalid author date:
   2011-09-08T02:38:50+518:00` and writes nothing. Commit 5e6ecdad has the raw timezone
   `+51800`, which git itself accepts. Could the extension skip or clamp such a date (with a
   warning) instead of failing the whole import? `--since` after that commit works around
   it. Also, the channel refuses Windows; a note in `relate extension --help` saying so
   would save a try."

## Questions answered

- Relate's own MCP server (`relate serve --mcp stdio --read-only --safe`) is in `.mcp.json`
  next to BugTrail's, on the same store (Phase 7, see `docs/claude_code_demo.md`).
