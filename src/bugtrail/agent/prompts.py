"""Prompts and output schemas for the two LLM decisions: analyze the issue, judge evidence."""

from __future__ import annotations

ISSUE_CHARS = 2000

ANALYZE_SYSTEM = (
    "You help localize bugs in the Python repository '{repo}'. You read an issue and say "
    "which code is likely involved. Answer with JSON only."
)
ANALYZE_USER = """Issue:
{issue}

Files a search engine ranked first for this issue (may be wrong):
{files}

Return JSON with:
- "symbols": up to 6 Python identifiers likely changed by the fix: functions, methods or
  classes, as they would be written in code (e.g. "parse_url", "Session.request").
- "keywords": up to 6 short phrases (2-5 words) describing the code that implements the
  behaviour (what the code does, not the symptom)."""

ANALYZE_SCHEMA = {
    "type": "object",
    "properties": {
        "symbols": {"type": "array", "items": {"type": "string"}, "maxItems": 6},
        "keywords": {"type": "array", "items": {"type": "string"}, "maxItems": 6},
    },
    "required": ["symbols", "keywords"],
}

JUDGE_SYSTEM = (
    "You review evidence to localize a bug in the Python repository '{repo}'. Each candidate "
    "is a function with its signature, docstring, first lines and graph neighbours. Answer "
    "with JSON only."
)
JUDGE_USER = """Issue:
{issue}

Candidates:
{candidates}

Return JSON with:
- "ranking": numbers of the candidates most likely to need a change to fix this issue,
  most likely first, at most 10. Leave out candidates that are clearly unrelated.
- "followup": if none of the candidates looks right, one short search query (2-6 words)
  for the code to look at next; otherwise "".{followup_note}"""

JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "ranking": {"type": "array", "items": {"type": "integer"}, "maxItems": 10},
        "followup": {"type": "string"},
    },
    "required": ["ranking", "followup"],
}


def clip_issue(text: str) -> str:
    text = text.strip()
    return text if len(text) <= ISSUE_CHARS else text[:ISSUE_CHARS] + " [...]"
