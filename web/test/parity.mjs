// Parity test: the browser engine (Relate WASM + engine.js) must rank like the Python package.
// node web/test/parity.mjs [path/to/@relate/relate-wasm]   (default: web/node_modules/...)
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { Engine } from "../engine.js";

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
  const r = eng.triage({ text: s.text, title: s.title, url: s.url || "", vector: s.query_vector });
  const got = r.suspects.map((x) => x.qname);
  const tests = r.tests_to_run.map((t) => t.test);
  const ok = JSON.stringify(got) === JSON.stringify(s.python_suspects) && JSON.stringify(tests) === JSON.stringify(s.python_tests);
  console.log(`${ok ? "OK  " : "FAIL"} ${s.id}: ${got.slice(0, 3).join(", ")} ... (${r.seconds} s)`);
  if (!ok) {
    failed++;
    console.log("  python suspects:", s.python_suspects);
    console.log("  wasm   suspects:", got);
    console.log("  python tests:", s.python_tests);
    console.log("  wasm   tests:", tests);
  }
  const ft = eng.triage({ text: s.text, title: s.title });
  console.log(`     full-text only: ${ft.suspects.slice(0, 3).map((x) => x.qname).join(", ")}`);
}
const hop = eng.nextHop("requests.adapters.HTTPAdapter.send");
if (!hop.edges?.length) {
  failed++;
  console.log("FAIL next_hop returned no edges");
} else console.log(`OK   next_hop: ${hop.edges.map((e) => `${e.rel}:${e.direction}(${e.total})`).join(" ")}`);
process.exit(failed ? 1 : 0);
