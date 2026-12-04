// BugTrail browser demo: page logic. Talks to the worker (Relate WASM + engine.js), renders
// the workspace, the evidence graph, the tabs and the Cypher log. Issue text and graph data
// are always inserted as text nodes, never parsed as HTML.
import { renderMarkdown, short } from "./engine.js";

const $ = (id) => document.getElementById(id);
const worker = new Worker("worker.js", { type: "module" });
const pending = new Map();
const params = new URLSearchParams(location.search);
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
let nextId = 1;
let logEntries = [];
let samples = [];
let bench = null;
let current = null; // the issue being triaged: {title, text, url, vector, fix, id}
let result = null;
let cy = null;
let selected = -1;
let anim = null;
let ready = false;

// ------------------------------------------------------------------ worker

worker.onmessage = (e) => {
  const m = e.data;
  if (m.type === "progress") setStatus(m.text);
  else if (m.type === "log") logEntries.push(m.entry);
  else if (m.type === "reply") {
    const p = pending.get(m.id);
    pending.delete(m.id);
    m.error ? p.reject(new Error(m.error)) : p.resolve(m.result);
  }
};
worker.onerror = (e) => setStatus(`The engine failed to start: ${e.message || "worker error"}. Reload to retry.`, "error");

function call(cmd, args = {}) {
  const id = nextId++;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject });
    worker.postMessage({ id, cmd, args });
  });
}

// ------------------------------------------------------------------ helpers

function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") n.className = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat()) if (k != null && k !== false) n.append(k instanceof Node ? k : document.createTextNode(String(k)));
  return n;
}

const monthFmt = new Intl.DateTimeFormat("en", { month: "short", year: "numeric", timeZone: "UTC" });
function fmtDate(d) {
  if (!d) return "?";
  const t = Date.parse(String(d).slice(0, 10) + "T00:00:00Z");
  return Number.isNaN(t) ? String(d) : monthFmt.format(t);
}
function fmtS(sec) {
  if (sec == null) return "";
  if (sec < 0.1) return `${Math.round(sec * 1000)} ms`;
  return `${sec < 1 ? sec.toFixed(2) : sec.toFixed(1)} s`;
}
const fmtMs = (ms) => (ms < 10 ? `${ms.toFixed(1)} ms` : ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`);

async function copy(text, btn) {
  try {
    await navigator.clipboard.writeText(text);
    flash(btn, "Copied");
  } catch {
    flash(btn, "Copy failed");
  }
}
function flash(btn, text) {
  if (!btn) return;
  const old = btn.textContent;
  btn.textContent = text;
  setTimeout(() => (btn.textContent = old), 1200);
}

function setStatus(text, state = "") {
  $("status").textContent = text;
  $("status-dot").className = `dot ${state}`;
}

const kindOf = (name) => (name === "query" || name === "issue" ? "issue" : name === "traceback" ? "traceback" : name.endsWith(".py") ? "file" : "function");
const edgeText = (label) => label.replace(/`/g, "").replace(/#/g, " #").replace(/\+/g, " + ").replace(/^mentions\s+/, "mentions ");

// ------------------------------------------------------------------ theme

function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}
function applyTheme(t, persist = true) {
  document.documentElement.dataset.theme = t;
  $("theme").setAttribute("aria-label", t === "dark" ? "Switch to light theme" : "Switch to dark theme");
  if (persist) {
    try {
      localStorage.setItem("bugtrail-theme", t);
    } catch {
      /* storage blocked: the choice lasts for this page only */
    }
  }
  if (cy) cy.style(graphStyle());
}
$("theme").addEventListener("click", () => applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"));
if (params.get("theme") === "light" || params.get("theme") === "dark") applyTheme(params.get("theme"), false);
else applyTheme(document.documentElement.dataset.theme || "dark", false);
if (/Mac|iPhone|iPad/.test(navigator.platform)) $("kbd").textContent = "⌘ ↵";

// ------------------------------------------------------------------ start

async function start() {
  setStatus("Loading Relate WASM…");
  const [s, b] = await Promise.all([
    fetch("data/samples.json").then((r) => r.json()).catch(() => []),
    fetch("data/benchmark.json").then((r) => r.json()).catch(() => null),
  ]);
  samples = s;
  bench = b;
  renderChips();
  renderBenchmark();
  try {
    const info = await call("init");
    const fns = info.stats.nodes.find((n) => n.label === "Function")?.n ?? "?";
    const rels = info.stats.rels.reduce((a, r) => a + r.n, 0);
    const repo = info.url.replace("https://github.com/", "");
    $("commit-pill").textContent = `${repo} @ ${info.commit.slice(0, 7)} · ${fmtDate(info.commitDate)}`;
    $("commit-pill").title = `The browser graph: ${repo} at commit ${info.commit} (${info.commitDate}). Pasted issues are triaged against this snapshot.`;
    setStatus(`Ready · ${repo} @ ${info.commit.slice(0, 7)}: ${fns} functions, ${rels.toLocaleString("en")} relationships, loaded in ${fmtS(info.ms / 1000)}`, "ready");
    ready = true;
    $("go").disabled = false;
    const want = params.get("issue");
    const fromBench = want && bench?.rows.find((r) => r.id === want && r.text);
    if (fromBench) loadBench(fromBench, false);
    else pick(samples.find((x) => x.id === want) || samples[0]);
    if (params.has("idle")) {
      // ?idle: load the engine and stop (recordings start from an untriaged page)
      $("suspects").replaceChildren(el("li", { class: "empty" }, "Pick a sample or paste an issue, then press Triage."));
      markChip("");
      return;
    }
    await runTriage();
    if (params.get("tab")) selectTab(`tab-${params.get("tab")}`);
  } catch (err) {
    setStatus(`Could not start Relate: ${err.message}. This page needs a browser with WebAssembly and module workers.`, "error");
    $("suspects").replaceChildren(el("li", { class: "empty" }, "The engine didn't start, so there is nothing to rank."));
  }
}

// ------------------------------------------------------------------ input

function renderChips() {
  $("samples").replaceChildren(
    ...samples.map((s) => el("button", { class: "chip", type: "button", "aria-pressed": "false", "data-id": s.id, title: s.title, onclick: () => (pick(s), runTriage()) }, s.chip || s.title)),
  );
}

function markChip(id) {
  for (const c of $("samples").children) c.setAttribute("aria-pressed", String(c.dataset.id === id));
}

function pick(s) {
  if (!s) return;
  current = { id: s.id, title: s.title, text: s.text, url: s.url || "", vector: s.query_vector, fix: s.fix || null, created: s.created || "" };
  $("issue").value = (s.title ? s.title + "\n\n" : "") + s.text;
  markChip(s.id);
  $("search-mode").textContent = "Hybrid search: BM25 + vector, fused in Cypher";
}

function loadBench(row, run = true) {
  current = {
    id: row.id,
    title: "",
    text: row.text,
    url: "",
    vector: row.query_vector,
    created: row.created,
    fix: { functions: row.gold_functions, files: row.gold_files, source: `SWE-bench ${row.id} gold patch, one of the frozen 150`, frozen_rank: row.fn_rank, ranked_of: row.fn_ranked_of },
  };
  $("issue").value = row.text;
  markChip("");
  $("search-mode").textContent = "Hybrid search: BM25 + vector, fused in Cypher";
  if (run) {
    window.scrollTo({ top: 0, behavior: reduceMotion ? "auto" : "smooth" });
    runTriage();
  }
}

$("issue").addEventListener("input", () => {
  current = null;
  markChip("");
  $("search-mode").textContent = "Pasted text: full-text search + graph (no embedding model in the browser)";
});

$("gh-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const m = $("gh-url").value.trim().match(/^https?:\/\/github\.com\/([\w.-]+)\/([\w.-]+)\/issues\/(\d+)/);
  const msg = $("gh-msg");
  msg.className = "hint";
  if (!m) {
    msg.className = "hint error";
    msg.textContent = "That isn't a GitHub issue URL (https://github.com/owner/repo/issues/123).";
    return;
  }
  $("gh-fetch").disabled = true;
  msg.textContent = "Fetching from the public GitHub API…";
  try {
    const res = await fetch(`https://api.github.com/repos/${m[1]}/${m[2]}/issues/${m[3]}`, { headers: { Accept: "application/vnd.github+json" } });
    if (res.status === 403 || res.status === 429) {
      const reset = Number(res.headers.get("x-ratelimit-reset")) * 1000;
      const when = reset ? ` Try again after ${new Date(reset).toLocaleTimeString()}.` : "";
      throw new Error(`GitHub's rate limit for anonymous requests (60/hour) is used up.${when} You can paste the issue text instead.`);
    }
    if (res.status === 404) throw new Error("GitHub says this issue doesn't exist or isn't public.");
    if (!res.ok) throw new Error(`GitHub answered ${res.status}.`);
    const d = await res.json();
    current = { id: `gh-${m[3]}`, title: d.title || "", text: d.body || "", url: d.html_url, vector: null, fix: null, created: d.created_at || "" };
    $("issue").value = `${current.title}\n\n${current.text}`;
    markChip("");
    const other = `${m[1]}/${m[2]}`.toLowerCase() !== "psf/requests";
    msg.textContent = other
      ? `Fetched #${m[3]}, but it's from ${m[1]}/${m[2]}: the graph here is psf/requests, so suspects won't mean much.`
      : `Fetched #${m[3]} (kept in this tab's memory only). Full-text search: no embedding model in the browser.`;
    $("search-mode").textContent = "Fetched issue: full-text search + graph";
    if (ready) runTriage();
  } catch (err) {
    msg.className = "hint error";
    msg.textContent = err.message.startsWith("GitHub") || err.message.startsWith("That") ? err.message : `Couldn't reach GitHub (${err.message}). Paste the issue text instead.`;
  } finally {
    $("gh-fetch").disabled = false;
  }
});

