# Demo video script (≤ 2:00)

Final cut: 1:59 (118.6 s). Problem first, then five scenes: psf__requests-1768, psf__requests-2153, the Benchmark tab,
the bot comment, Claude Code.

> **Superseded 2026-12-11** as the submitted video by a shorter second cut (1:50,
> <https://www.youtube.com/watch?v=r5ObL7MrFic>): eight scenes, one caption each, same footage sources and the same
> facts (90% [85, 95], strict 75%, past fixes as a hint). This script still describes the first cut,
> <https://www.youtube.com/watch?v=ubrMLwkIJhk>, which stays online.

- Own footage only, no third-party music.
- Upload to YouTube (public or unlisted).
- Record at 1440×900, light theme for the browser.
- **Captions are burned in** (see the end), so the video works muted. The voice-over says the
  same thing as the caption, a little longer.

## Before recording

- Browser demo open: the Pages URL, or `uv run python -m http.server 8080 --directory web` and
  <http://localhost:8080/?theme=light&idle>.
- Claude Code open in the clone, with both MCP servers approved (`/mcp` shows `bugtrail` and
  `relate`). Ask one throwaway question first, so the servers are warm.
- The bot's comment open in a tab: <https://github.com/zz75da/requests/issues/3> (text of
  psf/requests issue 6643; issue 4 is the redirect demo). Fork issues 1 and 2 no longer
  exist (deleted on 2026-12-07, see D44).
  Fallback: the browser's **Bot comment** tab shows the same markdown.
- Notifications off. Use a browser profile and terminal prompt with no personal data.

## Shots

| Time | Shot | Burned-in caption | Voice-over |
|---|---|---|---|
| 0:00–0:14 | **The problem.** A GitHub issue page: psf/requests #2045, "Uncaught socket.timeout during post", with its traceback. Slow scroll. | A bug report arrives. Nobody can reproduce it yet. Where do you start reading? | "A bug report arrives. Nobody has reproduced it yet. On a codebase you don't know, where do you start reading, and has this been fixed before? Crash-time tools need a failing run. BugTrail starts from the report." |
| 0:14–0:21 | Title card (6.9 s): **BugTrail starts from the bug report.** Under it: "Code, tests and git history in one Relate store. No LLM. 0 €." | BugTrail starts from the bug report | "BugTrail: code, tests and git history in one Relate graph, searched from the issue text." |
| 0:21–0:41 | **Scene 1: psf__requests-1768.** Browser, click **Auth from URL**. Suspects fill in. The green "Where the real fix was: #1" bar appears and the evidence path animates in the graph. Click the suspect's node: the next_hop drawer opens. | Relate runs in the browser (WebAssembly). The real fix is suspect #1, with the path that explains why. | "Paste an issue. Relate runs right here, in WebAssembly. One Cypher statement fuses full-text and vector search, then looks up what the issue names. The real fix, `get_auth_from_url`, is suspect one, and the graph shows why. Click a node and you can only walk the edges the store really has." |
| 0:41–1:06 | **Scene 2: psf__requests-2153.** Click **Socket timeout (past fix)**: red bar, the fix is not in the top 5. Scroll to **Similar past fixes**: "Handle socket errors in iter_content" → MODIFIED → `Response.iter_content`, with the "changed the fixed function" badge. Hold on the line "when the fix PR was opened". | Search misses this one. A similar earlier commit changed the very function the fix changed. | "Here search misses. But the repo's history has a commit with a similar message, made while this issue was open, that changed `iter_content`: exactly the function the final fix changed. Past fixes come from full-text and vector indexes over commit messages. Measured as a ranking signal, they were a hint, not a result, so they're shown as evidence and never re-rank." |
| 1:06–1:28 | **Scene 3: the Benchmark tab.** The note with both figures. Filter **Misses** and scroll. | 150 real SWE-bench issues, pre-registered. At least one fixed file in the top 5: 90%. All fixed files: 75%. | "I measured it on 150 real SWE-bench issues, pre-registered, with one frozen run. For 90 percent of them, at least one file the fix changed is in the top five. For 75 percent, all of them are. The misses are listed, and so is what didn't work: graph edges explain results, they don't re-rank them." |
| 1:28–1:38 | **Scene 4: the bot comment.** The GitHub Action's comment on the fork's issue: suspects, the pytest command, files that change with them, similar past fixes. | As a GitHub Action, it comments on new issues. No LLM, no secrets. | "As a GitHub Action, it comments on every new issue: suspects, tests to run, files that usually change with them. No LLM and no secrets." |
| 1:38–1:52 | **Scene 5: Claude Code.** Type: "Triage https://github.com/psf/requests/issues/6643 with bugtrail, then use next_hop from the top suspect and keep walking the graph until you reach the function that builds the request URL. Answer in 6 short lines: top suspects, the path you walked, the likely root cause and the fix." Waiting part sped up 3×, answer at normal speed, last frame held 4 s (about 14 s, answer on screen about 9.5 s). | Claude Code over MCP: triage finds suspects, next_hop walks the Relate graph from the top suspect to HTTPAdapter.request_url, the function the real fix changed. | "Coding agents get the same through MCP. Triage finds the suspects; next_hop walks the Relate graph from the top suspect to request_url, exactly where the maintainers fixed this bug." |
| 1:52–1:59 | End card (6.5 s), same style as the title card: **BugTrail**; "Before anyone can reproduce a bug, it tells you where to look, and shows you why."; "Try it in your browser" with **zz75da.github.io/bugtrail** as the largest line (about 55 px high at 1080p); "Code: github.com/zz75da/bugtrail"; "Built with Relate · Relate by Neo4j Hackathon 2026 · Apache-2.0". 6.5 s rather than 5 so the 16-word line isn't rushed. | Before anyone can reproduce a bug, BugTrail tells you where to look, and shows you why. | "Before anyone can reproduce a bug, BugTrail tells you where to look, and shows you why." |

## Burning in the captions

Write the captions as `captions.srt`, using the times above. Then:

```powershell
ffmpeg -i raw.mp4 -vf "subtitles=captions.srt:force_style='FontName=Inter,FontSize=22,PrimaryColour=&H00FFFFFF,BackColour=&H99000000,BorderStyle=4,MarginV=28'" -c:a copy bugtrail_demo_final.mp4
```

The same command works on macOS/Linux. On Windows, ffmpeg is available via `winget install
Gyan.FFmpeg`. Keep each caption to two lines at most.

## Checks before upload

- Duration ≤ 2:00 (YouTube shows it).
- No personal data on screen: terminal prompt, browser profile, notifications.
- The numbers spoken and captioned match the README: 90% [85, 95] and 75% [67, 81].
- For 2153, say "a commit made while the issue was open", never "before the issue" or
  "six days before the report". The issue (#2045) was filed on 2014-05-16. SWE-bench's date
  (2014-07-30) is the fix PR's.
- Never say "past fixes improve ranking": the pre-registered test was not significant
  (Holm p = 0.58).
- No names of other hackathon entries.
- Scene 5 never says the demo graph "contains the fix" or "predates the fix" (D45). The
  graph has the 2024 fix commit (60389df6), but a 2026 upstream change (fd628095, "Preserve
  leading slashes in request path_url") removed the guard, so the indexed `request_url` has
  none, as Claude says in the take. The caption only claims what the take shows: the walk
  reaches `HTTPAdapter.request_url`, the function the fix changed.
