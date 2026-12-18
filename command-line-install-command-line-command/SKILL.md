---
name: command-line-install-command-line-command
category: command-line
description: Prompts me for required information before installing a command line tool, generates a cheat sheet, and creates a runbook in ~/Projects/private/app-configuration
disable-model-invocation: true
---

# Install a Command-Line Tool

> Install a command-line tool (script or binary) on the current host, generate a cheat sheet in `~/cheats`, and append TODO entries to `~/todo/<os>/TODO.md` for each other host the user selects. There are four possible hosts (`fedora`, `mac`, `rpi`, `mac-container`); the user picks which of the non-current hosts to target from a checkbox (multi-select) prompt.

## Prerequisites

- Run on the FLDW, `work-macbook` (mac local) or the Raspberry Pi — **never inside `mac-container`**. Since WMI-45 the container sees `~/.dotfiles`, `~/cheats`, `~/todo` and `~/Projects/private/app-configuration` only through a read-only mirror or not at all. `mac-container` remains a valid *target* host (steps 2, 5 and 7); its install happens from its own TODO entry.
- `~/Projects/private/app-configuration` repo accessible and writable
- `~/.dotfiles` repo accessible and writable (`~/cheats` is a GNU Stow symlink into `~/.dotfiles/home/cheats/`)
- `~/todo/<os>/TODO.md` writable for each target OS
- Network access to download the tool or its documentation
- YouTrack access for the issue in step 3: the issue helper `~/Projects/private/youtrack.kevininscoe.com/scripts/yt-issue/run.sh` and, on a host where the directive requires it, `parzival` and `yt-elapsed`

## Instructions

0. **Refuse to run inside `mac-container`** — before anything else, check the host. If `/mac-home` exists or `hostname` is `mac-container`, stop immediately: tell the user this skill must be run on `work-macbook` (mac local) instead, and take no other action. `run.sh` carries the same guard; this step covers launches that bypass it.

1. **Read grounding files** — read the following files in full before taking any other action:
   - `~/.dotfiles/CLAUDE.md` — binary install paths, gitsign warning, stow structure
   - `~/todo/CLAUDE.md` — TODO entry format and folder mapping
   - `~/ai/directives/when-working-in-a-git-tracked-repo.md` — rules for any work in a git repo, including the commit workflow and guardrails that apply in `~/.dotfiles` and `~/todo`
   - `~/ai/directives/when-creating-a-runbook.md` — runbook structure and template (required before step 6)

2. **Gather information** — ask one question at a time; wait for each answer before asking the next:
   - Command name → check for collisions with `command -v`, `type -a`, and a direct check of `~/.local/bin`; if the name collides, ask the user to rename it (or suggest a rename)
   - Link to the best documentation to use for installation instructions (required — do not proceed without it)
   - One or more tags to associate with the command
   - A short summary of what the command does (always ask directly — do not infer from docs)
   - Which other hosts to install on — detect the current host first (see step 4), then present a **checkbox (multi-select) question** via `AskUserQuestion` listing only the other three of the four possible hosts (`fedora`, `mac`, `rpi`, `mac-container`) so the user can tick any combination. The current host is always installed and is never shown as an option; ticking every box is equivalent to `all`. Record the selected hosts for use in steps 5 and 7.
   - If installation is more complex than a single file, ask clarifying questions before proceeding
   - If multiple executables will be installed: gather the command name for each, perform collision evaluation for each, and create a separate cheat sheet for each

