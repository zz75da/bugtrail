# BugTrail in the browser

A static page, no server and no CDN: Relate's WebAssembly engine (`@relate/relate-wasm` 1.5.0,
vendored in `vendor/`) runs in a web worker, loads the demo graph (`data/graph.json`,
psf/requests at a pinned commit) and runs BugTrail's triage as Cypher, the same statements as
the Python package.

```powershell
uv run python -m http.server 8080 --directory web     # then open http://localhost:8080
```

(macOS/Linux: the same command.) It also works as is on GitHub Pages.

## What's on the page

- **Workspace.** On the left, the bug report: sample chips, a GitHub issue URL (fetched from
  the public API and kept in the tab's memory only) or pasted text; `Ctrl/⌘+Enter` runs.
  Below it, the ranked suspects, each with a score bar, the "why", its evidence path as
  chips, and buttons to copy `file:line` or a prompt for Claude Code. On the right, the
  evidence graph: select a suspect to replay its path; click a node to open its `next_hop`
  neighbours in the drawer (`Esc` closes it, arrow keys move through suspects).
- **Where the real fix was.** For benchmark issues and the samples, the page shows where the
  actual fix was and BugTrail's rank for it, here and in the frozen run. #6643 is kept on
  purpose as a miss.
- **Tabs.**
  - Next actions.
  - Tests to run: 5, hub functions left out. This is the post-hoc D41 variant, tuned on
    dev only.
  - Recent commits.
  - Changes with these.
  - Bot comment: the exact Markdown the GitHub Action would post.
  - Benchmark: all 150 frozen results with filters; psf/requests rows open in the triage
    view.
  - Under the hood: every Cypher statement with its rows and time, plus a read-only console.
- **Themes.** Dark by default, light on the toggle (kept in `localStorage`). URL options:
  - `?theme=light`;
  - `?issue=<sample or benchmark id>`;
  - `?tab=bench`;
  - `?idle` (load without triaging).

## Honest limits

- Samples and benchmark issues carry a precomputed query embedding and run the full hybrid
  query. Pasted or fetched text runs full-text + graph only: no embedding model ships to the
  browser.
- The graph is a newer psf/requests than each benchmark bug's own commit, so a live rank can
  differ from the frozen one. The page says which one it shows.

## Development

- **Parity:** `npm ci --prefix web` then `npm test --prefix web`. It loads the graph into
  Relate WASM under Node and checks that suspects, tests and the bot comment equal the
  Python triage for the samples, and that the top 5 match on all 37 psf/requests benchmark
  bugs. CI runs it on every push.
- **Rebuild the data:** `uv run python -m bugtrail.web_export`. It exports no function code,
  and authors appear only as hashes. `benchmark.json` is rebuilt only when the frozen run
  folder is present.
- **Vendored files:** `npm run vendor --prefix web` copies Relate WASM (Apache-2.0),
  cytoscape (MIT), Inter and JetBrains Mono (OFL-1.1) from `node_modules` into `vendor/`
  (see `vendor/README.md`).
- **Deploy:** `.github/workflows/pages.yml` (manual; enable Pages with "GitHub Actions" as
  the source first).
