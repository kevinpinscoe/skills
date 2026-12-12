---
name: daily-today
category: daily
description: Syncs daily working repos, resolves user-approved divergence, then walks through the current platform TODO file.
disable-model-invocation: true
---

# Today

> Syncs daily working repos, resolves user-approved divergence, then walks through the current platform TODO file.

---

> # ⚠️ STOP — THESE REPOS ARE NOT FORKS ⚠️
>
> **`~/Projects/public/skills` and `~/Projects/public/vermilian` are NOT forks. They have
> NEVER been forks. They are Kevin's OWN original repositories.**
>
> - **NEVER** call these repos "forks."
> - **NEVER** assume a repo is a fork because it lives under `~/Projects/public/`.
> - A repo is a fork **only** if `git remote -v` shows an `upstream` remote pointing at
>   someone else's account. If the only remote is `origin` under `github.com/kevinpinscoe`,
>   it is Kevin's own repo — **treat it as a normal repo** and pull it like any other.
> - Location on disk (`~/Projects/public/`) does **NOT** make a repo a fork. Verify with
>   `git remote -v`, never by guessing from the path.
>
> See section **4a** below for the full rules. This warning is repeated there and in the
> Notes because it has been gotten wrong before.

---

## Prerequisites

- Git is installed
- The user is present and ready to review diffs, approve merges, and confirm TODO actions
- The target repositories that exist locally have configured remotes
- Network access is available for `git pull` and `git push`

## Instructions

1. **Read required directives** — before touching any repo, read and follow:
   - `~/ai/directives/root-directive.md` (dispatcher — follow any additional directives it points to that apply to this task)
   - `~/ai/directives/when-working-in-a-git-tracked-repo.md`
   - `~/ai/directives/gitea.md`
   - `~/ai/directives/when-creating-or-cloning-a-git-repo.md`
   - `~/ai/directives/when-creating-a-runbook.md`
   - `~/ai/directives/storing-secrets.md`, if it exists

2. **Resolve the host identity and its category** — these are two separate things; do not
   conflate them:

   a. **`$TODO_HOST`** (host identity — the *only* thing that decides which single `TODO.md`
      this run touches in steps 9–11) and **`$HOST_CATEGORY`** (Work or Home — used only to
      pick the `check-git-repos` flag in step 3): resolve both by **hostname**, never by OS
      family alone. `~/ai/directives/kevins-federated-unix-universe.md` is the canonical,
      definitive registry for this — read it (required in step 1) and match the current
      `hostname` against its tables. As of that directive's current contents, the four hosts
      and their definitive hostnames are:

      | `hostname` | `$TODO_HOST` | `$HOST_CATEGORY` | Host |
      |---|---|---|---|
      | `KevinI-MBP24` | `mac` | `Work` | `work-macbook` (physical work Mac, macOS) |
      | `kevin` | `fedora` | `Home` | `FLDW` (home Fedora workstation) — **this label means FLDW specifically, never any other Linux/Fedora host** |
      | `core` | `rpi` | `Home` | `RPi5 "core"` (aka rpi5) |
      | `mac-container` | `mac-container` | `Work` | `mac-container` (Docker container on `work-macbook`, OS is Fedora Linux but is its own host — **Work category despite running Linux**) |

      Run `hostname` and match it against this table (fall back to `kevins-federated-unix-universe.md`
      directly if the table above has drifted from that file). If the hostname matches none of
      the rows, fall back to that directive's own resolution order (`uname -s` = `Darwin` or
      `/mac-home` present → `Work`, otherwise → `Home`) to resolve `$HOST_CATEGORY`, and report
      the unmatched hostname and stop rather than guessing at `$TODO_HOST` — a new host needs a
      row added to the directive (and this table) before this skill can pick a TODO file for it.

      **Every host is concerned with exactly one `TODO.md` file — its own.** Once `$TODO_HOST`
      is resolved, that is the only TODO file this run ever reads, writes, or even looks at. Do
      not open, list, or reference any other host's `TODO.md` in the same run.

   If `hostname` cannot be resolved, report the command output and stop.

