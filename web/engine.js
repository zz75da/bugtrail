// BugTrail triage in the browser: the same Cypher as the Python package, run by Relate's
// WebAssembly engine. Pure ES module: no DOM, no fetch. The worker (browser) and the parity
// test (Node) both import it and pass in a RelateDb.
//
// Every query goes through `q()`, which records the Cypher, its parameters, the row count
// and the time, so the page can show exactly what ran.

export const SCHEMA_VERSION = "bugtrail.triage/v1";

// ------------------------------------------------------------------ query log

export class Engine {
  constructor(db, meta, log = () => {}) {
    this.db = db;
    this.meta = meta;
    this.log = log;
    this.repo = "";
    this.repoUrl = "";
    this.commit = "";
  }

  q(label, cypher, params = null) {
    const t0 = performance.now();
    const env = JSON.parse(this.db.execute(cypher, params ? JSON.stringify(params) : null));
    const ms = performance.now() - t0;
    this.log({ label, cypher: cypher.trim(), params: summarize(params), ms, rows: env.rows?.length ?? 0, error: env.error });
    if (env.error) throw new Error(`${label}: ${env.error}`);
    return env.rows;
  }

  // ---------------------------------------------------------------- load

  load(graph, onProgress = () => {}) {
    const schema = [
      "CREATE CONSTRAINT repo_name IF NOT EXISTS FOR (r:Repo) REQUIRE r.name IS UNIQUE",
      "CREATE CONSTRAINT file_path IF NOT EXISTS FOR (f:File) REQUIRE f.path IS UNIQUE",
      "CREATE CONSTRAINT class_qname IF NOT EXISTS FOR (c:Class) REQUIRE c.qname IS UNIQUE",
      "CREATE CONSTRAINT fn_qname IF NOT EXISTS FOR (f:Function) REQUIRE f.qname IS UNIQUE",
      "CREATE CONSTRAINT commit_sha IF NOT EXISTS FOR (c:Commit) REQUIRE c.sha IS UNIQUE",
      "CREATE FULLTEXT INDEX fn_text IF NOT EXISTS FOR (f:Function) ON EACH [f.name, f.qname, f.search_text]",
      "CREATE VECTOR INDEX fn_embedding IF NOT EXISTS FOR (f:Function) ON (f.embedding) WITH [f.repo, f.is_test] " +
        "OPTIONS {indexConfig: {`vector.dimensions`: 384, `vector.similarity_function`: 'cosine'}}",
      // past-fix memory: commit messages, full-text + vector
      "CREATE FULLTEXT INDEX commit_text IF NOT EXISTS FOR (c:Commit) ON EACH [c.search_text]",
      "CREATE VECTOR INDEX commit_embedding IF NOT EXISTS FOR (c:Commit) ON (c.embedding) WITH [c.repo] " +
        "OPTIONS {indexConfig: {`vector.dimensions`: 384, `vector.similarity_function`: 'cosine'}}",
    ];
    for (const s of schema) this.q("schema", s);
    const N = graph.nodes;
    const batches = (rows, size = 500) => {
      const out = [];
      for (let i = 0; i < rows.length; i += size) out.push(rows.slice(i, i + size));
      return out;
    };
    const nodeQ = {
      Repo: "UNWIND $rows AS row CREATE (:Repo {name: row.name, url: row.url, commit: row.commit})",
      File: "UNWIND $rows AS row CREATE (:File {path: row.path, module: row.module, repo: row.repo})",
      Class: "UNWIND $rows AS row CREATE (:Class {qname: row.qname, name: row.name, file: row.file, lineno: row.lineno, repo: row.repo})",
      Function:
        "UNWIND $rows AS row CREATE (f:Function {qname: row.qname, name: row.name, file: row.file, " +
        "lineno: row.lineno, end_lineno: row.end_lineno, signature: row.signature, doc: row.doc, " +
        "is_test: row.is_test, search_text: row.search_text, change_count: row.change_count, " +
        "last_modified: row.last_modified, repo: row.repo}) " +
        "WITH f, row WHERE row.embedding IS NOT NULL SET f.embedding = vector(row.embedding, 384, FLOAT32)",
      Commit:
        "UNWIND $rows AS row CREATE (c:Commit {sha: row.sha, date: row.date, message: row.message, author_hash: row.author_hash, " +
        "repo: row.repo, search_text: row.search_text, refs: row.refs, pr: row.pr}) " +
        "WITH c, row WHERE row.embedding IS NOT NULL SET c.embedding = vector(row.embedding, 384, FLOAT32)",
    };
    for (const [label, cypher] of Object.entries(nodeQ)) {
      for (const b of batches(N[label] || [])) this.q(`load ${label}`, cypher, { rows: b });
      onProgress(`${label}: ${(N[label] || []).length}`);
    }
    for (const r of graph.rels) {
      const set = r.props.length ? " SET " + r.props.map((p) => `r.${p} = row.${p}`).join(", ") : "";
      const cypher =
        `UNWIND $rows AS row MATCH (a:${r.from[0]} {${r.from[1]}: row.a}) ` +
        `MATCH (b:${r.to[0]} {${r.to[1]}: row.b}) CREATE (a)-[r:${r.type}]->(b)${set}`;
      for (const b of batches(r.rows, 1000)) this.q(`load ${r.type}`, cypher, { rows: b });
      onProgress(`${r.type}: ${r.rows.length}`);
    }
    const repo = this.q("repo", "MATCH (r:Repo) RETURN r.name AS name, r.url AS url, r.commit AS commit LIMIT 1")[0];
    this.repo = repo.name;
    this.repoUrl = repo.url;
    this.commit = repo.commit;
  }

  stats() {
    const nodes = this.q("stats", "MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n");
    const rels = this.q("stats", "MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS n");
    return { nodes, rels };
  }

