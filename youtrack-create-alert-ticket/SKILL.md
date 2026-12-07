---
name: youtrack-create-alert-ticket
category: youtrack
description: Capture a pasted alert (or block of alerts) as a YouTrack issue in the Problem reports (PR) project — Type Problem, Status To do, assigned to Claude_Code — and hand back the ticket URL.
disable-model-invocation: true
---

# Create Alert Ticket

> Turn a pasted alert or block of alerts into a correctly-populated YouTrack issue in `Problem reports` (`PR`), then report its URL. Filing only — this skill never troubleshoots or works the alert itself; it puts the required investigation and remediation instructions in the ticket for the assigned agent.

**The project is fixed and is never asked for.** Every alert ticket goes to `Problem reports` — short name `PR`, internal ID `0-46`. The skill used to list all 34 YouTrack projects and prompt for a short name; that prompt only ever had one right answer, so AI-34 removed it (2026-09-09).

## Prerequisites

- Python 3 standard library only (`urllib`, `json`) — no `pip install` required
- Credential access goes through **parzival**, not a direct `bao` call. `run.sh` sources
  `~/.environment/openbao/openbao-env.sh` itself and fetches the token via
  `parzival exec --as ai youtrack-claude-code`. There is no vault token on disk to supply —
  PARZIVAL-2 revoked and removed `~/.environment/.vault-token`, and PARZIVAL-12 was filed
  because this skill broke when it did.
