---
name: daily-today
category: daily
description: Pulls ~/todo and runs pre-sync TODO entries first, syncs daily working repos, resolves user-approved divergence, then walks through the current platform TODO file.
disable-model-invocation: true
---

# Today

> Pulls ~/todo and runs pre-sync TODO entries first, syncs daily working repos, resolves user-approved divergence, then walks through the current platform TODO file.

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

- Git is installed, and `python3` (3.9 or later) for the skill's helper
  `~/.claude/skills/daily-today/repo-sync`
- The user is present and ready to answer one prompt per local change, approve merges, and
  confirm TODO actions
- The target repositories that exist locally have configured remotes
- Network access is available for `git pull` and `git push`

## How to ask: menus (AI-231)

Ask every question that has a fixed set of answers with Claude Code's question menu, the
`AskUserQuestion` tool, not as a line of text. Load it with `ToolSearch` first if it is deferred.

| Question | Step | Options |
| --- | --- | --- |
| Local change, nothing incoming | 6 | Commit and push / View diff / Restore / Skip |
| Local change, branch behind or diverged | 6 | Commit, rebase and push / View diff / Restore / Skip |
| Delete an untracked file for good | 6 | Keep it / Delete it |
| Delete a tracked file from the remote | 6 | Keep it / Delete it |
| Protected change | 6b | View diff / Route to change workflow / Skip |
| Remote changes | 5, 6a | Merge / Rebase / View diff / Skip |
| Push commits made before this run | 6a | Push / Skip |
| Branch alignment | 8 | Switch and keep / Switch and delete / Leave as is |
| TODO entry | 2b, 10 | Do it now / Skip |
| TODO entry already complete | 2b, 10 | Remove it / Keep it |
| Commit the TODO removals | 11 | Commit / Leave uncommitted |
| Push `~/todo` | 11 | Push / Leave unpushed |

- **One decision per menu, one menu at a time.**
- **Keep it short.** The question names the repository, the file and what the change is, plus at
  most one fact that affects the choice, in two sentences or fewer. The user may see only the
  menu, so it must make sense without the text above it. Do not write an explanation before it.
- **Background goes in the final report**, not before a menu: skipped repositories, clean
  checks, branch state. Say it earlier only when it changes the answer. The reasons step 6b
  requires for a protected change always come before its menu.
- **Four options at most.** The tool allows no more, and adds "Other" for a typed answer. A typed
  choice counts exactly like a menu option, including one the menu left out (`rebase`,
  `commit-and-push`), except where the step forbids it.
- **Leave out an option that a step forbids or that is not safe yet**, and say why in the question.
- **No answer is not a choice.** If the menu is dismissed or the answer is unclear, change
  nothing and ask again.
