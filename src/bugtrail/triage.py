"""Report-time triage: from a bug report to next actions, before anyone reproduces the bug.

Input: issue text, a GitHub issue URL (title + body, cached), and/or a Python traceback.
Output (schema `bugtrail.triage/v1`, see `TRIAGE_SCHEMA`):
- suspects: functions and files, each with its evidence path and a one-line templated "why";
- tests_to_run: tests linked to the suspects by TESTS, CO_CHANGED or IMPLEMENTS_HOOK edges,
  plus test frames quoted in the traceback, and the pytest command that runs them;
- recent_commits: commits that touched the suspects (authors are hashed in the store);
- co_change_warnings: files that usually change in the same commits as the suspects;
- past_fixes: past commits whose message is most similar to the issue (full-text + vector
  over commit messages), with the functions they modified: issue -> commit -> function.
  Evidence only; it does not change the ranking (docs/past_fix_memory_design.md).

Ranking is the frozen default (hybrid_mentions, `data/eval_config.json`). Traceback frames add
a seed bonus on top (D33, not part of the measured benchmark). No LLM anywhere: every "why"
is a template over the graph path.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bugtrail.ingest.ast_parser import is_test_file
from bugtrail.ingest.embed import DEFAULT_CACHE_DIR
from bugtrail.retrieval import Hit, file_ranking
from bugtrail.retrieval.mentions import extract_mentions
from bugtrail.retrieval.past_fixes import similar_commits
from bugtrail.tools import Toolbox

SCHEMA_VERSION = "bugtrail.triage/v1"
POOL = 30
TB_INNERMOST = 1.0  # the crash site: same weight as an exact function mention
TB_OTHER = 0.5  # other in-repo frames on the call stack
# Tuned on dev6 (data/test_selection_config.json) and measured once on the 150 (WP3, D40)
W_TESTS, W_HOOK, W_CO = 1.0, 0.0, 0.3
CHARS_PER_TOKEN = 4  # rough, conservative for JSON
K_PAST_FIXES = 3
MAX_MODIFIED_SHOWN = 5


class TriageInputError(Exception):
    """The input could not be read or fetched (exit code 3)."""


# ---------------------------------------------------------------- input


@dataclass
class Frame:
    path: str
    line: int
    func: str


_PY_FRAME = re.compile(r'File "([^"]+)", line (\d+), in ([\w<>.]+)')
_PYTEST_FRAME = re.compile(r"^\s*([\w./\\:-]+\.py):(\d+):(?: in ([\w<>.]+))?", re.M)


def parse_traceback(text: str) -> list[Frame]:
    """Frames of a Python traceback (`File "x.py", line 3, in f`) or of pytest's short form
    (`x.py:3: in f`), outermost first. Paths are normalised to forward slashes."""
    frames = [Frame(p, int(n), f) for p, n, f in _PY_FRAME.findall(text)]
    if not frames:
        frames = [Frame(p, int(n), f or "") for p, n, f in _PYTEST_FRAME.findall(text)]
    for fr in frames:
        fr.path = fr.path.replace("\\", "/")
    return frames


@dataclass
class Issue:
    text: str
    source: str = "text"  # text | file | github | stdin
    title: str = ""
    url: str = ""
    traceback: str = ""
    warnings: list[str] = field(default_factory=list)
    created_at: str = ""  # ISO 8601 when known: "past" fixes are the commits before it

    @property
    def full_text(self) -> str:
        return "\n\n".join(p for p in (self.title, self.text, self.traceback) if p)


GITHUB_ISSUE = re.compile(r"https?://github\.com/([\w.-]+)/([\w.-]+)/(?:issues|pull)/(\d+)")


def fetch_github_issue(
    url: str, cache_dir: Path | None = None, refresh: bool = False, timeout: float = 15
) -> Issue:
    """Title + body of a GitHub issue through the REST API, cached as JSON.

    Only the title, body, number, state and URL are kept (no user names). `GITHUB_TOKEN` is
    used when set (5,000 requests/hour instead of 60)."""
    m = GITHUB_ISSUE.match(url.strip())
    if not m:
        raise TriageInputError(f"not a GitHub issue URL: {url!r}")
    owner, repo, num = m.groups()
    cache = (cache_dir or DEFAULT_CACHE_DIR / "issues") / f"{owner}__{repo}__{num}.json"
    if cache.exists() and not refresh:
        data = json.loads(cache.read_text(encoding="utf-8"))
    else:
        api = f"https://api.github.com/repos/{owner}/{repo}/issues/{num}"
        req = urllib.request.Request(
            api, headers={"Accept": "application/vnd.github+json", "User-Agent": "bugtrail"}
        )
        if os.environ.get("GITHUB_TOKEN"):
            req.add_header("Authorization", f"Bearer {os.environ['GITHUB_TOKEN']}")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = json.load(resp)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            hint = " (rate limit? set GITHUB_TOKEN)" if "403" in str(e) else ""
            raise TriageInputError(f"cannot fetch {api}: {e}{hint}") from e
        data = {
            "owner": owner,
            "repo": repo,
            "number": int(num),
            "title": raw.get("title") or "",
            "body": raw.get("body") or "",
            "state": raw.get("state") or "",
            "html_url": raw.get("html_url") or url,
            "created_at": raw.get("created_at") or "",
        }
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(data, indent=1), encoding="utf-8")
    return Issue(
        text=data["body"],
        source="github",
        title=data["title"],
        url=data["html_url"],
        created_at=data.get("created_at", ""),
    )


# ---------------------------------------------------------------- graph queries

Q_FILES = "MATCH (fl:File) WHERE fl.repo = $repo RETURN fl.path AS path, fl.module AS module"

Q_FRAMES = """
UNWIND $frames AS fr
MATCH (fl:File {path: fr.file})-[:CONTAINS]->(fn:Function)
WHERE (fn.lineno <= fr.line AND fn.end_lineno >= fr.line) OR fn.name = fr.func
RETURN fr.i AS i, fn.qname AS qname, fn.file AS file, fn.name AS name, fn.lineno AS lineno,
       fn.end_lineno AS end_lineno, fn.is_test AS is_test