$("go").addEventListener("click", () => runTriage());

document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
    e.preventDefault();
    if (ready) runTriage();
  } else if (e.key === "Escape") {
    if (anim) finishAnimation();
    else if (!$("drawer").hidden) closeDrawer();
  }
});

// ------------------------------------------------------------------ triage

async function runTriage() {
  const text = $("issue").value.trim();
  if (!text) {
    $("suspects").replaceChildren(el("li", { class: "empty" }, "Paste an issue or pick a sample first: there is nothing to triage yet."));
    return;
  }
  logEntries = [];
  $("go").disabled = true;
  $("suspects").replaceChildren(el("li", { class: "skel" }), el("li", { class: "skel" }), el("li", { class: "skel" }));
  try {
    const args = current ? { text: current.text, title: current.title, url: current.url, vector: current.vector || null, created: current.created || "" } : { text };
    const r = await call("triage", { ...args, k: 5 });
    const log = logEntries;
    logEntries = []; // the rerun below is bookkeeping, not part of the triage's log
    if (current?.fix) {
      // where does the real fix rank beyond the 5 shown? (not logged: not part of the triage)
      const shown = r.suspects.some((s) => current.fix.functions.includes(s.qname));
      if (!shown) {
        const r10 = await call("triage", { ...args, k: 10 });
        r.fix_rank = r10.suspects.find((s) => current.fix.functions.includes(s.qname))?.rank ?? null;
      }
    }
    logEntries = log;
    result = r;
    render(r);
  } catch (err) {
    setStatus(`Triage failed: ${err.message}`, "error");
    $("suspects").replaceChildren(el("li", { class: "empty" }, "Something went wrong in the engine; the Under the hood tab shows the last statement."));
  } finally {
    $("go").disabled = false;
    renderLog();
  }
}

function render(r) {
  setStatus(`Triaged in ${fmtS(r.seconds)} in your browser · ${logEntries.length} Cypher statements · ${r.input.search}${r.input.traceback_frames ? ` · traceback: ${r.input.frames_in_repo} of ${r.input.traceback_frames} frames in the repo` : ""}`, "ready");
  $("suspects-meta").textContent = `top ${r.suspects.length} of the graph`;
  renderFix(r);
  renderSuspects(r);
  renderPastFixes(r);
  drawGraph(r);
  renderTabs(r);
  $("replay").disabled = !r.suspects.length;
  if (r.suspects.length) {
    selectSuspect(0, { animate: true });
    openDrawer(r.suspects[0].qname, { keepLog: true });
  }
}

