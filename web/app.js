// Page logic: talks to the worker, renders results, the evidence graph and the Cypher log.
const $ = (id) => document.getElementById(id);
const worker = new Worker("worker.js", { type: "module" });
const pending = new Map();
let nextId = 1;
let logEntries = [];
let samples = [];
let cy = null;

worker.onmessage = (e) => {
  const m = e.data;
  if (m.type === "progress") $("status").textContent = m.text;
  else if (m.type === "log") logEntries.push(m.entry);
  else if (m.type === "reply") {
    const p = pending.get(m.id);
    pending.delete(m.id);
    m.error ? p.reject(new Error(m.error)) : p.resolve(m.result);
  }
};

function call(cmd, args = {}) {
  const id = nextId++;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject });
    worker.postMessage({ id, cmd, args });
  });
}

// Build DOM nodes without innerHTML: issue text and graph data are never parsed as HTML.
function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v);
  }
  for (const k of kids.flat()) if (k != null) n.append(k instanceof Node ? k : document.createTextNode(String(k)));
  return n;
}

const short = (q) => {
  const p = q.split("@")[0].split(".");
  return p.length >= 2 && /^[A-Z]/.test(p[p.length - 2]) ? p.slice(-2).join(".") : p[p.length - 1];
};

// ------------------------------------------------------------------ start

async function start() {
  try {
    samples = await (await fetch("data/samples.json")).json();
  } catch {
    samples = [];
  }
  for (const s of samples) {
    $("samples").append(el("button", { class: "sample", onclick: () => pick(s) }, s.url ? `GitHub: ${s.title}` : s.title));
  }
  try {
    const info = await call("init");
    const fns = info.stats.nodes.find((n) => n.label === "Function")?.n ?? "?";
    const rels = info.stats.rels.reduce((a, r) => a + r.n, 0);
    $("status").textContent = `${info.url.replace("https://github.com/", "")} @ ${info.commit.slice(0, 8)}: ${fns} functions, ${rels} relationships, loaded in ${(info.ms / 1000).toFixed(1)} s`;
    $("go").disabled = false;
    if (samples.length) pick(samples[samples.length - 1]);
    if (new URLSearchParams(location.search).has("run")) $("go").click(); // ?run: triage now
  } catch (err) {
    $("status").textContent = `Could not start Relate: ${err.message}`;
  }
}

let current = null;
function pick(s) {
  current = s;
  $("issue").value = (s.title ? s.title + "\n\n" : "") + s.text;
  $("mode").textContent = "sample: hybrid search (BM25 + vector)";
}

$("issue").addEventListener("input", () => {
  current = null;
  $("mode").textContent = "pasted text: full-text search + graph";
});

$("go").addEventListener("click", async () => {
  logEntries = [];
  $("go").disabled = true;
  try {
    const args = current
      ? { text: current.text, title: current.title, url: current.url || "", vector: current.query_vector }
      : { text: $("issue").value };
    const r = await call("triage", args);
    render(r);
  } catch (err) {
    $("status").textContent = `Error: ${err.message}`;
  } finally {
    $("go").disabled = false;
    renderLog();
  }
});

// ------------------------------------------------------------------ results