"""

Q_FN_INFO = """
UNWIND $qs AS q
MATCH (fl:File)-[:CONTAINS]->(f:Function {qname: q})
RETURN f.qname AS qname, f.lineno AS lineno, f.change_count AS change_count,
       f.last_modified AS last_modified, fl.module AS module
"""

Q_TESTS_DIRECT = """
UNWIND $qs AS q
MATCH (fl:File)-[:CONTAINS]->(t:Function)-[r:TESTS]->(f:Function {qname: q})
WHERE t.is_test = true
RETURN q AS suspect, t.qname AS test, t.file AS file, fl.module AS module,
       coalesce(r.confidence, 1.0) AS conf, 'TESTS' AS edge, 0 AS n, '' AS via
"""

Q_TESTS_CO = """
UNWIND $qs AS q
MATCH (f:Function {qname: q})-[r:CO_CHANGED]-(t:Function)<-[:CONTAINS]-(fl:File)
WHERE t.is_test = true
RETURN q AS suspect, t.qname AS test, t.file AS file, fl.module AS module,
       1.0 AS conf, 'CO_CHANGED' AS edge, coalesce(r.count, 1) AS n, '' AS via
"""

Q_TESTS_HOOK = """
UNWIND $qs AS q
MATCH (f:Function {qname: q})-[:IMPLEMENTS_HOOK]-(h:Function)
MATCH (fl:File)-[:CONTAINS]->(t:Function)-[r:TESTS]->(h)
WHERE t.is_test = true
RETURN q AS suspect, t.qname AS test, t.file AS file, fl.module AS module,
       coalesce(r.confidence, 1.0) AS conf, 'IMPLEMENTS_HOOK' AS edge, 0 AS n, h.qname AS via
"""

Q_TEST_MODULES = """
UNWIND $qs AS q
MATCH (fl:File)-[:CONTAINS]->(t:Function {qname: q})
RETURN t.qname AS test, t.file AS file, fl.module AS module
"""

Q_COMMITS = """
UNWIND $qs AS q
MATCH (c:Commit)-[:MODIFIED]->(f:Function {qname: q})
RETURN c.sha AS sha, c.date AS date, c.message AS message, c.author_hash AS author_hash,
       q AS qname
"""

Q_CO_FILES = """
UNWIND $qs AS q
MATCH (f:Function {qname: q})<-[:MODIFIED]-(c:Commit)-[:MODIFIED]->(g:Function)
WHERE g.file <> f.file
RETURN DISTINCT c.sha AS sha, g.file AS file, g.qname AS other
"""

Q_REPO = "MATCH (r:Repo) RETURN r.name AS name, r.url AS url, r.commit AS commit LIMIT 1"


# ---------------------------------------------------------------- triage


def _short(qname: str) -> str:
    """`requests.sessions.Session.send` -> `Session.send` (class + name when there is one)."""
    parts = qname.split("@")[0].split(".")
    if len(parts) >= 2 and parts[-2][:1].isupper():
        return ".".join(parts[-2:])
    return parts[-1]


def _shorts(qnames: list[str]) -> list[str]:
    """Short names, each once (`f`, `f@910` and `f@914` are nested defs of one method)."""
    return list(dict.fromkeys(_short(q) for q in qnames))


def why(path: list[str]) -> str:
    """One templated sentence from an evidence path (no LLM)."""
    if not path or len(path) < 3:
        return "ranked by the search"
    head, label = path[0], path[1]
    if head == "traceback":
        return f"in the traceback ({label})"
    if label.startswith("mentions"):
        named = label.removeprefix("mentions ").strip()
        if len(path) > 3 and path[3] == "CONTAINS":
            return f"the issue names {named}, the file that contains it"
        return f"the issue names {named}"
    ranks = dict(r.split("#", 1) for r in label.split("+") if "#" in r)
    if ranks:
        parts = []
        if "bm25" in ranks:
            parts.append(f"keyword #{ranks['bm25']}")
        if "vector" in ranks:
            parts.append(f"meaning #{ranks['vector']}")
        base = "matches the issue text (" + ", ".join(parts) + ")"
        if len(path) > 3:
            hops = [path[i] for i in range(3, len(path) - 1, 2)]
            base += f", then reached via {' + '.join(hops)} from {_short(path[2])}"
        return base
    return f"reached via {label}"


def pytest_node_id(qname: str, file: str, module: str | None) -> str:
    """`tests.test_x.TestA.test_b` in `tests/test_x.py` -> `tests/test_x.py::TestA::test_b`."""
    q = re.sub(r"@\d+", "", qname)
    rest = q[len(module) + 1 :] if module and q.startswith(module + ".") else q.rsplit(".", 1)[-1]
    return f"{file}::{rest.replace('.', '::')}"


def _rows(tb: Toolbox, q: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    return [r.data() for r in tb.conn.execute(q, params)]


def _file_keys(tb: Toolbox) -> dict[str, str]:
    """Suffix -> store path. A file is known by its repo path (`src/requests/api.py`) and by
    its import path (`requests/api.py`), which is what an installed package's traceback shows
    (`.../site-packages/requests/api.py`)."""
    keys: dict[str, str] = {}
    for r in _rows(tb, Q_FILES, {"repo": tb.repo}):
        keys[r["path"]] = r["path"]
        if r["module"]:
            mod = r["module"].replace(".", "/")
            imp = mod + "/__init__.py" if r["path"].endswith("__init__.py") else mod + ".py"
            keys.setdefault(imp, r["path"])
    return keys


def match_frame_file(frame_path: str, keys: dict[str, str]) -> str | None:
    """The store file a traceback path points to: the longest key the path ends with."""
    p = frame_path.replace("\\", "/")
    best = [k for k in keys if p == k or p.endswith("/" + k)]
    return keys[max(best, key=len)] if best else None


def _frame_seeds(tb: Toolbox, frames: list[Frame]) -> list[dict[str, Any]]:
    """Map traceback frames to functions of the store: the function whose line range holds the
    frame's line, preferring one whose name matches (line numbers may have drifted)."""
    if not frames:
        return []
    keys = _file_keys(tb)
    params = []
    for i, f in enumerate(frames):
        file = match_frame_file(f.path, keys)
        if file:
            params.append({"i": i, "file": file, "line": f.line, "func": f.func})
    if not params:
        return []
    rows = _rows(tb, Q_FRAMES, {"frames": params})
    out = []
    for i, fr in enumerate(frames):
        cands = [r for r in rows if r["i"] == i]
        in_range = [r for r in cands if r["lineno"] <= fr.line <= (r["end_lineno"] or 0)]
        named = [r for r in cands if r["name"] == fr.func.split(".")[-1]]

        def dist(r: dict[str, Any], line: int = fr.line) -> int:
            return 0 if r["lineno"] <= line <= (r["end_lineno"] or 0) else abs(r["lineno"] - line)

        # the name is stable, line numbers drift between the reporter's version and the
        # store's commit: a named function wins, the nearest one if the name repeats
        best = sorted(named, key=dist)[:1] or sorted(in_range, key=lambda r: -r["lineno"])[:1]
        if best:
            out.append({**best[0], "frame": fr})
    return out