3. **Run check-git-repos** — discover repos that need attention:
   - **On `work-macbook` (`$TODO_HOST=mac`, running locally on the Mac itself), use the locally
     installed binary at the absolute path `/Users/kevini/.local/bin/check-git-repos` — never
     the one `command -v check-git-repos` resolves on `PATH`.** Invoke it by that full path, not
     by bare name, so a different `check-git-repos` earlier on `PATH` (e.g. a stale or
     quarantined Homebrew cask symlink) can never be picked up:
     ```
     /Users/kevini/.local/bin/check-git-repos --ignore-prefix
     ```
     It scans the Mac's real `$HOME` natively, so `--ignore-prefix` matches the Mac's own
     `~/.config/check-git-repos-source/ignore.txt` correctly (none of the `/mac-home` cross-mount
     problems below apply), and its output paths are already Mac paths. Verified running on
     2026-10-09. Still treat any `~/Projects/acst/` or `~/Projects/vancopayments/` path in the
     output as out of scope (see Notes). Only if that file is missing or not executable, or the
     run fails, fall back to the options below and say so in the final report.
   - **Fallbacks on `work-macbook` — the Homebrew cask cannot run there, and must not be
     installed.**
     CrowdStrike Falcon quarantines applications installed outside ACST's approved channels, and
     a Homebrew cask is not an approved channel: the binary is deleted within seconds of every
     install. Confirmed 2026-09-02 — it vanished twice, about 30 seconds apart, leaving a
     dangling symlink while `brew list --cask` still reported the cask installed. So on this host
     a `command -v` miss, or an exit 127 or 137, is **that** and not a missing install: do not
     run `brew install`/`brew reinstall` to "fix" it. Reinstalling cannot work, and each attempt
     raises a detection in ACST's Falcon console. If `/Users/kevini/.local/bin/check-git-repos`
     is unavailable, use one of these instead, in order of preference:
       1. **`~/bin/check-git-repos-via-container`** — the first fallback on this host. It runs the
          real tool on `mac-container` (option 2 below) over SSH, warns if the container's ignore
          file is missing, then does all the filtering option 2 leaves to you: it re-applies the
          Mac's ignore list against the `~/`-relative path (working around the `--ignore-prefix`
          cross-mount bug in the Notes), drops the container's own repos, drops `CHECKPOINT`-only
          repos, and prints the survivors as `~/...` paths ready to act on:
          ```
          check-git-repos-via-container --show-dropped
          ```
          The scan walks the whole tree over the Docker mount and takes several minutes, so run
          it in the background. Its output is the repo list for steps 4–8; no manual filtering is
          needed. To re-filter without re-scanning, capture `--raw` output to a file and pass it
          back as `CGR_SCAN_FILE=<file>`. Verified 2026-10-08: on that day's scan it produced
          exactly the result manual filtering did (78 lines, 0 in scope). Fall back to option 2
          only if the script is missing or fails.
       2. **Run the real tool on `mac-container` directly**, where it is installed at
          `/usr/bin/check-git-repos` — outside Homebrew, and not quarantined. It reaches this
          Mac's repositories through the `/mac-home` mount:
          ```
          ssh -p 2222 kevini@localhost 'CHECK_GIT_REPOS=/mac-home check-git-repos --ignore-prefix'
          ```
          **The output mixes two path shapes and they are not the same host.** A `/mac-home/...`
          path is one of *this Mac's* repositories: strip the `/mac-home` prefix to get the
          `~/...` path to act on, because every later step runs on the Mac. A bare `~/...` path
          is one of the *container's own* repositories — `~/local/parzival`, for instance, which
          does not exist on the Mac at all. Those are out of scope for this run: skip them, and
          never translate a `~/...` result into a Mac path.
          **The two hosts keep separate ignore files, and "drifted" is not the only failure
          mode — the container's copy can be missing entirely.** Confirmed 2026-09-16: after a
          container rebuild, `~/.config/check-git-repos-source/ignore.txt` did not exist on
          `mac-container` at all, so `--ignore-prefix` filtered nothing and the scan reported
          every repo under every tree the Mac's own ignore file excludes — including all of
          `~/Projects/acst/` and `~/Projects/vancopayments/` — as if they were in scope. **Before
          trusting the container's output, verify the file is actually present**
          (`ssh -p 2222 kevini@localhost 'cat /home/kevini/.config/check-git-repos-source/ignore.txt'`)
          — do not infer presence from the run succeeding, since a missing ignore file does not
          make the command fail, it just silently stops filtering. If it is missing, copy it from
          the Mac before proceeding (`cp -p /mac-home/.config/check-git-repos-source/ignore.txt
          /home/kevini/.config/check-git-repos-source/ignore.txt`, creating the destination
          directory first if needed), then re-run the scan rather than manually cross-referencing
          the raw output against the Mac's file.
          As of 2026-10-20 the canonical ignore list is: `~/Projects/acst`,
          `~/Projects/vancopayments`, `~/Projects/3rd-party-repos`, `~/Projects/workspaces/DOSD`,
          `~/Projects/workspaces/SRE`, `~/Projects/public/playbook`, `~/Library`, `~/.claude`,
          `~/.codex`, `~/.tmux/plugins`, and `~/tmp`. `~/tmp` was added on the Mac on 2026-10-20
          so scratch repos there (review fixtures, throwaway clones) stop appearing in the sync;
          `mac-container`'s copy was last reconciled on 2026-09-16 and does not have it yet.
          **`~/Projects/acst/` is out of scope for this skill by
          design, not merely by omission** — Kevin's daily repo sync never touches ACST-owned
          repos through this skill; work on them is handled separately. Nothing keeps either
          host's file in step with the other, so both existence and content can drift again —
          check presence every run, and treat any repo path reported under one of these trees as
          a scan bug to fix (missing/stale ignore file), not as a repo to process: skip it and say
          so in the final report rather than syncing it.
       3. **`~/bin/check-git-repos-shell`** — a pure-shell stand-in using stock git, reading the
          same `~/.config/check-git-repos-source/ignore.txt` and emitting the same
          `BEHIND`/`AHEAD`/`STAGED`/`UNSTAGED`/`UNTRACKED` statuses. Run
          `check-git-repos-shell --ignore-prefix`. Slower, and it has no `--worktree`,
          `--remove-locks` or stash-staleness support.
     Report which one was used (the local `~/.local/bin` binary or one of these three) in the
     final report, since their repo lists differ.
   - On every other host, locate the binary with `command -v check-git-repos`. If not found, report that `check-git-repos` is not installed and stop.
   - If `$HOST_CATEGORY=Work` (per step 2a — this includes `mac-container`, even though it
     runs Linux), run: `check-git-repos --ignore-prefix`
   - Otherwise (`$HOST_CATEGORY=Home`), run: `check-git-repos`
   - Capture each repo path from the output. These are the only repos to process in the steps below.
   - **Ignore the `CHECKPOINT` signal — it is a no-op for this skill.** `check-git-repos` emits
     `CHECKPOINT` when a repo contains a `CHECKPOINT.md`. That signal carries no action here: do
     not read the file, do not treat it as a collision, do not let it gate, defer, or skip a
     `git pull`, `git merge`, `git commit`, or `git push`, and do not report it to the user.
     Act only on whatever other signals it carries (`BEHIND`, `AHEAD`, `UNSTAGED`, `UNTRACKED`).
     A repo whose *only* signal is `CHECKPOINT` has nothing to sync — pass over it silently.
     `CHECKPOINT.md` belongs to another agent's session: never stage or commit it, and never let
     its presence block a branch switch. Leave it where it is.
   - This is deliberate. `~/ai/directives/root-directive.md` gates its `CHECKPOINT.md` collision
     check on *anticipated file changes*, and explicitly does not gate git operations on it. Do
     not reinstate a collision check inside this skill.
   - If the command produces no output, report that all repos are clean and skip ahead to the TODO steps.

