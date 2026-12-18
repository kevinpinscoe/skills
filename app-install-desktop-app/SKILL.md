---
name: app-install-desktop-app
category: app
description: Install a desktop application on the current host and create a runbook in ~/Projects/private/app-configuration.
disable-model-invocation: true
---

# Install a Desktop App

> Install a desktop application on the current host (Fedora KDE Plasma, macOS, or Raspberry Pi 5/Debian), create a runbook in ~/Projects/private/app-configuration, and optionally document install steps for other platforms.

## Prerequisites

- Official installation documentation (or a reputable source) for the application and target platform
- `~/Projects/private/app-configuration` repo accessible and writable
- `~/todo/mac/TODO.md` and `~/todo/rpi/TODO.md` writable (for cross-platform TODO entries)
- YouTrack access for the issue in step 4: the issue helper `~/Projects/private/youtrack.kevininscoe.com/scripts/yt-issue/run.sh` and, on a host where the directive requires it, `parzival` and `yt-elapsed`

## Instructions

1. **Read directives** — read the following files in full before taking any other action:
   - `~/.dotfiles/CLAUDE.md` — install paths, `gitsign` warning, GNU Stow conventions
   - `~/todo/CLAUDE.md` — TODO entry format and folder mapping
   - `~/ai/directives/when-working-in-a-git-tracked-repo.md` — rules for any work in a git repo, including the commit workflow and guardrails that apply in `~/.dotfiles` and `~/todo`
   - `~/ai/directives/when-creating-a-runbook.md` — runbook structure and template (required before step 5)

2. **Detect current platform** — run `uname -s` and `uname -m`; on Linux also read `/etc/os-release`. Record the platform for use in step 5 (platform-specific config subdirectories inside the app directory, if needed):
   - `fedora` for Fedora KDE Plasma
   - `mac` for macOS
   - `rpi5` for Raspberry Pi 5 (Debian Trixie)

3. **Gather information** — ask one question at a time; wait for each answer before asking the next:
   - Application name → derive `<app-slug>` (lowercase, spaces → hyphens, e.g. `it-commander`)
   - Primary website link
   - Installation documentation link for this OS/platform
   - Preferred install method (package manager / vendor download / Flatpak / Snap / Homebrew, etc.)

4. **Create or reuse, and start, the YouTrack issue for this install — before any change.** Running this skill authorizes filing the issue the install needs. Only read-only preflight comes first: the questions and checks above that identify the install, the target host and any existing issue. Nothing is downloaded, installed, written or configured until this step has finished. This step only orders the work; the authority for each part is the directive it names, read from disk now rather than from memory:
   1. Read `~/ai/directives/when-creating-a-youtrack-ticket.md` and `~/ai/directives/youtrack-project-name-guide.md`. On a Work host, that host's own copy of the YouTrack directive governs, through its own access route and credential. Track there only a personal install the user authorizes. If the install is employer work, the employer's process governs: ask whether to track it in YouTrack at all, and never put employer-confidential detail in the issue.
   2. Ask whether a YouTrack issue already exists for this install. If the user names one that fits, reuse it and create nothing.
   3. Otherwise settle the project by the directive's §1. Recommend the project the guide gives a desktop application. Under its *Tool vs App* rule that is usually `APP`, or `KSA` for a credential tool, but it depends on what the software does. Give the guide's reason and wait for the user's choice. If the user has named a project, use it. If it contradicts the guide, say so once and then proceed with their choice: no second confirmation and no refusal. Never choose a project yourself.
   4. Create the issue with the directive's §2–§6 fields, `Affected host` set to the host the install is on, using `~/Projects/private/youtrack.kevininscoe.com/scripts/yt-issue/run.sh create`, which picks the right route for this host. Hand back the issue's full URL as bare text.
   5. Start it with the directive's §7 start transaction, as that directive defines it for this host.
   6. **If creating, reusing or starting the issue fails, stop.** Report which operation failed, and do not go on with the install.

   Do every later step under this issue. Record on it, as the work happens: the install method, the installed version, the affected host, any configuration changed, the verification results, and anything left unresolved. Log each commit made in any repo to it (directive §12).