function fixRank(r) {
  if (!current?.fix) return null;
  const s = r.suspects.find((x) => current.fix.functions.includes(x.qname));
  return s ? s.rank : (r.fix_rank ?? null);
}

function renderFix(r) {
  const box = $("fix-summary");
  if (!current?.fix) {
    box.hidden = true;
    return;
  }
  const f = current.fix;
  const rank = fixRank(r);
  const names = f.functions.slice(0, 2).map(short).join(", ") + (f.functions.length > 2 ? ` +${f.functions.length - 2}` : "");
  let here;
  if (rank && rank <= r.suspects.length) here = `ranked #${rank} here`;
  else if (rank) here = `ranked #${rank} here, below the ${r.suspects.length} shown`;
  else {
    const fileRank = (f.files || []).map((p) => r.files.findIndex((x) => x.path === p) + 1).filter((x) => x > 0).sort((a, b) => a - b)[0];
    here = `not in the top 10 here${fileRank ? `; its file ranks #${fileRank}` : ""}`;
  }
  const frozen = f.frozen_rank !== undefined ? ` · frozen benchmark run: ${f.frozen_rank ? `#${f.frozen_rank}` : `not in the top ${f.ranked_of || 10}`}` : "";
  box.className = `fix-summary ${rank && rank <= 5 ? "hit" : "miss"}`;
  box.replaceChildren(
    el("div", {}, el("b", {}, "Where the real fix was: "), el("code", {}, names), ` — ${here}${frozen}`),
    el("div", { class: "src" }, f.source, f.frozen_rank !== undefined ? ". The benchmark ran on the bug's own commit; this graph is a newer psf/requests, so ranks can differ." : "."),
  );
  box.hidden = false;
}

// Similar past fixes: issue -> similar commit -> the functions it MODIFIED
function renderPastFixes(r) {
  const card = $("pastfix-card");
  const pf = r.past_fixes || [];
  // A GitHub issue's date is when it was filed; a SWE-bench row's date is when the fix PR was
  // opened (the benchmark's snapshot), which can be weeks after the report.
  const when = current?.url ? "when the issue was filed" : "when the fix PR was opened (SWE-bench's date; the report can be older)";
  const cutoff = r.input.created_at ? `commits before ${fmtDate(r.input.created_at)}, ${when}` : "all commits in the graph";
  $("pastfix-meta").textContent = cutoff;
  const fix = new Set(current?.fix?.functions || []);
  const base = (r.repo_url || "").replace(/\/$/, "");
  card.hidden = false;
  if (!pf.length) {
    $("pastfixes").replaceChildren(
      el("li", { class: "empty" }, r.input.created_at ? "No commit in this graph is older than that date: the graph's history window starts in May 2014." : "No similar commit in the graph's history."),
    );
    return;
  }
  $("pastfixes").replaceChildren(
    ...pf.map((c) => {
      const hit = c.modified.some((q) => fix.has(q));
      const subject = [];
      let rest = c.subject;
      // `#123` -> a link to the issue or PR (GitHub redirects /issues/N to a PR when it is one)
      for (const m of c.subject.matchAll(/#(\d+)/g)) {
        const i = rest.indexOf(m[0]);
        if (i < 0 || !c.refs.includes(Number(m[1])) || !base) continue;
        subject.push(rest.slice(0, i), el("a", { href: `${base}/issues/${m[1]}`, target: "_blank", rel: "noopener" }, m[0]));
        rest = rest.slice(i + m[0].length);
      }
      subject.push(rest);
      // one chip per short name: `f`, `f@910`, `f@914` are nested defs of one method
      const groups = new Map();
      for (const q of c.modified) groups.set(short(q), [...(groups.get(short(q)) || []), q]);
      const fns = [...groups.values()].map((qs) => [qs[0], qs.some((x) => fix.has(x))]).map(([q, isFix]) =>
        el("span", { class: `tag k-function fn-link${isFix ? " is-fix" : ""}`, "data-kind": "fn", title: q + (isFix ? " (changed by the real fix)" : ""), role: "button", tabindex: "0", onclick: () => openDrawer(q), onkeydown: (e) => e.key === "Enter" && openDrawer(q) }, short(q)),
      );
      const more = c.modified_total > c.modified.length ? [el("span", { class: "muted small" }, `+${c.modified_total - c.modified.length}`)] : [];
      return el(
        "li",
        { class: hit ? "fix-hit" : "" },
        el(
          "div",
          { class: "pf-head" },
          base ? el("a", { href: `${base}/commit/${c.sha}`, target: "_blank", rel: "noopener" }, el("code", {}, c.sha.slice(0, 8))) : el("code", {}, c.sha.slice(0, 8)),
          el("span", { class: "muted small" }, fmtDate(c.date)),
          el("span", { class: "subject", title: c.subject }, ...subject),
          hit ? el("span", { class: "fix-badge" }, "changed the fixed function") : null,
        ),
        el(
          "div",
          { class: "path" },
          el("span", { class: "tag k-issue", "data-kind": "issue" }),
          el("span", { class: "arrow", "aria-hidden": "true" }, "→"),
          el("span", { class: "tag k-edge", "data-kind": "" }, `similar (${c.ranks.map((x) => x.replace("bm25#", "keyword #").replace("vector#", "meaning #")).join(", ")})`),
          el("span", { class: "arrow", "aria-hidden": "true" }, "→"),
          el("span", { class: "tag k-commit", "data-kind": "commit" }, c.sha.slice(0, 8)),
          el("span", { class: "arrow", "aria-hidden": "true" }, "→"),
          el("span", { class: "tag k-edge", "data-kind": "" }, "MODIFIED"),
          el("span", { class: "arrow", "aria-hidden": "true" }, "→"),
          ...(fns.length ? fns : [el("span", { class: "muted small" }, "no production function")]),
          ...more,
        ),
      );
    }),
  );
}

function pathChips(path) {
  const out = [];
  for (let i = 0; i < path.length; i++) {
    if (i) out.push(el("span", { class: "arrow", "aria-hidden": "true" }, "→"));
    if (i % 2 === 1) out.push(el("span", { class: "tag k-edge", "data-kind": "" }, edgeText(path[i])));
    else {
      const k = kindOf(path[i]);
      out.push(el("span", { class: `tag k-${k}`, "data-kind": k === "function" ? "fn" : k, title: path[i] }, k === "issue" || k === "traceback" ? "" : k === "file" ? path[i].split("/").pop() : short(path[i])));
    }
  }
  return out;
}

function renderSuspects(r) {
  if (!r.suspects.length) {
    $("suspects").replaceChildren(el("li", { class: "empty" }, "No suspect: nothing in the graph matches this text. Add a function name, a file or a traceback."));
    return;
  }
  const top = Math.max(...r.suspects.map((s) => s.score)) || 1;
  const fix = new Set(current?.fix?.functions || []);
  $("suspects").replaceChildren(
    ...r.suspects.map((s, i) =>
      el(
        "li",
        { class: "suspect", role: "option", "aria-selected": "false", id: `s-${i}`, onclick: (e) => !e.target.closest("button") && selectSuspect(i, { animate: true, drawer: true }) },
        el("span", { class: "rank", "aria-label": `rank ${s.rank}` }, s.rank),
        el("div", { class: "s-top" }, el("span", { class: "s-name", title: s.qname }, s.qname), fix.has(s.qname) ? el("span", { class: "fix-badge", title: current.fix.source }, "real fix") : null),
        el("div", { class: "s-where" }, `${s.file}:${s.line ?? "?"}`, el("span", { class: "muted" }, s.last_modified ? ` · changed ${s.change_count}× · last ${fmtDate(s.last_modified)}` : " · no commit in the history window")),
        el("div", { class: "bar", role: "img", "aria-label": `relative score ${Math.round((100 * s.score) / top)}%` }, el("span", { style: `width:${Math.max(4, (100 * s.score) / top)}%` })),
        el("div", { class: "s-why", title: s.why }, s.why),
        el("div", { class: "path", "aria-label": `evidence: ${s.evidence}` }, pathChips(s.evidence_path)),
        el(
          "div",
          { class: "s-actions" },
          el("button", { class: "btn tiny", type: "button", onclick: (e) => copy(`${s.file}:${s.line ?? 1}`, e.currentTarget) }, "Copy file:line"),
          el("button", { class: "btn tiny", type: "button", onclick: (e) => copy(claudePrompt(s), e.currentTarget) }, "Copy prompt for Claude Code"),
        ),
      ),
    ),
  );
}

function claudePrompt(s) {
  const issue = current?.url || (current?.title ? `"${current.title}"` : `the issue below`);
  const body = current?.url ? "" : `\n\nIssue:\n${$("issue").value.trim().slice(0, 1200)}`;
  return (
    `Use the bugtrail MCP tools on this psf/requests issue: ${issue}.\n` +
    `1. Call triage on the issue.\n` +
    `2. Call next_hop on "${s.qname}" to see its tests, callers and co-changed code.\n` +
    `3. Tell me whether the fix belongs in ${s.qname} (${s.file}:${s.line ?? "?"}) and which tests to run.` +
    body
  );
}

$("suspects").addEventListener("keydown", (e) => {
  if (!result?.suspects.length) return;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    const n = result.suspects.length;
    selectSuspect((selected + (e.key === "ArrowDown" ? 1 : n - 1)) % n, { animate: true, drawer: true });
  } else if (e.key === "Enter" && selected >= 0) openDrawer(result.suspects[selected].qname);
});

