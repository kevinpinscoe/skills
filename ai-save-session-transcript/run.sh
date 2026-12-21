#!/usr/bin/env bash
# run.sh — the /ai-save-session-transcript skill (AI-225) archives the transcript of the Claude
# Code session it runs in, so it only works inside that session. Started from the `skills`
# chooser there is no session to save, so this explains how to run it and exits without doing
# anything.
set -euo pipefail
cat <<'MSG'
ai-save-session-transcript: this skill archives the transcript of the Claude Code session it
runs in, so it runs inside that session, not from the skills chooser.

In the Claude Code session whose transcript you want saved, type:   /ai-save-session-transcript
or say:                                                             save your transcript

To archive a transcript by hand instead:   ai-transcript --help

See ~/.claude/skills/ai-save-session-transcript/SKILL.md.
MSG
exit 1