def _suspects(
    tb: Toolbox, issue: Issue, frames: list[dict[str, Any]], k: int
) -> tuple[list[Hit], list[tuple[str, float]], dict[str, str]]:
    hits = {h.qname: h for h in tb.retriever().retrieve(issue.full_text, POOL)}
    prod_frames = [f for f in frames if not f["is_test"] and not is_test_file(f["file"])]
    in_tb: dict[str, str] = {}  # qname -> "api.py line 59": the frame that names it
    for j, f in enumerate(reversed(prod_frames)):  # innermost first
        if f["qname"] in in_tb:
            continue  # recursion or a repeated chained traceback: count each function once
        bonus = TB_INNERMOST if j == 0 else TB_OTHER
        fr: Frame = f["frame"]
        label = f"{fr.path.rsplit('/', 1)[-1]} line {fr.line}"
        in_tb[f["qname"]] = label + (", the innermost repo frame" if j == 0 else "")
        path = ["traceback", label, f["qname"]]
        h = hits.get(f["qname"])
        if h is None:
            hits[f["qname"]] = Hit(f["qname"], f["file"], bonus, path)
        else:
            if bonus >= h.score:
                h.evidence_path = path
            h.score += bonus
    ranked = sorted(hits.values(), key=lambda h: (-h.score, h.qname))
    files = file_ranking(ranked, tb.config.get("file_mode", "sum3"))
    return ranked[:k], files[:k], in_tb


@dataclass(frozen=True)
class TestWeights:
    """Edge weights for ranking tests from suspects (D35; measured in WP3)."""

    __test__ = False  # not a pytest class
    tests: float = W_TESTS
    hooks: float = W_HOOK
    co_changed: float = W_CO
    uniform: bool = False  # True: every suspect counts the same (gold functions have no order)
    # Post-hoc "specific tests" variant (D41, tuned on dev6 only, not measured on the 150).
    # All off by default, so the WP3 systems keep exactly their measured behaviour.
    hub_share: float = 0.0  # > 0: ignore suspects tested by more than this share of all tests
    specificity: float = 0.0  # TESTS score / (tests covering the suspect) ** specificity
    name_overlap: float = 0.0  # bonus x share of the test name's words found in the issue
    agg: str = "sum"  # "max": a test scores by its single best (most specific) suspect


# The product's tests to run (browser, CLI, bot): the D41 variant, chosen on dev6.
# data/test_selection_specific.json: hub=0.2|spec=0.5|name=0.5|sum ("max" tied on dev6)
SPECIFIC = TestWeights(hub_share=0.2, specificity=0.5, name_overlap=0.5, agg="sum")
K_TESTS = 5

Q_TEST_COUNTS = """
UNWIND $qs AS q
OPTIONAL MATCH (t:Function)-[:TESTS]->(f:Function {qname: q})
WHERE t.is_test = true
RETURN q AS qname, count(DISTINCT t) AS n
"""
Q_TEST_TOTAL = "MATCH (t:Function) WHERE t.repo = $repo AND t.is_test = true RETURN count(t) AS n"