function selectSuspect(i, { animate = false, drawer = false } = {}) {
  selected = i;
  for (const li of $("suspects").children) li.setAttribute("aria-selected", String(li.id === `s-${i}`));
  $("suspects").setAttribute("aria-activedescendant", `s-${i}`);
  $(`s-${i}`)?.scrollIntoView({ block: "nearest" });
  highlightPath(result.suspects[i], animate);
  if (drawer) openDrawer(result.suspects[i].qname);
}

// ------------------------------------------------------------------ graph

function graphStyle() {
  const c = {
    issue: cssVar("--c-issue"),
    traceback: cssVar("--c-traceback"),
    Function: cssVar("--c-function"),
    Class: cssVar("--c-class"),
    test: cssVar("--c-test"),
    File: cssVar("--c-file"),
    Commit: cssVar("--c-commit"),
  };
  const text = cssVar("--text");
  const muted = cssVar("--muted");
  const bg = cssVar("--bg");
  const line = cssVar("--border-strong");
  const accent = cssVar("--accent");
  return [
    {
      selector: "node",
      style: {
        label: "data(label)",
        "font-family": "Inter, system-ui, sans-serif",
        "font-size": 14,
        color: text,
        "text-valign": "bottom",
        "text-margin-y": 5,
        "text-outline-color": bg,
        "text-outline-width": 2,
        "background-color": (n) => c[n.data("kind")] || muted,
        width: 16,
        height: 16,
        "transition-property": "opacity, background-color, border-width",
        "transition-duration": "150ms",
      },
    },
    { selector: "node[kind = 'issue'], node[kind = 'traceback']", style: { shape: "round-rectangle", width: 44, height: 20, "font-weight": 600 } },
    { selector: "node[kind = 'Function']", style: { width: 18, height: 18 } },
    { selector: "node[kind = 'Class']", style: { shape: "round-rectangle" } },
    { selector: "node[kind = 'test']", style: { shape: "triangle", "font-size": 13 } },
    { selector: "node[kind = 'File']", style: { shape: "rectangle", width: 14, height: 14 } },
    { selector: "node[kind = 'Commit']", style: { shape: "diamond", "font-family": "JetBrains Mono, monospace", "font-size": 9.5 } },
    { selector: "node.fix", style: { "border-width": 3, "border-color": cssVar("--ok") } },
    { selector: "node:selected", style: { "border-width": 3, "border-color": accent } },
    {
      selector: "edge",
      style: {
        label: "data(label)",
        "font-family": "JetBrains Mono, monospace",
        "font-size": 11,
        color: muted,
        "text-background-color": bg,
        "text-background-opacity": 0.9,
        "text-background-padding": 2,
        "text-rotation": "autorotate",
        "curve-style": "bezier",
        "target-arrow-shape": "triangle",
        "arrow-scale": 0.8,
        width: 1.3,
        "line-color": line,
        "target-arrow-color": line,
        "transition-property": "opacity, line-color, width",
        "transition-duration": "150ms",
      },
    },
    { selector: ".dim", style: { opacity: 0.35 } },
    { selector: "node.hl", style: { opacity: 1, "border-width": 3, "border-color": accent } },
    { selector: "edge.hl", style: { opacity: 1, width: 2.6, "line-color": accent, "target-arrow-color": accent, color: text, "font-weight": 600 } },
  ];
}

