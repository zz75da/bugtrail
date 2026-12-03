# Error analysis (Phase 5)

Three failures of `hybrid_graph` on the **test** split, first run (v1, `docs/results_v1.md`,
config `data/eval_config_v1.json`). Each one: the issue, what we returned, why, and what it
taught us. Instance data: `data/swebench_subset.jsonl`; per-query outputs in
`runs/<timestamp>-test/instances.jsonl` (not committed, re-created by `invoke evaluate`).

## 1. psf/requests-2317: the issue names the file and the line, and we still miss it

> *"In requests/sessions.py is a command: `method = builtin_str(method)`. Converts method from
> b'GET' to "b'GET'"..."*

- **Gold:** `requests/sessions.py`, `Session.request`.
- **Returned:** `requests/utils.py`, `requests/models.py`, `requests/cookies.py` (gold file at
  rank 4, file MRR 0.25); `Session.request` at function rank ~20.
- **Why:** `Session.request` is 82 lines. `builtin_str(method)` sits after the first 1,500
  characters, and `search_text` (the full-text field) was built from the *truncated* code, so
  the one token that singles this function out was never indexed. The embedding (600 chars)
  can't see it either. BM25 then ranked short functions full of generic words (`method`,
  `string`, `binary`) higher.
- **Lesson / fix:** truncation for display must not leak into the index. Fixed after this
  analysis: `search_text` now holds every identifier of the whole body, deduplicated
  (`test_search_text_covers_code_past_the_stored_cut`). A second, unexploited signal: the issue
  quotes a **file path**. Mapping `requests/sessions.py` to a `File` node is a one-hop lookup in
  the graph: a good candidate for a future "explicit mention" seed.

## 2. pytest-dev/pytest-6116: a feature request whose answer is a long registration function

> *"pytest --collect-only needs a one char shortcut command."*

- **Gold:** `src/_pytest/main.py`, `pytest_addoption` (the fix adds `"--co"` next to
  `"--collect-only"`).
- **Returned:** `config/argparsing.py`, `hookspec.py`, `pytester.py` (gold file rank 7).
- **Why:** same truncation problem: `pytest_addoption` in `main.py` is 136 lines, and
  `"--collect-only"` appears past the cut. Meanwhile `argparsing.py` is *about* command-line
  options, so both BM25 and the embedding prefer it. The graph can't help either: hook
  implementations like `pytest_addoption` have **0 static callers** (pytest calls them through
  its plugin manager), so no `CALLS` edge leads to them.
- **Lesson:** plugin/hook architectures are invisible to static call graphs. A
  `(Function)-[:IMPLEMENTS_HOOK]->(hookspec)` edge, from the `pytest_*` naming convention,
  would connect the hook specification (`hookspec.py` *was* retrieved, rank 2) to every
  implementation.

## 3. pytest-dev/pytest-7220: purely relational, no shared vocabulary

> *"Wrong path to test file when directory changed in fixture. Files are shown as relative to
> new directory when working directory is changed in a fixture..."* (plus a reproduction test)

- **Gold:** `src/_pytest/nodes.py`, `Node._repr_failure_py` (the fix keeps the original
  working directory when making paths relative for the report).
- **Returned:** `pytester.py`, `monkeypatch.py` (`chdir`), `fixtures.py`: all reasonable
  readings of "directory changed in a fixture"; gold file not in the top 50 files' hits.
- **Why:** the issue describes a *symptom* in user terms (fixture, chdir, wrong path) while the
  cause is in failure-report formatting. The gold function's text does contain `getcwd`, but
  so do many functions; nothing in the issue says "repr" or "failure". This is the textbook
  multi-hop case: symptom → report rendering → path relativization.
- **Lesson:** this is where a graph *should* help (the issue's reproduction test fails → the
  failure is rendered by `Node._repr_failure_py`), but our seeds never reach that region: the
  issue's test is not in the repo, and `monkeypatch.chdir` has no edge to reporting code. An
  agent that reasons "where is the path in a failure report computed?" (Phase 6) has a better
  chance than any fixed expansion.

## After the fix (v2, `docs/results.md`)

`search_text` now covers whole bodies (D15). Effect on the two truncation failures:
requests-2317 improved at function level under `hybrid` (gold `Session.request` from rank ~22
to rank 7) but its file stays 3rd–4th; pytest-6116 did not move: with every identifier of a
136-line function indexed, BM25's length normalization now dilutes the one matching term.
Net test change is within noise (see `docs/progress.md`); on dev the fix helped clearly
(bm25 objective 0.69 → 0.92). A finer-grained index (per-statement or per-chunk documents
pointing to their function) would address the dilution: noted as a next step.

## What the graph actually did on the test split (v1)

Compared per instance with plain `hybrid`, `hybrid_graph` changed file MRR on 3 of 15
instances: +0.75 (pytest-7490), +0.08 (pytest-11148), −0.02 (pytest-6116). In 7490 the gain
came from **file aggregation** (`sum3` over three vector hits in `skipping.py`, on the graph's
rescaled scores), not from an edge path: no gold function in any top 10 was reached through a
`CALLS`/`TESTS`/`CO_CHANGED` edge. On dev, every non-zero graph weight scored below plain
hybrid. Honest reading: **with these weights, on these 23 bugs, graph expansion does not yet
beat text retrieval; its value so far is the explanation paths.** The failures above point to
the edges that are missing (hook implementations, file mentions), not to more propagation.
