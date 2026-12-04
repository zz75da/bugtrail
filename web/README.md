# BugTrail in the browser

A static page: Relate's WebAssembly engine (`@relate/relate-wasm` 1.5.0, from jsDelivr) runs in
a web worker, loads the demo graph (`data/graph.json`, psf/requests at the demo store's
commit), and runs BugTrail's triage as Cypher, the same statements as the Python package.
Every statement is shown on the page with its parameters, row count and time.

```powershell
uv run python -m http.server 8080 --directory web     # then open http://localhost:8080
```

Open `http://localhost:8080/?run` to triage the sample at once.

- **Search:** the samples come with a precomputed query embedding, so they run the full hybrid
  query (BM25 + vector, fused with RRF in one Cypher statement). Pasted text runs full-text
  search only, because no embedding model ships to the browser.
- **Graph walk:** click a node (or call `bugtrail.hop("<qname>")` in the console) to run
  `next_hop` and add the edges the store has.
- **Parity:** `npm ci --prefix web` then `npm test --prefix web` loads the graph into Relate
  WASM under Node and checks that suspects and tests equal the Python triage
  (`samples.json` stores the Python answer). CI runs it on every push.
- **Rebuild the data:** `uv run python -m bugtrail.web_export` (no function code is
  exported, and authors appear only as hashes).
- **Deploy:** `.github/workflows/pages.yml` (manual; enable Pages with "GitHub Actions" as
  the source first).