4. **Check repo state** — for each path flagged by `check-git-repos`:
   - Confirm it is a git repo. If it is not a git repo, skip it silently.
   - Check for nested `.git/` directories below the repo root. If found, warn the user and ask which repo should receive any changes before proceeding in that path.
   - Run `git status --short --branch` and tell the user about modified, deleted, renamed, and untracked files before taking action.
   - Stage only files relevant to this daily sync work. Never use `git add -A`.

4a. **Repos in `~/Projects/public/` — DO NOT assume they are forks.**

    > # ⚠️ NOT FORKS ⚠️
    > **`~/Projects/public/skills` and `~/Projects/public/vermilian` are NOT forks and have
    > never been forks. They are Kevin's OWN repositories.** Do not call them forks. Do not
    > apply fork handling to them. Pull them like any other normal repo (steps 5–7).

    **Living under `~/Projects/public/` does NOT make a repo a fork.** Most repos here are
    Kevin's own original projects. Never infer "fork" from the directory location.

    **How to decide if a repo is actually a fork — verify, do not guess:**
    - Run `git remote -v`.
    - It is a **fork ONLY IF** there is an `upstream` remote pointing at a *different* account
      (i.e. not `github.com/kevinpinscoe`).
    - If the only remote is `origin` under `github.com/kevinpinscoe`, it is **Kevin's own
      repo** — treat it as a normal repo and process it through steps 5–7 like everything else.
    - If you are ever unsure, ASK Kevin. Never label a repo a fork without confirming via the
      remote.

    **The fork-handling rules below apply ONLY to a repo you have confirmed is a real fork**
    (has an `upstream` remote to a different account). They do NOT apply to Kevin's own repos:

    **Pull rules (confirmed forks only):**
    - Do NOT run `git pull` on a confirmed fork unless the currently checked-out branch is a
      personal branch (e.g. `personal`). Pulling on `main` would silently overwrite local
      personal work.
    - If the confirmed fork is BEHIND on `main`: report it but do not pull unless the user
      explicitly requests it.

    **UNTRACKED files (confirmed forks only):**
    1. Run `git branch --list personal` to check for a `personal` branch.
    2. If a `personal` branch exists: tell the user, switch to it, then ask the user to confirm
       which untracked files to stage before doing so.
    3. If no `personal` branch exists: warn the user — do not commit untracked files to `main`.

    **UNSTAGED files (confirmed forks only):**
    - If on `personal` branch: proceed normally through steps 5–7.
    - If on `main` or default branch: warn the user and do not stage or commit until the user
      clarifies whether to create a `personal` branch or commit directly.

    **AHEAD commits (confirmed forks only):**
    - AHEAD commits represent personal work intended for an upstream PR when ready. Do not push
      automatically. Ask the user whether to push to their fork remote, and remind them that
      contributing to the original project requires opening a PR from the fork to upstream.