3. **Create or reuse, and start, the YouTrack issue for this install — before any change.** Running this skill authorizes filing the issue the install needs. Only read-only preflight comes first: the questions and checks above that identify the install, the target host and any existing issue. Nothing is downloaded, installed, written or configured until this step has finished. This step only orders the work; the authority for each part is the directive it names, read from disk now rather than from memory:
   1. Read `~/ai/directives/when-creating-a-youtrack-ticket.md` and `~/ai/directives/youtrack-project-name-guide.md`. On a Work host, that host's own copy of the YouTrack directive governs, through its own access route and credential. Track there only a personal install the user authorizes. If the install is employer work, the employer's process governs: ask whether to track it in YouTrack at all, and never put employer-confidential detail in the issue. The issue covers this host's install only; the other hosts ticked in step 2 get their own issue when their TODO entry is worked.
   2. Ask whether a YouTrack issue already exists for this install. If the user names one that fits, reuse it and create nothing.
   3. Otherwise settle the project by the directive's §1. Recommend the project the guide gives a command-line tool. Under its *Tool vs App* rule that is usually `KTA`, or `KSA` for a credential tool, but it depends on what the tool does. Give the guide's reason and wait for the user's choice. If the user has named a project, use it. If it contradicts the guide, say so once and then proceed with their choice: no second confirmation and no refusal. Never choose a project yourself.
   4. Create the issue with the directive's §2–§6 fields, `Affected host` set to the host the install is on, using `~/Projects/private/youtrack.kevininscoe.com/scripts/yt-issue/run.sh create`, which picks the right route for this host. Hand back the issue's full URL as bare text.
   5. Start it with the directive's §7 start transaction, as that directive defines it for this host.
   6. **If creating, reusing or starting the issue fails, stop.** Report which operation failed, and do not go on with the install.

   Do every later step under this issue. Record on it, as the work happens: the install method, the installed version, the affected host, any configuration changed, the verification results, and anything left unresolved. Log each commit made in any repo to it (directive §12).

4. **Install on the current host** — detect the platform with `uname -s` (and `/etc/os-release` on Linux). The current host is never the Mac-container — step 0 has already refused that case.

   - **Fedora Linux workstation (x86_64)**: prefer downloading the binary to `~/.local/bin/` (create it first if needed):
     ```bash
     curl -sSfL <download-url> -o ~/.local/bin/<command> && chmod +x ~/.local/bin/<command>
     ```
     If the tool provides a `dnf` package or official installer, that is also acceptable.
   - **macOS (Apple Silicon)**: prefer `brew install <package>`. If no Homebrew formula exists, fall back to `~/.local/bin/`.
   - **Raspberry Pi 5 (Debian Trixie)**: prefer downloading to `~/.local/bin/`. If the tool provides an `apt` package or official installer, that is also acceptable.

   If the tool requires or creates config files under the home directory, add them to `~/.dotfiles` using the GNU Stow symlink method.

5. **Create the cheat sheet** — choose the template and destination based on the OS scope from step 2:

   | Scope | Template | Destination |
   |---|---|---|
   | `all` (every host ticked) | `~/cheats/templates/all.md` (carries four install sections: Fedora, RPi, Mac, Mac-container) | `~/cheats/all/<command_name>` |
   | `fedora` | `~/cheats/templates/fedora.md` | `~/cheats/fedora/<command_name>` |
   | `mac` | `~/cheats/templates/mac.md` (or `all.md` if absent) | `~/cheats/mac/<command_name>` |
   | `rpi` | `~/cheats/templates/rpi.md` (or `all.md` if absent) | `~/cheats/rpi/<command_name>` |
   | `mac-container` | `~/cheats/templates/mac-container.md` | `~/cheats/mac-container/<command_name>` |

   Fill in all `{{VARIABLE}}` placeholders directly when writing the file — do not run `generate-cheat.sh` or update `GENERATE-CHEAT.md`:

   | Variable | Value |
   |---|---|
   | `{{COMMAND_NAME}}` | the executable name being installed |
   | `{{TAGS}}` | comma-delimited tag list from step 2 |
   | `{{SUMMARIZE}}` | the command summary from step 2 |
   | `{{DOCUMENTATION_URL}}` | the documentation URL from step 2 |
   | `{{INSTALL_METHOD_FEDORA}}` | command(s) to install on Fedora Linux 42/43 workstation (x86_64) |
   | `{{INSTALL_METHOD_MAC}}` | command(s) to install on Apple Silicon macOS |
   | `{{INSTALL_METHOD_RPI}}` | command(s) to install on Raspberry Pi 5 (Debian Trixie) |
   | `{{INSTALL_METHOD_MAC_CONTAINER}}` | command(s) to install on the Mac-container (Fedora Linux, ARM/aarch64) — same `dnf` as Fedora, but raw binaries use the `aarch64`/`arm64` build |
   | `{{COMMAND_PATH_FEDORA}}` | run `which <command>` after installing — e.g. `/usr/bin/<command>` or `~/.local/bin/<command>` |
   | `{{COMMAND_PATH_MAC}}` | e.g. `/opt/homebrew/bin/<command>` for brew, `~/.local/bin/<command>` for manual |
   | `{{COMMAND_PATH_RPI}}` | e.g. `/usr/bin/<command>` for apt, `~/.local/bin/<command>` for manual |
   | `{{COMMAND_PATH_MAC_CONTAINER}}` | e.g. `/usr/bin/<command>` for dnf, `~/.local/bin/<command>` for the manually-installed aarch64 build |

   Fill in the "Command options" section by reading the tool's `--help` output or documentation.

