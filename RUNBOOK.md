---
title: RUNBOOK.md — skills
tags: [runbook, operations]
vault_link: runbooks/home-kinscoe-.claude-skills.md
source_path: /home/kinscoe/.claude/skills/RUNBOOK.md
---

> 📓 Indexed in the PKM knowledge vault at `runbooks/home-kinscoe-.claude-skills.md` (symlink → this file).
>
# RUNBOOK.md — skills

## Metadata

| Field | Value |
| --- | --- |
| **Owner** | Kevin Inscoe |
| **Last Updated** | 2026-12-16 |
| **Last Tested** | 2026-08-21 |
| **Expected Duration** | Varies by skill |
| **Risk Level** | Low — this repo holds prompts and wrappers, not services |
| **Repo** | `~/.claude/skills` (GitHub `kevinpinscoe/skills`) |

---

## Purpose

> The entry point for every runbook in the `skills` repo. Covers how skills are launched and how a
> new one is added, and points at the per-skill runbooks for those that need one.

This repo is a collection of AI task automation skills, browsed and run with the `skills` Go TUI
(a separate project, `skills-tui`). It is not a service, so most skills need no runbook — the ones
that carry operational detail worth writing down have their own, listed below. No skill in this
repo runs on a timer today.

Its working tree is `~/.claude/skills` — Claude Code's own officially-recognized skill path.
The `get-shit-done` plugin's ~65 `gsd-*` directories that used to share it were removed on
2026-11-20 (AI-146); `.gitignore` still excludes `gsd-*` as a guard. See `README.md` →
"Structure" for the full model. It also
holds `synced/`, the claude.ai skills Claude Code syncs in. That directory belongs to Claude Code:
it is gitignored, never committed, and absent from a fresh clone until Claude Code syncs (AI-189).

---

## When to Use This Runbook

- **Use when:** you need to find the runbook for a particular skill, you need the general launch
  procedure, or you are adding a skill.
- **Do NOT use when:** you are operating one specific skill — go straight to its own runbook in
  the list below.

---

## Prerequisites

- [ ] Claude Code CLI at `~/.local/bin/claude`
- [ ] `mise.toml` is present at the repo root: run `mise install && mise doctor` before committing
- [ ] The `skills` TUI binary at `/usr/bin/skills`, from the `skills-tui` RPM (`dnf install skills-tui`;
      source: `github.com/kevinpinscoe/skills-tui`). `~/private-tools/skills` is a wrapper ahead of it on
      `PATH`; on this host it only hands off to that binary

---

## Stack

| Component | Details |
| --- | --- |
| **Language / Runtime** | Markdown prompts; Bash `run.sh` wrappers; occasional Python helper scripts; Go TUI |
| **External Services** | Per skill — Gmail, Google Calendar, YouTrack, and Gitea appear in various skills |
| **Databases / File Stores** | None at the repo level |
| **Credentials / Secrets** | Never stored here. Secrets live in OpenBao — see `~/ai/directives/storing-secrets.md` |

---

## Step-by-Step Procedure

### Step 1 — Launch a skill interactively

**Why:** the chooser is the normal path; it lists every skill under `~/.claude/skills` that has
a `run.sh` or a `SKILL.md` and is not excluded by `.gitignore`.

```bash
skills
```

**If this fails:** a skill directory missing both `run.sh` and `SKILL.md`, or matched by
`.gitignore` (e.g. `gsd-*`), will not be listed — that is the filter working, not a fault.

### Step 2 — Run a skill directly

**Why:** bypasses the chooser for a skill you can name, and is how a timer would invoke one.

```bash
bash ~/.claude/skills/<skill-name>/run.sh
```

Skills without a `run.sh` are launched through the chooser, or by handing `SKILL.md` to Claude
Code yourself.

Inside a Claude Code session that is already open, type `/<skill-name>` instead. That loads the
skill into the current session and does not start a new one.

### Step 3 — Keep skills out of model context (once per host, AI-52)

