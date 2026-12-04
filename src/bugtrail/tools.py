"""The tool layer: high-level, capped, read-only questions over one BugTrail store.

Shared by the MCP server (Claude Code, any MCP client), the deterministic loop and the LLM
agent, so every client sees the same tools. Rules (master prompt §5):
- results are capped: top-k <= MAX_K, paths <= 2 hops, code <= MAX_CODE_LINES lines;
- an unknown qname never errors: the closest names come back instead;
- `run_cypher` is read-only (store opened read-only + write keywords refused) and row-capped,
  and it is not given to the agents.
"""

from __future__ import annotations

import difflib
import json
import re
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import relate

from bugtrail.ingest.embed import Embedder
from bugtrail.retrieval import GraphWeights, Retriever, file_ranking, make_retriever

MAX_K = 10
POOL_K = 30  # internal callers (pool building) may ask for more than a client
MAX_CODE_LINES = 40
MAX_DEPTH = 2
MAX_ROWS = 50
REL_TYPES = ("CALLS", "TESTS", "CO_CHANGED", "IMPLEMENTS_HOOK", "HAS_METHOD", "INHERITS")
CONFIG = Path("data/eval_config.json")
_WRITE = re.compile(r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|LOAD|CALL\s+db\.)\b", re.I)


def _default_config() -> dict[str, Any]:
    """Strategy + weights tuned in the eval (falls back to defaults on a fresh clone)."""
    cfg = json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {}
    return {
        "strategy": "hybrid_mentions",
        "file_mode": cfg.get("file_mode", {}).get("hybrid_mentions", "sum3"),
        "weights": cfg.get("weights", {}).get("hybrid_mentions", {}),
    }


