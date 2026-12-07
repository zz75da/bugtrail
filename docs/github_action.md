# BugTrail triage bot (GitHub Action)

When an issue is opened, the bot indexes the repository at HEAD (code, tests, git
history) into a Relate graph and comments with:

- **Next actions**, templated from the graph (no LLM);
- **Suspects**: functions with their file/line and why they rank (search hit, mention,
  traceback frame, graph edge);
- **Tests to run**, as a ready `pytest` command;
- **Files that usually change with them** (git co-change);
- **Similar past fixes**: past commits whose message is most like the issue, and the
  functions they changed;
- recent commits on the suspects and a Mermaid evidence graph (collapsed).

It never notifies or cross-references anyone: `@`, `#N`, `GH-N` and github.com URLs in
the comment text are neutralised with a zero-width space.

It is a starting point for a maintainer, not a diagnosis. It costs 0 €: no LLM, no API
key, no secret beyond the workflow's own `GITHUB_TOKEN`. It works for Python projects.

A real comment, on [issue 3 of a fork of psf/requests](https://github.com/zz75da/requests/issues/3)
with the text of psf/requests issue 6643 (run on 2026-12-07: 44 s for the whole job, 0.6 s
for the triage itself):

![BugTrail's comment on an issue in a fork of psf/requests](img/bot_comment_1.png)

## Use it on your repository

Add `.github/workflows/bugtrail-triage.yml`:

```yaml
name: BugTrail triage
on:
  issues:
    types: [opened, reopened]
permissions:
  contents: read
  issues: write
jobs:
  triage:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0   # git history feeds the CO_CHANGED and MODIFIED edges
      - uses: zz75da/bugtrail/action@main
```

Inputs (all optional):

| Input | Default | Meaning |
|---|---|---|
| `issue-number` | the triggering issue | Issue to triage |
| `repo-path` | `.` | Checkout to index (needs full history) |
| `embed` | `true` | Vector search too (CPU model, ~70 MB, cached); `false` = BM25 + graph only |
| `comment` | `true` | `false` writes the comment to the job summary only (dry run) |
| `token` | `github.token` | Token used to comment |

Try it without commenting first: set `comment: "false"` and read the job summary.

### While the BugTrail repository is private

`uses: zz75da/bugtrail/action@main` needs a public BugTrail repository. A fork of a public
project (such as psf/requests) is public, and it can't load an action from a private
repository.

Until BugTrail is public, check BugTrail out with a read-only token and use the action
from a local path. The project goes into its own folder (`target/`), because the indexer
reads every `.py` file under the folder it's given.

```yaml
name: BugTrail triage
on:
  issues:
    types: [opened, reopened]
permissions:
  contents: read
  issues: write
jobs:
  triage:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          path: target
          fetch-depth: 0   # git history feeds the CO_CHANGED and MODIFIED edges
      - uses: actions/checkout@v4
        with:
          repository: zz75da/bugtrail
          token: ${{ secrets.BUGTRAIL_REPO_TOKEN }}
          path: bugtrail-src
      - uses: ./bugtrail-src/action
        with:
          repo-path: target
```

`BUGTRAIL_REPO_TOKEN` is a fine-grained personal access token with these settings:

- repository access: only `zz75da/bugtrail`;
- permissions: Contents read-only;
- a short expiry.

Once BugTrail is public, switch to the short workflow above. Delete the secret, and revoke
the token itself in GitHub settings: deleting the secret alone leaves the token valid.

## Cost and speed

On psf/requests (local measurement, a 2.3 MB store): indexing takes ~45 s, of which
~33 s is git history; triage takes under a second once the model is loaded. The store is
cached per commit, so issues opened before the next push reuse it.

## Security

- The issue title and body are untrusted input. They reach the script through
  environment variables, never through `${{ }}` inside `run:`, so a crafted title can't
  inject shell commands.
- The comment renders graph data only: names, paths and commit subjects from your own
  repository, escaped (no table-breaking pipes, no HTML, no `@` mentions). The issue text
  is never echoed back.
- Permissions: `contents: read` and `issues: write`.

## Limits

- Python only (the indexer parses Python ASTs).
- The ranking is measured on SWE-bench-style issues (see [results.md](results.md));
  traceback-frame seeding (D33) is **not** measured.
- Big repositories take longer to index on the first run of each commit.

## Run the same thing locally

```powershell
uv run bugtrail index path\to\repo --db data\repo.rl --name repo --url https://github.com/you/repo
uv run bugtrail triage --issue-file issue.md --db data\repo.rl --format markdown
```

(macOS/Linux: same commands with `/` in paths.)