5. **Create the runbook** — write `~/Projects/private/app-configuration/apps/<app-slug>/RUNBOOK.md`. Use `~/ai/directives/runbook-template.md` as the base structure, adapting it to desktop app documentation. If the app has platform-specific config files, place them under `~/Projects/private/app-configuration/apps/<app-slug>/<platform>/`. At minimum include:
   - `# <App Name>`
   - `## Summary` — brief description of what the app does
   - `## Links` — unordered list: main website, install docs, source repo (if applicable), community/support links (if applicable)
   - `## Operation` — exact install steps/commands, config file locations, post-install setup
   - `## Troubleshooting` — leave blank unless issues occur

   Follow all rules in `~/ai/directives/when-creating-a-runbook.md`.

6. **Install and verify** — install the application, then ask the user to confirm the app is installed and launches without errors. Record any issues and resolutions in `## Troubleshooting`.

7. **Cross-platform inquiry** — ask one question at a time; wait for each answer before asking the next:

   **macOS**: "Should this app also be installed on macOS?"
   - If yes: ask for the macOS install docs URL (research if not provided); add a `## macOS` section to `~/Projects/private/app-configuration/apps/<app-slug>/RUNBOOK.md` populated for macOS; append a TODO entry to `~/todo/mac/TODO.md`:
     ```
     YYYY-MM-DD <install command>  # install <App Name> on macOS (see <docs URL>, consult runbook: ~/Projects/private/app-configuration/apps/<app-slug>/RUNBOOK.md)
     ```

   **Raspberry Pi 5**: "Should this app also be installed on Raspberry Pi 5 (Debian Trixie)?"
   - If yes: ask for the RPi5 install docs URL (research if not provided); add a `## Raspberry Pi 5` section to `~/Projects/private/app-configuration/apps/<app-slug>/RUNBOOK.md` populated for Debian Trixie ARM64; append a TODO entry to `~/todo/rpi/TODO.md`:
     ```
     YYYY-MM-DD <install command>  # install <App Name> on Raspberry Pi 5 Debian Trixie (see <docs URL>, consult runbook: ~/Projects/private/app-configuration/apps/<app-slug>/RUNBOOK.md)
     ```

8. **Commit and push all changed repos** — do not mark the skill complete until every modified repo is pushed. For each repo (`~/Projects/private/app-configuration`, `~/todo`, or both):
   1. Show a summary of files changed and the proposed commit message.
   2. Ask for explicit confirmation before committing.
   3. Stage only the relevant files (never `git add -A`), commit, and push to origin.
   - Commit message: `chore: add <app-slug> runbook` (for `app-configuration`), `chore: add <app-slug> TODO entries` (for `~/todo`)

9. **Close out the YouTrack issue's work period.** Post a summary comment covering the install's method, version, host, configuration changes, verification and any remaining problems, if not already recorded. Write the stop per the directive's §9. Report what was delivered and verified, then ask the user whether to close the issue (§10). Never close it without their approval.

## Success Criteria

- A YouTrack issue for the install was created or reused, and started, before any install change. It records the method, version, host, configuration, verification and remaining problems
- `~/Projects/private/app-configuration/apps/<app-slug>/RUNBOOK.md` exists and is populated
- The app is confirmed installed and launches without errors on the current host
- Cross-platform sections added to the runbook (if requested) and TODO entries appended (if requested)
- All modified repos committed and pushed

## Notes

- Always use today's date (not a relative date) in TODO entries.
- Keep each TODO entry on a single line.
- Platform-specific config files (scripts, assets) go in `~/Projects/private/app-configuration/apps/<app-slug>/<platform>/`.
