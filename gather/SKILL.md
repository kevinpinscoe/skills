---
name: gather
category: project
description: Collect what this Claude Code session showed Kevin into one tar.gz named for the current YouTrack issue, holding a gather bundle of the files, a fresh yt-export of the issue and the full Git diff of each pull request the session created that is not yet merged, asking whether to add evidence files (off by default) or a prgather or prdiff; start it on "/gather" or when Kevin says "gather bundle".
---

# Gather

> Collect what this Claude Code session showed Kevin into one `.tar.gz` named for the current
> YouTrack issue: a `gather` bundle of the files, a fresh `yt-export` of the issue, and the full
> Git diff of each pull request the session created that is not yet merged, with optional evidence
> files and `prgather`/`prdiff` output.

## Prerequisites

- The **presented-paths Stop hook** installed on this host (`~/ai/hooks/presented-paths/`,
  AI-209): it logs every file path and pull request URL each reply reports, which is the only
  record of what this session showed Kevin. Check with
  `python3 -I ~/ai/hooks/presented-paths/install.py status`.
- `gather` 1.2.0 or later on `PATH` (`--non-interactive`); `yt-export` for the issue;
  `prgather` and `prdiff` for pull requests (all in `~/private-tools`).
- `tea` (Gitea) and `gh` (GitHub) authenticated, to read each pull request's state and diff.
- This runs **inside** the Claude Code session whose files it bundles. Its `run.sh` only
  explains that: started from the `skills` chooser there is no session to bundle.

## Parameters

| Name      | Description                                                        | Default                                              |
| --------- | ------------------------------------------------------------------ | ---------------------------------------------------- |
| `KEY`     | YouTrack issue key to export, and to name the archive after       | The issue this session is working now; else ask      |
| Evidence  | Whether to add this session's evidence files                       | **No**: never collected unless Kevin says yes        |
| Each PR   | `prgather`, `prdiff` or nothing more, on top of the full Git diff  | Asked in the menu; the full Git diff is always made  |

## Instructions

1. **Session id.** Run `printenv CLAUDE_CODE_SESSION_ID`. It must be a UUID. If it is missing,
   say the session cannot be identified and stop: never guess one or use another session's.

2. **Issue key.** Use the YouTrack issue this session is working **now**: the one whose work was
   most recently started in this conversation and not since stopped for a switch, or this
   session's `YouTrack issue:` line in the repository's `CHECKPOINT.md` lane. If there is none,
   or more than one could be meant, ask with `AskUserQuestion` (header `Issue`), offering each
   key this session has worked as an option; Kevin can type another under Other.