  // ---------------------------------------------------------------- text helpers (ports)

  splitIdentifier(name) {
    return (name.match(/[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+/g) || []).map((w) => w.toLowerCase());
  }

  sanitize(text) {
    const stop = new Set(this.meta.stop_words);
    const seen = new Set();
    const terms = [];
    for (const tok of text.match(/[A-Za-z_][A-Za-z0-9_]*/g) || []) {
      for (const t of [tok.toLowerCase(), ...this.splitIdentifier(tok)]) {
        if (t.length > 1 && !stop.has(t) && !seen.has(t)) {
          seen.add(t);
          terms.push(t);
        }
      }
    }
    return terms.slice(0, this.meta.max_terms).join(" ");
  }

  isTestFile(path) {
    const parts = path.split("/");
    const base = parts[parts.length - 1];
    const dirs = new Set(this.meta.test_dirs);
    return base.startsWith("test_") || base.endsWith("_test.py") || base === "conftest.py" || parts.slice(0, -1).some((p) => dirs.has(p));
  }

  looksLikeCode(name) {
    if (this.meta.generic_methods.includes(name.toLowerCase()) || name.startsWith("__")) return false;
    return name.includes("_") || /[A-Z]/.test(name.slice(1)) || name.includes(".");
  }

  extractMentions(text) {
    text = text.replace(/https?:\/\/\S+/g, " ");
    const uniq = (xs) => [...new Set(xs)];
    const all = (re) => [...text.matchAll(re)].map((m) => m[1]);
    const paths = uniq(all(/(?<![\w/.-])((?:[\w.-]+\/)*[\w-]+\.py)\b/g).map((p) => p.replace(/^[./]+/, "")));
    const dotted = all(/(?<![\w.])([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+)/g).filter((d) => !d.endsWith(".py"));
    const called = all(/(?<![\w.])([A-Za-z_]\w{3,})\s*\(/g).filter((c) => this.looksLikeCode(c));
    const ticked = all(/`([A-Za-z_][\w.]{3,})`/g).filter((t) => this.looksLikeCode(t));
    const symbols = uniq([...dotted, ...called, ...ticked]);
    for (const d of dotted) if (!paths.includes(d)) paths.push(d);
    return { paths, symbols };
  }

  // ---------------------------------------------------------------- mentions + search

  resolveMentions(text) {
    const m = this.extractMentions(text);
    const hits = [];
    if (m.symbols.length) {
      const rows = this.q(
        "mentions: functions",
        `UNWIND $mentions AS m
MATCH (fn:Function)
WHERE fn.repo = $repo AND (fn.qname = m OR fn.qname ENDS WITH '.' + m)
RETURN m AS mention, fn.qname AS qname, fn.file AS file, fn.is_test AS is_test`,
        { mentions: m.symbols, repo: this.repo },
      );
      const by = groupBy(rows, (r) => r.mention);
      for (const [mention, rs] of by) {
        if (rs.length <= this.meta.max_funcs_per_mention) {
          for (const r of rs) hits.push({ qname: r.qname, file: r.file, is_test: !!r.is_test, kind: "function", mention });
        }
      }
    }
    if (m.paths.length) {
      const rows = this.q(
        "mentions: files",
        `UNWIND $mentions AS m
MATCH (f:File)
WHERE f.repo = $repo AND (f.path = m OR f.path ENDS WITH '/' + m OR f.module = m)
RETURN m AS mention, f.path AS path`,
        { mentions: m.paths, repo: this.repo },
      );
      const per = groupBy(rows, (r) => r.mention);
      const files = new Map();
      for (const [mention, rs] of per) {
        const paths = new Set(rs.map((r) => r.path));
        if (paths.size <= this.meta.max_files_per_mention) for (const p of paths) files.set(p, mention);
      }
      if (files.size) {
        const fnRows = this.q(
          "mentions: functions of named files",
          `UNWIND $paths AS p
MATCH (:File {path: p})-[:CONTAINS]->(fn:Function)
RETURN p AS path, fn.qname AS qname, fn.is_test AS is_test`,
          { paths: [...files.keys()] },
        );
        const counts = new Map();
        for (const r of fnRows) counts.set(r.path, (counts.get(r.path) || 0) + 1);
        for (const r of fnRows) {
          if (counts.get(r.path) <= this.meta.max_funcs_per_file) {
            hits.push({ qname: r.qname, file: r.path, is_test: !!r.is_test, kind: "file", mention: files.get(r.path) });
          }
        }
      }
    }
    return { hits, mentions: m };
  }

  hybridSeeds(text, vector) {
    const q = this.sanitize(text) || "_";
    const depth = 50;
    const params = { q, repo: this.repo, tests: true, depth, limit: depth * 4 + 20, rrf_k: this.meta.rrf_k, k: this.meta.seeds };
    if (vector) {
      return this.q(
        "hybrid search: BM25 + vector, fused with RRF in Cypher",
        `CALL () {
  MATCH (f:Function)
  SEARCH f IN (FULLTEXT INDEX fn_text FOR $q LIMIT $limit) SCORE AS score
  WITH f, score
  WHERE f.repo = $repo AND ($tests OR NOT f.is_test)
  WITH f, score ORDER BY score DESC, f.qname LIMIT $depth
  WITH collect(f) AS hits
  UNWIND range(0, size(hits) - 1) AS i
  RETURN hits[i] AS node, i + 1 AS rank, 'bm25' AS source
  UNION ALL
  MATCH (f:Function)
  SEARCH f IN (VECTOR INDEX fn_embedding FOR $v WHERE f.repo = $repo LIMIT $depth) SCORE AS score
  WITH f, score ORDER BY score DESC, f.qname
  WITH collect(f) AS hits
  UNWIND range(0, size(hits) - 1) AS i
  RETURN hits[i] AS node, i + 1 AS rank, 'vector' AS source
}
WITH node, sum(1.0 / ($rrf_k + rank)) AS rrf, collect(source + '#' + toString(rank)) AS ranks
RETURN node.qname AS qname, node.file AS file, node.is_test AS is_test, rrf, ranks
ORDER BY rrf DESC, qname
LIMIT $k`,
        { ...params, v: vector },
      );
    }
    return this.q(
      "full-text search (BM25; no embedding model in the browser)",
      `CALL () {
  MATCH (f:Function)
  SEARCH f IN (FULLTEXT INDEX fn_text FOR $q LIMIT $limit) SCORE AS score
  WITH f, score
  WHERE f.repo = $repo AND ($tests OR NOT f.is_test)
  WITH f, score ORDER BY score DESC, f.qname LIMIT $depth
  WITH collect(f) AS hits
  UNWIND range(0, size(hits) - 1) AS i
  RETURN hits[i] AS node, i + 1 AS rank, 'bm25' AS source
}
WITH node, sum(1.0 / ($rrf_k + rank)) AS rrf, collect(source + '#' + toString(rank)) AS ranks
RETURN node.qname AS qname, node.file AS file, node.is_test AS is_test, rrf, ranks
ORDER BY rrf DESC, qname
LIMIT $k`,
      params,
    );
  }

  // ---------------------------------------------------------------- traceback

  parseTraceback(text) {
    let frames = [...text.matchAll(/File "([^"]+)", line (\d+), in ([\w<>.]+)/g)].map((m) => ({ path: m[1], line: +m[2], func: m[3] }));
    if (!frames.length) {
      frames = [...text.matchAll(/^\s*([\w./\\:-]+\.py):(\d+):(?: in ([\w<>.]+))?/gm)].map((m) => ({ path: m[1], line: +m[2], func: m[3] || "" }));
    }
    for (const f of frames) f.path = f.path.replace(/\\/g, "/");
    return frames;
  }

  frameSeeds(frames) {
    if (!frames.length) return [];
    const keys = new Map();
    for (const r of this.q("traceback: file keys", "MATCH (fl:File) WHERE fl.repo = $repo RETURN fl.path AS path, fl.module AS module", { repo: this.repo })) {
      keys.set(r.path, r.path);
      if (r.module) {
        const mod = r.module.replace(/\./g, "/");
        const imp = r.path.endsWith("__init__.py") ? mod + "/__init__.py" : mod + ".py";
        if (!keys.has(imp)) keys.set(imp, r.path);
      }
    }
    const params = [];
    frames.forEach((f, i) => {
      const best = [...keys.keys()].filter((k) => f.path === k || f.path.endsWith("/" + k));
      if (best.length) params.push({ i, file: keys.get(best.sort((a, b) => b.length - a.length)[0]), line: f.line, func: f.func });
    });
    if (!params.length) return [];
    const rows = this.q(
      "traceback: frames -> functions",
      `UNWIND $frames AS fr
MATCH (fl:File {path: fr.file})-[:CONTAINS]->(fn:Function)
WHERE (fn.lineno <= fr.line AND fn.end_lineno >= fr.line) OR fn.name = fr.func
RETURN fr.i AS i, fn.qname AS qname, fn.file AS file, fn.name AS name, fn.lineno AS lineno,
       fn.end_lineno AS end_lineno, fn.is_test AS is_test`,
      { frames: params },
    );
    const out = [];
    frames.forEach((fr, i) => {
      const cands = rows.filter((r) => r.i === i);
      const dist = (r) => (r.lineno <= fr.line && fr.line <= (r.end_lineno || 0) ? 0 : Math.abs(r.lineno - fr.line));
      const fname = fr.func.split(".").pop();
      const named = cands.filter((r) => r.name === fname).sort((a, b) => dist(a) - dist(b));
      const inRange = cands.filter((r) => r.lineno <= fr.line && fr.line <= (r.end_lineno || 0)).sort((a, b) => b.lineno - a.lineno);
      const best = named[0] || inRange[0];
      if (best) out.push({ ...best, frame: fr });
    });
    return out;
  }

  // ---------------------------------------------------------------- triage

  triage({ text, title = "", url = "", vector = null, created = "" }, k = 5, kTests = 5) {
    const t0 = performance.now();
    const full = [title, text].filter(Boolean).join("\n\n");
    if (!full.trim()) throw new Error("empty issue");
    // hybrid_mentions: hybrid seeds (tests allowed) + exact mention seeds, no edge expansion
    const nodes = new Map();
    const seeds = this.hybridSeeds(full, vector);
    const top = Math.max(...seeds.map((r) => r.rrf), 1e-9);
    for (const r of seeds) {
      nodes.set(r.qname, { file: r.file, is_test: !!r.is_test, seed: r.rrf / top, path: ["query", r.ranks.join("+"), r.qname] });
    }
    const { hits: mentionHits, mentions } = this.resolveMentions(full);
    for (const m of mentionHits) {
      const bonus = m.kind === "function" ? this.meta.mention_fn : this.meta.mention_file;
      if (bonus <= 0) continue;
      const n = nodes.get(m.qname) || { file: m.file, is_test: m.is_test, seed: 0, path: null };
      nodes.set(m.qname, n);
      const path = m.kind === "function" ? ["query", `mentions \`${m.mention}\``, m.qname] : ["query", `mentions \`${m.mention}\``, m.file, "CONTAINS", m.qname];
      if (bonus >= n.seed) n.path = path;
      n.seed += bonus;
    }
    let ranked = [...nodes.entries()]
      .filter(([, n]) => !n.is_test)
      .map(([q, n]) => ({ qname: q, file: n.file, score: n.seed, path: n.path || [q] }))
      .sort((a, b) => b.score - a.score || cmp(a.qname, b.qname))
      .slice(0, 2 * this.meta.pool + 20)
      .filter((h) => !this.isTestFile(h.file))
      .slice(0, this.meta.pool);
    // traceback frames (D33: unmeasured)
    const frames = this.parseTraceback(full);
    const frameFns = this.frameSeeds(frames);
    const prodFrames = frameFns.filter((f) => !f.is_test && !this.isTestFile(f.file));
    const inTb = new Map();
    prodFrames.reverse().forEach((f, j) => {
      if (inTb.has(f.qname)) return;
      const bonus = j === 0 ? this.meta.tb_innermost : this.meta.tb_other;
      const label = `${f.frame.path.split("/").pop()} line ${f.frame.line}`;
      inTb.set(f.qname, label + (j === 0 ? ", the innermost repo frame" : ""));
      const path = ["traceback", label, f.qname];
      const h = ranked.find((x) => x.qname === f.qname);
      if (!h) ranked.push({ qname: f.qname, file: f.file, score: bonus, path });
      else {
        if (bonus >= h.score) h.path = path;
        h.score += bonus;
      }
    });
    ranked.sort((a, b) => b.score - a.score || cmp(a.qname, b.qname));
    const files = fileRanking(ranked, this.meta.file_mode).slice(0, k);
    const hits = ranked.slice(0, k);
    const info = new Map(
      this.q(
        "suspects: details",
        `UNWIND $qs AS q
MATCH (fl:File)-[:CONTAINS]->(f:Function {qname: q})
RETURN f.qname AS qname, f.lineno AS lineno, f.change_count AS change_count,
       f.last_modified AS last_modified, fl.module AS module`,
        { qs: hits.map((h) => h.qname) },
      ).map((r) => [r.qname, r]),
    );
    const suspects = hits.map((h, i) => {
      let reason = why(h.path);
      if (inTb.has(h.qname) && h.path[0] !== "traceback") reason += `; also in the traceback (${inTb.get(h.qname)})`;
      const fi = info.get(h.qname) || {};
      return {
        rank: i + 1,
        qname: h.qname,
        file: h.file,
        line: fi.lineno ?? null,
        score: round4(h.score),
        why: reason,
        evidence: explain(h.path),
        evidence_path: h.path,
        change_count: fi.change_count || 0,
        last_modified: fi.last_modified || null,
      };
    });
    const tests = this.rankTests(hits, frameFns, kTests, full);
    const ids = tests.map((t) => t.node_id);
    const result = {
      schema: SCHEMA_VERSION,
      repo: this.repo,
      repo_url: this.repoUrl,
      store_commit: this.commit,
      input: {
        source: url ? "github" : "text",
        url: url || null,
        title: title || null,
        chars: full.length,
        traceback_frames: frames.length,
        frames_in_repo: frameFns.length,
        mentions: [...mentions.symbols, ...mentions.paths.filter((p) => p.endsWith(".py"))].slice(0, 10),
        created_at: created || null,
        search: vector ? "hybrid (BM25 + vector)" : "full-text only",
      },
      suspects,
      files: files.map(([path, score]) => ({ path, score: round4(score) })),
      tests_to_run: tests,
      pytest_command: ids.length ? "python -m pytest " + ids.join(" ") : "",
      recent_commits: this.recentCommits(hits, 5),
      co_change_warnings: this.coChange(hits, 5),
      past_fixes: this.pastFixes(full, vector, created, hits.map((h) => h.qname)),
      warnings: [],
    };
    result.mermaid = mermaid(suspects, tests);
    result.next_actions = nextActions(result);
    result.seconds = round4((performance.now() - t0) / 1000);
    result.truncated = false;
    return result;
  }

  // D41 "specific tests" (post-hoc, dev6-tuned): same switches as Python's TestWeights
  issueWords(text) {
    const stop = new Set(this.meta.stop_words);
    const out = new Set();
    for (const tok of text.match(/[A-Za-z_][A-Za-z0-9_]*/g) || []) for (const w of this.splitIdentifier(tok)) if (w.length > 2 && !stop.has(w)) out.add(w);
    return out;
  }

  testNameWords(test) {
    return [...new Set(this.splitIdentifier(test.split(".").pop()))].filter((w) => w !== "test" && w !== "tests");
  }

  rankTests(suspects, frames, k, issueText = "") {
    const sp = this.meta.specific || {};
    const qs = suspects.map((h) => h.qname);
    const rank = new Map(qs.map((q, i) => [q, i]));
    const best = new Map();
    let nTests = new Map();
    let hubs = new Set();
    if (sp.hub_share > 0 || sp.specificity > 0) {
      nTests = new Map(
        this.q(
          "tests: how many tests cover each suspect",
          `UNWIND $qs AS q
OPTIONAL MATCH (t:Function)-[:TESTS]->(f:Function {qname: q})
WHERE t.is_test = true
RETURN q AS qname, count(DISTINCT t) AS n`,
          { qs },
        ).map((r) => [r.qname, r.n]),
      );
    }
    if (sp.hub_share > 0) {
      const total = this.q("tests: all test functions", "MATCH (t:Function) WHERE t.repo = $repo AND t.is_test = true RETURN count(t) AS n", { repo: this.repo })[0]?.n || 1;
      hubs = new Set([...nTests].filter(([, n]) => n / total > sp.hub_share).map(([q]) => q));
    }
    const offer = (test, file, module, score, reason, extra) => {
      const cur = best.get(test);
      if (!cur) best.set(test, { test, file, node_id: nodeId(test, file, module), score, reason, ...extra, _top: score });
      else {
        cur.score = sp.agg === "max" ? Math.max(cur.score, score) : cur.score + score;
        if (score > cur._top) Object.assign(cur, { reason, ...extra });
        cur._top = Math.max(cur._top, score);
      }
    };
    const tbTests = frames.filter((f) => f.is_test);
    if (tbTests.length) {
      const mods = new Map(
        this.q(
          "tests: modules of traceback tests",
          "UNWIND $qs AS q MATCH (fl:File)-[:CONTAINS]->(t:Function {qname: q}) RETURN t.qname AS test, fl.module AS module",
          { qs: tbTests.map((f) => f.qname) },
        ).map((r) => [r.test, r.module]),
      );
      for (const f of tbTests) offer(f.qname, f.file, mods.get(f.qname), 10, "in the traceback: the failing test", { edge: "TRACEBACK", suspect: null });
    }
    const rows = [
      ...this.q(
        "tests: TESTS edges into the suspects",
        `UNWIND $qs AS q
MATCH (fl:File)-[:CONTAINS]->(t:Function)-[r:TESTS]->(f:Function {qname: q})
WHERE t.is_test = true
RETURN q AS suspect, t.qname AS test, t.file AS file, fl.module AS module,
       coalesce(r.confidence, 1.0) AS conf, 'TESTS' AS edge, 0 AS n, '' AS via`,
        { qs },
      ),
      ...this.q(
        "tests: tests of the hook partner (IMPLEMENTS_HOOK)",
        `UNWIND $qs AS q
MATCH (f:Function {qname: q})-[:IMPLEMENTS_HOOK]-(h:Function)
MATCH (fl:File)-[:CONTAINS]->(t:Function)-[r:TESTS]->(h)
WHERE t.is_test = true
RETURN q AS suspect, t.qname AS test, t.file AS file, fl.module AS module,
       coalesce(r.confidence, 1.0) AS conf, 'IMPLEMENTS_HOOK' AS edge, 0 AS n, h.qname AS via`,
        { qs },
      ),
      ...this.q(
        "tests: tests changed together with the suspects (CO_CHANGED)",
        `UNWIND $qs AS q
MATCH (f:Function {qname: q})-[r:CO_CHANGED]-(t:Function)<-[:CONTAINS]-(fl:File)
WHERE t.is_test = true
RETURN q AS suspect, t.qname AS test, t.file AS file, fl.module AS module,
       1.0 AS conf, 'CO_CHANGED' AS edge, coalesce(r.count, 1) AS n, '' AS via`,
        { qs },
      ),
    ];
    for (const r of rows) {
      const s = r.suspect;
      if (hubs.has(s)) continue;
      const prio = 1 / (rank.get(s) + 1);
      const name = `\`${short(s)}\` (suspect #${rank.get(s) + 1})`;
      let score, reason;
      if (r.edge === "TESTS") {
        [score, reason] = [this.meta.w_tests * r.conf * prio, `tests ${name}`];
        if (sp.specificity > 0) {
          const n = Math.max(1, nTests.get(s) || 1);
          score /= n ** sp.specificity;
          reason = `tests ${name}, one of ${n} tests that cover it`;
        }
      } else if (r.edge === "IMPLEMENTS_HOOK") [score, reason] = [this.meta.w_hook * r.conf * prio, `tests hook \`${short(r.via)}\`, which ${name} implements or specifies`];
      else [score, reason] = [this.meta.w_co * Math.min(1, r.n / 3) * prio, `changed together with ${name} in ${r.n} past commit(s)`];
      if (score <= 0) continue;
      offer(r.test, r.file, r.module, score, reason, { edge: r.edge, suspect: s });
    }
    if (sp.name_overlap > 0 && issueText) {
      const words = this.issueWords(issueText);
      for (const t of best.values()) {
        if (t.edge === "TRACEBACK") continue;
        const tw = this.testNameWords(t.test);
        const shared = tw.filter((w) => words.has(w));
        if (shared.length) {
          t.score += (sp.name_overlap * shared.length) / tw.length;
          t.reason += `; name shares ${shared.slice(0, 3).join(", ")} with the issue`;
        }
      }
    }
    return [...best.values()]
      .sort((a, b) => b.score - a.score || cmp(a.test, b.test))
      .slice(0, k)
      .map(({ _top, ...t }) => ({ ...t, score: round4(t.score) }));
  }

  recentCommits(suspects, k) {
    const rows = this.q(
      "history: commits that touched the suspects",
      `UNWIND $qs AS q
MATCH (c:Commit)-[:MODIFIED]->(f:Function {qname: q})
RETURN c.sha AS sha, c.date AS date, c.message AS message, c.author_hash AS author_hash, q AS qname`,
      { qs: suspects.map((h) => h.qname) },
    );
    const by = new Map();
    for (const r of rows) {
      const c = by.get(r.sha) || { sha: r.sha.slice(0, 10), date: String(r.date || "").slice(0, 10), subject: (r.message || "").split("\n")[0].slice(0, 100), author_hash: r.author_hash, touches: new Set(), _d: String(r.date || "") };
      c.touches.add(r.qname);
      by.set(r.sha, c);
    }
    return [...by.values()]
      .sort((a, b) => cmp(b._d, a._d))
      .slice(0, k)
      .map(({ _d, ...c }) => ({ ...c, touches: [...c.touches].sort() }));
  }

  // Port of retrieval.past_fixes.similar_commits + triage.past_fixes: the most similar past
  // commit messages (older than the issue when its date is known) and what they modified.
  pastFixes(text, vector, before, suspects) {
    const k = this.meta.k_past_fixes;
    const depth = this.meta.past_fix_depth;
    const params = { q: this.sanitize(text) || "_", repo: this.repo, limit: depth * 4 + 20, depth, rrf_k: this.meta.rrf_k, k, before: before || null };
    const ret = `RETURN node.sha AS sha, node.date AS date, node.message AS message, node.refs AS refs,
       node.pr AS pr, rrf, ranks
ORDER BY rrf DESC, sha
LIMIT $k`;
    const rows = vector
      ? this.q(
          "past fixes: similar commit messages (BM25 + vector, RRF)",
          `CALL () {
  MATCH (c:Commit)
  SEARCH c IN (FULLTEXT INDEX commit_text FOR $q LIMIT $limit) SCORE AS score
  WITH c, score
  WHERE c.repo = $repo AND ($before IS NULL OR c.date < $before)
  WITH c, score ORDER BY score DESC, c.sha LIMIT $depth
  WITH collect(c) AS hits
  UNWIND range(0, size(hits) - 1) AS i
  RETURN hits[i] AS node, i + 1 AS rank, 'bm25' AS source
  UNION ALL
  MATCH (c:Commit)
  SEARCH c IN (VECTOR INDEX commit_embedding FOR $v WHERE c.repo = $repo LIMIT $depth)
    SCORE AS score
  WITH c, score
  WHERE $before IS NULL OR c.date < $before
  WITH c, score ORDER BY score DESC, c.sha
  WITH collect(c) AS hits
  UNWIND range(0, size(hits) - 1) AS i
  RETURN hits[i] AS node, i + 1 AS rank, 'vector' AS source
}
WITH node, sum(1.0 / ($rrf_k + rank)) AS rrf, collect(source + '#' + toString(rank)) AS ranks
${ret}`,
          { ...params, v: vector },
        )
      : this.q(
          "past fixes: similar commit messages (full-text)",
          `MATCH (c:Commit)
SEARCH c IN (FULLTEXT INDEX commit_text FOR $q LIMIT $limit) SCORE AS score
WITH c, score
WHERE c.repo = $repo AND ($before IS NULL OR c.date < $before)
WITH c, score ORDER BY score DESC, c.sha LIMIT $k
WITH collect(c) AS hits
UNWIND range(0, size(hits) - 1) AS i
WITH hits[i] AS node, i + 1 AS rank
RETURN node.sha AS sha, node.date AS date, node.message AS message, node.refs AS refs,
       node.pr AS pr, 1.0 / ($rrf_k + rank) AS rrf, ['bm25#' + toString(rank)] AS ranks
ORDER BY rrf DESC, sha`,
          params,
        );
    if (!rows.length) return [];
    const top = Math.max(...rows.map((r) => r.rrf)) || 1;
    const mod = groupBy(
      this.q(
        "past fixes: functions those commits MODIFIED",
        `UNWIND $shas AS s
MATCH (c:Commit {sha: s})-[:MODIFIED]->(f:Function)
WHERE f.is_test = false
RETURN s AS sha, f.qname AS qname, f.file AS file
ORDER BY sha, qname`,
        { shas: rows.map((r) => r.sha) },
      ).filter((r) => !this.isTestFile(r.file)),
      (r) => r.sha,
    );
    const sus = new Set(suspects);
    return rows.map((r) => {
      const fns = (mod.get(r.sha) || []).map((x) => x.qname);
      const msg = (r.message || "").trim();
      return {
        sha: r.sha.slice(0, 10),
        date: String(r.date || "").slice(0, 10),
        subject: msg ? msg.split("\n")[0].slice(0, 100) : "",
        refs: (r.refs || []).map(Number),
        pr: r.pr ?? null,
        similarity: round4(r.rrf / top),
        ranks: r.ranks,
        modified: fns.slice(0, this.meta.max_modified_shown),
        modified_total: fns.length,
        also_suspects: fns.filter((q) => sus.has(q)),
      };
    });
  }

  coChange(suspects, k) {
    const own = new Set(suspects.map((h) => h.file));
    const qs = suspects.map((h) => h.qname);
    const touched = new Set(
      this.q("history: commits on the suspects", "UNWIND $qs AS q MATCH (c:Commit)-[:MODIFIED]->(f:Function {qname: q}) RETURN DISTINCT c.sha AS sha", { qs }).map((r) => r.sha),
    );
    const rows = this.q(
      "history: other files changed in the same commits",
      `UNWIND $qs AS q
MATCH (f:Function {qname: q})<-[:MODIFIED]-(c:Commit)-[:MODIFIED]->(g:Function)
WHERE g.file <> f.file
RETURN DISTINCT c.sha AS sha, g.file AS file, g.qname AS other`,
      { qs },
    );
    const per = new Map();
    for (const r of rows) {
      if (own.has(r.file) || this.isTestFile(r.file)) continue;
      const e = per.get(r.file) || { shas: new Set(), fns: new Map() };
      e.shas.add(r.sha);
      e.fns.set(r.other, (e.fns.get(r.other) || 0) + 1);
      per.set(r.file, e);
    }
    return [...per.entries()]
      .filter(([, e]) => e.shas.size >= 2)
      .map(([file, e]) => ({
        file,
        shared_commits: e.shas.size,
        of_commits: touched.size,
        examples: [...e.fns.entries()].sort((a, b) => b[1] - a[1] || cmp(a[0], b[0])).slice(0, 2).map(([q]) => q),
      }))
      .sort((a, b) => b.shared_commits - a.shared_commits || cmp(a.file, b.file))
      .slice(0, k);
  }

  // ---------------------------------------------------------------- next_hop

  nextHop(node, k = 5) {
    const kinds = [
      ["Function", "qname"],
      ["Class", "qname"],
      ["File", "path"],
      ["Commit", "sha"],
    ];
    for (const [label, key] of kinds) {
      const found = this.q(`next_hop: is it a ${label}?`, `MATCH (n:${label} {${key}: $v}) RETURN 1 AS x LIMIT 1`, { v: node });
      if (!found.length) continue;
      const rows = this.q(
        "next_hop: edges that exist",
        `MATCH (a:${label} {${key}: $v})-[r]-(b) WHERE NOT b:Repo
RETURN type(r) AS rel, startNode(r) = a AS out, labels(b)[0] AS kind,
       coalesce(b.qname, b.path, b.sha) AS id, b.file AS file, b.signature AS signature,
       b.message AS message, b.date AS date, r.count AS count`,
        { v: node },
      );
      const groups = groupBy(rows, (r) => `${r.rel}:${r.rel === "CO_CHANGED" ? "both" : r.out ? "out" : "in"}`);
      const edges = [];
      for (const [g, rs] of groups) {
        const [rel, direction] = g.split(":");
        const uniq = [...new Map(rs.map((r) => [r.id, r])).values()];
        uniq.sort((a, b) => (rel === "CO_CHANGED" ? (b.count || 0) - (a.count || 0) : rel === "MODIFIED" ? cmp(String(b.date), String(a.date)) : 0) || cmp(a.id, b.id));
        edges.push({
          rel,
          direction,
          total: uniq.length,
          why: HOP_WHY[g] || g,
          targets: uniq.slice(0, k).map((r) => ({
            id: r.id,
            kind: r.kind,
            file: r.file || null,
            summary: r.kind === "Commit" ? `${String(r.date).slice(0, 10)} ${(r.message || "").slice(0, 80)}` : (r.signature || "").slice(0, 100),
            commits: r.count || null,
          })),
        });
      }
      edges.sort((a, b) => (HOP_RANK[a.rel] ?? 99) - (HOP_RANK[b.rel] ?? 99) || cmp(a.direction, b.direction));
      return { node, kind: label, edges };
    }
    return { error: `unknown node ${node}` };
  }
}

// ------------------------------------------------------------------ pure helpers

const HOP_WHY = {
  "CALLS:out": "callee: the bug may sit in code this function calls",
  "CALLS:in": "caller: may pass the bad input or misuse this function",
  "TESTS:in": "a test of this function: run it, or read it for the expected behaviour",
  "TESTS:out": "code this test exercises",
  "CO_CHANGED:both": "changed in the same past commits: a fix often touches both",
  "IMPLEMENTS_HOOK:out": "the hook specification this function implements",
  "IMPLEMENTS_HOOK:in": "a plugin function implementing this hook",
  "MODIFIED:in": "a past commit that changed it (newest first)",
  "MODIFIED:out": "a function this commit changed",
  "CONTAINS:in": "the file that defines it",
  "CONTAINS:out": "defined here",
  "HAS_METHOD:in": "its class",
  "HAS_METHOD:out": "a method of this class",
  "INHERITS:out": "a base class",
  "INHERITS:in": "a subclass",
  "IMPORTS:out": "a module this file imports",
  "IMPORTS:in": "a file that imports this one",
};
const HOP_RANK = Object.fromEntries(["TESTS", "CALLS", "CO_CHANGED", "IMPLEMENTS_HOOK", "MODIFIED", "HAS_METHOD", "INHERITS", "CONTAINS", "IMPORTS"].map((r, i) => [r, i]));

// Python's default string order (code points), not localeCompare
export const cmp = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
const round4 = (x) => Math.round(x * 1e4) / 1e4;

function groupBy(rows, key) {
  const m = new Map();
  for (const r of rows) {
    const k = key(r);
    if (!m.has(k)) m.set(k, []);
    m.get(k).push(r);
  }
  return m;
}

function summarize(params) {
  if (!params) return null;
  const out = {};
  for (const [k, v] of Object.entries(params)) {
    if (Array.isArray(v)) out[k] = v.length > 6 ? `[${v.length} items]` : v;
    else if (typeof v === "string" && v.length > 120) out[k] = v.slice(0, 117) + "...";
    else out[k] = v;
  }
  return out;
}

export function short(qname) {
  const parts = qname.split("@")[0].split(".");
  if (parts.length >= 2 && /^[A-Z]/.test(parts[parts.length - 2])) return parts.slice(-2).join(".");
  return parts[parts.length - 1];
}

export function explain(p) {
  if (!p || !p.length) return "";
  let s = p[0];
  for (let i = 1; i < p.length - 1; i += 2) s += ` -[${p[i]}]-> ${p[i + 1]}`;
  return s;
}

export function why(path) {
  if (!path || path.length < 3) return "ranked by the search";
  const [head, label] = path;
  if (head === "traceback") return `in the traceback (${label})`;
  if (label.startsWith("mentions")) {
    const named = label.replace(/^mentions /, "").trim();
    if (path.length > 3 && path[3] === "CONTAINS") return `the issue names ${named}, the file that contains it`;
    return `the issue names ${named}`;
  }
  const ranks = Object.fromEntries(label.split("+").filter((r) => r.includes("#")).map((r) => r.split("#")));
  if (Object.keys(ranks).length) {
    const parts = [];
    if (ranks.bm25) parts.push(`keyword #${ranks.bm25}`);
    if (ranks.vector) parts.push(`meaning #${ranks.vector}`);
    return `matches the issue text (${parts.join(", ")})`;
  }
  return `reached via ${label}`;
}

export function nodeId(qname, file, module) {
  const q = qname.replace(/@\d+/g, "");
  const rest = module && q.startsWith(module + ".") ? q.slice(module.length + 1) : q.split(".").pop();
  return `${file}::${rest.replace(/\./g, "::")}`;
}

export function fileRanking(hits, mode) {
  const per = new Map();
  for (const h of hits) {
    if (!per.has(h.file)) per.set(h.file, []);
    per.get(h.file).push(h.score);
  }
  const W = [1, 0.5, 0.25];
  const scored = [...per.entries()].map(([f, s]) => {
    const top = s.sort((a, b) => b - a).slice(0, 3);
    const v = mode === "max" ? top[0] : mode === "sum3" ? top.reduce((a, b) => a + b, 0) : top.reduce((a, x, i) => a + W[i] * x, 0);
    return [f, v];
  });
  return scored.sort((a, b) => b[1] - a[1] || cmp(a[0], b[0]));
}

// Port of triage._mermaid: the evidence graph in the bot comment.
export function mermaid(suspects, tests) {
  const nodes = new Map();
  const edges = [];
  const shapes = { start: (l) => `(["${l}"])`, fn: (l) => `["${l}"]`, file: (l) => `[("${l}")]`, test: (l) => `[/"${l}"/]` };
  const nid = (name, kind) => {
    if (!nodes.has(name)) {
      const i = `n${nodes.size}`;
      const label = kind === "start" || kind === "file" ? name : short(name);
      nodes.set(name, [i, i + shapes[kind](label.replace(/"/g, "'"))]);
    }
    return nodes.get(name)[0];
  };
  const edge = (a, b, label) => {
    const clean = label.replace(/\|/g, "/").replace(/`/g, "").replace(/#/g, " ").replace(/\+/g, " + ");
    const e = `  ${a} -->|"${clean}"| ${b}`;
    if (!edges.includes(e)) edges.push(e);
  };
  for (const s of suspects) {
    const p = s.evidence_path || [];
    if (p.length < 3) continue;
    let prev = nid({ query: "issue", traceback: "traceback" }[p[0]] || p[0], "start");
    for (let i = 1; i < p.length - 1; i += 2) {
      const dst = p[i + 1];
      const kind = dst.endsWith(".py") ? "file" : "fn";
      const label = p[i].startsWith("<-") ? p[i].slice(2) + " (reverse)" : p[i];
      const cur = nid(dst, kind);
      edge(prev, cur, label);
      prev = cur;
    }
  }
  for (const t of tests.slice(0, 5)) if (t.suspect) edge(nid(t.test, "test"), nid(t.suspect, "fn"), t.edge);
  return ["flowchart LR", ...[...nodes.values()].map(([, d]) => `  ${d}`), ...edges].join("\n");
}

// Port of triage._md: nothing GitHub would turn into a notification (@user) or a
// cross-reference (#3, GH-3, github.com URLs); a zero-width space stops the autolinking.
const ZWSP = "​";
const md = (s) =>
  String(s)
    .replace(/\|/g, "\\|")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/@/g, "@" + ZWSP)
    .replace(/#/g, "#" + ZWSP)
    .replace(/GH-/g, "GH" + ZWSP + "-")
    .replace(/github\.com/g, "github" + ZWSP + ".com");

// Port of triage.render_markdown: the exact comment the GitHub Action posts.
export function renderMarkdown(r) {
  const out = ["### BugTrail triage", ""];
  const sha = (r.store_commit || "").slice(0, 10);
  out.push(`_Graph of \`${md(r.repo)}\` at \`${sha}\`, ${r.seconds} s, no LLM. Suggestions to start from, not a diagnosis._`);
  if (r.input.traceback_frames) out.push(`_Traceback: ${r.input.traceback_frames} frames, ${r.input.frames_in_repo} in this repo._`);
  for (const w of r.warnings) out.push(`> **Warning:** ${md(w)}`);
  out.push("", "**Next actions**", "");
  out.push(...(r.next_actions.length ? r.next_actions.map((a, i) => `${i + 1}. ${md(a)}`) : ["_none_"]));
  out.push("", "**Suspects**", "", "| # | Function | Where | Why |", "|---|---|---|---|");
  for (const s of r.suspects) out.push(`| ${s.rank} | \`${md(s.qname)}\` | \`${md(s.file)}:${s.line}\` | ${md(s.why)} |`);
  if (r.tests_to_run.length) {
    out.push("", "**Tests to run**", "", "```bash", r.pytest_command, "```", "");
    out.push(...r.tests_to_run.map((t) => `- \`${md(t.node_id)}\`: ${md(t.reason)}`));
  }
  if (r.co_change_warnings.length) {
    out.push("", "**Usually changes with these**", "");
    for (const w of r.co_change_warnings) {
      const ex = w.examples.map((q) => `\`${md(short(q))}\``).join(", ");
      out.push(`- \`${md(w.file)}\`: ${w.shared_commits} of ${w.of_commits} commits (e.g. ${ex})`);
    }
  }
  if (r.past_fixes?.length) {
    out.push("", "<details><summary>Similar past fixes</summary>", "");
    out.push("_Past commits with the most similar message, and what they changed._", "");
    for (const c of r.past_fixes) {
      const fns = [...new Set(c.modified.map(short))].map((n) => `\`${md(n)}\``).join(", ") || "_no function_";
      out.push(`- \`${c.sha}\` ${c.date} ${md(c.subject)} → ${fns}`);
    }
    out.push("", "</details>");
  }
  if (r.recent_commits.length) {
    out.push("", "<details><summary>Recent commits on the suspects</summary>", "");
    out.push(...r.recent_commits.map((c) => `- \`${c.sha}\` ${c.date} ${md(c.subject)}`));
    out.push("", "</details>");
  }
  if (r.mermaid) out.push("", "<details><summary>Evidence graph</summary>", "", "```mermaid", r.mermaid, "```", "", "</details>");
  out.push("", "<sub>[BugTrail](https://github.com/zz75da/bugtrail): report-time triage on a Relate graph (code, tests, git history).</sub>");
  return out.join("\n");
}

export function nextActions(r) {
  const acts = [];
  if (r.suspects.length) {
    const s = r.suspects[0];
    acts.push(`Read ${s.qname} (${s.file}:${s.line}): ${s.why}.`);
  }
  if (r.tests_to_run.length) acts.push(`Run: ${r.pytest_command}`);
  if (r.recent_commits.length) {
    const c = r.recent_commits[0];
    acts.push(`Check the last change to the suspects: ${c.sha} ${c.date} ${c.subject}`);
  }
  if (r.co_change_warnings.length) {
    const w = r.co_change_warnings[0];
    acts.push(`A fix may also need ${w.file}: it changed in ${w.shared_commits} of the ${w.of_commits} commits that touched the suspects.`);
  }
  return acts;
}