function render(r) {
  $("results").hidden = false;
  $("graphcard").hidden = false;
  $("actions").replaceChildren(...r.next_actions.map((a) => el("li", {}, a)));
  $("suspects").replaceChildren(
    ...r.suspects.map((s) =>
      el(
        "li",
        {},
        el("div", { class: "fn" }, el("code", {}, s.qname)),
        el("div", { class: "muted small" }, `${s.file}:${s.line} · changed ${s.change_count}× · last ${s.last_modified || "?"}`),
        el("div", {}, s.why),
        el("div", { class: "path" }, s.evidence),
      ),
    ),
  );
  $("tests").replaceChildren(
    ...(r.tests_to_run.length
      ? r.tests_to_run.map((t) => el("li", {}, el("code", {}, t.node_id), el("div", { class: "muted small" }, t.reason)))
      : [el("li", { class: "muted" }, "no linked tests in the graph")]),
  );
  $("pytest").textContent = r.pytest_command || "";
  $("commits").replaceChildren(
    ...r.recent_commits.map((c) => el("li", {}, el("code", {}, c.sha), ` ${c.date} ${c.subject} `, el("span", { class: "muted small" }, `[${c.touches.map(short).join(", ")}]`))),
  );
  $("cochange").replaceChildren(
    ...(r.co_change_warnings.length
      ? r.co_change_warnings.map((w) => el("li", {}, el("code", {}, w.file), ` ${w.shared_commits} of ${w.of_commits} commits (e.g. ${w.examples.map(short).join(", ")})`))
      : [el("li", { class: "muted" }, "none")]),
  );
  $("status").textContent = `Triage: ${r.seconds} s in the browser, ${logEntries.length} Cypher statements, ${r.input.search}`;
  drawGraph(r);
}

$("copy").addEventListener("click", () => navigator.clipboard?.writeText($("pytest").textContent));

// ------------------------------------------------------------------ graph

// Layered: issue / traceback on top, suspects below, then tests and walked neighbours.
const LAYOUT = () => ({
  name: "breadthfirst",
  roots: "[kind = 'issue']",
  directed: false,
  spacingFactor: 1.1,
  padding: 20,
  animate: false,
  stop: (e) => declutter(e.cy),
});

// Rows with nodes closer than a label's width get diagonal labels (parallel, not overlapping).
function declutter(g) {
  const rows = new Map();
  g.nodes().forEach((n) => {
    const y = Math.round(n.position("y"));
    rows.set(y, [...(rows.get(y) || []), n]);
  });
  for (const row of rows.values()) {
    const xs = row.map((n) => n.position("x")).sort((a, b) => a - b);
    const gap = Math.min(Infinity, ...xs.slice(1).map((x, i) => x - xs[i]));
    const crowded = gap < 90;
    for (const n of row) {
      n.style(crowded ? { "text-rotation": 0.6, "text-max-width": 130, "text-margin-x": 42, "text-margin-y": 26 } : { "text-rotation": 0, "text-margin-x": 0, "text-margin-y": 4 });
    }
  }
}

const COLORS = { issue: "#7a5cff", Function: "#1f7a8c", test: "#e09f3e", File: "#556b2f", Commit: "#8c8c8c", Class: "#9b2915" };