def issue_words(text: str) -> set[str]:
    """Lower-case words of the issue (identifiers split), stop words and 1-2 letters dropped."""
    from bugtrail.ingest.ast_parser import split_identifier
    from bugtrail.retrieval.bm25 import STOP_WORDS

    words = set()
    for tok in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", text):
        words.update(split_identifier(tok))
    return {x for x in words if len(x) > 2 and x not in STOP_WORDS}


def test_name_words(test_qname: str) -> list[str]:
    """`tests.test_utils.TestX.test_get_auth_from_url` -> [get, auth, from, url]."""
    from bugtrail.ingest.ast_parser import split_identifier

    name = test_qname.rsplit(".", 1)[-1]
    return [x for x in dict.fromkeys(split_identifier(name)) if x not in ("test", "tests")]


def rank_tests(
    tb: Toolbox,
    suspects: list[Hit],
    frames: list[dict[str, Any]] | None = None,
    k: int = 8,
    w: TestWeights | None = None,
    issue_text: str = "",
) -> list[dict[str, Any]]:
    """Tests linked to the suspects through the graph, best first. A test's score sums,
    over suspects, 1/rank x edge weight (TESTS, IMPLEMENTS_HOOK, CO_CHANGED x min(1, n/3));
    test frames from a traceback come first. The D41 options (hub filter, specificity, max
    aggregation, name overlap with the issue) are off unless `w` turns them on."""
    w = w or TestWeights()
    frames = frames or []
    qs = [h.qname for h in suspects]
    rank = {q: i for i, q in enumerate(qs)}
    best: dict[str, dict[str, Any]] = {}
    n_tests: dict[str, int] = {}
    hubs: set[str] = set()
    if w.hub_share > 0 or w.specificity > 0:
        n_tests = {r["qname"]: r["n"] for r in _rows(tb, Q_TEST_COUNTS, {"qs": qs})}
    if w.hub_share > 0:
        total = (_rows(tb, Q_TEST_TOTAL, {"repo": tb.repo}) or [{"n": 0}])[0]["n"] or 1
        hubs = {q for q, n in n_tests.items() if n / total > w.hub_share}

    def offer(test: str, file: str, module: str | None, score: float, reason: str, **kw: Any):
        cur = best.get(test)
        if cur is None:
            best[test] = {
                "test": test,
                "file": file,
                "node_id": pytest_node_id(test, file, module),
                "score": score,
                "reason": reason,
                **kw,
            }
        else:
            if w.agg == "max":
                cur["score"] = max(cur["score"], score)
            else:
                cur["score"] += score  # several suspects point at it: it is a better pick
            if score > cur.get("_top", 0):
                cur.update(reason=reason, **kw)
        best[test]["_top"] = max(best[test].get("_top", 0), score)

    # tests quoted in the traceback: the failing test itself, run it first
    tb_tests = [f for f in frames if f["is_test"] or is_test_file(f["file"])]
    if tb_tests:
        mods = {
            r["test"]: r["module"]
            for r in _rows(tb, Q_TEST_MODULES, {"qs": [f["qname"] for f in tb_tests]})
        }
        for f in tb_tests:
            if f["is_test"]:
                offer(
                    f["qname"],
                    f["file"],
                    mods.get(f["qname"]),
                    10.0,
                    "in the traceback: the failing test",
                    edge="TRACEBACK",
                    suspect=None,
                )

    rows = []
    for q in (Q_TESTS_DIRECT, Q_TESTS_HOOK, Q_TESTS_CO):
        rows += _rows(tb, q, {"qs": qs})
    for r in rows:
        s = r["suspect"]
        if s in hubs:  # e.g. requests.api.request: almost every test calls it
            continue
        prio = 1.0 if w.uniform else 1.0 / (rank[s] + 1)
        name = f"`{_short(s)}` (suspect #{rank[s] + 1})"
        if r["edge"] == "TESTS":
            score, reason = w.tests * r["conf"] * prio, f"tests {name}"
            if w.specificity > 0:
                n = max(1, n_tests.get(s, 1))
                score /= n**w.specificity
                reason = f"tests {name}, one of {n} tests that cover it"
        elif r["edge"] == "IMPLEMENTS_HOOK":
            score = w.hooks * r["conf"] * prio
            reason = f"tests hook `{_short(r['via'])}`, which {name} implements or specifies"
        else:
            score = w.co_changed * min(1.0, r["n"] / 3) * prio
            reason = f"changed together with {name} in {r['n']} past commit(s)"
        if score <= 0:
            continue
        offer(r["test"], r["file"], r["module"], score, reason, edge=r["edge"], suspect=s)
    if w.name_overlap > 0 and issue_text:
        words = issue_words(issue_text)
        for t in best.values():
            if t.get("edge") == "TRACEBACK":
                continue
            tw = test_name_words(t["test"])
            shared = [x for x in tw if x in words]
            if shared:
                t["score"] += w.name_overlap * len(shared) / len(tw)
                t["reason"] += f"; name shares {', '.join(shared[:3])} with the issue"
    out = sorted(best.values(), key=lambda t: (-t["score"], t["test"]))[:k]
    for t in out:
        t.pop("_top", None)
        t["score"] = round(t["score"], 4)
    return out


