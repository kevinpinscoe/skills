---
name: gather
category: project
description: Collect what this Claude Code session showed Kevin into one tar.gz named for the current YouTrack issue, holding a gather bundle of the files, a fresh yt-export of the issue and the full Git diff of each pull request the session created that has not been merged, asking whether to add evidence files (off by default) or a prgather or prdiff; start it on "/gather" or when Kevin says "gather bundle".
---

# Gather

> Collect what this Claude Code session showed Kevin into one `.tar.gz` named for the current
> YouTrack issue: a `gather` bundle of the files, a fresh `yt-export` of the issue, and the full
> Git diff of each pull request the session created that has not been merged, with optional evidence
> files and `prgather`/`prdiff` output, and a manifest saying whether it is complete.

## Prerequisites

- The **presented-paths Stop hook** installed on this host (`~/ai/hooks/presented-paths/`,
  AI-209): it logs every file path and pull request URL each reply reports, which is the only
  record of what this session showed Kevin. Check with
  `python3 -I ~/ai/hooks/presented-paths/install.py status`.
- `gather` 1.2.0 or later on `PATH` (`--non-interactive`); `yt-export` for the issue; `prr`,
  `prgather` and `prdiff` for pull requests (all in `~/private-tools`).
- Read access to the forges, as `prr` gets it (Gitea through Parzival), and `gh` for GitHub diffs.
- This runs **inside** the Claude Code session whose files it bundles. Its `run.sh` only
  explains that: started from the `skills` chooser there is no session to bundle.

## Parameters

| Name      | Description                                                        | Default                                              |
| --------- | ------------------------------------------------------------------ | ---------------------------------------------------- |
| `KEY`     | YouTrack issue key to export, and to name the archive after       | The issue this session is working now; else ask      |
| Evidence  | Whether to add this session's evidence files                       | **No**: never collected unless Kevin says yes        |
| Each PR   | `prgather`, `prdiff` or nothing more, for each **open** PR         | Asked in the menu; the full Git diff is always made  |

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

4. **Work out which pull requests this session created.** Every one that has **not been merged**
   (open, draft, or closed without merging) gets a full Git diff in the archive. The log's `prs`
   are only the URLs that replies *named*: a pull request can be named without being created
   here, and created without being named. Neither forge records which session created one, so
   only you can say. From **this conversation**, not from the log, gather:
   - `--created <url>` for each pull request you saw being created here (the `gh pr create` or
     `tea pr create` output, or the record you made of it on the issue or in this lane's section
     of `CHECKPOINT.md`);
   - `--mentioned <url>=<reason>` for each one that was only referred to. Use it only when you
     know that. **When you cannot tell, give neither**: it is then included and reported;
   - `--issue <KEY>` for each other issue this session worked;
   - `--repo <host>/<owner>/<repo>` for each repository this session pushed a branch to;
   - `--context-complete` only if you still have this whole conversation. After a context summary,
     or if anything about pull requests is unclear, use `--context-incomplete "<why>"` instead.

   **Never open a Claude Code transcript or `tool-results/` file to settle this.** Then run, with
   those options:

   ```bash
   python3 -I ~/.claude/skills/gather/collect.py prs --session <SESSION_ID> --key <KEY> <OPTIONS>
   ```

   It also looks in the issue's export, each repository's newest pull requests and Gitea, reads
   every one's merge status from its forge, and prints `prs` (each with `status`, `provenance` and
   `eligible`), `uncertain` and `checked`. For each one whose `provenance` is `unknown`, add
   `--created` or `--mentioned` if this conversation settles it, and leave it alone if not. Never
   mark one as mentioned just to clear an uncertainty.

5. **Ask, in one Claude Code menu** (`AskUserQuestion`, at most 4 questions per call). Skip any
   question that has nothing to ask about, and skip the call when none remain. **The issue export
   and the full Git diffs are not questions**: they are always made.
   - **Evidence**, only when `evidence` is not empty. Header `Evidence`. Question: "Include the
     N evidence files this session produced (under ~/evidence/) in the gather bundle?" Options:
     `No (Recommended)` — "Leave evidence out; the default" — and `Yes` — "Add them after the
     session's other files". Never include evidence without a `Yes`.
   - **One question per pull request that is `eligible` with `state` `open`**, header `PR <n>`.
     Question: "The full Git diff of <full URL> is always included. What else should be added for
     it?" Options: `prgather` — "every changed file in full"; `prdiff` — "a second diff, of its
     latest commit only"; `Nothing more` — "only the full Git diff". Ask the ones that do not fit
     in a second call.

6. **Run it**, with the same options as step 4, `--evidence` only if Kevin answered Yes, and
   `--prgather <url>` or `--prdiff <url>` for each such answer:

   ```bash
   python3 -I ~/.claude/skills/gather/collect.py run --session <SESSION_ID> --key <KEY> <OPTIONS>
   ```

   It collects everything, writes and checks the archive, and prints JSON whose `status` is:

   | `status`     | Exit | Meaning                                                                       |
   | ------------ | ---- | ----------------------------------------------------------------------------- |
   | `COMPLETE`   | 0    | Every required artifact is present and verified, and nothing is uncertain     |
   | `INCOMPLETE` | 3    | An archive was made, but something required is missing or cannot be established |
   | `FAILED`     | 1    | No verified archive. `kept` names the directory with what was collected       |

   Exit 2 means an option was wrong and nothing was done: correct it. Never try another credential
   or route for something that failed, and never put an older export in its place.