**Why:** every model-invocable skill's description is loaded into every Claude Code session. This
repo's own skills opt out in their frontmatter (`disable-model-invocation: true`, tracked). The
untracked ones (the `vanco-skills` symlinks, and any plugin's skills) are opted out per host in
`~/.claude/settings.json` → `skillOverrides`, which git never carries. See `README.md`, "Why
skills outside `synced/` are user-invocable only".

Run after the first clone on a host, after pulling a change that adds a skill, and after any
plugin installs skills into `~/.claude/skills`:

```bash
git -C ~/.claude/skills pull --ff-only origin main
bash ~/.claude/skills/sync-skill-overrides.sh --check   # report only; exit 1 = gaps
bash ~/.claude/skills/sync-skill-overrides.sh           # add the missing overrides
```

The script only **adds** entries, backs up `settings.json` to `settings.json.bak-<timestamp>`
first, and keeps the file's mode (`0600`). It reports stale entries (skills no longer on disk)
but never deletes them. Restart open Claude Code sessions afterwards.

A skill this repo does not own that Kevin has explicitly made model-invocable goes in
`~/.claude/model-invocable-skills` on that host, one name per line, with the approving issue in
a `#` comment. The script skips it and prints it under `allowlisted:`. It also reports an
allowlisted skill that still has an override, and an allowlist entry with no skill on disk. The
file never goes in git: this repository is public (AI-108).

`gather` is the one skill this repo owns that is model-invocable (AI-209). It has no
frontmatter flag, so the script would add an override for it too: list it in
`~/.claude/model-invocable-skills` on every host as well (`gather  # AI-209`). Its name is
public already, so naming it here is safe.

### Step 4 — Add a new skill

**Why:** every skill has the same shape, and three things break quietly when it does not: the
chooser groups by `category:`, Claude Code matches `name:` to the directory, and a missing
`disable-model-invocation` line puts the skill back into every session's context. These steps
apply to whoever adds the skill: a person, an LLM, or a coding agent.

**1. Create the directory and its two files.** The name is `<category>-<verb-noun>`, lowercase
and hyphenated. Never use the `gsd-` prefix; it is gitignored.

```bash
cd ~/.claude/skills
NAME=docker-prune-unused-images        # your skill's directory name
mkdir "$NAME"
cp template.md "$NAME/SKILL.md"
cp food-make-me-a-bagel/run.sh "$NAME/run.sh"
```

That `run.sh` is the standard interactive wrapper, shared unchanged by most skills here. It
finds the `claude` CLI, then starts a normal session with the `SKILL.md` content framed as the
active task. It needs no editing. Write a different one only when the skill must run unattended
or needs a credential broker around it; `youtrack-create-alert-ticket/run.sh` is an example.

**2. Fill in `SKILL.md`.** Edit the frontmatter first:

| Field | Rule |
| --- | --- |
| `name:` | Exactly the directory name |
| `category:` | Lowercase, hyphenated slug matching the directory prefix, e.g. `docker`, `raspberry-pi-5` |
| `description:` | One sentence |
| `disable-model-invocation: true` | Leave it. Remove it only when Kevin has asked for a skill Claude may start on its own, and say why in the skill's `## Notes` |

Then write the sections the template lists: the H1 title, the one-sentence blockquote,
Prerequisites, Parameters (optional), Instructions as explicit numbered steps, Success Criteria,
and Notes (optional). Those keep that relative order. Additional `##` sections may go wherever
they help a reader understand or carry out the skill, but anything that governs a step —
a prerequisite, a restriction, or the conditions for an unattended invocation — goes before
the step it governs, so an agent reads it before acting. Delete the template's guidance note
from the finished skill. Helper scripts, tests and a skill's own `RUNBOOK.md` go in the same
directory. Never put a secret, token, or password in any of these files; this repo is
published on GitHub.

**3. Update the documentation.** Add the directory to the tree under "Structure" in `README.md`.
If the skill gets its own `RUNBOOK.md`, add it under "Subdirectory Runbooks" below.

**4. Check it.**

```bash
python3 validate_skills.py                        # compliance: must end "N of N owned skills comply"
bash sync-skill-overrides.sh --check              # this host: must end "ok: nothing to add"
skills                                            # this host: the skill appears under its category
```

`validate_skills.py` is the compliance check and works in any clone. The other two are checks
of this host's `~/.claude/skills`; "Verification" below explains the split.

**5. Commit on a branch and open a pull request against `main`.** Stage only the new directory and
the documentation you changed. In Kevin's own workflow the branch is named for the YouTrack
issue, and he merges the pull request himself.

**A skill that belongs to `vanco-skills`** is created in that repository, not here. This repo
then gets a relative symlink to it: add one entry to `LINKS` in `install.sh`, run
`bash install.sh`, and commit the symlink.

**If this fails:** each `FAIL` line from `validate_skills.py` names the problem to fix. A skill
missing from the chooser has no `SKILL.md` or `run.sh`, or is matched by `.gitignore`. A
`--check` that reports the new skill means it is missing the frontmatter flag.

### Step 5 — Migrating a checkout past the `synced/` untrack (AI-189)

**Status:** the FLDW and `core` were migrated on 2026-12-12 (AI-194, AI-195) and pull normally
again; the work Mac and `mac-container` follow 5d. This step is now needed only for a checkout
that still predates PR2 (an old clone, or a host that was offline). A new clone needs nothing.

`synced/` is written by Claude Code, not by this repository. AI-189 stopped Git tracking it in two
pull requests: PR1 shipped `scripts/migrate-synced-untrack.sh`, and PR2 (#61, `b53b800`) removed
`synced/` from the index and ignored it. **An ordinary `git pull` across PR2 is unsafe on a
checkout that still tracks `synced/`.** On a clean checkout Git deletes every file under `synced/`; on one whose
`manifest.json` Claude Code has changed, it refuses. Every existing checkout, the FLDW included,
therefore crosses PR2 with the script, never with `git pull`.

The script is Linux only. It never moves, deletes or rewrites anything under `synced/`. It also
never resets, stashes, cleans or force-checks-out the working tree, and never removes a Git lock
file. `--repo` is required: there is no default checkout.

**Exit codes:**

| Code | Meaning |
| --- | --- |
| `0` | Done (`migrate` prints `MIGRATED OK (backup and evidence: <dir>)`) |
| `1` | Verification failed. Nothing was deleted, and the journal and evidence are kept |
| `2` | Usage or precondition error (`ERROR: …`) |
| `3` | Stopped for a person (`STOP (needs Kevin): …`). Nothing unsafe was done, and the message gives the state and the next command |
| `4` | Nothing to do, for example PR2 is not published yet, or the checkout is already migrated |

#### 5a. Before PR2 merges: pull PR1 and install the pull guard

PR1 does not touch `synced/`, so an ordinary pull of it is safe on every checkout:

```bash
git -C ~/.claude/skills pull --ff-only
bash ~/.claude/skills/scripts/migrate-synced-untrack.sh guard install --repo "$HOME/.claude/skills"
bash ~/.claude/skills/scripts/migrate-synced-untrack.sh guard status --repo "$HOME/.claude/skills"   # installed
```

The guard saves `branch.main.merge` in `ai189.guard.original` and points it at a branch that does
not exist. From then on, `git pull` and `git pull --ff-only` refuse the checkout, and `/today`
reports it as skipped. `git fetch` still works. The guard does **not** stop an explicit
`git pull origin main` or `git merge origin/main`, so never type either in this checkout until it
is migrated. The guard is local Git configuration only: no hook, no remote change, and no tracked
file.

PR2 is merged only after every Linux checkout reports `installed` and the work Mac's checkout has
been verified or protected (AI-189).

#### 5b. After PR2 merges: migrate, with Claude Code stopped

1. Checkpoint and exit every Claude Code session on the host. `migrate` refuses while a `claude`
   process runs. `--allow-running-claude` exists only for testing, and may be used on a live
   checkout only with Kevin's separate authorization.
2. Read the plan. `inspect` changes nothing:

   ```bash
   bash ~/.claude/skills/scripts/migrate-synced-untrack.sh inspect --repo "$HOME/.claude/skills"
   ```

   `0` means ready, `3` means a person must look first, and `4` means nothing to do.
3. Migrate:

   ```bash
   bash ~/.claude/skills/scripts/migrate-synced-untrack.sh migrate --repo "$HOME/.claude/skills"
   ```

   It takes a private, verified backup under `~/backups/skills-synced/<UTC>-<host>-<pid>/`
   (directory `0700`, files `0600`), snapshots the working tree, and moves `main` to the untrack
   merge in the index only. It then fast-forwards past anything merged later and verifies the
   whole working tree against the snapshot. On success it removes the guard and restores the
   saved upstream.
4. Confirm: `MIGRATED OK` was printed, and `guard status` says `absent`.
   `git config --get branch.main.merge` is `refs/heads/main` again. `git status` shows nothing
   under `synced/`, and `git check-ignore -q synced` succeeds. Start Claude Code and check that the
   claude.ai skills are still offered and that a sync lands in `synced/`. Run `/today` and check
   that it pulls the repository instead of skipping it.

The backup message names exactly what was verified (content, type, mode, owner, nanosecond mtime,
symlink targets, POSIX ACLs and user xattrs). It also names anything it could not check, for
example `xattrs NOT checked: no getfattr` on a host without the `attr` package.

#### 5c. When a run did not finish

| Situation | What to do |
| --- | --- |
| Interrupted, failed or killed (`STOP`, exit `3`) | `migrate` refuses while `.git/ai-189-migrate.journal` exists. `recover --repo "$HOME/.claude/skills"` finishes the run and verifies it. `recover --undo` returns the index to `HEAD`, limited to `synced` and `.gitignore` |
| A Git lock file was left by a killed Git process | The script stops and names the lock. A person checks that no Git process is running, then removes the lock. The script never does |
| Verification failed (exit `1`) | Nothing was deleted. Compare against the backup with `verify-snapshot`, fix the cause, then `recover` |
| An ordinary pull deleted `synced/` on an unguarded checkout | `restore --backup <backup-dir> --repo "$HOME/.claude/skills"` puts back missing entries and never overwrites newer ones. Claude Code's next sync refreshes the rest |
| The checkout has local commits that touch `synced/` | The script stops. Kevin decides; nothing is reset automatically |
| The host is offline when PR2 merges | Nothing to hurry. The guarded checkout cannot be pulled by accident, and the script works from any number of commits behind |

Re-tracking `synced/`, or reverting PR2, needs Kevin's separate approval.

#### 5d. The work Mac and `mac-container`

The script does not run on macOS. The Mac's checkout is first verified, read-only, to confirm
that Claude Code's live `~/.claude/skills/synced` is a separate directory from the checkout.
After that, the checkout takes PR2 with an ordinary pull, which removes only its redundant
tracked copy. The live directory is snapshotted first and verified unchanged afterwards. If the
layout check finds anything else, nothing runs on the Mac until the procedure is revised.
`mac-container` shares the Mac's skills directory through `/mac-home` and is verified with it.
This is tracked in YouTrack WMI-103, WMI-104 and WMI-105.

#### Testing the script

```bash
bash scripts/test-migrate-synced-untrack.sh "$HOME/evidence/<ticket>/$(date -u +%Y%m%dT%H%M%SZ)"
```

The harness builds throwaway repositories under a temporary directory and sandboxes `HOME`, so it
never touches a live checkout. It exits `0` only when every check passes. `SKIP` lines, such as
the xattr checks on a host without `setfattr`, are reported and are not passes.

---

## Verification

The checks fall into two groups. **Portable repository checks** look only at the files in a
clone, so they give the same answer in any checkout on any host: `~/.claude/skills`, the work
Mac's `~/Projects/public/skills`, or an `ai-wt/` worktree. **Host-specific checks** look at
this host's `~/.claude/skills` and at state git never carries: what the chooser lists, whether
the `vanco-skills` links resolve, and `~/.claude/settings.json`.

Discovery and compliance are different questions. The chooser lists any directory holding a
`SKILL.md` **or** a `run.sh`, so being listed proves only that a skill can be found. Compliance
is stricter: an owned skill needs **both** files, an executable `run.sh`, and the frontmatter and
sections in `template.md`.

### Portable repository checks

```bash
python3 validate_skills.py          # from the repository root
python3 test_validate_skills.py     # the validator's own tests
python3 scripts/test-kuma-monitor-steps.py   # Uptime Kuma steps follow the one procedure (AI-236)
```

**Expected output:** the validator ends `N of N owned skills comply` and exits 0; the tests end
`OK`.

**Success criteria:** every owned skill — a real top-level directory that is not a symlink, not
gitignored, and not `synced/`, `ai-wt/`, a `gsd-*` directory or a dot-directory — has
`SKILL.md` and an executable `run.sh`, frontmatter with `name:` equal to the directory name, a
`category:` slug that prefixes it, `description:` and `disable-model-invocation: true`, an H1,
a `>` blockquote, and Prerequisites, Instructions and Success Criteria in order (Parameters and
Notes optional). Additional sections are allowed. A `FAIL` line names each problem, and the run
exits 1. The `EXCEPTIONS` table in `validate_skills.py` lifts named rules for named skills only,
each with its issue, and the `ok` line says which were used: today `gather` (AI-209), which is
model-invocable and keeps its bare name for `/gather`, and `review-bundle` (AI-213), which keeps
its bare name for `/review-bundle` and is user-invocable only like every other skill.

The validator also checks `synced/` (AI-189). It fails when `git ls-files -- synced` is
non-empty, when a file under the top-level `synced/` is not ignored, or when the repository's
own `.gitignore` does not ignore `synced/` through the root-anchored `/synced/` rule. The rule is
checked even when `synced/` does not exist yet, so a fresh clone is protected before Claude Code
first syncs; a negated, unanchored or `.git/info/exclude`-only rule fails. Otherwise it prints
`ok   not tracked, ignored by the root-anchored /synced/ rule`. A nested `foo/synced/` is not
affected. The check is skipped (`skipped`) only when `--root` is genuinely outside a Git
checkout, or below its top. Inside a checkout it fails closed: if Git cannot run or a Git
command fails, the run fails with `Git check failed … (failing closed)` and names the command.

The validator only reads. It runs no skill, changes no setting, and writes no file. It does not
follow the `vanco-skills` symlinks to identify skills: it lists them separately as linked
skills, which never fail the run. A link it reports as `does not resolve here` is **expected**
anywhere except `~/.claude/skills` on the FLDW layout, because the committed relative links
assume that location (see `README.md`, "Skills bridged in from `vanco-skills`").

### `daily-today` helper tests (AI-97)

`daily-today` syncs each repository in both directions through its read-only helper
`daily-today/repo-sync` (`classify`, `view-diff`, `restore-preview`). The helper's behaviour is
tested against throwaway Git fixtures from `git-fixture-harness`, which lives in
`~/private-tools` (KTA-119):

```bash
cd ~/.claude/skills/daily-today
python3 -m unittest discover -s tests -v
```

**Expected output:** `OK` (51 tests). Where `git-fixture-harness` is not on `PATH` the suite is
reported as skipped, not passed. The tests build their fixtures in a temporary directory and
point `HOME` at it, so no real repository and nothing in `~/tmp` is touched.

The skill asks its fixed-choice questions with Claude Code's question menu (AI-231).
`tests/test_menus.py` checks the menu table in `daily-today/SKILL.md`: no menu has more than four
options, every local-change choice is still available, and a protected change is never offered
commit, restore or rebase. It needs no fixtures, so it runs everywhere.

**Not covered by the tests:** the conversation itself — that each local change gets its menu,
that the questions read well, and that nothing happens without an answer. That is checked by
Kevin running `/daily-today`.

### YouTrack issue step in install skills (AI-219)

The skills that install a desktop application (`app-install-desktop-app`), install a
command-line tool (`command-line-install-command-line-command`), or create a self-hosted
container (`docker-create-a-self-hosted-docker-container`, `app-create-new-external-webapp`)
create or reuse, and start, a YouTrack issue before any change. Each one points at
`~/ai/directives/when-creating-a-youtrack-ticket.md` rather than restating it. A harness checks
the prompt text offline, with no YouTrack call and no install:

```bash
cd ~/.claude/skills
python3 -I scripts/test-youtrack-issue-step.py "$HOME/evidence/<ticket>/$(date -u +%Y%m%dT%H%M%SZ)"
```

**Expected output:** `59/59 checks passed`, exit `0`. It checks that the issue step comes before
the first changing step and that every earlier step is read-only. It also checks that an
explicit human project choice is accepted after one note, that the `FC` standing assignment is
kept, that an existing issue is reused, that a failed create or start stops the work, and that
closure waits for Kevin. It confirms that the projects the skills recommend exist in the guide,
that the directives carry the AI-219 policy, that the frontmatter is valid, and that
`sync-skill-overrides.sh --check` passes. Then it runs the same checks on broken copies in a
temporary directory, and each must fail. Set `DIRECTIVES=<dir>` to check a directives worktree.

**Not covered:** what an agent actually does when it runs the skill. That is a prompt, so it is
judged by Kevin's review and by running the skill.

### Host-specific checks

Discovery — what the chooser will list on this host:

```bash
find ~/.claude/skills -mindepth 1 -maxdepth 1 \( -type d -o -type l \) \
  ! -name 'gsd-*' ! -name '.*' ! -name ai-wt ! -name synced -print | \
  xargs -I{} sh -c 'test -e "{}/SKILL.md" -o -e "{}/run.sh" || echo "{}"'
```

**Expected output:** nothing. **Success criteria:** every directory and link the chooser would
consider holds a `SKILL.md` or a `run.sh`. Any path printed is a directory the TUI will not
list, or a `vanco-skills` link whose target is missing on this host. This says nothing about
compliance; that is the validator's job.

Model invocation — this host's `skillOverrides`:

```bash
bash ~/.claude/skills/sync-skill-overrides.sh --check
```

**Expected output:** ends `ok: nothing to add`, exit 0. **Success criteria:** every top-level
skill directory under `~/.claude/skills` that has a `SKILL.md` on this host is user-invocable
only: this repo's owned skills through their frontmatter flag, and the resolving
`vanco-skills` links (and any plugin skills) through a `skillOverrides` entry. The check skips a link
whose target is missing here, and it covers nothing outside `~/.claude/skills`'s top level.

**The `synced/` exception still holds.** The claude.ai skills under `synced/` are deliberately
model-invocable, and neither this check nor the validator looks inside `synced/` (`README.md`,
"Why skills outside `synced/` are user-invocable only"). In a new Claude Code session, the skill
list the model is shown contains none of this repo's skills, while
`/<skill-name>` still runs each one. The `synced/` skills may still appear in that list.

---

## Rollback Procedure

1. `cd ~/.claude/skills`
2. `git log --oneline -- <skill-name>/`
3. `git checkout <good-sha> -- <skill-name>/`

---

## Escalation

| Condition | Contact | How |
| --- | --- | --- |
| A skill modified files outside this repo unexpectedly | Kevin | Report before committing anything — see the side-effect rules in `CLAUDE.md` |

---

## Subdirectory Runbooks

- [`project-review-all-checkpoints/RUNBOOK.md`](project-review-all-checkpoints/RUNBOOK.md) — reviews every `CHECKPOINT.md` on this host; on demand, not scheduled
- [`review-bundle/RUNBOOK.md`](review-bundle/RUNBOOK.md) — `/review-bundle`: one Markdown file of a fresh issue export plus full or incremental pull request exports for an external AI reviewer; state in `~/.local/state/ai-review-bundle/`; on demand, tests run with `python3 test_review_bundle.py`
- [`youtrack-bundle-project-tickets-that-are-still-open/RUNBOOK.md`](youtrack-bundle-project-tickets-that-are-still-open/RUNBOOK.md) — bundles one YouTrack project's open issues (complete `yt-export` output) into `~/tmp/gather-youtrack-project-<name>.md`; on demand, read-only, tests run with `python3 test_bundle.py`

**Not listed here:** the `jira-*` skills, `daily-run-through-my-os-todo`, and nine of the
`youtrack-*` skills are symlinks into `~/Projects/private/vanco-skills/skills/` (`install.sh` has
the full list). Their skills and runbooks belong to that repository and are maintained there — per
`when-creating-a-runbook.md` step 4, a runbook for a tool in another repo is updated in that tool's
own repo. They appear in the chooser because the TUI follows the symlinks; they are not files this
repo owns. The other six `youtrack-*` skills are owned here. Only
`youtrack-bundle-project-tickets-that-are-still-open` has a runbook of its own, listed above.

---

## Troubleshooting

| Symptom | Likely Cause | Resolution |
| --- | --- | --- |
| A skill is not listed in the chooser | No `run.sh`/`SKILL.md`, or excluded by `.gitignore` | Add one, check `.gitignore`, or launch its `run.sh` directly |
| `validate_skills.py` reports `FAIL` for a skill the chooser lists | Listing needs only one of `SKILL.md`/`run.sh`; compliance needs both and the template's structure | Fix each problem the `FAIL` lines name; the chooser listing it is not evidence it complies |
| `validate_skills.py` fails a new top-level directory that is not a skill | The directory is not in the validator's `NON_SKILL_DIRS` and is not gitignored | Gitignore it if it is local junk, or add it to `NON_SKILL_DIRS` if it is tracked infrastructure |
| `git status` still shows changes under `synced/` (usually `manifest.json`) | The checkout predates the AI-189 untrack and has not been migrated | Do not commit, stash or pull. Migrate it with Step 5 (`inspect`, then `migrate` with Claude Code stopped) |
| `git pull` fails with `Your configuration specifies to merge with the ref 'refs/heads/AI-189-guard--run-scripts-migrate-synced-untrack-first'` | The AI-189 pull guard is installed and the checkout has not been migrated | Expected until Step 5b runs; `migrate` removes the guard on success. Never work around it with `git pull origin main` or `git merge origin/main` |
| `validate_skills.py` reports files under `synced/` tracked by Git | Something was committed with `git add -f`, or PR2 was reverted | Fix forward in a pull request: `git rm -r --cached synced` (files stay on disk). Re-tracking `synced/` needs Kevin's approval |
| `validate_skills.py` reports `synced/` not ignored, or ignored by some other rule | `/synced/` was removed from `.gitignore`, re-included by a later `!` rule, unanchored, or moved to `.git/info/exclude` | Restore the root-anchored `/synced/` line in the repository `.gitignore`, with no later rule re-including it |
| `validate_skills.py` reports `Git check failed … (failing closed)` | Git is not installed, the checkout's `.git` is broken, or a Git command failed | Fix Git or the checkout and rerun. The check never skips inside a checkout, so this is never a pass |
| `claude: command not found` in a `run.sh` | Non-interactive shell without `~/.local/bin` on `PATH` | The wrappers call `$HOME/.local/bin/claude` by absolute path; update the path if the CLI moved |
| A `vanco-skills` symlink (`jira-*`, some `youtrack-*`) is broken or missing | `vanco-skills` was moved, the link was clobbered, or it is an old absolute link | Run `bash ~/.claude/skills/install.sh`; it recreates the relative link (`../../Projects/private/vanco-skills/skills/<name>`) and reports `ok` for correct ones |
| `install.sh` prints `skip: … is not ~/.claude/skills` | The clone is elsewhere (the work Mac's `~/Projects/public/skills`, or an `ai-wt/` worktree), where the committed relative links cannot resolve | Expected — nothing was changed. On the Mac, `~/.claude/skills` is wired by `~/Projects/private/vanco-skills/wire-claude-skills.sh`. Set `VANCO_ROOT` only for a deliberate local rewrite |
| `git status` shows the `vanco-skills` symlinks modified after a pull | A pre-AI-53 absolute link was rewritten locally, or `VANCO_ROOT` was used | `git checkout -- <link>` to restore the committed relative text, then `bash ~/.claude/skills/install.sh` should report `ok` without changing it |
| Claude starts a skill on its own, or skill descriptions are back in every session's context | A new skill without the frontmatter flag, or new skills from a plugin install | `bash ~/.claude/skills/sync-skill-overrides.sh`, and add `disable-model-invocation: true` to any skill this repo owns |
| `--check` lists a skill Kevin made model-invocable as `missing override` | It is not in this host's `~/.claude/model-invocable-skills` | Add its name to that file. Never run the sync first: it would add the override and disable the skill |
| `/<skill-name>` is not recognized | The skill was set to `off` rather than `user-invocable-only`, or the session predates the change | Check `jq .skillOverrides ~/.claude/settings.json`; restart the session |

---

## Logs

Skills run in the foreground and report to the terminal. Nothing in this repo logs anywhere else
today. A skill that is later put on a user timer would log to the journal:

```bash
journalctl --user -u <skill-name>.service -n 100
```

---

## Monitoring

> Monitoring belongs to an individual timer-driven skill, not to the repository, and is recorded in
> that skill's own runbook `## Monitoring` section. No skill here runs on a timer today.

| Field | Value |
| --- | --- |
| **Monitoring** | **Waived at the repository level** — a repo of prompts has no run to monitor |
| **Rationale** | Nothing executes at the repo level. Each unattended skill carries its own monitoring decision in its own runbook |
| **Revisit when** | Something in this repo runs on a schedule other than through a per-skill timer |
| **Approved by** | Kevin Inscoe, 2026-08-12 |

---

## Maintenance Notes

- **Last game-day test:** 2026-08-21
- **Next scheduled review:** when a skill gains or loses a timer
- **Known drift risks:**
  - `skillOverrides` in `~/.claude/settings.json` is per-host and untracked. A plugin that
    installs skills here leaves them model-invocable until `sync-skill-overrides.sh` is re-run
    on that host (AI-52).
  - The `## Structure` tree in `README.md` and the runbook list above are both maintained by hand
    and drift as skills are added. `CLAUDE.md` requires the README tree to be updated whenever a
    skill is added, renamed, or removed; this list needs the same care.
  - The two dead legacy directories that used to sit under `skills/daily/` and
    `skills/task-management/` (an empty, no-`SKILL.md` directory and a misspelled empty one) were
    dropped entirely during the FSM-3 flattening rather than migrated — nothing to track here now.
  - `synced/` is rewritten whenever Claude Code syncs the claude.ai skills. Since AI-189 it is
    gitignored and never committed, so a sync no longer leaves the working tree modified and no
    `chore: sync claude.ai …` commits are made. The validator fails if it is ever tracked again.
  - `.git/ai-189-migrate.lock` stays in a migrated checkout. It is the migration script's own
    lock file, not a Git lock, and is harmless; `check-git-repos` may report the repo `LOCKED`
    because of it.
  - `validate_skills.py` encodes `template.md`'s required sections and order, and the list of
    tracked non-skill directories (`NON_SKILL_DIRS`). A change to either has to be made in the
    validator and its tests in the same pull request.
