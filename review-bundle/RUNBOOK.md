---
title: RUNBOOK.md — review-bundle
tags: [runbook, operations]
vault_link: runbooks/home-kinscoe-.claude-skills-review-bundle.md
source_path: /home/kinscoe/.claude/skills/review-bundle/RUNBOOK.md
---

> 📓 Indexed in the PKM knowledge vault at `runbooks/home-kinscoe-.claude-skills-review-bundle.md` (symlink → this file).

# RUNBOOK.md — review-bundle

## Metadata

| Field                 | Value                                                                  |
| --------------------- | ---------------------------------------------------------------------- |
| **Owner**             | Kevin Inscoe                                                           |
| **Last Updated**      | 2026-12-16 (AI-213)                                                    |
| **Last Tested**       | 2026-12-16 — offline test suite; live acceptance run pending           |
| **Expected Duration** | Under a minute per run; longer when `prgather` must fetch a head       |
| **Risk Level**        | Low (reads forges and YouTrack; writes only `~/tmp` and its own state) |
| **Repo**              | `~/.claude/skills` (`review-bundle/`)                                  |

---

## Purpose

`/review-bundle` turns the YouTrack issue a Claude Code session is working, and that issue's pull
requests, into **one** Markdown file to upload to an external AI reviewer. The first bundle for a
pull request carries its complete contents (`prgather`); later bundles carry only what changed
since the last *exported* head (`prdiff --since`). Every bundle carries a fresh `yt-export` of the
issue. The skill is `SKILL.md`; the work is `review_bundle.py`.

It is separate from `/gather` (`../gather/`), which bundles the files a session showed Kevin.
Both read the presented-paths hook's log; neither changes the other.

---

## When to Use This Runbook

- **Use when:** a `/review-bundle` run fails, reports an incomplete bundle, exports more or less
  than expected, or its state needs inspecting or resetting.
- **Do NOT use when:** the problem is inside `prgather`, `prdiff`, `gather` or `yt-export`
  themselves — those are in `~/private-tools/RUNBOOK.md`.

---

## Prerequisites

- [ ] `python3` 3.9 or later (standard library only).
- [ ] `yt-export`, `prgather`, `prdiff`, `gather` on `PATH`: `command -v yt-export prgather prdiff gather`.
- [ ] The presented-paths hook installed: `python3 -I ~/ai/hooks/presented-paths/install.py status`.
- [ ] If `mise.toml` is present in the repo: run `mise install && mise doctor` before proceeding.

---

## Stack