7. **Report.** Verify the archive (or, for `FAILED`, the `kept` directory) with `test -e` in this
   same turn, then give, with `~/` paths (never `/home/<user>/…`):
   - **the status, first and in capitals.** Never call an `INCOMPLETE` or `FAILED` run done;
   - the archive, its `members`, and how many files the session bundle holds (and whether
     evidence was added);
   - for anything but `COMPLETE`: each `required` item not collected with its `reason`, and
     everything in `uncertain`;
   - every pull request found, by full URL, with its merge status, and whether it was included, or
     excluded and why (`excluded`);
   - `excluded_files`, each with its reason, and `note` if there is one.

## Success Criteria

- The report gives the status `collect.py run` printed, and for `COMPLETE` or `INCOMPLETE` the one
  `~/tmp/gather-<KEY>-<YYYY-MM-DD-HH-MM>.tar.gz` it named exists, with a `MANIFEST.md` inside.
- Every pull request the session created that has not been merged has its full Git diff in the
  archive, or is named as missing with the reason.
- Nothing that could not be established was left unsaid.
- Evidence was included only after an explicit `Yes`.
- No Claude Code transcript or tool result was opened or bundled.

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
- **Credential files are always left out, unopened** (KTA-149). `collect.py` decides from the
  path alone, before reading anything. It checks the path as shown and what it resolves to, by
  path component and without regard to case, plus hard links to the known credential files in
  HOME.
  - **The rules** are private-tools' `gather-go/internal/gather/credential_paths.json`, copied as
    `CREDENTIAL_RULES`; the tests check that the copy is equal. They cover:
    - `.netrc`, `_netrc`, `.authinfo` (and `.gpg` forms), `.curlrc`, `.git-credentials`, `.pgpass`,
      `.npmrc`, `.pypirc`, and the file `NETRC` names
    - `.config/gh` and `.ssh`, `.gnupg`, `.secrets`, AWS, Azure, gcloud, kube, docker and Terraform
      credential trees, anywhere in a path
    - OpenBao tokens
    - `.env` and `.env.*`
    - keys and key stores, and `id_*` except `*.pub`
    - SecretIDs and the break-glass directory
    - keychains, 1Password exports, Terraform state, Parzival RAM disks
    - templates of any of these, such as `.env.example` or `server.key.bak`
  - **A session file** of one of these kinds is reported in `excluded_files` by path and category
    only.
  - **A pull request's changed files are checked first**, from the forge's files API: a protected
    name, or a list that is incomplete, unverifiable or at the forge's limit, stops it before the
    raw diff is fetched.
  - **A pull request's full Git diff** that names a protected path anywhere, or a file the list
    did not, is dropped in memory before it is written: in `diff --git`, `rename`/`copy` and
    `---`/`+++` lines, plain or C-quoted. A header that cannot be read unambiguously is refused,
    never guessed. The run is then `INCOMPLETE`, with the paths and categories as the reason.
  - **Raw diffs never leave the collector:** a refused one is discarded in memory; an accepted one
    goes only into the archive in `~/tmp`.
  - **`prgather` and `prdiff`** refuse such a pull request themselves (private-tools KTA-149).
  - **Never bundle one by hand either.**
  - **A preventative safeguard:** path rules do not find a secret inside an ordinary source file.
    Hard links are matched only against the known credential files in HOME, and a file changed
    between the check and the read is caught only by gather's own open-time check.
- **Transcripts are always left out** (AI-229): `*.jsonl` files and `tool-results/` directories
  under `~/.claude/projects/`, of any session, which agents are denied reading. `collect.py`
  decides that from the path and never opens them. Never bundle one by hand either. This rule, the
  evidence rule and the earlier-output rule all look at what a symbolic link resolves to as well.
- **The full Git diff is not `prdiff`'s**: `prdiff` covers only the latest commit by default. The
  forge's own diff covers everything the pull request changes against its merge base. It counts as
  collected only when `git apply --numstat` reads it as a whole patch, and its files, additions and
  deletions match the forge's numbers. A diff that fails, or cannot be checked, is left out and the
  run is `INCOMPLETE` (AI-229).
- **Files already in `~/tmp` are never touched**: `gather`, `prgather` and `prdiff` each write into
  a new private directory that is removed afterwards.
- **What discovery cannot see**: a pull request in a repository not given with `--repo`, unless it is
  on Gitea with an issue key in its title. In a listed repository only the newest are looked at (100
  on GitHub, 50 on Gitea), matched on the issue keys. That is why step 4 starts from what you know.
- **A session started before the hook was installed** has a log only from the installation on.
- Tests: `python3 -I ~/.claude/skills/gather/test_collect.py` (scratch HOME, the
  tools and both forges stubbed).
- Related: `gather`, `prgather` and `prdiff` in `~/private-tools/RUNBOOK.md`.