@dataclass
class Toolbox:
    conn: relate.Connection
    embedder: Embedder
    repo: str = ""
    config: dict[str, Any] = field(default_factory=_default_config)
    _names: list[str] | None = None

    @classmethod
    def open(cls, db: str | Path, embedder: Embedder, **kw: Any) -> Toolbox:
        conn = relate.connect(str(db), read_only=True)
        tb = cls(conn, embedder, **kw)
        if not tb.repo:
            row = next(iter(conn.execute("MATCH (r:Repo) RETURN r.name AS n LIMIT 1")), None)
            tb.repo = row["n"] if row else ""
        return tb

    def close(self) -> None:
        self.conn.close()

    # ---------- helpers ----------
    def _rows(self, q: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        return [r.data() for r in self.conn.execute(q, params or {})]

    def _all_qnames(self) -> list[str]:
        if self._names is None:
            self._names = [r["q"] for r in self._rows("MATCH (f:Function) RETURN f.qname AS q")]
        return self._names

    def _closest(self, qname: str, n: int = 5) -> list[str]:
        names = self._all_qnames()
        tail = qname.rsplit(".", 1)[-1]
        same_tail = [q for q in names if q.rsplit(".", 1)[-1] == tail]
        close = difflib.get_close_matches(qname, names, n=n, cutoff=0.5)
        return list(dict.fromkeys([*same_tail[:n], *close]))[:n]

    def _known(self, qname: str) -> dict[str, Any] | None:
        rows = self._rows(
            "MATCH (f:Function {qname: $q}) RETURN f.qname AS qname, f.file AS file, "
            "f.signature AS signature, f.is_test AS is_test",
            {"q": qname},
        )
        return rows[0] if rows else None

    def _unknown(self, qname: str) -> dict[str, Any]:
        return {"error": f"unknown function {qname!r}", "closest": self._closest(qname)}

    def retriever(self, strategy: str | None = None) -> Retriever:
        """The configured ranking (production code only), as used by search_code and triage."""
        strategy = strategy or self.config["strategy"]
        w = GraphWeights(**self.config.get("weights", {}))
        return make_retriever(
            strategy, self.conn, self.repo, self.embedder, w, production_only=True
        )

    # ---------- tools ----------
    def search_code(
        self, query: str, k: int = MAX_K, strategy: str | None = None, cap: int = MAX_K
    ) -> dict[str, Any]:
        """Ranked functions (production code only) and files for a natural-language query."""
        k = max(1, min(k, cap))
        hits = self.retriever(strategy).retrieve(query, max(k, 30))
        files = file_ranking(hits, self.config.get("file_mode", "sum3"))
        return {
            "functions": [
                {"qname": h.qname, "file": h.file, "score": round(h.score, 4), "why": h.explain()}
                for h in hits[:k]
            ],
            "files": [{"path": f, "score": round(s, 4)} for f, s in files[:k]],
        }

    def find_symbol(self, name: str, k: int = 5) -> dict[str, Any]:
        """Functions whose qname is `name` or ends with `.name` (case-sensitive), production
        code first; when nothing matches, the closest names."""
        k = max(1, min(k, MAX_K))
        name = name.strip().strip("`").removesuffix("()")
        rows = self._rows(
            "MATCH (f:Function) WHERE f.qname = $n OR f.qname ENDS WITH '.' + $n "
            "RETURN f.qname AS qname, f.file AS file, f.signature AS signature, "
            "f.is_test AS is_test",
            {"n": name},
        )
        from bugtrail.ingest.ast_parser import is_test_file

        rows.sort(key=lambda r: (bool(r["is_test"]) or is_test_file(r["file"]), r["qname"]))
        if rows:
            return {"matches": rows[:k], "total": len(rows)}
        return {"matches": [], "total": 0, "closest": self._closest(name, k)}

    def neighbors(
        self, qname: str, rel_types: list[str] | None = None, depth: int = 1, k: int = MAX_K
    ) -> dict[str, Any]:
        """Functions linked to `qname` by typed relationships, both directions, <= 2 hops."""
        if not self._known(qname):
            return self._unknown(qname)
        types = [t for t in (rel_types or REL_TYPES) if t in REL_TYPES] or list(REL_TYPES)
        depth = max(1, min(depth, MAX_DEPTH))
        k = max(1, min(k, MAX_K))
        out: list[dict[str, Any]] = []
        seen = {qname}
        frontier = [qname]
        for hop in range(1, depth + 1):
            nxt: list[str] = []
            for src in frontier:
                for r in self._edges(src, types):
                    if r["other"] in seen:
                        continue
                    seen.add(r["other"])
                    out.append({**r, "hop": hop, "via": src})
                    nxt.append(r["other"])
            frontier = nxt[:k]
        return {"qname": qname, "neighbors": out[: k * depth]}

    def _edges(self, qname: str, types: list[str]) -> list[dict[str, Any]]:
        rows = self._rows(
            "MATCH (a:Function {qname: $q})-[r]->(b:Function) WHERE type(r) IN $t "
            "RETURN b.qname AS other, type(r) AS rel, 'out' AS direction, b.file AS file "
            "UNION ALL "
            "MATCH (a:Function {qname: $q})<-[r]-(b:Function) WHERE type(r) IN $t "
            "RETURN b.qname AS other, type(r) AS rel, 'in' AS direction, b.file AS file",
            {"q": qname, "t": types},
        )
        return sorted(rows, key=lambda r: (r["rel"], r["direction"], r["other"]))

    def trace_test(self, test_qname: str, k: int = MAX_K) -> dict[str, Any]:
        """Production functions a test exercises, most recently changed first."""
        if not self._known(test_qname):
            return self._unknown(test_qname)
        rows = self._rows(
            "MATCH (t:Function {qname: $q})-[r:TESTS|CALLS]->(f:Function) "
            "WHERE f.is_test = false "
            "RETURN DISTINCT f.qname AS qname, f.file AS file, f.last_modified AS last_modified, "
            "f.change_count AS change_count",
            {"q": test_qname},
        )
        rows.sort(key=lambda r: (str(r["last_modified"] or ""), r["qname"]), reverse=True)
        return {"test": test_qname, "exercises": rows[: min(k, MAX_K)]}

    def co_changed(self, qname: str, k: int = MAX_K) -> dict[str, Any]:
        """Functions changed together with `qname` in past commits (before base_commit)."""
        if not self._known(qname):
            return self._unknown(qname)
        rows = self._rows(
            "MATCH (a:Function {qname: $q})-[r:CO_CHANGED]-(b:Function) "
            "RETURN b.qname AS qname, b.file AS file, r.count AS count",
            {"q": qname},
        )
        rows.sort(key=lambda r: (-(r["count"] or 0), r["qname"]))
        return {"qname": qname, "co_changed": rows[: min(k, MAX_K)]}

    def get_code(self, qname: str, max_lines: int = MAX_CODE_LINES) -> dict[str, Any]:
        """Signature, docstring, location and the first lines of a function's code."""
        rows = self._rows(
            "MATCH (f:Function {qname: $q}) RETURN f.qname AS qname, f.file AS file, "
            "f.lineno AS lineno, f.end_lineno AS end_lineno, f.signature AS signature, "
            "f.doc AS doc, f.code AS code, f.change_count AS change_count, "
            "f.last_modified AS last_modified",
            {"q": qname},
        )
        if not rows:
            return self._unknown(qname)
        r = rows[0]
        lines = (r.pop("code") or "").splitlines()
        n = max(1, min(max_lines, MAX_CODE_LINES))
        r["code"] = "\n".join(lines[:n])
        r["truncated"] = len(lines) > n
        return r

    def explain_path(self, from_qname: str, to_qname: str) -> dict[str, Any]:
        """Shortest path between two functions over typed relationships (<= 4 hops),
        as text and as a Mermaid flowchart."""
        for q in (from_qname, to_qname):
            if not self._known(q):
                return self._unknown(q)
        prev: dict[str, tuple[str, str, str] | None] = {from_qname: None}
        queue = deque([(from_qname, 0)])
        while queue:
            node, d = queue.popleft()
            if node == to_qname:
                break
            if d >= 4:
                continue
            for r in self._edges(node, list(REL_TYPES)):
                if r["other"] not in prev:
                    prev[r["other"]] = (node, r["rel"], r["direction"])
                    queue.append((r["other"], d + 1))
        if to_qname not in prev:
            return {"found": False, "text": f"no path within 4 hops: {from_qname} -> {to_qname}"}
        steps: list[tuple[str, str, str, str]] = []
        node = to_qname
        while prev[node] is not None:
            src, rel, direction = prev[node]  # type: ignore[misc]
            steps.append((src, rel, direction, node))
            node = src
        steps.reverse()
        text = from_qname + "".join(
            f" -[{rel}]-> {dst}" if dr == "out" else f" <-[{rel}]- {dst}"
            for _, rel, dr, dst in steps
        )
        ids = {q: f"n{i}" for i, q in enumerate([from_qname, *[s[3] for s in steps]])}
        mermaid = ["flowchart LR"] + [f'  {i}["{q}"]' for q, i in ids.items()]
        for src, rel, dr, dst in steps:
            a, b = (ids[src], ids[dst]) if dr == "out" else (ids[dst], ids[src])
            mermaid.append(f"  {a} -->|{rel}| {b}")
        return {"found": True, "hops": len(steps), "text": text, "mermaid": "\n".join(mermaid)}

    def graph_stats(self) -> dict[str, Any]:
        """Node and relationship counts of the store."""
        nodes = self._rows("MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n")
        rels = self._rows("MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS n")
        return {
            "repo": self.repo,
            "nodes": {r["label"]: r["n"] for r in sorted(nodes, key=lambda r: r["label"])},
            "relationships": {r["type"]: r["n"] for r in sorted(rels, key=lambda r: r["type"])},
        }

    def run_cypher(self, query: str, limit: int = MAX_ROWS) -> dict[str, Any]:
        """Read-only Cypher, at most MAX_ROWS rows. Not part of the agents' toolset."""
        if _WRITE.search(query):
            return {"error": "read-only: write clauses are refused"}
        try:
            rows = []
            for i, r in enumerate(self.conn.execute(query)):
                if i >= min(limit, MAX_ROWS):
                    break
                rows.append({k: _plain(v) for k, v in r.data().items()})
        except Exception as e:  # noqa: BLE001 (surface the database message to the client)
            return {"error": str(e)}
        return {"rows": rows, "capped_at": min(limit, MAX_ROWS)}


def _plain(v: Any) -> Any:
    if isinstance(v, str | int | float | bool) or v is None:
        return v
    if isinstance(v, list | tuple):
        return [_plain(x) for x in v]
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    return str(v)
