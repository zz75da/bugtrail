// Parity test: the browser engine (Relate WASM + engine.js) must rank like the Python package.
// node web/test/parity.mjs [path/to/@relate/relate-wasm]   (default: web/node_modules/...)
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { Engine, renderMarkdown } from "../engine.js";

const here = dirname(fileURLToPath(import.meta.url));
const pkg = process.argv[2] || join(here, "..", "node_modules", "@relate", "relate-wasm");
const relate = await import(pathToFileURL(join(pkg, "relate.js")).href);
await relate.default({ module_or_path: readFileSync(join(pkg, "relate_bg.wasm")) });

const graph = JSON.parse(readFileSync(join(here, "..", "data", "graph.json"), "utf8"));
const samples = JSON.parse(readFileSync(join(here, "..", "data", "samples.json"), "utf8"));
const log = [];
const eng = new Engine(new relate.RelateDb(), graph.meta, (e) => log.push(e));
const t0 = performance.now();
eng.load(graph);
console.log(`loaded in ${Math.round(performance.now() - t0)} ms, ${log.length} statements`);

let failed = 0;
for (const s of samples) {
  const r = eng.triage({ text: s.text, title: s.title, url: s.url || "", vector: s.query_vector, created: s.created || "" });
  const got = r.suspects.map((x) => x.qname);
  const tests = r.tests_to_run.map((t) => t.test);
  const pf = r.past_fixes.map((c) => c.sha);
  const ok =
    JSON.stringify(got) === JSON.stringify(s.python_suspects) &&
    JSON.stringify(tests) === JSON.stringify(s.python_tests) &&
    JSON.stringify(pf) === JSON.stringify(s.python_past_fixes);
  console.log(`${ok ? "OK  " : "FAIL"} ${s.id}: ${got.slice(0, 3).join(", ")} ... (${r.seconds} s)`);
  if (!ok) {
    failed++;
    console.log("  python suspects:", s.python_suspects);
    console.log("  wasm   suspects:", got);
    console.log("  python tests:", s.python_tests);
    console.log("  wasm   tests:", tests);
    console.log("  python past fixes:", s.python_past_fixes);
    console.log("  wasm   past fixes:", pf);
  }
  if (s.python_markdown) {
    const norm = (m) => m.replace(/, [\d.]+ s, no LLM/, ", N s, no LLM");
    const mdOk = norm(renderMarkdown(r)) === norm(s.python_markdown);
    console.log(`${mdOk ? "OK  " : "FAIL"} ${s.id}: bot comment markdown`);
    if (!mdOk) {
      failed++;
      const a = norm(renderMarkdown(r)).split("\n");
      const b = norm(s.python_markdown).split("\n");
      const i = a.findIndex((x, j) => x !== b[j]);
      console.log(`  first difference at line ${i}:\n  python ${b[i]}\n  wasm   ${a[i]}`);
    }
  }
  const ft = eng.triage({ text: s.text, title: s.title });
  console.log(`     full-text only: ${ft.suspects.slice(0, 3).map((x) => x.qname).join(", ")}`);
}
// every psf/requests benchmark bug: same top 5 suspects as Python on the same graph
const bench = JSON.parse(readFileSync(join(here, "..", "data", "benchmark.json"), "utf8"));
let same = 0;
let samePf = 0;
const live = bench.rows.filter((b) => b.text);
for (const b of live) {
  const r = eng.triage({ text: b.text, vector: b.query_vector, created: b.created });
  const got = r.suspects.map((x) => x.qname);
  if (JSON.stringify(got) === JSON.stringify(b.python_suspects)) same++;
  else console.log(`FAIL ${b.id}:\n  python ${b.python_suspects}\n  wasm   ${got}`);
  const pf = r.past_fixes.map((c) => c.sha);
  if (JSON.stringify(pf) === JSON.stringify(b.python_past_fixes)) samePf++;
  else console.log(`FAIL ${b.id} past fixes:\n  python ${b.python_past_fixes}\n  wasm   ${pf}`);
}
console.log(`${same === live.length ? "OK  " : "FAIL"} benchmark: ${same}/${live.length} requests bugs rank the same top 5`);
console.log(`${samePf === live.length ? "OK  " : "FAIL"} benchmark: ${samePf}/${live.length} requests bugs get the same past fixes`);
if (same !== live.length || samePf !== live.length) failed++;

const hop = eng.nextHop("requests.adapters.HTTPAdapter.send");
if (!hop.edges?.length) {
  failed++;
  console.log("FAIL next_hop returned no edges");
} else console.log(`OK   next_hop: ${hop.edges.map((e) => `${e.rel}:${e.direction}(${e.total})`).join(" ")}`);
process.exit(failed ? 1 : 0);