def _recent_commits(tb: Toolbox, suspects: list[Hit], k: int) -> list[dict[str, Any]]:
    by_sha: dict[str, dict[str, Any]] = {}
    for r in _rows(tb, Q_COMMITS, {"qs": [h.qname for h in suspects]}):
        c = by_sha.setdefault(
            r["sha"],
            {
                "sha": r["sha"][:10],
                "date": str(r["date"] or "")[:10],
                "subject": (r["message"] or "").strip().splitlines()[0][:100]
                if r["message"]
                else "",
                "author_hash": r["author_hash"],
                "touches": [],
                "_date": str(r["date"] or ""),
            },
        )
        c["touches"].append(r["qname"])
    out = sorted(by_sha.values(), key=lambda c: c["_date"], reverse=True)[:k]
    for c in out:
        c.pop("_date")
        c["touches"] = sorted(set(c["touches"]))
    return out


def _subject(message: str | None) -> str:
    return (message or "").strip().splitlines()[0][:100] if (message or "").strip() else ""


def past_fixes(
    tb: Toolbox, text: str, suspects: list[str], k: int = K_PAST_FIXES, before: str = ""
) -> list[dict[str, Any]]:
    """Past commits whose message is most similar to the issue, and what they modified."""
    vector = tb.embedder.embed_query(text) if tb.embedder is not None else None
    out = []
    for c in similar_commits(tb.conn, tb.repo, text, k, vector=vector, before=before or None):
        fns = [q for q, _ in c.functions]
        out.append(
            {
                "sha": c.sha[:10],
                "date": c.date[:10],
                "subject": _subject(c.message),
                "refs": c.refs,
                "pr": c.pr,
                "similarity": round(c.score, 4),
                "ranks": c.ranks,
                "modified": fns[:MAX_MODIFIED_SHOWN],
                "modified_total": len(fns),
                "also_suspects": [q for q in fns if q in suspects],
            }
        )
    return out


def _co_change_warnings(tb: Toolbox, suspects: list[Hit], k: int) -> list[dict[str, Any]]:
    """Production files outside the suspects' files that changed in the same commits."""
    own = {h.file for h in suspects}
    qs = [h.qname for h in suspects]
    touched = {r["sha"] for r in _rows(tb, Q_COMMITS, {"qs": qs})}
    per_file: dict[str, dict[str, Any]] = {}
    for r in _rows(tb, Q_CO_FILES, {"qs": qs}):
        if r["file"] in own or is_test_file(r["file"]):
            continue
        e = per_file.setdefault(r["file"], {"shas": set(), "fns": {}})
        e["shas"].add(r["sha"])
        e["fns"][r["other"]] = e["fns"].get(r["other"], 0) + 1
    out = []
    for f, e in per_file.items():
        n = len(e["shas"])
        if n < 2:
            continue  # one shared commit is a coincidence, not a habit
        top = sorted(e["fns"].items(), key=lambda x: (-x[1], x[0]))[:2]
        out.append(
            {
                "file": f,
                "shared_commits": n,
                "of_commits": len(touched),
                "examples": [q for q, _ in top],
            }
        )
    out.sort(key=lambda w: (-w["shared_commits"], w["file"]))
    return out[:k]


def _mermaid(suspects: list[dict[str, Any]], tests: list[dict[str, Any]]) -> str:
    """Evidence graph: issue/traceback -> suspects (with the edge that ranked them), and the
    top tests pointing at the suspect they cover. Node ids are full names, labels short."""
    nodes: dict[str, tuple[str, str]] = {}  # full name -> (id, declaration)
    edges: list[str] = []
    shapes = {"start": '(["{}"])', "fn": '["{}"]', "file": '[("{}")]', "test": '[/"{}"/]'}

    def nid(name: str, kind: str) -> str:
        if name not in nodes:
            i = f"n{len(nodes)}"
            label = name if kind in ("start", "file") else _short(name)
            nodes[name] = (i, i + shapes[kind].format(label.replace('"', "'")))
        return nodes[name][0]

    def edge(a: str, b: str, label: str) -> None:
        # `#` starts an entity code in Mermaid: "bm25#1+vector#3" -> "bm25 1 + vector 3"
        clean = label.replace("|", "/").replace("`", "").replace("#", " ").replace("+", " + ")
        e = f'  {a} -->|"{clean}"| {b}'
        if e not in edges:
            edges.append(e)

    for s in suspects:
        p = s.get("evidence_path") or []
        if len(p) < 3:
            continue
        prev = nid({"query": "issue", "traceback": "traceback"}.get(p[0], p[0]), "start")
        for i in range(1, len(p) - 1, 2):
            dst = p[i + 1]
            kind = "file" if dst.endswith(".py") else "fn"
            label = p[i][2:] + " (reverse)" if p[i].startswith("<-") else p[i]
            cur = nid(dst, kind)
            edge(prev, cur, label)
            prev = cur
    for t in tests[:5]:
        if t.get("suspect"):
            edge(nid(t["test"], "test"), nid(t["suspect"], "fn"), t["edge"])
    return "\n".join(["flowchart LR"] + [f"  {d}" for _, d in nodes.values()] + edges)


def _next_actions(r: dict[str, Any]) -> list[str]:
    acts = []
    if r["suspects"]:
        s = r["suspects"][0]
        acts.append(f"Read {s['qname']} ({s['file']}:{s['line']}): {s['why']}.")
    if r["tests_to_run"]:
        acts.append(f"Run: {r['pytest_command']}")
    if r["recent_commits"]:
        c = r["recent_commits"][0]
        acts.append(f"Check the last change to the suspects: {c['sha']} {c['date']} {c['subject']}")
    if r["co_change_warnings"]:
        w = r["co_change_warnings"][0]
        acts.append(
            f"A fix may also need {w['file']}: it changed in {w['shared_commits']} of the "
            f"{w['of_commits']} commits that touched the suspects."
        )
    return acts


