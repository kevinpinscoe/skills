---
name: gather
category: project
description: Bundle the files this Claude Code session showed Kevin into one gather Markdown file named for the current YouTrack issue, asking whether to add evidence files (off by default) and whether to prgather or prdiff each pull request the session opened; start it on "/gather" or when Kevin says "gather bundle".
---

# Gather

> Bundle the files this Claude Code session showed Kevin into one `gather` Markdown file named
> for the current YouTrack issue, with optional evidence files and optional `prgather`/`prdiff`
> output for the session's open pull requests.

## Prerequisites

- The **presented-paths Stop hook** installed on this host (`~/ai/hooks/presented-paths/`,
  AI-209): it logs every file path and pull request URL each reply reports, which is the only
  record of what this session showed Kevin. Check with
  `python3 -I ~/ai/hooks/presented-paths/install.py status`.
- `gather` 1.2.0 or later on `PATH` (`--non-interactive`); `prgather` and `prdiff` for pull
  requests (all three in `~/private-tools`).
- `tea` (Gitea) and `gh` (GitHub) authenticated, to read whether each pull request is still open.
- This runs **inside** the Claude Code session whose files it bundles. Its `run.sh` only
  explains that: started from the `skills` chooser there is no session to bundle.

## Parameters

| Name      | Description                                                        | Default                                              |
| --------- | ------------------------------------------------------------------ | ---------------------------------------------------- |
| `KEY`     | YouTrack issue key used in the bundle's name and title             | The issue this session is working now; else ask      |
| Evidence  | Whether to add this session's evidence files                       | **No**: never collected unless Kevin says yes        |
| Each PR   | `prgather`, `prdiff` or skip, for each open PR the session opened  | Asked in the menu; nothing assumed                   |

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
   installed after the session's last reply), name the runbook
   `~/ai/hooks/presented-paths/RUNBOOK.md`, and stop.

4. **Which pull requests are still open.** For each URL in `prs`:
   - GitHub (`https://github.com/.../pull/<n>`): `gh pr view <url> --json state -q .state` —
     open when it prints `OPEN`.
   - Gitea (`https://git.kevininscoe.com/<owner>/<repo>/pulls/<n>`):
     `tea api repos/<owner>/<repo>/pulls/<n>` — open when `"state"` is `"open"`.

   Merged and closed ones are not offered. A pull request whose state cannot be read is not
   offered either; name it in the report.

5. **Ask, in one Claude Code menu** (`AskUserQuestion`, at most 4 questions per call). Skip any
   question that has nothing to ask about, and skip the call when none remain:
   - **Evidence**, only when `evidence` is not empty. Header `Evidence`. Question: "Include the
     N evidence files this session produced (under ~/evidence/) in the gather bundle?" Options:
     `No (Recommended)` — "Leave evidence out; the default" — and `Yes` — "Add them after the
     session's other files". Never include evidence without a `Yes`.
   - **One question per open pull request**, header `PR <n>`, naming the full URL. Options:
     `prgather` — "every file in the pull request, as a fresh bundle"; `prdiff` — "only what
     its latest commit changed, as a diff"; `Skip` — "neither". With more than 3 open pull
     requests (or more than 4 with no evidence question), ask the rest in a second call.

6. **Bundle.** Run, adding `--evidence` only if Kevin answered Yes:

   ```bash
   python3 -I ~/.claude/skills/gather/collect.py bundle --session <SESSION_ID> --key <KEY>
   ```

   It writes `~/tmp/gather-<KEY>-session-<YYYY-MM-DD-HH-MM>.md` (titled `<KEY> session bundle`)
   through `gather --non-interactive`, and prints the JSON again with `output` and `bundled`.
   Exit 1 with `nothing to bundle` means no presented file qualified: say so and continue with
   the pull requests. Any other failure: show gather's message and stop.

7. **Pull requests.** For each answer: `prgather <url>` or `prdiff <url>`. Each prints
   `prgather: wrote <path> …` or `prdiff: wrote <path> …` on stderr; take the path from that
   line. A failure is reported with its message; carry on with the others.

8. **Report.** Verify every file written with `test -e` in this same turn, then list, as `~/`
   paths (never `/home/<user>/…`):
   - the session bundle, and how many files it holds (and whether evidence was added);
   - each `prgather` / `prdiff` output, with its pull request URL;
   - the files left out, each with its reason from `dropped`, and pull requests not offered.

## Success Criteria

- `collect.py bundle` exited 0 and `~/tmp/gather-<KEY>-session-<YYYY-MM-DD-HH-MM>.md` exists, or
  Kevin was told plainly that there was nothing to bundle.
- Evidence was included only after an explicit `Yes`.
- Every open pull request this session opened was offered `prgather`, `prdiff` or skip, and each
  chosen command reported `wrote <path>`.
- The report lists every file written as a verified `~/` path, and every file left out with its
  reason.

## Notes

- **Model-invocable by Kevin's explicit decision (AI-209)**, so "gather bundle" in conversation
  starts it as well as `/gather`. That is why this file has no `disable-model-invocation` line,
  the exception `when-creating-a-new-skill.md` step 5 allows.
- **Named `gather`, not `<category>-…`**, so the command is `/gather` (AI-209). `name:` must match
  the directory, so the usual prefix would have changed the command.
- **What counts as presented** is what the hook logged: a path that existed as a file when a
  reply ended. Directories are not bundled, except that a shown directory under `~/evidence/`
  contributes its files to the evidence list. Earlier `~/tmp/gather-*` bundles are never
  re-bundled.
- **A session started before the hook was installed** has a log only from the installation on.
- Tests: `python3 -I ~/.claude/skills/gather/test_collect.py` (scratch HOME, `gather` stubbed).
- Related: `gather`, `prgather` and `prdiff` in `~/private-tools/RUNBOOK.md`.
