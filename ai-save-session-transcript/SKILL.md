---
name: ai-save-session-transcript
category: ai
description: Archive this Claude Code session's own transcript with ai-transcript under the lane's current YouTrack issue or Jira ticket.
disable-model-invocation: true
---

# Save this session's transcript

> Archive this Claude Code session's own transcript with `ai-transcript` under the lane's
> current YouTrack issue or Jira ticket.

## Prerequisites

- Runs **inside** the Claude Code session whose transcript is being saved. Started from the
  `skills` chooser there is no session to save, so `run.sh` only explains this.
- `ai-transcript` (`~/private-tools/ai-transcript`) and `zstd` on `PATH`. If either is missing,
  say so and stop; never copy or compress the transcript another way.
- Working tracker access for the lookup `ai-transcript` makes: `yt-export` for YouTrack, the
  vanco-skills Jira broker for Jira (`~/private-tools/RUNBOOK.md` → `## ai-transcript`).
- The rules around this skill are `~/ai/directives/when-saving-a-session-transcript.md`.
- **Never read, print, quote, upload or paste the transcript or the archive.** Only their paths
  are handled. Transcripts can hold credentials and private source, and compression is not
  encryption.

## Instructions

1. **Resolve this session's transcript path, without looking for it.** Follow
   `~/ai/directives/root-directive.md` (the transcript-announcement rule):
   - the session UUID is `printenv CLAUDE_CODE_SESSION_ID`, accepted only if it is a valid UUID
     (8-4-4-4-12 hexadecimal digits), in lowercase;
   - the directory is the session's **original** working directory, the one the Environment
     system-reminder states, with every character that is not an ASCII letter or digit replaced
     by `-` (`/home/me/my.repo` → `-home-me-my-repo`);
   - the path is `~/.claude/projects/<encoded-dir>/<session-uuid>.jsonl`, confirmed with a
     name-only `test -e` on that one path.

   Never `ls`, `find`, glob or read anything under `~/.claude/projects`. If the UUID is invalid or
   the test fails, say which and stop.

2. **Find the lane's current ticket.** Check each source the session has:
   - the ticket this session started or resumed, or that Kevin named for this work;
   - the tab name, `set-ghostty-tab-name --show`, with a trailing lowercase `c` removed (it marks
     a closed ticket, which is still a valid target);
   - this lane's own `Ticket:` line in the repository's `CHECKPOINT.md`: the `## Lane <uuid>`
     section whose id is this session's UUID, never another lane's.

   If the sources that answer all name the same ticket, use it. **If none answers, or two
   disagree, ask Kevin which ticket, and wait.** Never guess or invent a key.

3. **Decide the tracker from the ticket's record, never from the key.** YouTrack and Jira keys
   look alike, and `ai-transcript` treats a bare key as YouTrack.
   - **YouTrack** (`https://youtrack.kevininscoe.com/issue/<KEY>`, or a YouTrack issue this
     session worked): the argument is the key, such as `AI-225`.
   - **Jira** (the ticket's Jira URL, or a Jira ticket this session worked): the argument is the
     ticket's full Jira browse URL, in the form `ai-transcript --help` shows, which selects Jira
     by itself. Never rely on remembering `--jira` with a bare key.

   If you cannot tell which tracker it is, ask Kevin.

4. **Run it with both arguments and no terminal input:**

   ```bash
   ai-transcript "$HOME/.claude/projects/<encoded-dir>/<session-uuid>.jsonl" <KEY or Jira URL> </dev/null
   ```

   It takes a few seconds for a typical transcript, longer for a very large one (level 22
   compression). On exit 0 it prints the tracker line, `Transcript archived successfully:` and
   the archive path.

5. **Handle a failure.** Report the exit code and its meaning from
   `~/private-tools/RUNBOOK.md` → `## ai-transcript`, then stop, except:
   - **exit 8** (this filename already archived for this ticket this minute): wait until the
     next minute and run step 4 once more;
   - **exit 4** (no such ticket): do not retry against the other tracker; ask Kevin.

   Never reach for another credential or route after exit 5 or 6.

6. **Record it on a YouTrack issue.** Add a comment through
   `~/Projects/private/youtrack.kevininscoe.com/scripts/yt-issue/run.sh comment <KEY> --file <file>`,
   reading the clock (`TZ=America/New_York date '+%Y-%m-%d %H:%M'`) as you write it:

   ```text
   Transcript archived <YYYY-MM-DD HH:MM> (snapshot; later turns not included)
   Host: <host>
   Archive: ~/ai-transcripts/<KEY>/<YYYY-MM-DD-HH-MM>/<session-uuid>.jsonl.zst
   ```

   **For a Jira ticket write nothing to Jira**; the report in step 7 is the record.

7. **Report** to Kevin: the ticket (YouTrack issue URL or Jira URL), the archive path as
   `ai-transcript` printed it, and that the archive is a **snapshot** taken mid-session: the turns
   after it are not included, and asking again at the end of the session makes a newer archive.

## Success Criteria

- `ai-transcript` exited 0 and printed an archive path under `~/ai-transcripts/<KEY>/`.
- The transcript archived was this session's own, found by derivation, never by search.
- The ticket and tracker came from the session's own records or from Kevin.
- A YouTrack issue carries the archive comment; nothing was written to Jira.
- No transcript or archive content appeared in the session.

## Notes

- User-invocable only (AI-52). When Kevin says "save your transcript", the agent follows these
  Instructions directly, because `~/ai/directives/when-saving-a-session-transcript.md` says so
  (AI-225).
- Each run adds a new timestamped archive; none is overwritten or deleted. Archive layout,
  exit codes, cleanup after an interrupted run, and reading an archive back (`zstd -dc`) are in
  `~/private-tools/RUNBOOK.md` → `## ai-transcript`.
- ConTower's **Export transcript** button writes an uncompressed copy to
  `~/ai-transcripts/<KEY>/<session-uuid>.jsonl`. The two layouts share the tree but do not
  collide.