- YouTrack API token in OpenBao at mount `app`, secret `YouTrack-Claude-Code`, field `token` — **not** `app/YouTrack` (that path is reserved for Kevin's own human-run scripts) and **not** `app/YouTrack-backups`
- The `Claude_Code` YouTrack user must already be on the `PR` project's team, or the create call 404s
- Network access to `https://youtrack.kevininscoe.com` (or `$YOUTRACK_BASE_URL` if overridden)

## Instructions

1. Run the skill from this directory:

   ```sh
   ./run.sh
   ```

2. The script will:
   1. Prompt for the alert(s) — paste the block, then type a line containing only `END` and press Enter to finish. Re-run if nothing was pasted (the script refuses an empty block).
   2. Resolve `PR` to its internal project ID against the live project list. **Nothing is displayed and nothing is asked.** The ID is looked up rather than hardcoded because it is an instance detail; the short name is the thing pinned. If `PR` is absent from the live instance, or archived, the script stops and says so rather than falling back to another project.
   3. Resolve the project's live custom-field names for `Type` (`157-1`), `Status` (`157-2`), `Assignee` (`157-3`), and `Date time entered` (`157-15`) by prototype ID, per `~/ai/directives/when-creating-a-youtrack-ticket.md`. This reads the schema off one existing issue in the project (`GET /api/issues?query=project: PR`) rather than the admin `customFields` endpoint — the `Claude_Code` token gets a silent `200 {}` from that admin endpoint (a permissions truncation, not "no fields attached"; confirmed 2026-09-02). A project with no issues yet to sample falls back to the known stock name/`$type` for these four fields — a path `PR` no longer takes, since it already holds issues. If a prototype still can't be resolved, it stops and says which.
   4. Resolve the `Claude_Code` user's internal ID via `GET /api/users`.
   5. Create the issue:
      - `Type` = `Problem`
      - `Status` = `To do`
      - `Assignee` = `Claude_Code`
      - `Date time entered` = now, epoch milliseconds
      - `summary` derived from the first non-blank line of the pasted alert text (truncated to 120 chars)
      - `description` begins with `Resolve and prevent re-occurence of alert(s): `, followed by a blank line and the full pasted alert text, unmodified. After the pasted text, the script appends the **Required ticket work** instructions below (`REQUIRED_WORK` in `create_alert_ticket.py`; keep the two in step).
   6. Print `CREATED: <issue-key> in <project>` and the full issue URL.
   7. **Read the issue back and verify it (AI-170).** `GET /api/issues/<key>?fields=idReadable,summary,description`, then compare: the summary exactly, the description exactly (CRLF and trailing whitespace at the very end are normalized), the pasted alert text present unmodified, and the `## Required ticket work` block present. On a match it prints `VERIFIED: <key> (<n> chars, <m> alert lines …)` and exits `0`. On any mismatch, or if the read fails, it prints `NOT VERIFIED: <key>` with each difference, warns **not to delete the original alert messages**, and exits `2`. The issue exists either way, so a `NOT VERIFIED` run must not simply be re-run without checking it.
3. **Report the verification result with the URL.** Say `VERIFIED` only if the script printed it. On `NOT VERIFIED` (exit `2`), tell Kevin plainly that the ticket may not hold his alerts and that he must keep the original messages, and quote the differences the script listed.
4. **Report the full URL back to Kevin as bare text** (`https://youtrack.kevininscoe.com/issue/<KEY>`), never as a Markdown link and never the bare key alone, per the directive's URL-reporting rule.

## Required ticket work

Every created problem ticket must direct its assigned agent to follow these rules (AI-173, after PR-123, where the working agent read only the summary alert, called the system healthy without evidence, and closed the issue on an ambiguous message):

1. **Read the full description first.** Before any analysis, read this ticket's description from the API (`GET /api/issues/<KEY>?fields=description`, or an equivalent that returns it) and inventory every pasted alert, not just the summary line, which is only the first alert. `yt-issue get` does not return the description and is not enough.
2. **Explain every alert** (consolidated into events where they share a cause) in plain language: what the alert is and what it monitors; what happened; why it occurred, with confirmed facts kept apart from hypotheses; whether it is resolved now, checked against live state rather than assumed; if resolved, what resolved it (self-recovery, a human action or an AI action), including the YouTrack issue that resolved it; and if unresolved, the YouTrack issue tracking it, or a statement that none exists.
3. **Back any claim that the system is not broken with evidence.** An expected alert, a deliberate pause or a transient must be shown, not asserted: journal lines, change log entries, the issue that authorized it, and current status output, quoted in this ticket or saved under `~/evidence/<KEY>/<timestamp>/` with the paths named in this ticket.
4. **Log all of it in this ticket.** A chat summary does not count.
5. **Never close this ticket without Kevin's explicit permission.** Report the findings, ask him plainly whether to close it, and treat anything ambiguous as no (the AI-29 closure rule).

It must also direct the agent to do the following work:

1. Consolidate related alerts that represent the same underlying condition into a single event. Do not treat repeated alerts for the same underlying condition as independent incidents unless the evidence shows they are separate events.
2. For each event, determine the root cause or most likely cause from the available evidence, verify the current condition rather than assuming the alert remains active, and distinguish confirmed facts from hypotheses.
3. If the condition is still occurring, identify and recommend an appropriate corrective action.
4. Determine whether the condition could reasonably recur once the immediate issue is resolved. If it could, recommend preventive or hardening measures that address the underlying cause and reduce the likelihood of recurrence.
5. Before proposing corrective or preventive work, check whether work is already tracking, investigating, or remediating the condition. Review relevant issues in `https://youtrack.kevininscoe.com`, current `CHECKPOINT.md` files in likely affected or remediation repositories, and any branches, pull requests, commits, follow-up tickets, or dependencies those sources reference. Use the findings to determine whether work is already in progress.
6. Do not create duplicate remediation recommendations when appropriate work is underway. Reference that work and identify only what remains unresolved.
7. Capture the investigation results, current status, remediation, prevention recommendations, and existing-work review in the associated problem ticket.

For each event, the ticket must clearly document:

- the alerts consolidated into the event;
- what happened;
- the identified or suspected cause and its supporting evidence;
- whether the condition is still occurring;
- the recommended immediate fix, if needed;
- recommended preventive or hardening measures, if recurrence is possible;
- actions already taken and their results; and
- remaining follow-up work, dependencies, or unresolved questions.

The ticket must also document:

- related YouTrack issues found;
- relevant repositories and `CHECKPOINT.md` findings;
- the current status of related work;
- whether that work appears to address the alert condition fully, partially, or not at all; and
- any gaps, stalled work, missing follow-up, or discrepancies between the alert condition and tracked remediation.

## Success Criteria

- A new issue exists in `Problem reports` (`PR`) with `Type = Problem`, `Status = To do`, `Assignee = Claude_Code`, `Date time entered` populated, the pasted alert text, and the five working rules (read the full description, explain every alert with the resolving issue, evidence for any "not broken" claim, log it in the ticket, no closure without Kevin's permission) and the required ticket-work instructions to investigate consolidated events, verify their current state, review existing related work, recommend only needed remediation and prevention, and document the results.
- Script output shows `CREATED: <issue-key> in <project>` and the issue's full URL, then `VERIFIED: <issue-key> …`, and exits `0`. Only then is the ticket proven to hold the pasted alerts, so the original messages can safely be deleted.
- Exit `2` (`NOT VERIFIED`) means the issue was created but does not match what was sent, or could not be read back. Keep the originals and check the issue by hand.
- Test harness: `python3 -m unittest discover -s youtrack-create-alert-ticket/tests -v` from the repo root (standard library only, a fake YouTrack on 127.0.0.1, never the real one) passes.

## Notes

- This skill only files the ticket — per `~/ai/directives/when-creating-a-youtrack-ticket.md` §11, filing an issue never touches the one-ticket-at-a-time lock, so `Status` is left at `To do` rather than moved to `In Progress`, and it creates no worktree or terminal-tab rename. The assigned agent's required ticket work may review existing `CHECKPOINT.md` files.
- **The worked example is PR-123** (https://youtrack.kevininscoe.com/issue/PR-123): its rewritten analysis — every pasted alert explained, with evidence and the resolving issue, logged in the issue — is the shape of output the rules above expect.
- **Checking a ticket's description by hand:** `yt-issue get` does not return the description field, so an empty-looking result there is not evidence the paste was lost (PR-122). Read `description` from the API directly, which is what this script's read-back does.
- A `404` on create almost always means `Claude_Code` has not been added to the `PR` project's team yet — that is a per-project grant Kevin makes, not something this skill can fix.
- If the paste needs to be abandoned mid-entry, `Ctrl-D` also ends input. Nothing is prompted for after the paste any more, so this is no longer the trap it was — but an empty block still aborts the run, which is the intended way out.
- **Related skill** — `../youtrack-report-a-problem` is the closer analog for a live service/infrastructure symptom Kevin is experiencing directly and wants corroborated before filing; this skill is for capturing an already-fired alert (from monitoring, email, etc.) with no corroboration step. Both file into `PR`; the difference is the investigation step, not the destination.