| Component                   | Details                                                                     |
| --------------------------- | --------------------------------------------------------------------------- |
| **Language / Runtime**      | Python 3, run as `python3 -I`                                               |
| **External Services**       | YouTrack (via `yt-export`); Gitea and github.com (via `prdiff`'s API layer) |
| **Databases / File Stores** | State `~/.local/state/ai-review-bundle/`; bundles `~/tmp/review-*.md`       |
| **Staging**                 | `~/tmp/.review-bundle/<bundle-id>-*`, removed after each run                |
| **Credentials / Secrets**   | None of its own; the tools' routes (Parzival, `gh`) are used unchanged      |

---

## How a run decides what to export

| Pull request                                         | Export                          | Manifest says                       |
| ---------------------------------------------------- | ------------------------------- | ----------------------------------- |
| No baseline recorded for it under this issue         | `prgather` (complete)           | `full`, "first export"              |
| `full` given                                         | `prgather` (complete)           | `full`, "forced complete export"    |
| Head equals the baseline                             | nothing                         | `unchanged`                         |
| Baseline still one of its commits (forge's list)     | `prdiff --since <baseline>`     | `incremental`, both heads           |
| Baseline no longer one of its commits                | `prgather` (complete)           | `full`, "rebase or force push"      |
| Merged or closed (not named with `--include`)        | nothing                         | `skipped`                           |
| Unreadable, or any export or check failing           | nothing                         | `failed`; the bundle is INCOMPLETE  |

**Fallback to `prgather` is decided only by the forge's commit list.** A `prdiff` failure for any
other reason (authentication, network, no local clone) is a failure, reported as such.

**Which pull requests belong to the issue.** Those the session reported (the presented-paths log)
plus any `--include`. **When the session has no presented-paths log, the run stops (exit 3,
`confirm`) and writes nothing** until Kevin confirms; it then runs with `--without-session-log`,
bundles only the pull requests he named, and says so in three places: the title ends
`— PR discovery unavailable`, the manifest's `Status` carries a warning, and its
`Pull request discovery` line reads `UNAVAILABLE`. A head branch that is the key, or `<user>/<KEY>[-suffix]`, places it (the
rule `prgather` itself uses); else a title naming that key alone. A pull request naming another
key is left out and listed under `excluded`. One naming no key, or several including this one,
stops the run with exit 3 so the skill can ask.

**Integrity checks.** Each tool's output is moved into the run's own staging directory as soon as
the tool reports it, and must be newer than the tool's start. Staged names carry the forge host,
owner, repository and number (`20-github-com-<owner>-<repo>-pr<n>-full-<head>.md`,
`30-…-pr<n>-<base>..<head>.diff`), so same-named repositories on other forges or owners, even
with the same pull request number and commit hash, never share a name. A `prgather` bundle is then compared
section by section with `git show <head>:<path>` in the worktree it was built from: an
uncommitted, stale or foreign file fails it, and every pull request file missing from it must be
one that is not text at the head. A `prdiff` header must name the pull request's URL, the
baseline and the head. The head is read from the forge before and after each export; if it moved,
or a check failed, the export is tried again (3 attempts in all), then reported as failed.

---

## State registry

Location: `~/.local/state/ai-review-bundle/` (mode `0700`), on this host only. It is never
committed, never copied between hosts, and holds no credentials, tokens or exported source.

| File            | Contents                                                                                      |
| --------------- | --------------------------------------------------------------------------------------------- |
| `registry.json` | `{"version": 1, "prs": {…}, "issues": {…}}` — written atomically under the lock               |
| `history.jsonl` | One line per bundle written: id, issue, time, session, output path, complete, state advanced  |
| `lock`          | `flock` target; held briefly to read the registry and to commit it                            |

A `prs` key is `<youtrack-host>/<ISSUE>|<forge-host>/<owner>/<repo>#<n>`, and its value records
`url`, `last_head` (the last **successfully exported** head — not a record of review or
approval), `previous_head`, `exported_at`, `bundle_id`, `method`, plus the key's parts. An
`issues` entry records the issue's last complete `bundle_id`, shown as "Previous bundle".

**When state advances:** only after a bundle is complete, written and verified, and then for
every exported pull request at once. An incomplete bundle advances nothing. If another run changed
one of the same baselines while this one ran, nothing is advanced and the run says so
(`state_note`); the bundle is still correct against the baselines it used.

---

## Step-by-Step Procedure

### Step 1 — Run it in the session

**Why:** the skill needs the session's id and its presented-paths log.

```text
/review-bundle            # incremental where possible
/review-bundle full       # complete exports for a fresh, independent review
/review-bundle AI-123     # a specific issue
```

**Expected output:** a verified `~/tmp/review-<KEY>-<YYYY-MM-DD-HH-MM-SS>.md` and one line per pull
request (`full`, `incremental`, `unchanged`, `skipped` or `failed`).

**If this fails:** see Troubleshooting.

### Step 2 — Run the backend by hand (diagnosis)

```bash
python3 -I ~/.claude/skills/review-bundle/review_bundle.py plan --session <SESSION_ID> --key <KEY>
python3 -I ~/.claude/skills/review-bundle/review_bundle.py run  --session <SESSION_ID> --key <KEY>
```

`plan` reads and places the pull requests without exporting anything.

---

## Verification

```bash
python3 -I ~/.claude/skills/review-bundle/test_review_bundle.py
python3 -m json.tool ~/.local/state/ai-review-bundle/registry.json >/dev/null && echo registry ok
```

**Expected output:** `OK` at the end of the tests, and `registry ok`.

**Success criteria:** the bundle exists, starts with `# Review bundle <KEY>` (or `# INCOMPLETE
review bundle …`), and its manifest lists every pull request with both heads and its method.

---

## Recovery

- **Missing state:** nothing to do. Every pull request is exported in full on the next run.
- **Unreadable or wrong-version `registry.json`:** the run stops with exit 2 and writes nothing.
  Move it aside, then run again (every pull request gets a complete export):

  ```bash
  mv ~/.local/state/ai-review-bundle/registry.json \
     ~/.local/state/ai-review-bundle/registry.json.bad-$(date +%Y%m%d%H%M%S)
  ```

- **A baseline you no longer trust:** run `/review-bundle full`. Its bundle is complete on its
  own and resets the baselines for every pull request it exports.
- **Incomplete bundle:** fix the failure named in the manifest and run again; the same changes
  are exported, because no baseline moved.
- **A kept staging directory** (named in the error after a `gather` failure) holds the exports of
  that run; delete it when done: `rm -r ~/tmp/.review-bundle/<bundle-id>-*`.

---

## Rollback Procedure

1. Remove the skill directory from a checkout, or revert its commit; nothing outside
   `~/.claude/skills/review-bundle/` depends on it.
2. Optionally remove its state: `rm -r ~/.local/state/ai-review-bundle`.

---

## Related Runbooks

- [`RUNBOOK.md`](../RUNBOOK.md) — the skills repository's root runbook
- `~/private-tools/RUNBOOK.md` — `gather`, `prgather`, `prdiff`, `yt-export`
- `~/ai/hooks/presented-paths/RUNBOOK.md` — the hook that records the session's pull requests

---

## Troubleshooting

| Symptom | Likely Cause | Resolution |
| ------- | ------------ | ---------- |
| Exit 3 with `confirm` (`no_session_log`) | The hook is not installed, or recorded nothing for this session | Install or check the hook; or confirm and name the pull requests (`--without-session-log --include URL`) |
| A pull request is missing | It was never reported in a reply, or the hook is not installed | Name it after the command (`/review-bundle <url>`); check the hook's `status` |
| Exit 3 every time for one pull request | Neither its branch nor its title names one key | Answer the question; the skill reruns with `--include` or `--exclude` |
| `failed`: "prdiff failed: … 401" | Forge credentials | Fix the route (`gh auth status`, Parzival); not a baseline problem, so no fallback |
| `failed`: "differs from its content at head" | `prgather` bundled a worktree with uncommitted or stale changes | Commit or stash in that worktree, then run again |
| `failed`: "head moved … during the export" | Commits were pushed while it ran | Run again when pushing has stopped |
| Exit 2: "another review-bundle run holds …lock" | A run in another session is committing state | Wait and run again |
| Exit 2: "yt-export … failed" | YouTrack route | `yt-export <KEY>` by hand; see `~/private-tools/RUNBOOK.md` |

---

## Logs

```bash
tail -n 5 ~/.local/state/ai-review-bundle/history.jsonl
```

---

## Monitoring

Not applicable: an on-demand skill run by hand inside a session, not a job, service or
automation (`when-establishing-monitoring-for-a-job-or-service.md`).