function drawGraph(r) {
  const els = [];
  const seen = new Set();
  const node = (id, label, kind) => {
    if (seen.has(id)) return;
    seen.add(id);
    els.push({ data: { id, label, kind } });
  };
  const edge = (a, b, label) => els.push({ data: { id: `${a}|${label}|${b}`, source: a, target: b, label } });
  node("issue", "issue", "issue");
  for (const s of r.suspects) {
    const p = s.evidence_path;
    let prev = p[0] === "traceback" ? "traceback" : "issue";
    if (prev === "traceback") node("traceback", "traceback", "issue");
    for (let i = 1; i < p.length - 1; i += 2) {
      const dst = p[i + 1];
      const kind = dst.endsWith(".py") ? "File" : "Function";
      node(dst, kind === "File" ? dst : short(dst), kind);
      edge(prev, dst, p[i].replace(/`/g, ""));
      prev = dst;
    }
  }
  for (const t of r.tests_to_run.slice(0, 6)) {
    if (!t.suspect) continue;
    node(t.test, t.test.split(".").pop(), "test");
    edge(t.test, t.suspect, t.edge);
  }
  if (!window.cytoscape) {
    $("cy").textContent = "Graph library unavailable (offline?)";
    return;
  }
  cy?.destroy();
  cy = window.cytoscape({
    container: $("cy"),
    elements: els,
    style: [
      { selector: "node", style: { label: "data(label)", "font-size": 10, "background-color": (n) => COLORS[n.data("kind")] || "#888", color: "#222", "text-valign": "bottom", "text-margin-y": 4, width: 18, height: 18, "text-wrap": "ellipsis", "text-max-width": 110 } },
      { selector: "node[kind = 'issue']", style: { shape: "round-rectangle", width: 40 } },
      { selector: "node[kind = 'test']", style: { shape: "triangle", "font-size": 8, "text-wrap": "ellipsis", "text-max-width": 95 } },
      { selector: "edge", style: { label: "data(label)", "font-size": 8, color: "#555", "curve-style": "bezier", "target-arrow-shape": "triangle", width: 1.2, "line-color": "#bbb", "target-arrow-color": "#bbb", "text-rotation": "autorotate" } },
    ],
    layout: LAYOUT(),
  });
  cy.on("tap", "node", (evt) => hop(evt.target.id()));
}

async function hop(id) {
  if (id === "issue" || id === "traceback") return;
  logEntries = [];
  const h = await call("next_hop", { node: id, k: 4 });
  renderLog();
  if (h.error) {
    $("hop").replaceChildren(el("p", { class: "muted" }, h.error));
    return;
  }
  $("hop").replaceChildren(
    el("h4", {}, el("code", {}, short(id)), ` (${h.kind})`),
    ...h.edges.map((e) =>
      el(
        "div",
        { class: "hopgroup" },
        el("div", {}, el("b", {}, `${e.rel} ${e.direction}`), ` · ${e.total}`),
        el("div", { class: "muted small" }, e.why),
        el("ul", { class: "plain" }, ...e.targets.map((t) => el("li", {}, el("a", { href: "#", onclick: (ev) => (ev.preventDefault(), hop(t.id)) }, t.kind === "Function" ? short(t.id) : t.id), t.commits ? ` (${t.commits} commits)` : "", t.summary ? el("span", { class: "muted small" }, ` ${t.summary}`) : ""))),
      ),
    ),
  );
  if (!cy) return;
  const added = [];
  for (const e of h.edges) {
    if (["MODIFIED", "CONTAINS", "HAS_METHOD"].includes(e.rel) && e.total > 4) continue;
    for (const t of e.targets) {
      if (!cy.getElementById(t.id).length) added.push({ group: "nodes", data: { id: t.id, label: t.kind === "Function" ? short(t.id) : t.id.slice(0, 18), kind: t.kind } });
      const [a, b] = e.direction === "in" ? [t.id, id] : [id, t.id];
      const eid = `${a}|${e.rel}|${b}`;
      if (!cy.getElementById(eid).length) added.push({ group: "edges", data: { id: eid, source: a, target: b, label: e.rel } });
    }
  }
  if (!cy.getElementById(id).length) return;
  cy.add(added);
  cy.layout(LAYOUT()).run();
}

// ------------------------------------------------------------------ Cypher log

function renderLog() {
  const total = logEntries.reduce((a, e) => a + e.ms, 0);
  $("qsum").textContent = logEntries.length ? `${logEntries.length} statements, ${total.toFixed(0)} ms in Relate` : "";
  $("log").replaceChildren(
    ...logEntries.map((e, i) =>
      el(
        "details",
        { class: "q", ...(i < 2 ? { open: "" } : {}) },
        el("summary", {}, el("b", {}, e.label), el("span", { class: "muted small" }, ` · ${e.rows} rows · ${e.ms.toFixed(1)} ms`), e.error ? el("span", { class: "err" }, ` ${e.error}`) : ""),
        el("pre", {}, e.cypher),
        e.params ? el("pre", { class: "params" }, "params: " + JSON.stringify(e.params)) : "",
      ),
    ),
  );
}

$("runq").addEventListener("click", async () => {
  logEntries = [];
  try {
    const r = await call("cypher", { query: $("userq").value });
    $("userout").textContent = JSON.stringify(r.rows, null, 1) + (r.total > 50 ? `\n... ${r.total} rows (first 50 shown)` : "");
  } catch (err) {
    $("userout").textContent = err.message;
  }
  renderLog();
});

window.bugtrail = { hop, call }; // console + automated checks: bugtrail.hop("requests.api.get")
start();