- **Where the menu is not available** (another agent, or a run without the tool), ask the same
  question as one line of text, in the form each step shows.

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
      this run touches in steps 2b and 9–11) and **`$HOST_CATEGORY`** (Work or Home — used only to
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

   b. **Pull `~/todo` first, then run the pre-sync TODO entries (AI-212)** — before step 3 scans
      or syncs any other repository:

      - **Pull `~/todo` on its own, first.** Run `repo-sync classify ~/todo` and handle it exactly
        as steps 5–7 do (`git pull --ff-only` when behind, one prompt per local change, never a
        stash). Other hosts and agents add entries to the TODO files during the day — KSA-279's
        landed 18 minutes before the run that missed them — so the file has to be current before
        it is read. If `~/todo` cannot be brought up to date (fetch failed, divergence skipped),
        tell the user the TODO file may be stale and ask whether to go on.
      - **Read `$TODO_HOST`'s `TODO.md`** — the one file step 9 names for this host, and no other.
      - **Find the pre-sync entries.** A pre-sync entry is one that must happen *before* a
        repository is pulled, synced or otherwise updated: it says so ("Do this BEFORE the dotfiles
        pull", "ORDER MATTERS", "only AFTER the check above"), or the instructions it points to say
        so (a ticket comment saying a pull of that repository counts as an update). Name the
        repository it gates. If it is unclear whether an entry gates a pull, ask.
      - **Run each pre-sync entry now**, in file order, before step 3. Explain it, name the
        repository it gates, and ask whether to perform it now. If the user says yes, perform it
        in full exactly as step 10 performs an item — including everything the entry points to
        (a ticket comment's procedure, a check script, posting its result). Running the entry is
        the point of this step; deferring it to step 10 is what broke the order before. When it
        is done, remove its line under step 10's rules.
      - **Hold the gated repository.** Until its pre-sync entry has passed, steps 5–7 do not pull,
        merge or rebase it, whatever `check-git-repos` reports. It stays held for the whole run if
        the user skips the entry, if the entry fails, or if the entry's own stop condition fires
        (KSA-279: "If the check finds this host relying on that store … DO NOT run this update").
        Only an explicit "pull it anyway" from the user, after being told what the entry says,
        releases it. Report every held repository in step 12 with the reason.
      - Entries that only have to run *after* the gated pull (KSA-279's `install.sh`) are not
        pre-sync entries; they stay for step 10, which runs after the sync.
      - **Worked example — KSA-279 on `core`, 2026-12-15.** `~/todo/rpi/TODO.md` said to run the
        store-dependency check from KSA-279 comment 7-24962 "BEFORE the dotfiles pull", and comment
        7-25045 said a pull of `~/.dotfiles` main counts as the update. The run pulled `~/todo` and
        `~/.dotfiles` in one batch and read the TODO file afterwards, so the pull removed the
        global `credential.helper store` before the check had run. With this step, `~/todo` is
        pulled first, the check runs and posts "Store check: core", and `~/.dotfiles` is pulled
        only once it reports no dependency.

   c. **GitHub credential policy check (work-macbook only, KSA-367)** — when `$TODO_HOST` is
      `mac` and `~/bin/audit-agent-credential-paths.sh` is executable, run its read-only gate
      every time, after `~/todo` and before step 3, so drift another application made (as
      `gh auth setup-git` did on 2026-12-23) is caught without anyone remembering to look:

      ```bash
      ~/bin/audit-agent-credential-paths.sh --check-github-policy --repo "$HOME/.dotfiles" \
        > ~/tmp/today-github-policy-$(date +%Y%m%d-%H%M%S).txt 2>&1
      ```

      Then read the file and report by exit status, without printing the whole file:
      - `0`: one line, `GitHub credential policy: no drift in what was checked`.
      - `3`: open the report with a heading line `GITHUB CREDENTIAL POLICY DRIFT`, then each
        `DRIFT` and `FAILED` line and the report's path. Repeat it at the top of step 12.
      - `4`: the same, headed `GITHUB CREDENTIAL POLICY NOT VERIFIED`: a check could not be
        completed, which proves nothing either way.
      - anything else, or the script absent or not executable: say the check could not run
        and why. Say it again in step 12.

      Never repair drift from this skill and never retry another way. The fixes (restoring the
      managed file, logging out a native `gh` login, setting `git_protocol`) are Kevin's
      decisions, made through the change workflow. Carry on with steps 3–11. Drift does not
      stop unrelated repositories or TODO items. A drifted `~/.dotfiles` change is still
      handled as a protected change (step 6b).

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
   - Run `~/.claude/skills/daily-today/repo-sync classify <repo>`. It fetches (`git fetch
     --prune`), then prints the sync state (`in-sync`, `behind`, `ahead`, `diverged`,
     `no-upstream` or `detached`) and every local change as a numbered list, with probable
     tool-made renames already paired up. It never changes the repository. Tell the user that
     summary — **do not print diffs**; a diff is shown only when the user asks for one (step 6).
   - If it reports `fetch failed`, or a rebase or merge already in progress, report the repo
     and skip it rather than working around it.
   - It lists an untracked `CHECKPOINT.md` as ignored and counts existing stashes; report the
     stash count, and never create, apply, pop or drop a stash (see the Notes).
   - **Protected changes (KSA-367).** classify marks a local change `[PROTECTED: …]`, with a
     `why:` line per path, when it touches a security-sensitive path listed in
     `daily-today/protected-paths.json`: git configuration and credential helpers (the managed
     `~/.dotfiles/git/` tree above all), GitHub CLI auth configuration, agent credential
     wrappers (the `gh` wrapper, Parzival config, `with-credentials`), and security and
     credential policy files. It prints `PROTECTED OUTGOING:` when an unpushed commit touches
     one. Detection covers staged and unstaged changes, additions, deletions and renames (both
     names), and **every** outgoing commit, inspected one by one, so a protected change that a
     later commit reverted still counts. A merge commit counts for the paths it changes against
     every parent. `OUTGOING NOT INSPECTED:` means the push destination or the outgoing history
     could not be established. That repository is not pushed. `STAGED PROTECTED:` names a protected
     change already in the index. Commit around it only as step 6's commit procedure says. If classify fails because the list cannot be read, treat
     every change in that repo as protected. Handle these as step 6b says, then go on with the
     repo's other changes and the other repos.
   - Stage only the paths of the change being handled. Never use `git add -A` or `git add .`.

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

5. **Bring remote changes down** — using the state from step 4:
   - `no-upstream` or `detached`: report the repo as skipped for that reason and continue.
   - **Held by a pre-sync TODO entry (step 2b)**: do not pull, merge or rebase it; report it as
     held, with the entry, and go on to its local changes (step 6) only if the entry allows it.
   - `in-sync` or `ahead`: nothing to pull; go to step 6.
   - `behind`: run `git pull --ff-only`. If Git refuses because a local change would be
     overwritten, do **not** stash: tell the user, handle the local changes first (step 6),
     then pull again.
   - `diverged`: show the commits on each side (`git log --oneline @{u}..HEAD` and
     `git log --oneline HEAD..@{u}`) and the one-line summary `git diff --stat HEAD...@{u}`.
     Do not print the full diff. Ask with the *Remote changes* menu; as text:
     `Remote changes: merge, rebase, view diff or skip`.
     - **view diff**: run `repo-sync view-diff <repo> --incoming`, give the user the
       `bash ~/tmp/…` line it prints to run in another terminal, and ask again.
     - **merge**: `git merge @{u}`; conflicts go to step 7.
     - **rebase**: `git pull --rebase` — never with `--autostash`. It needs a clean working
       tree, so if there are local changes, handle them first (step 6) and rebase then. A
       protected change that is left in place keeps the tree dirty, so rebase is unavailable
       in that repository for this run. Say so and offer merge or skip instead. Conflicts go to
       step 7.
     - Either way the result is pushed only through step 6a's push gate.
     - **skip**: leave the repo as it is and report it.

6. **Local changes — one prompt per change.** For each change in the classify list, in order,
   ask with the *Local change* menu (a change marked PROTECTED gets step 6b's menu instead).
   Use the *behind or diverged* row when the branch still has incoming commits and rebase is
   possible; otherwise use the *nothing incoming* row. As text:

   ```text
   Local change <n> (<what it is>): commit-and-push, restore, view diff, rebase or skip
   ```

   For a **probable rename** (a deleted tracked file plus an untracked file with identical
   content), say so in `<what it is>` and give classify's recommendation before asking —
   restore when the new name looks machine-generated (for example
   `report-20261018062931.pdf`), otherwise review. Never take any of these actions without the
   user's choice, and **never offer or use `git stash`**.

   - **view diff**: run `repo-sync view-diff <repo> <paths…>`. It writes a script under
     `~/tmp` and prints `bash ~/tmp/today-diff-….sh`; give the user that line to run in another
     terminal, away from this session, then ask the same prompt again for the same change.
   - **restore**: run `repo-sync restore-preview <repo> <paths…>` and tell the user its
     one-line summary of what would be discarded. If it says an untracked file would be deleted
     and cannot be recovered, ask once more (*Keep it* / *Delete it*) before doing it. Then run exactly the
     commands it printed.
   - **commit-and-push**: propose a commit message and let the user change it: put the message
     in the description of the menu's commit option, so choosing it approves the message, and
     "Other" takes different wording. **If the change
     deletes a tracked file, ask the user to confirm deleting that specific path from the
     remote first**; without that confirmation, leave it uncommitted. Then commit **only that
     change's paths**, always this way, so nothing else that is staged (an already-staged
     protected file above all) can ride along:

     ```bash
     git add -- <paths…>
     git commit --only -F <message-file> -- <paths…>
     ~/.claude/skills/daily-today/repo-sync verify-commit <repo> <paths…>
     ```

     For a rename, `<paths…>` is both names. `--only` commits exactly those paths and leaves
     every other staged entry staged and unchanged. Never use a bare `git commit` or `-a`. If
     `verify-commit` exits non-zero, the commit took more than the change. Stop work in that
     repository: do not push it, and report what it printed. Do **not** reset, amend, unstage or
     restore anything to repair it. The protected change stays exactly as it is, and the
     repair goes through the change workflow. Push in step 6a.
   - **rebase**: commit the change exactly as commit-and-push does, then bring the remote
     changes in under it with `git pull --rebase` (never `--autostash`), resolving any conflict
     here and now (step 7), then push in step 6a. If other changes are still uncommitted, Git
     refuses to rebase; ask about those changes first and rebase once they are settled. Do not
     offer rebase while a protected change is present in the repository: it stays uncommitted,
     so the rebase cannot run.
   - **skip**: leave the change exactly as it is. It is listed in the final report.

6a. **Push** — once every change in the repo has an answer:
   - Check whether the push remote is `no_push`: `git remote get-url --push origin 2>/dev/null`.
     If it is, skip the push, note the repo in the final report (step 12) and move on.
   - **The push gate (KSA-367): immediately before every push attempt**, including each retry
     after a merge, a rebase or a rejected push, and the `~/todo` push in step 11, run:

     ```bash
     ~/.claude/skills/daily-today/repo-sync push-check <repo>
     ```

     It refreshes the push destination's ref and inspects every commit that push would send.
     - exit `0` with `PUSH WITH: git push --no-follow-tags --recurse-submodules=no <remote>
       refs/heads/<b>:refs/heads/<b>`: push with **exactly that command**, never a bare
       `git push`. Then the destination is the one that was checked, and no tag or submodule is
       pushed implicitly. `NOTHING TO PUSH` means skip the push.
     - It refuses (exit `4`) when the remote pushes to a different URL than it fetches from, or to
       several URLs, or is `no_push`. The range it inspected is only valid for the URL it fetched.
     - exit `3` (`REFUSED: … protected change(s)`): do not push the repository from this
       skill, even if the user asks or the commits predate this run. Report the commits, paths
       and `why:` lines as needing the change workflow (step 6b), and move on.
     - exit `4` or any other failure (`REFUSED:` the destination or the history could not be
       established, an operation in progress, `no_push`): do not push, report the reason, and
       move on. Never push "to see what happens".
   - Commits made in this run for commit-and-push or rebase are pushed once the gate passes;
     the user's choice was the approval. Local commits that already existed before this run
     are pushed only after asking, and only through the gate.
   - If the push is rejected as non-fast-forward, run `git fetch`, show the incoming commits
     and `git diff --stat HEAD...@{u}`, and ask with the *Remote changes* menu exactly as in
     step 5. Then run the gate again before pushing again.

6b. **Protected changes (KSA-367)** — a change classify marks `[PROTECTED: …]`:
   - **Say why before asking:** the repository, each path, and its `why:` reason. For the
     managed `~/.dotfiles/git/.gitconfig`, add that a tool such as `gh auth setup-git` can
     rewrite it, as on 2026-12-23. That change replaced the managed GitHub credential helper
     and was nearly committed by this skill on 2026-12-28.
   - Ask with the *Protected change* menu; as text:

     ```text
     Protected change <n> (<repo>: <paths>): view diff, route to change workflow or skip
     ```

   - **Never offer or take commit-and-push, restore or rebase** for it, even if the user names
     one: a protected change is reviewed and authorized separately, in a ticket with a worktree
     and a reviewed PR, or restored deliberately in that ticket. **Never restore, discard,
     check out or stash it automatically**, even when it looks accidental: the working copy may
     be the only evidence of what changed it.
   - **view diff**: as in step 6 (a `~/tmp` script for another terminal), then ask again.
   - **route to change workflow**: leave the change exactly as it is, and record it for the
     final report as needing a ticket, with the repo, paths and reasons. The skill does not
     open the ticket or the worktree itself. On work-macbook, suggest also running
     `~/bin/audit-agent-credential-paths.sh --check-github-policy` when the path is git or gh
     configuration.
   - **skip**: leave it as it is; it is listed in the final report as a protected change left
     in place.
   - Then go on with the repo's other changes (step 6). An ordinary change in the same repo
     can still be committed and pushed, staged by its own paths only, as long as no outgoing
     commit is protected (step 6a). Then continue with the other repos and the TODO walk.

7. **Resolve conflicts** — for a merge or a rebase that stops on conflicts:
   - List the conflicted files with `git status --short`. Offer `repo-sync view-diff <repo>
     <file>` for the detail rather than printing every hunk.
   - **A conflicted file on a protected path (KSA-367) is not resolved by this skill.** Check
     each one with `repo-sync classify <repo> --no-fetch`, or against `protected-paths.json`.
     Explain why it is protected and offer only: abort the merge or rebase this run started
     (`git merge --abort` / `git rebase --abort`, with the user's choice), or leave it as it
     is for the change workflow. Never pick a side for it, and never stage it.
   - Ask the user how to resolve each file (keep local, keep remote, or edit it together)
     before editing it.
   - Stage only the resolved files. For a merge, commit with a clear message such as
     `Merge remote changes for daily sync`; for a rebase, run `git rebase --continue`. The
     result is pushed only through step 6a's push gate.
   - If the user wants to back out, `git merge --abort` or `git rebase --abort` returns the
     repo to where it was before.
   - If a merge completes without conflicts and Git created the merge commit, report its hash.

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
      If there are staged, modified, or untracked files, or any stash entries, report it to the user and ask what should happen to that work (commit it or leave it — never stash it) before proceeding. Existing stash entries are reported only; never create, apply, pop or drop one. Do not switch or delete branches while uncommitted work exists unless the user has given explicit instructions for how to handle it.

   d. **Check for open pull requests** — check for PRs or unmerged commits:
      - If `gh` is available and the remote is GitHub, run: `gh pr list --head <current-branch> --json number,title,url`
      - If `tea` is available and the remote is Gitea, run: `tea pr list --output simple` and filter by the current branch
      - In all cases, run `git log origin/<default>..<current> --oneline` to show commits not yet merged into the default branch
      Report any open PRs or unmerged commits to the user before suggesting deletion.

   e. **Ask the user what to do** — give a short summary of the findings and ask with the *Branch alignment* menu:
      1. Switch to the default branch and **keep** the current branch (no deletion)
      2. Switch to the default branch and **delete** the current branch locally — only offer this option if there is no uncommitted work, no open PRs, and no unmerged commits; otherwise explain why it is not safe yet
      3. Leave the repo on the current branch and skip it for now
      Do not take any branch action until the user has chosen.

   Protected changes (KSA-367) are never carried, committed or discarded by a branch action.
   Do not switch away from a branch that has a protected local change, and never delete a
   branch whose unpushed commits include one (`repo-sync push-check` exit 3). Report it for
   the change workflow. Pushing a branch here goes through step 6a's push gate like any other
   push.

   f. **Execute the user's choice** — if the user chooses to switch:
      - Run `git checkout <default>` then `git pull --ff-only`.
      - If deletion was approved, run `git branch -d <branch>` (safe delete; will refuse if unmerged). Only escalate to `git branch -D` (force delete) if the user explicitly requests it after being warned that unmerged commits will be lost.

9. **Open the platform TODO file** — using `$TODO_HOST` resolved in step 2a (by hostname, not
   OS family), select the **one** file for this host and open only that file:
   - `mac` -> `~/todo/mac/TODO.md`
   - `fedora` -> `~/todo/FLDW/TODO.md` (FLDW only — the directory is `FLDW`, not `fedora`)
   - `rpi` -> `~/todo/rpi/TODO.md`
   - `mac-container` -> `~/todo/mac-container/TODO.md`

   Do not open, cat, or grep any other host's `TODO.md` as part of this step — this run is
   scoped to `$TODO_HOST`'s single file for the remainder of steps 9–11.

10. **Walk through TODO items** — read the selected `TODO.md` top-to-bottom. Entries already
    run in step 2b were removed there; one the user skipped in step 2b is not asked about again.
    For each line:
    - Briefly explain the task and ask the user whether it should be performed now.
    - If the user says yes, perform the task interactively, asking clarifying questions as needed.
    - If the user says no or asks to skip it, leave the line in place and move to the next item.
    - If the task is already complete, show the evidence and ask whether to remove it as complete.
    - When a task is completed or the user confirms it is already complete, remove only that line from the platform `TODO.md`. Do not reorder or modify other lines.

11. **Commit TODO removals** — if any lines were removed from the platform TODO file:
    - Show the diff for the changed `TODO.md`.
    - Ask the user whether to commit the removal.
    - If approved, stage only the changed platform `TODO.md` and commit only that path:
      ```
      git -C ~/todo add -- <platform>/TODO.md
      git -C ~/todo commit --only -m "todo: mark completed items done on <platform>" -- <platform>/TODO.md
      ~/.claude/skills/daily-today/repo-sync verify-commit ~/todo <platform>/TODO.md
      ```
    - Ask separately before pushing `~/todo`, and push it through step 6a's push gate.

12. **Final report** — for each repo processed, say what came down (pulled, merged or
    rebased commits), what went up (pushed commits), and what was left uncommitted and why
    (skipped by the user, deletion not confirmed, rebase blocked by skipped changes, no
    upstream, no_push). Then summarize:
    - Repos pulled cleanly
    - Repos merged after user approval
    - Repos pushed after user approval
    - Repos with a `no_push` remote: pulled normally, push skipped automatically
    - Repos on a non-default branch: whether switched, kept, or skipped; and whether any branches were deleted
    - Pre-sync TODO entries run in step 2b, and their results
    - Repos held by a pre-sync TODO entry, and why (entry skipped, failed, or its stop condition fired)
    - **GitHub credential policy (step 2c, work-macbook)**: first in the report when it found drift, was not verified, or could not run, with the `DRIFT`/`FAILED` lines and the report path; otherwise one line
    - Protected changes and protected outgoing commits (KSA-367): repo, paths, reasons, and the choice made (routed to the change workflow, or skipped); none was committed, pushed or restored
    - Repos not pushed because the push gate refused them, with its `REFUSED:` reason
    - TODO items completed and removed
    - TODO items skipped and left in place

## Success Criteria

- Every repo flagged by `check-git-repos` was fetched and either pulled, merged with user approval, pushed with user approval, or explicitly reported as skipped because it lacked an upstream or had an unresolved issue.
- No missing directory produced a complaint during processing.
- Every repo was handled in both directions in one run: remote changes brought down, then
  each local change answered through its menu.
- Every fixed-choice question was asked with the menu, or as one line of text where the menu
  was not available, and nothing was done without an answer.
- No diff was printed unless the user chose *view diff*, and each *view diff* produced a
  `~/tmp` script for the user to run in another terminal.
- Every probable tool-made rename was reported as one change, with its restore or review
  recommendation, before anything was committed.
- Nothing was committed, restored, rebased or pushed without the user's choice, no tracked file
  was deleted from the remote without confirmation of that path, and `git stash` was never used.
- On work-macbook the GitHub credential policy gate ran (step 2c) and its result was reported,
  drift prominently, without stopping unrelated work.
- Every push ran the exact command `repo-sync push-check` printed, immediately after it passed;
  no repository was pushed after a refusal, and every commit used `git commit --only` and
  passed `verify-commit`.
- No change or outgoing commit marked PROTECTED was committed, pushed, restored, rebased or
  stashed by the skill; each was explained with its repo, paths and reasons, and was
  routed to the change workflow or skipped, while other repos and ordinary changes went on.
- No divergent branches were merged or rebased before the user saw the summary and chose.
- Merge conflict resolutions were committed after approval.
- Every repo on a non-default branch was reported with its current branch, default branch, and outstanding commit delta; uncommitted work and open PRs were surfaced before any branch action; the user chose the outcome and no branch was deleted without explicit approval.
- `git branch -D` (force delete) was only used when the user explicitly requested it after being warned about unmerged commits.
- `~/todo` was pulled before any other repository was scanned or synced, and every pre-sync TODO
  entry was offered and, when the user agreed, run in full before the repository it gates was
  pulled; no gated repository was pulled before its entry passed, unless the user said to pull it
  anyway.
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
- **`~/todo` first, pre-sync entries before the sync (AI-212).** A TODO entry can require work
  before a repository is pulled — KSA-279's store check had to precede any `~/.dotfiles` pull.
  Reading the TODO file only after the sync made that impossible, so step 2b pulls `~/todo`,
  runs those entries, and holds the repositories they gate. It is the one TODO read before the
  sync; everything else still waits for step 10.
- Use absolute dates in any generated TODO or commit context when dates matter.
- **Never stash (AI-97).** Stashes get lost. The skill never creates, applies, pops or drops a
  stash and never uses `--autostash`; where Git needs a clean tree, the local changes are
  answered first. Existing stash entries are only reported (`git stash list` reads them).
- **Protected paths (KSA-367).** `daily-today/protected-paths.json` lists the security-
  sensitive paths (paths only, never content; this repository is public): global patterns
  for every repo, plus per-repository rules keyed by the `owner/repo` of its origin URL.
  Add a path there, never an exception in the procedure. classify reads and validates it on
  every run and fails, instead of protecting nothing, when it is unreadable or invalid. The
  file itself is protected. `push-check` and `verify-commit` are the only gates before a push
  and after a commit. The 2026-12-23 `gh auth setup-git`
  overwrite of `~/.dotfiles/git/.gitconfig` is why it exists. Tests:
  `daily-today/tests/test_protected_paths.py`.
- **`repo-sync` is read-only.** It never changes the working tree, index, branches or stashes;
  `classify` only fetches, and `view-diff` only writes its script under `~/tmp`. All changes are
  made by the skill's own Git commands after the user chooses. Its tests are
  `daily-today/tests/test_repo_sync.py`, built on `git-fixture-harness` (KTA-119): run
  `python3 -m unittest discover -s tests -v` from `~/.claude/skills/daily-today`.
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