const LAYOUT = () => ({ name: "breadthfirst", roots: "[kind = 'issue'], [kind = 'traceback']", directed: false, spacingFactor: 1.15, padding: 24, animate: false, stop: (e) => declutter(e.cy) });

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
    const widest = Math.max(...row.map((n) => String(n.data("label") || "").length)) * 7.8; // ~px at 14px
    const crowded = row.length > 1 && gap < widest + 8;
    for (const n of row) {
      const half = (String(n.data("label") || "").length * 7.8) / 2;
      // rotated about its centre: shift the label so it starts just below-right of the node
      n.style(crowded ? { "text-rotation": 0.6, "text-margin-x": half * 0.83, "text-margin-y": 8 + half * 0.56 } : { "text-rotation": 0, "text-margin-x": 0, "text-margin-y": 5 });
    }
  }
}

const nodeLabel = (id, kind) => (kind === "test" ? id.split(".").pop() : kind === "Function" ? short(id) : kind === "File" ? id.split("/").pop() : kind === "Commit" ? id.slice(0, 7) : id);

function drawGraph(r) {
  if (!window.cytoscape) {
    $("cy").replaceChildren(el("p", { class: "empty" }, "The graph library didn't load (vendor/cytoscape.min.js), so the evidence graph can't be drawn."));
    return;
  }
  const els = [];
  const seen = new Set();
  const fix = new Set(current?.fix?.functions || []);
  const node = (id, kind) => {
    if (seen.has(id)) return;
    seen.add(id);
    els.push({ data: { id, label: nodeLabel(id, kind), kind }, classes: fix.has(id) ? "fix" : "" });
  };
  const edge = (a, b, label) => {
    const id = `${a}|${label}|${b}`;
    if (!seen.has(id)) {
      seen.add(id);
      els.push({ data: { id, source: a, target: b, label: edgeText(label) } });
    }
  };
  for (const s of r.suspects) {
    const p = s.evidence_path;
    const head = p[0] === "traceback" ? "traceback" : "issue";
    node(head, head);
    let prev = head;
    for (let i = 1; i < p.length - 1; i += 2) {
      const dst = p[i + 1];
      node(dst, dst.endsWith(".py") ? "File" : "Function");
      edge(prev, dst, p[i]);
      prev = dst;
    }
  }
  for (const t of r.tests_to_run) {
    if (!t.suspect) continue;
    node(t.test, "test");
    edge(t.test, t.suspect, t.edge);
  }
  cy?.destroy();
  $("cy").replaceChildren();
  cy = window.cytoscape({ container: $("cy"), elements: els, style: graphStyle(), layout: LAYOUT(), minZoom: 0.3, maxZoom: 2.5 });
  cy.on("tap", "node", (evt) => {
    const id = evt.target.id();
    if (id !== "issue" && id !== "traceback") openDrawer(id);
  });
  cy.on("mouseover", "node, edge", (evt) => {
    const d = evt.target.data();
    const tip = $("tip");
    tip.textContent = evt.target.isNode() ? `${d.kind === "test" ? "test" : d.kind}: ${d.id}` : `${d.label}`;
    const p = evt.renderedPosition || evt.target.renderedMidpoint?.() || { x: 0, y: 0 };
    tip.style.left = `${Math.min(p.x + 12, $("cy").clientWidth - 260)}px`;
    tip.style.top = `${p.y + 14}px`;
    tip.hidden = false;
  });
  cy.on("mouseout", "node, edge", () => ($("tip").hidden = true));
}

function pathElements(s) {
  if (!cy || !s) return [];
  const p = s.evidence_path;
  // [node, edge, node, edge, node] with the ids drawGraph gave them
  const seq = [];
  let prev = p[0] === "traceback" ? "traceback" : "issue";
  seq.push(cy.getElementById(prev));
  for (let i = 1; i < p.length - 1; i += 2) {
    seq.push(cy.getElementById(`${prev}|${p[i]}|${p[i + 1]}`));
    seq.push(cy.getElementById(p[i + 1]));
    prev = p[i + 1];
  }
  // the tests of this suspect light up last
  for (const t of result.tests_to_run.filter((t) => t.suspect === s.qname)) {
    seq.push(cy.getElementById(`${t.test}|${t.edge}|${t.suspect}`));
    seq.push(cy.getElementById(t.test));
  }
  return seq.filter((x) => x && x.length);
}

function highlightPath(s, animate) {
  if (!cy) return;
  finishAnimation(false);
  cy.elements().removeClass("hl").addClass("dim");
  const seq = pathElements(s);
  if (!animate || reduceMotion) {
    seq.forEach((x) => x.removeClass("dim").addClass("hl"));
    return;
  }
  let i = 0;
  const step = () => {
    if (i >= seq.length) return finishAnimation(false);
    seq[i].removeClass("dim").addClass("hl");
    i++;
    anim.timer = setTimeout(step, 300);
  };
  anim = { seq, timer: null };
  step();
}

function finishAnimation(complete = true) {
  if (!anim) return;
  clearTimeout(anim.timer);
  if (complete) anim.seq.forEach((x) => x.removeClass("dim").addClass("hl"));
  anim = null;
}