def triage(tb: Toolbox, issue: Issue, k: int = 5, k_tests: int = K_TESTS) -> dict[str, Any]:
    """The full triage result (schema `bugtrail.triage/v1`)."""
    t0 = time.perf_counter()
    if not issue.full_text.strip():
        raise TriageInputError("empty issue: give text, a GitHub issue URL or a traceback")
    repo = _rows(tb, Q_REPO, {})
    repo_row = repo[0] if repo else {"name": tb.repo, "url": "", "commit": ""}
    warnings = list(issue.warnings)
    m = GITHUB_ISSUE.match(issue.url or "")
    if m and repo_row.get("url"):
        want = f"github.com/{m.group(1)}/{m.group(2)}".lower()
        if want not in repo_row["url"].lower():
            warnings.append(
                f"the issue is from {m.group(1)}/{m.group(2)} but the store holds "
                f"{repo_row['url']}: results are unlikely to be useful"
            )

    frames = parse_traceback(issue.full_text)
    frame_fns = _frame_seeds(tb, frames)
    hits, files, in_tb = _suspects(tb, issue, frame_fns, k)
    info = {r["qname"]: r for r in _rows(tb, Q_FN_INFO, {"qs": [h.qname for h in hits]})}
    suspects = []
    for i, h in enumerate(hits, 1):
        fi = info.get(h.qname, {})
        reason = why(h.evidence_path)
        if h.qname in in_tb and h.evidence_path[:1] != ["traceback"]:
            reason += f"; also in the traceback ({in_tb[h.qname]})"
        suspects.append(
            {
                "rank": i,
                "qname": h.qname,
                "file": h.file,
                "line": fi.get("lineno"),
                "score": round(h.score, 4),
                "why": reason,
                "evidence": h.explain(),
                "evidence_path": h.evidence_path,
                "change_count": fi.get("change_count") or 0,
                "last_modified": str(fi.get("last_modified") or "")[:10] or None,
            }
        )
    tests = rank_tests(tb, hits, frame_fns, k_tests, w=SPECIFIC, issue_text=issue.full_text)
    node_ids = [t["node_id"] for t in tests]
    mentions = extract_mentions(issue.full_text)
    result: dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "repo": repo_row["name"],
        "repo_url": repo_row.get("url") or "",
        "store_commit": repo_row.get("commit") or "",
        "input": {
            "source": issue.source,
            "url": issue.url or None,
            "title": issue.title or None,
            "chars": len(issue.full_text),
            "traceback_frames": len(frames),
            "frames_in_repo": len(frame_fns),
            "mentions": (mentions.symbols + [p for p in mentions.paths if p.endswith(".py")])[:10],
            "created_at": issue.created_at or None,
        },
        "suspects": suspects,
        "files": [{"path": f, "score": round(s, 4)} for f, s in files],
        "tests_to_run": tests,
        "pytest_command": ("python -m pytest " + " ".join(node_ids)) if node_ids else "",
        "recent_commits": _recent_commits(tb, hits, 5),
        "co_change_warnings": _co_change_warnings(tb, hits, 5),
        "past_fixes": past_fixes(
            tb, issue.full_text, [h.qname for h in hits], before=issue.created_at
        ),
        "warnings": warnings,
    }
    result["mermaid"] = _mermaid(suspects, tests)
    result["next_actions"] = _next_actions(result)
    result["seconds"] = round(time.perf_counter() - t0, 3)
    result["truncated"] = False
    return result


# ---------------------------------------------------------------- budget


