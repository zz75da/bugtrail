# Demo video script (≤ 2 minutes)

Own footage only, no third-party music. Upload to YouTube (public or unlisted). Record at
1440×900 in the light theme for the browser parts. The voice-over is below each shot; the
times are targets.

## Before recording

- Browser demo open: GitHub Pages URL, or `uv run python -m http.server 8080 --directory web`
  and <http://localhost:8080/?theme=light&idle>.
- A terminal in the clone (PowerShell, font size 16+), with the embedding model warm:
  run `uv run bugtrail triage --issue-file data/demo_issue.md` once.
- Claude Code open in the clone, the two MCP servers approved (`/mcp` shows `bugtrail` and
  `relate`).
- The bot's comment on the fork's issue (Needs Zobir: fork + 2 issues), open in a tab.

## Shots

| Time | Shot | Voice-over |
|---|---|---|
| 0:00–0:10 | Title card: "BugTrail starts from the bug report." Then a GitHub issue page. | "Bug reports arrive before anyone can reproduce them. Where do you start reading?" |
| 0:10–0:35 | Browser, sample **Auth from URL** (psf__requests-1768). Click it: suspects fill in, the evidence path animates, the green "Where the real fix was: ranked #1" bar. | "Paste an issue. Relate runs in your browser, as WebAssembly. One Cypher statement fuses full-text and vector search, then exact lookups of what the issue names. The real fix, `get_auth_from_url`, is suspect number one, with the path that explains why." |
| 0:35–0:55 | Sample **Socket timeout** (psf__requests-2153). Suspects: the fix is *not* in the top 5 (red bar). Scroll to **Similar past fixes**: "Handle socket errors in iter_content", path issue → commit → MODIFIED → `Response.iter_content`, with the "changed the fixed function" badge. | "Search misses this one. But the repo has been here before: a commit from six days earlier, with a similar message, changed `iter_content`, exactly the function the real fix changed. Past fixes come from Relate full-text and vector indexes over commit messages, cut at the issue's date." |
| 0:55–1:10 | Click a node in the graph: the next_hop drawer. Then the **Under the hood** tab: the Cypher statements with rows and timings. | "Every node can be walked: next_hop only offers edges the store really has. And every query that ran is right here." |
| 1:10–1:25 | Claude Code: "Triage https://github.com/psf/requests/issues/6643 with bugtrail, then use next_hop from the top suspect." Show the tool calls and the answer. | "Coding agents get the same through MCP: BugTrail's tools and Relate's own read-only server, on the same single-file store." |
| 1:25–1:35 | The bot comment on the fork's issue (or the browser's **Bot comment** tab). | "And as a GitHub Action, it comments on new issues: suspects, tests to run, files that change with them. No LLM, no secrets." |
| 1:35–1:55 | **Benchmark** tab: the headline, then filter "misses". | "We measured it on 150 real SWE-bench issues, pre-registered. At least one fixed file is in the top 5 for 90% of them; all fixed files for 75%. Misses are listed too, and so is what didn't work: graph edges explain results, they don't re-rank them." |
| 1:55–2:00 | End card: repo URL, "Relate by Neo4j Hackathon". | "BugTrail. From the bug report, to where to look." |

## Checks before upload

- Duration ≤ 2:00 (YouTube shows it).
- No personal data on screen (terminal prompt, browser profile, notifications off).
- The numbers said out loud match the README (90% [85, 95], 75% [67, 81]).
- If the past-fix result is null, keep the psf__requests-2153 shot but say "a case where", never
  "past fixes improve ranking".
