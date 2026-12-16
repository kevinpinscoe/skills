---
name: review-bundle
category: project
description: Build one Markdown review bundle for an external AI reviewer — a fresh YouTrack issue export plus full or incremental exports of the issue's pull requests — tracking what was last exported so later runs send only the changes; start it on "/review-bundle".
disable-model-invocation: true
---

# Review bundle

> Build one Markdown file for an external AI reviewer (ChatGPT, for example): a fresh export of
> the YouTrack issue this session is working, plus each of its pull requests, exported in full
> the first time and as a diff since the last export after that.

## Prerequisites

- The **presented-paths Stop hook** installed on this host (`~/ai/hooks/presented-paths/`): it
  logs the pull request URLs each reply reports, which is how this skill finds the session's
  pull requests. Check with `python3 -I ~/ai/hooks/presented-paths/install.py status`.
- `yt-export`, `prgather`, `prdiff` and `gather` (1.2.0 or later, `--non-interactive`) on
  `PATH`, all from `~/private-tools`. Forge reads go through the installed `prdiff`'s own API
  layer, so whatever `prgather`/`prdiff` can read, this can.
- This runs **inside** the Claude Code session whose issue and pull requests it bundles. Its
  `run.sh` only explains that.

## Parameters

| Name     | Description                                                              | Default                                         |
| -------- | ------------------------------------------------------------------------ | ----------------------------------------------- |
| `KEY`    | YouTrack issue the bundle is for (`/review-bundle AI-123`)               | The issue this session is working now; else ask |
| `full`   | `/review-bundle full`: complete export of every pull request, ignoring what was exported before | Off: incremental where possible |
| PR URLs  | Pull request URLs typed after the command are added and treated as the issue's (`--include`) | None                       |

## Instructions

This is one invocation. Do not ask Kevin to approve a plan, and ask nothing at all when the
issue and its pull requests are clear. The only questions are the issue (step 2), a missing
session log (step 4) and a pull request that cannot be placed (step 5).

1. **Session id.** `printenv CLAUDE_CODE_SESSION_ID`. It must be a UUID; if not, say the session
   cannot be identified and stop. Never guess one or use another session's.

2. **Issue key.** A key typed after the command wins. Otherwise use the YouTrack issue this
   session is working **now**: the one whose work was most recently started in this conversation
   and not since stopped for a switch, or this session's `Ticket:` line in the repository's
   `CHECKPOINT.md` lane. If there is none, or more than one could be meant, ask with
   `AskUserQuestion` (header `Issue`), offering each key this session has worked; Kevin can type
   another under Other.

3. **Run it.** Add `--full` when Kevin typed `full`, and `--include <url>` for each pull request
   URL he typed:

   ```bash
   python3 -I ~/.claude/skills/review-bundle/review_bundle.py run --session <SESSION_ID> --key <KEY>
   ```

   It prints one JSON object. Its exit status decides the next step.

4. **Exit 3 with `confirm` — no session log.** The presented-paths log for this session does not
   exist (`confirm.log`), so its pull requests cannot be found automatically. Do not proceed on
   your own. Ask with `AskUserQuestion`, header `No PR log`, saying that pull requests will not
   be discovered and the bundle will say so: options `Proceed` — "bundle the issue plus only the
   pull requests I name" — and `Stop` — "write nothing". Kevin can type pull request URLs under
   Other. On `Proceed` (or URLs), run step 3 again with `--without-session-log` and an
   `--include <url>` for each URL named; on `Stop`, stop. The bundle's title then ends
   `— PR discovery unavailable` and its manifest carries the warning; say that in the report.

5. **Exit 3 with `decisions` — a pull request cannot be placed.** `decisions` lists each one with `url`,
   `reason`, `title` and `branch`. Ask in one `AskUserQuestion` call (at most 4 questions; more in
   a second call), header `PR <n>`, naming the full URL and the reason: options `Include` —
   "treat it as part of <KEY>" — and `Leave out` — "not part of this bundle". Then run step 3
   again with `--include <url>` or `--exclude <url>` for every answer.

6. **Exit 2 — nothing was written.** Show `error` as it is. Nothing was exported to a bundle and
   no baseline changed. If the error names a kept staging directory, give its path. Stop.

7. **Exit 0 or 1 — a bundle was written.** Verify `output` with `test -e` in this same turn,
   then report:
   - the bundle as its verified `~/` path, and `bundle_id`;
   - when `pr_discovery` is `unavailable (confirmed)`, first and plainly: pull requests were
     not discovered automatically, so the bundle holds only those Kevin named;
   - for exit 1, first and plainly: **the bundle is INCOMPLETE** (its name ends
     `-INCOMPLETE.md`), it is not complete review material, and no export baseline was advanced,
     so the next run exports the same changes again;
   - one line per entry in `prs`: its URL and outcome — `full` (with `note`, e.g. first export,
     forced, or the rebase/force-push fallback), `incremental` (previous → current head, and
     `detail`), `unchanged`, `skipped` (merged or closed) or `failed` (with `note`);
   - every item in `problems`, `excluded` (pull requests left out as another issue's) and
     `notes`;
   - `state_note` when `state_advanced` is false on a complete bundle.

   Do not report a path that `test -e` did not confirm. Do not change the issue's `Status`, and
   do not merge, close, approve or modify any pull request.

## Success Criteria

- `review_bundle.py run` exited 0 and the reported `~/tmp/review-<KEY>-<YYYY-MM-DD-HH-MM-SS>.md`
  exists; or it exited 1 and Kevin was told the bundle is incomplete and why; or it exited 2 and
  he was shown the error.
- Kevin was asked only about issues or pull requests that could not be determined.
- Every pull request's outcome, and every omission or failure, is in the report.

## Notes

- **Relationship to `/gather`:** `/gather` bundles the *files* a session showed Kevin and asks
  about each pull request; `/review-bundle` bundles one *issue* for review and decides
  `prgather`/`prdiff` itself from what it last exported. They share the presented-paths log and
  the tools, and neither changes the other.
- **Export state** lives in `~/.local/state/ai-review-bundle/` on this host only, and is never
  committed or synchronised; see `RUNBOOK.md` in this directory for its layout and recovery.
- **`/review-bundle full`** produces a bundle a reviewer can read with no earlier bundle.
- **Named `review-bundle`, not `<category>-…`**, so the command is `/review-bundle` (AI-213); the
  `unprefixed-name` exception is recorded in `validate_skills.py`.
- Tests: `python3 -I ~/.claude/skills/review-bundle/test_review_bundle.py`.