def estimate_tokens(obj: Any) -> int:
    text = obj if isinstance(obj, str) else json.dumps(obj, separators=(",", ":"))
    return -(-len(text) // CHARS_PER_TOKEN)


_LEVELS: list[dict[str, Any]] = [
    # (suspects, files, tests, commits, warnings, keep mermaid, keep path lists, keep next)
    {"s": 99, "f": 99, "t": 99, "c": 99, "w": 99, "p": 99, "mermaid": True, "paths": True},
    {"s": 99, "f": 99, "t": 99, "c": 99, "w": 99, "p": 99, "mermaid": False, "paths": True},
    {"s": 5, "f": 5, "t": 5, "c": 3, "w": 3, "p": 2, "mermaid": False, "paths": False},
    {"s": 3, "f": 3, "t": 3, "c": 1, "w": 1, "p": 1, "mermaid": False, "paths": False},
    {"s": 1, "f": 1, "t": 1, "c": 0, "w": 0, "p": 0, "mermaid": False, "paths": False},
]


def compact(result: dict[str, Any], budget_tokens: int) -> dict[str, Any]:
    """The largest version of `result` whose compact JSON fits `budget_tokens`
    (approximation: 4 characters per token). Drops the Mermaid graph first, then the path
    lists, then trims every list. `truncated` and `budget_tokens` say what happened."""
    for lvl in _LEVELS:
        r = dict(result)
        r["suspects"] = [dict(s) for s in result["suspects"][: lvl["s"]]]
        if not lvl["paths"]:
            for s in r["suspects"]:
                s.pop("evidence_path", None)
        r["files"] = result["files"][: lvl["f"]]
        r["tests_to_run"] = result["tests_to_run"][: lvl["t"]]
        r["recent_commits"] = result["recent_commits"][: lvl["c"]]
        r["co_change_warnings"] = result["co_change_warnings"][: lvl["w"]]
        r["past_fixes"] = result.get("past_fixes", [])[: lvl["p"]]
        if not lvl["mermaid"]:
            r.pop("mermaid", None)
        if lvl["t"] < len(result["tests_to_run"]):
            ids = [t["node_id"] for t in r["tests_to_run"]]
            r["pytest_command"] = ("python -m pytest " + " ".join(ids)) if ids else ""
        r["next_actions"] = _next_actions(r)
        r["truncated"] = lvl is not _LEVELS[0]
        r["budget_tokens"] = budget_tokens
        if estimate_tokens(r) <= budget_tokens:
            return r
    r["over_budget"] = True
    return r


# ---------------------------------------------------------------- text


def render_text(r: dict[str, Any]) -> str:
    """Plain ASCII report (safe on any Windows console code page)."""
    inp = r["input"]
    src = inp.get("url") or inp["source"]
    out = [f"BugTrail triage  repo={r['repo']}  input={src}  ({r['seconds']} s, no LLM)"]
    if inp.get("title"):
        out.append(f"issue: {inp['title']}")
    if inp["traceback_frames"]:
        out.append(f"traceback: {inp['traceback_frames']} frames, {inp['frames_in_repo']} in repo")
    for w in r["warnings"]:
        out.append(f"WARNING: {w}")
    out.append("\nNEXT ACTIONS")
    out += [f"  {i}. {a}" for i, a in enumerate(r["next_actions"], 1)] or ["  (none)"]
    out.append("\nSUSPECTS")
    for s in r["suspects"]:
        out.append(f"  {s['rank']}. {s['qname']}  ({s['file']}:{s['line']})")
        out.append(f"     why: {s['why']}")
        out.append(f"     path: {s['evidence']}")
    if not r["suspects"]:
        out.append("  (none found)")
    if r["files"]:
        out.append("\nFILES")
        out += [f"  {i}. {f['path']}" for i, f in enumerate(r["files"], 1)]
    out.append("\nTESTS TO RUN")
    for t in r["tests_to_run"]:
        out.append(f"  - {t['node_id']}")
        out.append(f"      {t['reason']}")
    if not r["tests_to_run"]:
        out.append("  (no linked tests in the graph)")
    if r["recent_commits"]:
        out.append("\nRECENT COMMITS ON THE SUSPECTS")
        for c in r["recent_commits"]:
            touched = ", ".join(_short(q) for q in c["touches"][:3])
            out.append(f"  {c['sha']} {c['date']} {c['subject']}  [{touched}]")
    if r["co_change_warnings"]:
        out.append("\nUSUALLY CHANGES WITH THESE")
        for w in r["co_change_warnings"]:
            ex = ", ".join(_short(q) for q in w["examples"])
            out.append(
                f"  {w['file']}: {w['shared_commits']} of {w['of_commits']} commits (e.g. {ex})"
            )
    if r.get("past_fixes"):
        out.append("\nSIMILAR PAST FIXES (similar commit message: evidence, not a cause)")
        for c in r["past_fixes"]:
            refs = " ".join(f"#{n}" for n in c["refs"])
            out.append(f"  {c['sha']} {c['date']} {c['subject']}" + (f"  [{refs}]" if refs else ""))
            if c["modified"]:
                more = c["modified_total"] - len(c["modified"])
                fns = ", ".join(_shorts(c["modified"])) + (f" +{more}" if more else "")
                out.append(f"      issue -> {c['sha'][:8]} -> MODIFIED {fns}")
    if r.get("truncated"):
        out.append(f"\n(compacted to fit ~{r.get('budget_tokens')} tokens)")
    return "\n".join(out)


_ZWSP = "\u200b"  # zero-width space: invisible, but it stops GitHub's autolinking


def _md(s: str) -> str:
    """Safe inside a Markdown table cell or list item: no pipes, no HTML, and nothing GitHub
    would turn into a notification or a cross-reference. `@user` would notify someone;
    `#3`, `GH-3` and github.com issue URLs would link old issues and add a "mentioned this"
    event to each of them (ranks like "keyword #3" and commit subjects like "(#7431)" are
    everywhere in a triage)."""
    s = str(s).replace("|", "\\|").replace("<", "&lt;").replace(">", "&gt;")
    s = s.replace("@", "@" + _ZWSP).replace("#", "#" + _ZWSP)
    return s.replace("GH-", "GH" + _ZWSP + "-").replace("github.com", "github" + _ZWSP + ".com")


def render_markdown(r: dict[str, Any]) -> str:
    """A GitHub issue comment (the Action bot). Only graph data is rendered, never the issue
    text, so nothing a reporter writes is echoed back."""
    out = ["### BugTrail triage", ""]
    sha = (r.get("store_commit") or "")[:10]
    out.append(
        f"_Graph of `{_md(r['repo'])}` at `{sha}`, {r['seconds']} s, no LLM. "
        "Suggestions to start from, not a diagnosis._"
    )
    if r["input"]["traceback_frames"]:
        out.append(
            f"_Traceback: {r['input']['traceback_frames']} frames, "
            f"{r['input']['frames_in_repo']} in this repo._"
        )
    for w in r["warnings"]:
        out.append(f"> **Warning:** {_md(w)}")
    out += ["", "**Next actions**", ""]
    out += [f"{i}. {_md(a)}" for i, a in enumerate(r["next_actions"], 1)] or ["_none_"]
    out += ["", "**Suspects**", "", "| # | Function | Where | Why |", "|---|---|---|---|"]
    for s in r["suspects"]:
        out.append(
            f"| {s['rank']} | `{_md(s['qname'])}` | `{_md(s['file'])}:{s['line']}` | "
            f"{_md(s['why'])} |"
        )
    if r["tests_to_run"]:
        out += ["", "**Tests to run**", "", "```bash", r["pytest_command"], "```", ""]
        out += [f"- `{_md(t['node_id'])}`: {_md(t['reason'])}" for t in r["tests_to_run"]]
    if r["co_change_warnings"]:
        out += ["", "**Usually changes with these**", ""]
        for w in r["co_change_warnings"]:
            ex = ", ".join(f"`{_md(_short(q))}`" for q in w["examples"])
            out.append(
                f"- `{_md(w['file'])}`: {w['shared_commits']} of {w['of_commits']} commits "
                f"(e.g. {ex})"
            )
    if r.get("past_fixes"):
        out += ["", "<details><summary>Similar past fixes</summary>", ""]
        out += ["_Past commits with the most similar message, and what they changed._", ""]
        for c in r["past_fixes"]:
            fns = ", ".join(f"`{_md(n)}`" for n in _shorts(c["modified"])) or "_no function_"
            out.append(f"- `{c['sha']}` {c['date']} {_md(c['subject'])} → {fns}")
        out += ["", "</details>"]
    if r["recent_commits"]:
        out += ["", "<details><summary>Recent commits on the suspects</summary>", ""]
        out += [f"- `{c['sha']}` {c['date']} {_md(c['subject'])}" for c in r["recent_commits"]]
        out += ["", "</details>"]
    if r.get("mermaid"):
        out += [
            "",
            "<details><summary>Evidence graph</summary>",
            "",
            "```mermaid",
            r["mermaid"],
            "```",
            "",
            "</details>",
        ]
    out += [
        "",
        "<sub>[BugTrail](https://github.com/zz75da/bugtrail): report-time triage on a "
        "Relate graph (code, tests, git history).</sub>",
    ]
    return "\n".join(out)


# ---------------------------------------------------------------- schema

_STR, _INT, _NUM, _BOOL = (
    {"type": "string"},
    {"type": "integer"},
    {"type": "number"},
    {"type": "boolean"},
)
_NSTR = {"type": ["string", "null"]}

TRIAGE_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": SCHEMA_VERSION,
    "title": "BugTrail triage result",
    "type": "object",
    "required": [
        "schema",
        "repo",
        "input",
        "suspects",
        "files",
        "tests_to_run",
        "pytest_command",
        "recent_commits",
        "co_change_warnings",
        "warnings",
        "next_actions",
        "seconds",
        "truncated",
    ],
    "properties": {
        "schema": {"const": SCHEMA_VERSION},
        "repo": _STR,
        "repo_url": _STR,
        "store_commit": _STR,
        "input": {
            "type": "object",
            "required": ["source", "chars", "traceback_frames", "frames_in_repo"],
            "properties": {
                "source": {"enum": ["text", "file", "github", "stdin"]},
                "url": _NSTR,
                "title": _NSTR,
                "chars": _INT,
                "traceback_frames": _INT,
                "frames_in_repo": _INT,
                "mentions": {"type": "array", "items": _STR},
                "created_at": _NSTR,
            },
        },
        "suspects": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["rank", "qname", "file", "score", "why", "evidence"],
                "properties": {
                    "rank": _INT,
                    "qname": _STR,
                    "file": _STR,
                    "line": {"type": ["integer", "null"]},
                    "score": _NUM,
                    "why": _STR,
                    "evidence": _STR,
                    "evidence_path": {"type": "array", "items": _STR},
                    "change_count": _INT,
                    "last_modified": _NSTR,
                },
            },
        },
        "files": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["path", "score"],
                "properties": {"path": _STR, "score": _NUM},
            },
        },
        "tests_to_run": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["test", "file", "node_id", "reason", "edge"],
                "properties": {
                    "test": _STR,
                    "file": _STR,
                    "node_id": _STR,
                    "score": _NUM,
                    "reason": _STR,
                    "edge": {"enum": ["TESTS", "CO_CHANGED", "IMPLEMENTS_HOOK", "TRACEBACK"]},
                    "suspect": _NSTR,
                },
            },
        },
        "pytest_command": _STR,
        "recent_commits": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["sha", "date", "subject", "touches"],
                "properties": {
                    "sha": _STR,
                    "date": _STR,
                    "subject": _STR,
                    "author_hash": _NSTR,
                    "touches": {"type": "array", "items": _STR},
                },
            },
        },
        "co_change_warnings": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["file", "shared_commits", "of_commits"],
                "properties": {
                    "file": _STR,
                    "shared_commits": _INT,
                    "of_commits": _INT,
                    "examples": {"type": "array", "items": _STR},
                },
            },
        },
        "past_fixes": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["sha", "date", "subject", "similarity", "modified"],
                "properties": {
                    "sha": _STR,
                    "date": _STR,
                    "subject": _STR,
                    "refs": {"type": "array", "items": _INT},
                    "pr": {"type": ["integer", "null"]},
                    "similarity": _NUM,
                    "ranks": {"type": "array", "items": _STR},
                    "modified": {"type": "array", "items": _STR},
                    "modified_total": _INT,
                    "also_suspects": {"type": "array", "items": _STR},
                },
            },
        },
        "warnings": {"type": "array", "items": _STR},
        "next_actions": {"type": "array", "items": _STR},
        "mermaid": _STR,
        "seconds": _NUM,
        "truncated": _BOOL,
        "budget_tokens": _INT,
        "over_budget": _BOOL,
    },
}
