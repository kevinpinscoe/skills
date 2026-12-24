# My personal skills

There are repetitive prompts which have graduated into skills.

Many of these skills are run from the command line; over time they will become agentic.

## Skills TUI

The [`skills` TUI](https://github.com/kevinpinscoe/skills-tui) lets you browse and launch skills interactively from the terminal.

## How skills work

A skill is a directory holding at least two files. `SKILL.md` is the instructions, written for
an AI agent to carry out. `run.sh` is a wrapper that starts Claude Code with those instructions
as its task. A skill may also carry optional helper scripts, tests, and documentation of its own
(a `RUNBOOK.md`, for example) beside those two. This section is for anyone working in this repo:
a person, an LLM, or a coding agent. The same rules apply to all three.

### Creating a skill

1. Make a directory at the top level of this repo named `<category>-<verb-noun>`, lowercase and
   hyphenated, for example `prescription-check-for-refills`. Never start the name with `gsd-`;
   that prefix is still gitignored, left over from the removed `get-shit-done` plugin.
2. Copy `template.md` to `<directory>/SKILL.md` and fill it in. In the frontmatter, `name:` must
   equal the directory name exactly, `category:` is the lowercase slug the chooser groups by, and
   `disable-model-invocation: true` stays as it is.
3. Copy the standard `run.sh` from an existing skill into the directory. It needs no editing.
4. Add the new directory to the tree under "Structure" below.
5. Run the checks, including `python3 validate_skills.py`, then open a pull request against
   `main`.

The exact commands, the checks, and the special cases are in `RUNBOOK.md`, Step 4.

### Running a skill

| How | Command | When to use it |
| --- | --- | --- |
| The chooser | `skills` | Browsing, or when you do not remember the name |
| Directly | `bash ~/.claude/skills/<skill-name>/run.sh` | You know the name, or a script or timer is calling it |
| Inside Claude Code | type `/<skill-name>` | You are already in a session |

The first two start a new Claude Code session with the `SKILL.md` content as its task. The
third loads the skill into the session you are in. An agent that is not Claude Code cannot use
`run.sh`; it reads the skill's `SKILL.md` and follows its Instructions section directly.

### When Claude Code loads a skill

**Nothing from these skills is in Claude Code's context when a session starts**, with one
exception, `gather` (below). A skill's `SKILL.md` is read only when the skill is invoked in one of
the three ways above.

By default Claude Code does more than that: it puts the name and description of every skill into
every session, so that it can decide on its own to start one. This repo turns that off. Each
skill here sets `disable-model-invocation: true`, which removes it from that startup list and
means Claude never starts it unprompted. Skills this repo cannot edit get the same result from a
per-host setting. "Why skills outside `synced/` are user-invocable only" below has the detail,
including the exceptions.

## Structure

This repo's working tree lives at **`~/.claude/skills`** — Claude Code's own
officially-recognized skill path — flat, one level deep: **skill directory** → **`SKILL.md`**,
paired with a **`run.sh`** that launches it. Third-party content installed into that same
directory belongs in this repo's `.gitignore`. The `gsd-*` pattern there is a leftover guard:
the `get-shit-done` plugin that installed ~65 `gsd-*` directories was removed on 2026-11-20
(AI-146) after its upstream repository was archived.
Every skill directory in this repo carries a `run.sh` — see "Why every skill has a `run.sh`"
below.

Directory names carry their old category as a naming-convention prefix
(`docker-create-a-self-hosted-docker-container`) purely for human browsability — there is no
category subdirectory. `skills-tui` determines a skill's actual category from a `category:`
field in its `SKILL.md` frontmatter, never from the directory name (several categories are
themselves multi-hyphen — `raspberry-pi-5`, `task-management`, `command-line` — so parsing the
prefix back out of the name would be ambiguous).

```text
~/.claude/skills/
├── ai-save-session-transcript/  # /ai-save-session-transcript: archive this session's transcript under its ticket (AI-225)
│   ├── SKILL.md
│   └── run.sh                # explains that it runs inside a session
├── app-create-new-external-webapp/
│   ├── SKILL.md
│   └── run.sh
├── app-install-desktop-app/
│   ├── SKILL.md
│   └── run.sh
├── command-line-install-command-line-command/
│   ├── SKILL.md
│   └── run.sh
├── daily-run-through-my-os-todo/      # symlink → vanco-skills
├── daily-run-through-my-os-todos/
│   ├── SKILL.md
│   └── run.sh
├── daily-today/
│   ├── SKILL.md
│   ├── repo-sync             # read-only helper: classify, view-diff, restore-preview (AI-97)
│   ├── run.sh
│   └── tests/                # test_repo_sync.py, built on git-fixture-harness (KTA-119)
├── decision-kevins-values-system-decision-matrix/
│   ├── SKILL.md
│   └── run.sh
├── docker-check-for-or-upgrade-docker-containers-on-this-system/
│   ├── SKILL.md
│   └── run.sh
├── docker-create-a-self-hosted-docker-container/
│   ├── SKILL.md
│   └── run.sh
├── food-make-me-a-bagel/
│   ├── SKILL.md
│   └── run.sh
├── gather/                   # /gather: one tar.gz of a session's files, issue export and PR diffs (AI-209, AI-229; model-invocable)
│   ├── SKILL.md
│   ├── run.sh                # explains that it runs inside a session
│   ├── collect.py            # reads the presented-paths hook log; runs gather and yt-export; writes the archive
│   └── test_collect.py       # its offline tests
├── git-clone-a-repo/
│   ├── SKILL.md
│   └── run.sh
├── git-create-a-repo/
│   ├── SKILL.md
│   ├── run.sh
│   └── category-chooser.py   # runtime category chooser (reads profile.yml live)
├── jira-create-a-jira-ticket/         # symlink → vanco-skills, see below
├── jira-create-jira-tickets-bookmark/ # symlink → vanco-skills
├── jira-update-menu-app-yaml-from-jira-html/  # symlink → vanco-skills
├── knowledge-create-a-pcm-note/
│   ├── SKILL.md
│   └── run.sh
├── knowledge-create-a-pkm-note/
│   ├── SKILL.md
│   └── run.sh
├── knowledge-first-moc-level/
│   ├── SKILL.md
│   └── run.sh
├── knowledge-second-moc-level/
│   ├── SKILL.md
│   └── run.sh
├── knowledge-third-moc-level/
│   ├── SKILL.md
│   └── run.sh
├── parzival-maintain-k-fed-config/
│   ├── SKILL.md
│   └── run.sh
├── prescription-check-for-refills/
│   ├── SKILL.md
│   ├── check-for-refills.py     # reads the prescription inventory's Next due rows
│   └── run.sh
├── project-review-all-checkpoints/
│   ├── SKILL.md
│   ├── RUNBOOK.md
│   ├── collect-checkpoints.py   # parses every CHECKPOINT.md the host reports
│   └── run.sh
├── raspberry-pi-5-unplanned-restart/
│   ├── SKILL.md
│   └── run.sh
├── review-bundle/            # /review-bundle: issue + PR review bundle for an external AI reviewer (AI-213)
│   ├── SKILL.md
│   ├── RUNBOOK.md            # decision table, state registry layout, recovery
│   ├── run.sh                # explains that it runs inside a session
│   ├── review_bundle.py      # yt-export, prgather/prdiff per PR, gather writes the bundle
│   └── test_review_bundle.py # its offline tests (stub tools, fixture repos)
├── services-check-improvmx-logs/
│   ├── SKILL.md
│   └── run.sh
├── task-management-human-todos/
│   ├── SKILL.md
│   └── run.sh
├── task-management-os-todo/
│   ├── SKILL.md
│   └── run.sh
├── youtrack-bundle-project-tickets-that-are-still-open/
│   ├── SKILL.md
│   ├── RUNBOOK.md
│   ├── bundle.py             # selection, yt-export per issue, overview; gather writes the bundle
│   ├── run.sh
│   └── test_bundle.py        # offline tests
├── youtrack-check-for-duplicate-tickets-and-tag/       # symlink → vanco-skills
├── youtrack-create-a-security-triage-investigation/
│   ├── SKILL.md
│   └── run.sh
├── youtrack-create-a-youtrack-project/                 # symlink → vanco-skills
├── youtrack-create-alert-ticket/
│   ├── SKILL.md
│   ├── create_alert_ticket.py
│   ├── run.sh
│   └── run_inner.sh          # the work itself; run.sh wraps it in the credential broker
├── youtrack-create-ticket-in-youtrack/                 # symlink → vanco-skills
├── youtrack-get-my-assigned-tickets-from-jira-into-youtrack/  # symlink → vanco-skills
├── youtrack-insert-specific-jira-ticket-in-youtrack/   # symlink → vanco-skills
├── youtrack-move-a-youtrack-ticket/
│   ├── SKILL.md
│   ├── run.sh
│   └── scripts/              # yt_move.py, yt-move (parzival wrapper), tests, fixtures
├── youtrack-prioritize-youtrack-tickets/
│   ├── SKILL.md
│   ├── run.sh
│   └── scripts/              # yt_backlog.py, yt-backlog (parzival wrapper), tests
├── youtrack-read-updates-from-tasks-and-generate-stand-up/    # symlink → vanco-skills
├── youtrack-reconcile/                                 # symlink → vanco-skills
├── youtrack-report-a-fldw-dns-issue-and-investigate/
│   ├── SKILL.md
│   └── run.sh
├── youtrack-report-a-fldw-swap-issue-and-investigate/
│   ├── SKILL.md
│   └── run.sh
├── youtrack-report-a-problem/                          # symlink → vanco-skills
├── youtrack-sync-jira-ticket-status-with-youtrack/     # symlink → vanco-skills
├── synced/            # claude.ai skills — Claude Code's, never committed (gitignored), see below
├── scripts/           # repo tooling, not skills: the AI-189 migration script and its harness, the AI-219 issue-step harness
├── install.sh
├── sync-skill-overrides.sh   # per-host: keeps untracked skills out of model context
├── validate_skills.py    # read-only owned-skill compliance check; also fails if synced/ is tracked
├── test_validate_skills.py   # its offline tests, run against temporary fixtures
├── template.md
├── mise.toml          # pins Python for the skill helper scripts
├── LICENSE
├── ai-wt/             # project worktrees, one per YouTrack issue — gitignored
└── ...                # this repo's own README.md, RUNBOOK.md, CLAUDE.md, etc.
```

The `skills` command reads `~/.claude/skills` by default (overridable via `SKILLS_DIR`), lists
directories that contain a `run.sh` or a `SKILL.md`, and excludes anything matched by
`~/.claude/skills/.gitignore` — which is how third-party content installed there stays out of
the chooser without the tool needing to know anything about it specifically.

### Skills synced in from claude.ai

`synced/` is not a skill directory, and it is not this repository's. Claude Code writes the
claude.ai account's skills into it (`docx`, `pdf`, `pptx`, `xlsx`, `deep-research` and others),
one level further down under an ID-named directory, with a `manifest.json` and a
`.last-complete-round` marker, and rewrites it on every host's sync. Since AI-189 it belongs to
Claude Code alone:

- **Never committed.** `.gitignore` carries the root-anchored `/synced/` (a nested `foo/synced/`
  is unaffected), and nothing under it is tracked. Never `git add` anything there, `-f`
  included. `validate_skills.py` fails if a file under `synced/` is tracked or not ignored, or
  if `.gitignore` loses the `/synced/` rule, even in a fresh clone where `synced/` does not
  exist yet.
- **A fresh clone has no `synced/`.** It appears only after Claude Code syncs on that host, and
  each host's copy is that host's own; there is nothing to pull or push.
- **Do not edit it by hand.** The next sync overwrites any edit, and Git keeps no history of it.

The chooser does not list it, because `synced/` itself holds neither a `SKILL.md` nor a
`run.sh`. `sync-skill-overrides.sh` does not look inside it either. A checkout made before
AI-189 that still tracks `synced/` is migrated with `scripts/migrate-synced-untrack.sh`
(RUNBOOK.md), never with a plain `git pull`.

### Skills bridged in from `vanco-skills`

`jira-*`, the `youtrack-*` entries marked as symlinks in the tree above, and
`daily-run-through-my-os-todo` are symlinks — their content lives
in, and is owned by, the private `~/Projects/private/vanco-skills` repo, not this one. Git
tracks only the symlinks, and they are **relative** (`../../Projects/private/vanco-skills/skills/<name>`,
resolved from `~/.claude/skills`), so the committed text is identical on every host and never needs a
local rewrite (AI-53). `install.sh` recreates them if a target goes missing or a link gets clobbered,
and rewrites an old absolute link to the relative form; see `RUNBOOK.md`. The relative text assumes
this repo is checked out at `~/.claude/skills` (the FLDW layout). Where it is not — the work Mac keeps
its clone at `~/Projects/public/skills` and wires `~/.claude/skills` with `vanco-skills`'s
`wire-claude-skills.sh` — the links dangle inside the clone (harmless: Claude Code reads only
`~/.claude/skills`), and `install.sh` leaves them untouched and says so. `vanco-skills` itself now matches this naming convention (flat
`jira-<skill-name>`/`youtrack-<skill-name>` directories with complete frontmatter) as of
WORK-193.

### Why every skill has a `run.sh`

When a skill directory has no `run.sh`, `skills` falls back to launching Claude Code with the
raw `SKILL.md` content as the prompt and no framing around it — which can read as more
background documentation rather than an active task to execute, instead of being acted on.
Every skill here now ships a `run.sh` that wraps its `SKILL.md` content in an explicit "this is
your active task, begin at Step 1" directive before invoking `claude`, run as a normal
interactive session (no `-p`, no `--dangerously-skip-permissions`) unless the skill is meant to
run unattended. An earlier ticket, `FSM-2`, tried to make `skills-tui` itself refuse a
no-`run.sh` skill directory — it's now `Wont do`, superseded by this flat + `.gitignore`-filtered
layout (`FSM-3`), which solves the same underlying problem (distinguishing "mine" from
"bundled") without needing `run.sh` presence as the signal.

### Why skills outside `synced/` are user-invocable only

Claude Code puts the name and description of every skill it may invoke on its own into the
model's context at the start of **every** session. With ~40 skills here, that costs tokens in
every session for skills that are only ever run on purpose,
by typing `/<skill-name>` or through `skills`/`run.sh`. So none of those are model-invocable
(AI-52):

- **Skills this repo owns** set `disable-model-invocation: true` in their `SKILL.md`
  frontmatter, and so does `template.md`. That setting is tracked, so it reaches every host
  with `git pull`.
- **Skills this repo does not own** (the `vanco-skills` symlinks, and any plugin's skills) cannot carry
  that edit. `sync-skill-overrides.sh` covers them instead: for every skill that does not set
  the flag, it adds a `"<skill>": "user-invocable-only"` entry under `skillOverrides` in the
  host's `~/.claude/settings.json`. That file is per-machine and never reaches git, so the
  script is **run once on each host** after pulling, and again after any plugin installs skills.
  See `RUNBOOK.md`.
- **A skill this repo does not own that Kevin has made model-invocable** is named in the host's
  `~/.claude/model-invocable-skills` allowlist (one name per line, `#` comments). The script
  skips it and lists it as `allowlisted`, so `--check` still passes. The file is per-host and
  never in git, because this repository is public and a private skill's name must not be
  published (AI-108).

**One skill this repo owns is model-invocable by Kevin's explicit decision: `gather`
(AI-209)**, so saying "gather bundle" in a session starts it as well as `/gather`. Its
`SKILL.md` has no `disable-model-invocation` line, and its name has no category prefix so the
command is `/gather`. `validate_skills.py` names both exceptions in its `EXCEPTIONS` table and
reports them. Because `sync-skill-overrides.sh` would otherwise give it a user-invocable-only
override, `gather` is also listed in each host's `~/.claude/model-invocable-skills`; that is safe
to name here, since the skill itself is public.

**The claude.ai skills under `synced/` are outside this rule.** They stay model-invocable, so
Claude can start one on its own and their descriptions are loaded into each session. Neither
mechanism above reaches them: this repo does not write their frontmatter, and
`sync-skill-overrides.sh` does not look inside `synced/`.

Neither change affects `/<skill-name>`, `skills`, or `run.sh`, which pass the `SKILL.md`
content to `claude` directly. What changes is that Claude no longer starts a skill on its own.
To make a skill model-invocable again, remove the flag from its frontmatter. Do that only
deliberately — see `~/ai/directives/when-creating-a-new-skill.md`.