$("replay").addEventListener("click", () => selected >= 0 && highlightPath(result.suspects[selected], true));
$("cy").addEventListener("pointerdown", () => anim && finishAnimation());

// ------------------------------------------------------------------ drawer (next_hop)

async function openDrawer(id, { keepLog = false } = {}) {
  const log = logEntries;
  logEntries = [];
  let h;
  try {
    h = await call("next_hop", { node: id, k: 5 });
  } catch (err) {
    h = { error: err.message };
  }
  if (keepLog) logEntries = log; // the automatic drawer after a triage keeps the triage's log
  renderLog();
  $("drawer-title").textContent = id;
  const body = $("drawer-body");
  if (h.error) body.replaceChildren(el("p", { class: "muted" }, `${h.error}.`));
  else if (!h.edges?.length) body.replaceChildren(el("p", { class: "muted" }, "This node has no neighbours in the graph."));
  else
    body.replaceChildren(
      el("p", { class: "muted small" }, `${h.kind} · ${h.edges.length} relationship types, most useful first`),
      ...h.edges.map((e) =>
        el(
          "div",
          { class: "hop-group" },
          el("h3", {}, el("span", {}, `${e.rel} ${e.direction === "both" ? "↔" : e.direction === "in" ? "←" : "→"}`), el("span", { class: "count" }, e.total)),
          el("p", { class: "why" }, e.why),
          el(
            "ul",
            {},
            ...e.targets.map((t) =>
              el(
                "li",
                {},
                el("button", { class: "link", type: "button", title: t.id, onclick: () => expand(id, e, t) }, t.kind === "Function" ? short(t.id) : t.kind === "Commit" ? t.id.slice(0, 10) : t.id),
                t.commits ? el("span", { class: "muted small" }, ` · ${t.commits} commits`) : null,
                t.summary ? el("span", { class: "sum", title: t.summary }, t.summary) : null,
              ),
            ),
          ),
          e.total > e.targets.length ? el("p", { class: "muted small" }, `+${e.total - e.targets.length} more (next_hop pages with offset)`) : null,
        ),
      ),
      el("button", { class: "btn small", type: "button", onclick: () => addNeighbours(id, h) }, "Add these to the graph"),
    );
  setDrawer(true);
  if (cy) {
    cy.$(":selected").unselect();
    cy.getElementById(id).select();
  }
}

// The drawer sits beside the graph (not over it): resize and refit the graph to what is left.
function setDrawer(open) {
  const was = !$("drawer").hidden;
  $("drawer").hidden = !open;
  $("graph-card").querySelector(".graph-wrap").classList.toggle("drawer-open", open);
  if (cy && was !== open) {
    cy.resize();
    cy.fit(undefined, 24);
  }
}

function addNeighbours(id, h, only = null) {
  if (!cy || !cy.getElementById(id).length) return;
  const added = [];
  for (const e of h.edges) {
    if (only && e !== only.e) continue;
    for (const t of e.targets) {
      if (only && t !== only.t) continue;
      const kind = t.kind === "Function" && /(^|\.)tests?(\.|_)|\.test_/.test(t.id) ? "test" : t.kind;
      if (!cy.getElementById(t.id).length) added.push({ group: "nodes", data: { id: t.id, label: nodeLabel(t.id, kind), kind } });
      const [a, b] = e.direction === "in" ? [t.id, id] : [id, t.id];
      const eid = `${a}|${e.rel}|${b}`;
      if (!cy.getElementById(eid).length) added.push({ group: "edges", data: { id: eid, source: a, target: b, label: e.rel } });
    }
  }
  cy.add(added);
  cy.layout(LAYOUT()).run();
  cy.elements().removeClass("dim");
}

function expand(from, e, t) {
  addNeighbours(from, { edges: [e] }, { e, t });
  openDrawer(t.id);
}

function closeDrawer() {
  setDrawer(false);
  cy?.$(":selected").unselect();
}
$("drawer-close").addEventListener("click", closeDrawer);

// ------------------------------------------------------------------ tabs

const TABS = ["tab-actions", "tab-tests", "tab-commits", "tab-cochange", "tab-bot", "tab-bench", "tab-hood"];
function selectTab(id) {
  if (!TABS.includes(id)) return;
  for (const t of TABS) {
    const on = t === id;
    $(t).setAttribute("aria-selected", String(on));
    $(t).tabIndex = on ? 0 : -1;
    $($(t).getAttribute("aria-controls")).hidden = !on;
  }
}
for (const t of TABS) $(t).addEventListener("click", () => selectTab(t));
document.querySelector(".tabs").addEventListener("keydown", (e) => {
  const i = TABS.indexOf(document.activeElement?.id);
  if (i < 0 || (e.key !== "ArrowRight" && e.key !== "ArrowLeft")) return;
  const j = (i + (e.key === "ArrowRight" ? 1 : TABS.length - 1)) % TABS.length;
  selectTab(TABS[j]);
  $(TABS[j]).focus();
});
selectTab("tab-actions");

