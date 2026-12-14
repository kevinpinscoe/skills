#!/usr/bin/env bash
# run.sh — the /gather skill (AI-209) bundles what a running Claude Code session showed you,
# so it only works inside that session. Started from the `skills` chooser there is no session
# to bundle, so this explains how to run it and exits without doing anything.
set -euo pipefail
cat <<'MSG'
gather: this skill bundles the files a Claude Code session has shown you, so it runs inside
that session, not from the skills chooser.

In the Claude Code session you want bundled, type:   /gather
or say:                                             gather bundle

See ~/.claude/skills/gather/SKILL.md.
MSG
exit 1