4b. **The skills repository and `synced/` (AI-189).** `synced/` in the skills checkout
    (`~/.claude/skills`) is written by Claude Code and is being taken out of Git. The checkout
    is **not migrated yet** when `git status` shows changes under `synced/` (usually a
    `manifest.json`), or when step 5 finds no upstream because the AI-189 pull guard is installed
    (`git config --get branch.main.merge` then names
    `refs/heads/AI-189-guard--run-scripts-migrate-synced-untrack-first`). Tell the user so, and
    that the procedure is `RUNBOOK.md` → "Step 5 — Migrating a checkout past the `synced/`
    untrack (AI-189)". Then:
    - **never stage or commit anything under `synced/`**;
    - never pull or merge it by hand (`git pull origin main` and `git merge origin/main` get
      past the guard and are unsafe here);
    - never remove the guard;
    - never restore, reset, stash, clean or discard anything to make the pull work;
    - report the repository as skipped for this reason, and carry on with other changes in it
      only if they are outside `synced/`.

5. **Pull safely** — fetch and inspect upstream before merging:
   - Run `git fetch --prune`.
   - Determine the current branch and its upstream with `git rev-parse --abbrev-ref HEAD` and `git rev-parse --abbrev-ref --symbolic-full-name @{u}`.
   - If there is no upstream, report that path as skipped and continue to the next repo.
   - Show the user the local-only commits with `git log --oneline @{u}..HEAD`, if any.
   - Show the user the remote-only commits with `git log --oneline HEAD..@{u}`, if any.
   - If local and remote have not diverged, run `git pull --ff-only`.
   - If a fast-forward pull is not possible, show the user the relevant differences before merging:
     ```
     git diff --stat HEAD...@{u}
     git diff HEAD...@{u}
     ```
     Then ask whether to merge the remote changes into the local branch. Do not merge until the user confirms.