function renderTabs(r) {
  $("actions").replaceChildren(...(r.next_actions.length ? r.next_actions.map((a) => el("li", {}, a)) : [el("li", { class: "muted" }, "No action: no suspect was found.")]));

  $("tests").replaceChildren(
    ...(r.tests_to_run.length
      ? r.tests_to_run.map((t) => el("li", {}, el("code", {}, t.node_id), el("div", { class: "reason" }, t.reason.replace(/`/g, ""))))
      : [el("li", { class: "empty" }, "No test is linked to these suspects in the graph (hub functions are left out).")]),
  );
  $("copy-tests").disabled = !r.pytest_command;

  const commits = $("commits");
  commits.replaceChildren(
    el("thead", {}, el("tr", {}, el("th", {}, "Commit"), el("th", {}, "Date"), el("th", {}, "Subject"), el("th", {}, "Touches"))),
    el(
      "tbody",
      {},
      ...(r.recent_commits.length
        ? r.recent_commits.map((c) => el("tr", {}, el("td", {}, el("code", {}, c.sha)), el("td", { class: "muted" }, fmtDate(c.date)), el("td", {}, c.subject), el("td", {}, ...c.touches.map((q) => el("span", { class: "tag k-function", "data-kind": "" }, short(q))))))
        : [el("tr", {}, el("td", { colspan: "4", class: "muted" }, "No commit in the graph's history window touched these suspects."))]),
    ),
  );

  $("cochange").replaceChildren(
    ...(r.co_change_warnings.length
      ? r.co_change_warnings.map((w) => el("li", {}, el("code", {}, w.file), ` changed in ${w.shared_commits} of the ${w.of_commits} commits that touched the suspects (e.g. ${w.examples.map(short).join(", ")})`))
      : [el("li", { class: "muted" }, "No other file changes regularly with these suspects.")]),
  );

  const md = renderMarkdown(r);
  $("bot").replaceChildren(...renderMd(md));
  $("copy-md").onclick = (e) => copy(md, e.currentTarget);
}
$("copy-tests").addEventListener("click", (e) => result && copy(result.pytest_command, e.currentTarget));

// A renderer for the Markdown subset the bot emits (headings, emphasis, code, lists, tables,
// blockquotes, <details>, <sub>). DOM only: the input is our own generator's output, but it
// still never goes through innerHTML.
function inline(text) {
  const out = [];
  // `_x_` is emphasis only at word boundaries (GitHub's rule): get_auth_from_url stays intact
  const re = /(`[^`]+`|\*\*[^*]+\*\*|(?<![\w])_[^_\n]+_(?![\w])|\[[^\]]+\]\([^)]+\))/g;
  let last = 0;
  for (const m of text.matchAll(re)) {
    if (m.index > last) out.push(unescape(text.slice(last, m.index)));
    const t = m[0];
    if (t.startsWith("`")) out.push(el("code", {}, unescape(t.slice(1, -1))));
    else if (t.startsWith("**")) out.push(el("strong", {}, ...inline(t.slice(2, -2))));
    else if (t.startsWith("_")) out.push(el("em", {}, ...inline(t.slice(1, -1))));
    else {
      const [, label, href] = t.match(/\[([^\]]+)\]\(([^)]+)\)/);
      out.push(/^https:\/\//.test(href) ? el("a", { href }, label) : label);
    }
    last = m.index + t.length;
  }
  if (last < text.length) out.push(unescape(text.slice(last)));
  return out;
}
const unescape = (s) => s.replace(/\\\|/g, "|").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");

function renderMd(md) {
  const lines = md.split("\n");
  const root = el("div");
  const stack = [root];
  const top = () => stack[stack.length - 1];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (line.startsWith("```")) {
      const lang = line.slice(3);
      const body = [];
      i++;
      while (i < lines.length && !lines[i].startsWith("```")) body.push(lines[i++]);
      i++;
      top().append(el("pre", { "data-lang": lang }, el("code", {}, body.join("\n"))));
      continue;
    }
    if (line.startsWith("<details>")) {
      const d = el("details", {}, el("summary", {}, line.replace(/<\/?details>|<\/?summary>/g, "")));
      top().append(d);
      stack.push(d);
    } else if (line === "</details>") {
      if (stack.length > 1) stack.pop();
    } else if (line.startsWith("<sub>")) {
      top().append(el("p", {}, el("sub", {}, ...inline(line.replace(/<\/?sub>/g, "")))));
    } else if (line.startsWith("### ")) {
      top().append(el("h3", {}, ...inline(line.slice(4))));
    } else if (line.startsWith("> ")) {
      top().append(el("blockquote", {}, el("p", {}, ...inline(line.slice(2)))));
    } else if (line.startsWith("|")) {
      const rows = [];
      while (i < lines.length && lines[i].startsWith("|")) rows.push(lines[i++]);
      const cells = (r) => r.slice(1, -1).split(/(?<!\\)\|/).map((c) => c.trim());
      const head = cells(rows[0]);
      top().append(
        el("table", {}, el("thead", {}, el("tr", {}, ...head.map((c) => el("th", {}, ...inline(c))))), el("tbody", {}, ...rows.slice(2).map((r) => el("tr", {}, ...cells(r).map((c) => el("td", {}, ...inline(c))))))),
      );
      continue;
    } else if (/^\d+\. /.test(line) || line.startsWith("- ")) {
      const ordered = /^\d+\. /.test(line);
      const list = el(ordered ? "ol" : "ul");
      while (i < lines.length && (ordered ? /^\d+\. /.test(lines[i]) : lines[i].startsWith("- "))) list.append(el("li", {}, ...inline(lines[i++].replace(/^(\d+\. |- )/, ""))));
      top().append(list);
      continue;
    } else if (line.trim()) {
      top().append(el("p", {}, ...inline(line)));
    }
    i++;
  }
  return [...root.childNodes];
}

// ------------------------------------------------------------------ benchmark tab

function renderBenchmark() {
  if (!bench) {
    $("bench-note").textContent = "The benchmark data (data/benchmark.json) didn't load.";
    return;
  }
  const n = bench.rows.length;
  const hits = bench.rows.filter((r) => r.file_hit5).length;
  const anyHit = bench.rows.filter((r) => (r.files_in_top5 || 0) >= 1 || (r.file_rank && r.file_rank <= 5)).length;
  const live = bench.rows.filter((r) => r.text).length;
  const pct = (k) => Math.round((100 * k) / n);
  $("bench-note").replaceChildren(
    el("b", {}, `All ${n} results from the frozen benchmark run, including the misses. `),
    `At least one file the fix changed is in BugTrail's top 5 for ${anyHit} of ${n} issues (${pct(anyHit)}%). `,
    `Stricter, every file the fix changed: ${hits} of ${n} (${pct(hits)}%); a fix that touches 3 files with 2 found counts as a miss there. `,
    `Ranks are from that run, each on the bug's own commit; nothing here is re-run. `,
    `The ${live} psf/requests issues can be opened in the triage view, on this page's newer requests graph, so their live rank can differ. `,
    el("a", { href: "https://github.com/zz75da/bugtrail/blob/main/docs/results.md" }, "Method and confidence intervals"),
    ".",
  );
  const repos = [...new Set(bench.rows.map((r) => r.repo))].sort();
  $("b-repo").append(...repos.map((r) => el("option", { value: r }, r)));
  for (const id of ["b-search", "b-repo", "b-result", "b-mention"]) $(id).addEventListener("input", drawBench);
  drawBench();
}

function drawBench() {
  const q = $("b-search").value.trim().toLowerCase();
  const repo = $("b-repo").value;
  const res = $("b-result").value;
  const men = $("b-mention").value;
  const rows = bench.rows.filter(
    (r) =>
      (!repo || r.repo === repo) &&
      (!res || (res === "hit") === r.file_hit5) &&
      (!men || (men === "yes") === r.mentions_code) &&
      (!q || `${r.id} ${r.title} ${r.gold_functions.join(" ")}`.toLowerCase().includes(q)),
  );
  $("b-count").textContent = `${rows.length} of ${bench.rows.length}`;
  $("bench").replaceChildren(
    el("thead", {}, el("tr", {}, el("th", {}, "Issue"), el("th", {}, "Real fix"), el("th", {}, "Rank of the fix"), el("th", {}, "Fixed files in top 5"), el("th", {}, "Names the code"), el("th", {}, ""))),
    el(
      "tbody",
      {},
      ...rows.map((r) => {
        const open = r.text ? () => loadBench(r) : null;
        return el(
          "tr",
          { class: open ? "clickable" : "", tabindex: open ? "0" : null, onclick: open, onkeydown: open ? (e) => e.key === "Enter" && open() : null, title: open ? "Open in the triage view" : "Only psf/requests issues run in this page's graph" },
          el("td", {}, el("div", { class: "mono small muted" }, r.id), el("div", {}, r.title)),
          el("td", {}, r.gold_functions.length ? el("code", { title: r.gold_functions.join("\n") }, r.gold_functions.slice(0, 2).map(short).join(", ") + (r.gold_functions.length > 2 ? ` +${r.gold_functions.length - 2}` : "")) : el("span", { class: "muted" }, "module-level change")),
          el("td", { class: "mono" }, r.fn_rank ? `#${r.fn_rank}` : el("span", { class: "muted" }, `not in top ${r.fn_ranked_of || 10}`)),
          el(
            "td",
            {},
            el("span", { class: `res ${r.file_hit5 ? "hit" : "miss"}` }, r.file_hit5 ? "hit" : "miss"),
            el("div", { class: "muted small" }, r.gold_files.length > 1 ? `${r.files_in_top5 ?? "?"} of ${r.gold_files.length} files` : r.file_rank ? `file #${r.file_rank}` : "file not in top 5"),
          ),
          el("td", { class: "muted" }, r.mentions_code ? "yes" : "no"),
          el("td", {}, open ? el("span", { class: "btn tiny" }, "Triage →") : el("span", { class: "muted small" }, r.repo)),
        );
      }),
    ),
  );
}

// ------------------------------------------------------------------ under the hood

const CY_KW = /^(MATCH|OPTIONAL|WHERE|RETURN|WITH|UNWIND|AS|ORDER|BY|DESC|ASC|LIMIT|SKIP|CALL|UNION|ALL|SEARCH|IN|FOR|INDEX|SCORE|AND|OR|NOT|IS|NULL|DISTINCT|CREATE|SET|COUNT|COLLECT|EXISTS|CASE|WHEN|THEN|ELSE|END|TRUE|FALSE|STARTS|ENDS|CONTAINS|VECTOR|FULLTEXT|count|collect|coalesce|range|size|toString|sum|min|max|labels|type)$/;
function highlightCypher(src) {
  const out = [];
  const re = /(\/\/[^\n]*)|('(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")|(\$\w+)|(:\s*`?[A-Z_][A-Za-z_]*`?)|(\b\d+(?:\.\d+)?\b)|(\b[A-Za-z_]\w*\b)/g;
  let last = 0;
  for (const m of src.matchAll(re)) {
    if (m.index > last) out.push(src.slice(last, m.index));
    const [t, com, str, param, label, num, word] = m;
    if (com) out.push(el("span", { class: "cy-com" }, t));
    else if (str) out.push(el("span", { class: "cy-str" }, t));
    else if (param) out.push(el("span", { class: "cy-param" }, t));
    else if (label) out.push(el("span", { class: "cy-label" }, t));
    else if (num) out.push(el("span", { class: "cy-num" }, t));
    else if (word && CY_KW.test(word)) out.push(el("span", { class: "cy-kw" }, t));
    else out.push(t);
    last = m.index + t.length;
  }
  if (last < src.length) out.push(src.slice(last));
  return out;
}

function renderLog() {
  const total = logEntries.reduce((a, e) => a + e.ms, 0);
  $("hood-meta").textContent = logEntries.length ? `${logEntries.length} queries · ${fmtMs(total)} in Relate` : "";
  if (!logEntries.length) {
    $("log").replaceChildren(el("p", { class: "muted" }, "Nothing has run yet."));
    return;
  }
  $("log").replaceChildren(
    ...logEntries.map((e, i) =>
      el(
        "details",
        { class: "q", open: i < 2 },
        el("summary", {}, el("b", {}, e.label), el("span", { class: "mini" }, `${e.rows} rows`), el("span", { class: "mini" }, fmtMs(e.ms)), e.error ? el("span", { class: "mini err" }, e.error) : null),
        el("pre", {}, el("code", {}, ...highlightCypher(e.cypher))),
        e.params ? el("pre", { class: "params" }, "params " + JSON.stringify(e.params)) : null,
      ),
    ),
  );
}

$("runq").addEventListener("click", async () => {
  logEntries = [];
  try {
    const r = await call("cypher", { query: $("userq").value });
    $("userout").textContent = r.rows.length ? JSON.stringify(r.rows, null, 1) + (r.total > 50 ? `\n… ${r.total} rows (first 50 shown)` : "") : "No rows.";
  } catch (err) {
    $("userout").textContent = err.message;
  }
  renderLog();
});

window.bugtrail = { call, openDrawer, selectSuspect, selectTab }; // console + automated checks
start();
