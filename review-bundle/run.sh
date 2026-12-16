#!/usr/bin/env bash
# run.sh — the /review-bundle skill (AI-213) bundles the YouTrack issue a running Claude Code
# session is working, with that session's pull requests, so it only works inside that session.
# Started from the `skills` chooser there is no session, so this explains how to run it and exits
# without doing anything.
set -euo pipefail
cat <<'MSG'
review-bundle: this skill bundles the issue and pull requests of a Claude Code session, so it
runs inside that session, not from the skills chooser.

In the Claude Code session whose issue you want reviewed, type:   /review-bundle
For complete exports, ignoring earlier ones:                      /review-bundle full

See ~/.claude/skills/review-bundle/SKILL.md and RUNBOOK.md.
MSG
exit 1