6. **Resolve divergence** — when the user approves a merge:
   - Run `git merge @{u}`.
   - If conflicts occur, show the conflicted files with `git status --short` and show conflict diffs with `git diff`.
   - Ask the user how each conflict should be resolved before editing conflicted files.
   - After resolving conflicts, stage only the resolved files and commit the merge with a clear message such as:
     ```
     Merge remote changes for daily sync
     ```
   - If the merge completes without conflicts and Git created the merge commit automatically, report the commit hash.

7. **Push when needed** — after pull or merge handling:
   - Check whether the push remote is `no_push`: `git remote get-url --push origin 2>/dev/null`.
   - If the push remote is `no_push`, skip the push prompt entirely — note the repo in the final report (step 12) and move on.
   - Run `git status --short --branch`.
   - If the local branch is ahead of upstream, ask the user whether to push.
   - If approved, run `git push`.
   - If the working tree has changes that should be committed, show the diffs, ask the user what should be included, stage only approved files, commit with a clear message, then ask separately before pushing.

8. **Check default branch alignment** — after syncing, review branch state for every repo processed in steps 4–7:

   a. **Determine branches** — in each repo, run:
      ```
      git branch --no-color --show-current
      git remote show origin | sed -n '/HEAD branch/s/.*: //p'
      ```
      If the repo is already on its default branch, note it as aligned and move to the next repo.

   b. **Report misalignment** — for any repo whose current branch differs from the default branch, clearly state:
      - The repo path
      - The current branch name
      - The default branch name
      - How many commits the current branch is ahead of or behind the default: `git log --oneline <default>..<current>` and `git log --oneline <current>..<default>`

   c. **Check for uncommitted work** — before suggesting any branch action, run:
      ```
      git status --short
      git stash list
      ```
      If there are staged, modified, or untracked files, or any stash entries, report the full details to the user and ask what should happen to that work (commit it, stash it, or leave it) before proceeding. Do not switch or delete branches while uncommitted work exists unless the user has given explicit instructions for how to handle it.

   d. **Check for open pull requests** — check for PRs or unmerged commits:
      - If `gh` is available and the remote is GitHub, run: `gh pr list --head <current-branch> --json number,title,url`
      - If `tea` is available and the remote is Gitea, run: `tea pr list --output simple` and filter by the current branch
      - In all cases, run `git log origin/<default>..<current> --oneline` to show commits not yet merged into the default branch
      Report any open PRs or unmerged commits to the user before suggesting deletion.

   e. **Ask the user what to do** — present a clear summary of findings and ask the user to choose one of:
      1. Switch to the default branch and **keep** the current branch (no deletion)
      2. Switch to the default branch and **delete** the current branch locally — only offer this option if there is no uncommitted work, no open PRs, and no unmerged commits; otherwise explain why it is not safe yet
      3. Leave the repo on the current branch and skip it for now
      Do not take any branch action until the user has chosen.

   f. **Execute the user's choice** — if the user chooses to switch:
      - Run `git checkout <default>` then `git pull --ff-only`.
      - If deletion was approved, run `git branch -d <branch>` (safe delete; will refuse if unmerged). Only escalate to `git branch -D` (force delete) if the user explicitly requests it after being warned that unmerged commits will be lost.