6. **Create the runbook** — write `~/Projects/private/app-configuration/apps/<command-name>/RUNBOOK.md` using `~/ai/directives/runbook-template.md` as the base structure. Per-app/command runbooks live under `apps/<command-name>/` (the repo root `RUNBOOK.md` documents the repo itself, not individual tools). After writing the runbook, add the new `apps/<command-name>/` entry to the "Current apps" tree in `~/Projects/private/app-configuration/README.md`. At minimum include:
   - `# <command-name>` as the title
   - `## Purpose` — the short summary from step 2
   - `## Prerequisites` — any dependencies or requirements to run the tool
   - `## Step-by-Step Procedure` — the install command(s) used in step 4, with expected output and any post-install config steps
   - `## Verification` — `which <command>` and a version check command with expected output
   - `## Related Runbooks` — leave blank unless related tools are documented under `~/Projects/private/app-configuration/`

   Follow all rules in `~/ai/directives/when-creating-a-runbook.md`.

7. **Append TODO entries for the selected other hosts** — for each host the user ticked in the step 2 checkbox (all are non-current by construction), append one line to `~/todo/<os>/TODO.md`:
   ```
   YYYY-MM-DD <shell command to install the tool>  # install <command_name>: <one-line summary>
   ```
   Host mapping: macOS → `~/todo/mac/TODO.md`, Fedora workstation → `~/todo/FLDW/TODO.md`, Raspberry Pi 5 → `~/todo/rpi/TODO.md`, Mac-container (Fedora/ARM) → `~/todo/mac-container/TODO.md`. For the Mac-container entry, the install command must reference the `aarch64`/`arm64` build when it downloads a raw binary.

8. **Commit and push all affected repos** — ask for explicit confirmation before committing each repo. Stage only the relevant files (never `git add -A`):
   - `~/Projects/private/app-configuration` — runbook under `apps/<command-name>/RUNBOOK.md` plus the `README.md` "Current apps" tree update; commit message: `chore: add <command_name> runbook`
   - `~/.dotfiles` — cheat sheet under `home/cheats/` (cheat sheets continue to live in `~/.dotfiles` using that repo's existing layout, stowed to `~/cheats/`); commit message: `chore: add <command_name> cheat sheet`
   - `~/todo` — TODO entries appended; commit message: `chore: add <command_name> TODO entries`

9. **Close out the YouTrack issue's work period.** Post a summary comment covering the install's method, version, host, configuration changes, verification and any remaining problems, if not already recorded. Write the stop per the directive's §9. Report what was delivered and verified, then ask the user whether to close the issue (§10). Never close it without their approval.

## Success Criteria

- A YouTrack issue for the install was created or reused, and started, before any install change. It records the method, version, host, configuration, verification and remaining problems
- Tool is installed and `which <command>` returns the expected path on the current host
- Cheat sheet file exists at the correct path under `~/cheats/`
- Runbook exists at `~/Projects/private/app-configuration/apps/<command-name>/RUNBOOK.md` and is populated
- TODO entries appended for every other host the user ticked in the step 2 checkbox
- All modified repos committed and pushed

## Notes

- Prefer `~/.local/bin/` for third-party tools; only use a system package manager if it is the tool's standard/recommended install method.
- If the tool requires config files, add them to `~/.dotfiles` via GNU Stow symlinking.