3. **Collect.** Run:

   ```bash
   python3 -I ~/.claude/skills/gather/collect.py list --session <SESSION_ID>
   ```

   It prints JSON: `files` (to bundle), `evidence` (files under `~/evidence/`), `dropped`
   (with reasons), `prs` and `log_found`. If `log_found` is false, tell Kevin the
   presented-paths hook has recorded nothing for this session (not installed, switched off, or
   installed after the session's last reply), so no files or pull requests are known, name the
   runbook `~/ai/hooks/presented-paths/RUNBOOK.md`, and **carry on**: the issue is still exported.

4. **Which pull requests this session created and are not yet merged.** `prs` lists every pull
   request URL the session's replies showed, so first drop the ones this session only mentioned
   and did not create. If you cannot tell, keep it. Then, for each one left:
   - GitHub (`https://github.com/.../pull/<n>`): `gh pr view <url> --json state -q .state` —
     open when it prints `OPEN`.
   - Gitea (`https://git.kevininscoe.com/<owner>/<repo>/pulls/<n>`):
     `tea api repos/<owner>/<repo>/pulls/<n>` — open when `"state"` is `"open"`.

   Merged and closed ones are left out, with no diff. So is a pull request whose state cannot be read; name it
   in the report.

5. **Ask, in one Claude Code menu** (`AskUserQuestion`, at most 4 questions per call). Skip any
   question that has nothing to ask about, and skip the call when none remain. **The issue export
   and each open pull request's Git diff are not questions**: they are always made.
   - **Evidence**, only when `evidence` is not empty. Header `Evidence`. Question: "Include the
     N evidence files this session produced (under ~/evidence/) in the gather bundle?" Options:
     `No (Recommended)` — "Leave evidence out; the default" — and `Yes` — "Add them after the
     session's other files". Never include evidence without a `Yes`.
   - **One question per open pull request**, header `PR <n>`. Question: "The full Git diff of
     <full URL> is always included. What else should be added for it?" Options: `prgather` —
     "every changed file in full"; `prdiff` — "a second diff, of its latest commit only";
     `Nothing more` — "only the full Git diff". With more than 3 open pull requests (or more
     than 4 with no evidence question), ask the rest in a second call.

6. **Bundle the files and export the issue.** Run, adding `--evidence` only if Kevin answered Yes:

   ```bash
   python3 -I ~/.claude/skills/gather/collect.py bundle --session <SESSION_ID> --key <KEY>
   ```

   It creates the staging directory `~/tmp/gather-<KEY>-<YYYY-MM-DD-HH-MM>/`, puts the session
   bundle and a fresh `yt-export` of the issue in it, and prints JSON with `stage`, `bundled`,
   `outputs` and `problems`. **Read `problems`**: it exits 0 when only one of the two could be
   made. Report each problem with its reason and carry on. Never try another credential or route
   for a failed export, and never use an older `~/tmp/<KEY>.md` in its place. On any other exit
   status, show the message and stop.

7. **Pull requests.** For **every pull request step 4 found open**, always write its full Git diff
   into the staging directory, so that it goes into the archive:
   - GitHub: `gh pr diff <url> > <stage>/<owner>-<repo>-pr<n>-full.diff`
   - Gitea: `tea api repos/<owner>/<repo>/pulls/<n>.diff > <stage>/<owner>-<repo>-pr<n>-full.diff`

   Keep the `-full.diff` ending: step 8 checks those files, because `tea api` exits 0 with an
   error message as its output. If a command fails, delete its file and report the message.

   Then, for each `prgather` or `prdiff` answer, run `prgather <url>` or `prdiff <url>`. Each
   prints `prgather: wrote <path> …` or `prdiff: wrote <path> …` on stderr; keep that path for
   step 8. A failure is reported with its message; carry on with the others.

8. **Archive.** Run, with one `--add` for each path from step 7:

   ```bash
   python3 -I ~/.claude/skills/gather/collect.py archive --stage <STAGE> --add <PATH>
   ```

   It writes `<STAGE>.tar.gz`, checks it against the collected files, then removes the staging
   directory and prints JSON with `archive`, `members` and `problems` (such as a `-full.diff`
   that was not a Git diff). Exit 1 means no archive was made: show the message, which names the
   directory where the files were kept, or says there was nothing to archive.

9. **Report.** Verify the archive with `test -e` in this same turn, then give, as `~/` paths
   (never `/home/<user>/…`):
   - the archive, its members, and how many files the session bundle holds (and whether evidence
     was added);
   - each pull request's full URL and what was included for it;
   - everything missing, each with its reason: `problems` from steps 6 and 8, failed commands,
     and plainly **the issue export or a pull request's Git diff if either could not be made**;
   - the files left out, each with its reason from `dropped`, and pull requests left out.

## Success Criteria

- `collect.py archive` exited 0 and the one `~/tmp/gather-<KEY>-<YYYY-MM-DD-HH-MM>.tar.gz` it
  named exists; no other file from this run is left in `~/tmp`.
- The archive holds a fresh export of the issue and a full Git diff of every pull request
  this session created that is not yet merged, or the report says which is missing and why.
- Evidence was included only after an explicit `Yes`.
- No Claude Code transcript or tool result was opened or bundled.
- The report lists the archive's members, and every file left out with its reason.

## Notes

- **Model-invocable by Kevin's explicit decision (AI-209)**, so "gather bundle" in conversation
  starts it as well as `/gather`. That is why this file has no `disable-model-invocation` line,
  the exception `when-creating-a-new-skill.md` step 5 allows.
- **Named `gather`, not `<category>-…`**, so the command is `/gather` (AI-209). `name:` must match
  the directory, so the usual prefix would have changed the command.
- **What counts as presented** is what the hook logged: a path that existed as a file when a
  reply ended. Directories are not bundled, except that a shown directory under `~/evidence/`
  contributes its files to the evidence list. Earlier `~/tmp/gather-*` output is never
  re-bundled.
- **Transcripts are always left out** (AI-229): `*.jsonl` files and `tool-results/` directories
  under `~/.claude/projects/`, of any session, which agents are denied reading. `collect.py`
  decides that from the path and never opens them. Never bundle one by hand either.
- **The full Git diff is not `prdiff`'s**: `prdiff` covers only the latest commit by default. The
  forge's own diff covers everything the pull request changes against its merge base (AI-229).
- **A session started before the hook was installed** has a log only from the installation on.
- Tests: `python3 -I ~/.claude/skills/gather/test_collect.py` (scratch HOME,
  `gather` and `yt-export` stubbed).
- Related: `gather`, `prgather` and `prdiff` in `~/private-tools/RUNBOOK.md`.