9. **Open the platform TODO file** — using `$TODO_HOST` resolved in step 2b (by hostname, not
   OS family), select the **one** file for this host and open only that file:
   - `mac` -> `~/todo/mac/TODO.md`
   - `fedora` -> `~/todo/FLDW/TODO.md` (FLDW only — the directory is `FLDW`, not `fedora`)
   - `rpi` -> `~/todo/rpi/TODO.md`
   - `mac-container` -> `~/todo/mac-container/TODO.md`

   Do not open, cat, or grep any other host's `TODO.md` as part of this step — this run is
   scoped to `$TODO_HOST`'s single file for the remainder of steps 9–11.

10. **Walk through TODO items** — read the selected `TODO.md` top-to-bottom. For each line:
    - Briefly explain the task and ask the user whether it should be performed now.
    - If the user says yes, perform the task interactively, asking clarifying questions as needed.
    - If the user says no or asks to skip it, leave the line in place and move to the next item.
    - If the task is already complete, show the evidence and ask whether to remove it as complete.
    - When a task is completed or the user confirms it is already complete, remove only that line from the platform `TODO.md`. Do not reorder or modify other lines.

11. **Commit TODO removals** — if any lines were removed from the platform TODO file:
    - Show the diff for the changed `TODO.md`.
    - Ask the user whether to commit the removal.
    - If approved, stage only the changed platform `TODO.md` and commit:
      ```
      git -C ~/todo add <platform>/TODO.md
      git -C ~/todo commit -m "todo: mark completed items done on <platform>"
      ```
    - Ask separately before pushing `~/todo`.

12. **Final report** — summarize:
    - Repos pulled cleanly
    - Repos merged after user approval
    - Repos pushed after user approval
    - Repos with a `no_push` remote: pulled normally, push skipped automatically
    - Repos on a non-default branch: whether switched, kept, or skipped; and whether any branches were deleted
    - TODO items completed and removed
    - TODO items skipped and left in place

## Success Criteria

- Every repo flagged by `check-git-repos` was fetched and either pulled, merged with user approval, pushed with user approval, or explicitly reported as skipped because it lacked an upstream or had an unresolved issue.
- No missing directory produced a complaint during processing.
- No divergent files were merged before the user saw the differences and confirmed the merge.
- Merge conflict resolutions were committed after approval.
- Every repo on a non-default branch was reported with its current branch, default branch, and outstanding commit delta; uncommitted work and open PRs were surfaced before any branch action; the user chose the outcome and no branch was deleted without explicit approval.
- `git branch -D` (force delete) was only used when the user explicitly requested it after being warned about unmerged commits.
- The current platform TODO file was processed top-to-bottom with user confirmation for each task.
- Completed TODO items were removed only from the current platform's `TODO.md`.

## Notes

- **⚠️ `~/Projects/public/skills` and `~/Projects/public/vermilian` are NOT forks — they are
  Kevin's own repositories. Never call them forks. Never assume a repo is a fork based on its
  directory. A repo is a fork ONLY if `git remote -v` shows an `upstream` remote to a different
  account. See section 4a.**
- **The `CHECKPOINT` signal from `check-git-repos` is a no-op here.** It is informational only
  and never gates or defers a pull, merge, commit, or push. Do not read the `CHECKPOINT.md`, and
  do not report the marker. See step 3.
