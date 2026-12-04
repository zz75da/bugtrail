// Web worker: owns the Relate WebAssembly engine, so a long statement never freezes the page
// (the WASM build has no statement timeout; terminating the worker is the bound).
import init, { RelateDb } from "./vendor/relate-wasm/relate.js"; // vendored: no runtime CDN
import { Engine } from "./engine.js";

const WRITE = /\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|LOAD|CALL\s+db\.)\b/i;
let eng = null;
let logging = true;

const post = (msg) => self.postMessage(msg);

self.onmessage = async (e) => {
  const { id, cmd, args } = e.data;
  try {
    let result;
    if (cmd === "init") {
      const t0 = performance.now();
      post({ type: "progress", stage: "wasm", text: "Loading Relate WASM…" });
      await init();
      post({ type: "progress", stage: "graph", text: "Loading graph…" });
      const graph = await (await fetch("data/graph.json")).json();
      logging = false; // the load is ~26 batched statements: summarised, not listed
      eng = new Engine(new RelateDb(), graph.meta, (entry) => logging && post({ type: "log", entry }));
      eng.load(graph, (text) => post({ type: "progress", stage: "graph", text: `Loading graph… ${text}` }));
      logging = true;
      const stats = eng.stats();
      result = { repo: eng.repo, url: eng.repoUrl, commit: eng.commit, commitDate: graph.meta.commit_date || "", stats, ms: performance.now() - t0 };
    } else if (cmd === "triage") {
      result = eng.triage(args, args.k || 5);
    } else if (cmd === "next_hop") {
      result = eng.nextHop(args.node, args.k || 5);
    } else if (cmd === "cypher") {
      if (WRITE.test(args.query)) throw new Error("read-only: write clauses are refused in the demo");
      const rows = eng.q("your query", args.query);
      result = { rows: rows.slice(0, 50), total: rows.length };
    } else {
      throw new Error(`unknown command ${cmd}`);
    }
    post({ type: "reply", id, result });
  } catch (err) {
    post({ type: "reply", id, error: String(err?.message || err) });
  }
};