- Use absolute dates in any generated TODO or commit context when dates matter.
- Preserve secrets: never print, store, stage, or commit tokens, passwords, private keys, or sensitive host details.
- Host mapping (`$TODO_HOST`, resolved by `hostname` per `kevins-federated-unix-universe.md` — see step 2a): `mac` is `work-macbook` (macOS), `rpi` is `RPi5 "core"` (Debian Linux), `fedora` is `FLDW` specifically (Fedora Linux on Intel — not any other Fedora/Linux host), and `mac-container` is the Docker container running Fedora Linux hosted on the macOS work machine. Four hosts, four `TODO.md` files, per `~/todo/CLAUDE.md`. Each run touches exactly one of them — the one matching this run's resolved `$TODO_HOST`, never inferred from OS family alone.
- The `check-git-repos --ignore-prefix` flag (step 3) is gated on `$HOST_CATEGORY` (Work vs
  Home), not on OS family. `mac-container` runs Linux but is `Work` category (hosted on
  `work-macbook`), so it gets `--ignore-prefix` the same as `work-macbook` itself — a plain
  `linux` vs `mac` check would get this wrong.
- **On `work-macbook`, `check-git-repos` is quarantined by CrowdStrike Falcon and cannot be
  installed** — Homebrew is not an approved channel, so the binary is deleted within seconds of
  each install. Never try to reinstall it there. **Use the locally installed
  `/Users/kevini/.local/bin/check-git-repos` (by absolute path, never the `PATH` lookup) first.**
  Only if that is unavailable, fall back to `~/bin/check-git-repos-via-container`,
  which runs the real tool on `mac-container` over SSH (outside Homebrew, reaching the Mac via
  `/mac-home`) and does the out-of-scope filtering itself; then the raw SSH command; then
  `~/bin/check-git-repos-shell`. The two hosts keep separate ignore files (reconciled 2026-09-02,
  but nothing keeps them in step — and as of 2026-09-16 the container's copy can go missing
  entirely after a rebuild, not just drift, which silently disables all filtering rather than
  erroring), and the container's scan also covers the container's *own* repos, whose paths come
  back as `~/...` rather than `/mac-home/...` — see step 3.
- **Scope is limited to non-acst top-level directories.** `~/Projects/acst/` (and the equally
  out-of-scope `~/Projects/vancopayments/`) are excluded from this skill's repo processing,
  deliberately — this skill's daily sync never pulls, merges, or pushes ACST-owned repos. If
  either tree ever shows up in a run's output, that means the ignore file is missing, stale, or
  (see next note) simply not matching under this run's mount setup — not that those repos are
  newly in scope. Treat any `acst/` or `vancopayments/` path in the output as **always** out of
  scope and filter it out yourself even if the tool's own `--ignore-prefix` filtering did not.
- **`--ignore-prefix` can silently filter nothing when run via `CHECK_GIT_REPOS=/mac-home`.**
  Confirmed 2026-09-16: even with a byte-identical, present ignore file on both hosts, the
  container-via-SSH scan still reported every `acst/`/`vancopayments/` repo. Cause: the ignore
  file's entries are written as `~/Projects/acst`-style paths, which expand against the
  container's own `$HOME` (`/home/kevini`) — but `CHECK_GIT_REPOS=/mac-home` walks
  `/mac-home/Projects/acst` instead, so the expanded ignore entry never matches the scanned path.
  The flag works when running natively against the real `$HOME` (e.g. `check-git-repos-shell` on
  the Mac itself, or the container scanning its own repos) but not in this cross-mount shape.
  **Do not trust `--ignore-prefix` to have filtered anything in the `CHECK_GIT_REPOS=/mac-home`
  case — manually strip any `Projects/acst/`, `Projects/vancopayments/`, or other ignore-listed
  prefix from the raw output before processing it**, regardless of whether the flag was passed.
- This skill intentionally combines the behavior of daily repo sync and platform TODO processing; if only TODO processing is needed, use `run-through-my-os-todos`.
