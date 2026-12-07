#!/usr/bin/env python3
"""Create a YouTrack alert-response ticket.

Prompts for a pasted alert (or block of alerts), then files an issue into
the fixed target project -- Problem reports (PR) -- with:
  - Type = Problem              (157-1)
  - Status = To do              (157-2)
  - Assignee = Claude_Code      (157-3)
  - Date time entered = now     (157-15)
  - Description = "Resolve and prevent re-occurence of alert(s): " followed
    by the pasted alert text, then the "Required ticket work" block

After creating it, the script reads the issue back and compares the stored
summary and description with what it sent (AI-170). Kevin deletes the
original alert messages once the ticket exists, so the ticket must be proven
to hold them. It prints VERIFIED on a match; on any mismatch or failed read it
prints NOT VERIFIED, warns not to delete the originals, and exits 2.

Filing only -- Status is left at "To do", never moved to "In Progress". Per
~/ai/directives/when-creating-a-youtrack-ticket.md SS11, filing an issue is
not working it: no worktree, no CHECKPOINT.md, no tab rename, no one-ticket
lock check.

Required env vars:
  YOUTRACK_TOKEN    - YouTrack API token for the Claude_Code account
  YOUTRACK_BASE_URL - Base URL (default: https://youtrack.kevininscoe.com)
"""

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

PAGE_SIZE = 100
PROJECT_FIELDS = "id,shortName,name,archived"

# The target project is fixed, not a runtime choice: every alert ticket goes
# to Problem reports. Kevin's instruction, 2026-09-09 (AI-34) -- the prompt
# this replaced listed all 34 projects and only ever had one right answer.
PROJECT_SHORT_NAME = "PR"

DESCRIPTION_PREFIX = "Resolve and prevent re-occurence of alert(s): "
ASSIGNEE_LOGIN = "Claude_Code"
TERMINATOR = "END"

# Exit code when the issue was created but could not be proven to hold what
# was sent. Distinct from die()'s 1, which means nothing was created.
EXIT_NOT_VERIFIED = 2

# Appended after the pasted alerts. Mirrors SKILL.md "Required ticket work";
# keep the two in step.
REQUIRED_WORK_HEADING = "## Required ticket work"

# Rules that govern how the ticket is worked and closed (AI-173, after
# PR-123). SKILL.md carries these five lines verbatim; the harness checks
# both the filed description and SKILL.md against this tuple.
PR_RULES = (
    "1. **Read the full description first.** Before any analysis, read this ticket's description from the API (`GET /api/issues/<KEY>?fields=description`, or an equivalent that returns it) and inventory every pasted alert, not just the summary line, which is only the first alert. `yt-issue get` does not return the description and is not enough.",
    "2. **Explain every alert** (consolidated into events where they share a cause) in plain language: what the alert is and what it monitors; what happened; why it occurred, with confirmed facts kept apart from hypotheses; whether it is resolved now, checked against live state rather than assumed; if resolved, what resolved it (self-recovery, a human action or an AI action), including the YouTrack issue that resolved it; and if unresolved, the YouTrack issue tracking it, or a statement that none exists.",
    "3. **Back any claim that the system is not broken with evidence.** An expected alert, a deliberate pause or a transient must be shown, not asserted: journal lines, change log entries, the issue that authorized it, and current status output, quoted in this ticket or saved under `~/evidence/<KEY>/<timestamp>/` with the paths named in this ticket.",
    "4. **Log all of it in this ticket.** A chat summary does not count.",
    "5. **Never close this ticket without Kevin's explicit permission.** Report the findings, ask him plainly whether to close it, and treat anything ambiguous as no (the AI-29 closure rule).",
)
PR_RULES_BLOCK = "\n".join(PR_RULES)

REQUIRED_WORK = f"""{REQUIRED_WORK_HEADING}

The agent assigned to this ticket must follow these rules:

{PR_RULES_BLOCK}

The agent assigned to this ticket must also:

1. Consolidate related alerts that represent the same underlying condition into a single event. Do not treat repeated alerts for the same underlying condition as independent incidents unless the evidence shows they are separate events.
2. For each event, determine the root cause or most likely cause from the available evidence, verify the current condition rather than assuming the alert remains active, and distinguish confirmed facts from hypotheses.
3. If the condition is still occurring, identify and recommend an appropriate corrective action.
4. Determine whether the condition could reasonably recur once the immediate issue is resolved. If it could, recommend preventive or hardening measures that address the underlying cause and reduce the likelihood of recurrence.
5. Before proposing corrective or preventive work, check whether work is already tracking, investigating, or remediating the condition: relevant YouTrack issues, current `CHECKPOINT.md` files in likely affected or remediation repositories, and any branches, pull requests, commits, follow-up tickets, or dependencies those reference.
6. Do not create duplicate remediation recommendations when appropriate work is underway. Reference that work and identify only what remains unresolved.
7. Capture the investigation results, current status, remediation, prevention recommendations, and existing-work review in this ticket.

For each event, document: the alerts consolidated into it; what happened; the identified or suspected cause and its evidence; whether the condition is still occurring; the recommended immediate fix, if needed; preventive or hardening measures, if recurrence is possible; actions already taken and their results; and remaining follow-up work, dependencies, or unresolved questions.

Also document: related YouTrack issues found; relevant repositories and `CHECKPOINT.md` findings; the current status of related work; whether that work addresses the alert condition fully, partially, or not at all; and any gaps, stalled work, missing follow-up, or discrepancies between the alert condition and tracked remediation.
"""

PROTOTYPE_TYPE = "157-1"
PROTOTYPE_STATUS = "157-2"
PROTOTYPE_ASSIGNEE = "157-3"
PROTOTYPE_DATE_ENTERED = "157-15"

# Fallback field name/$type for each prototype, used only when a project has
# no existing issue to sample the live schema from (see
# resolve_project_fields). All four are stock fields YouTrack attaches to
# every project, so the name is safe to assume -- confirmed against
# reference/custom-fields.md's "Stock and pre-existing fields" table.
STOCK_FIELD_FALLBACK = {
    PROTOTYPE_TYPE: {"name": "Type", "type": "SingleEnumIssueCustomField"},
    PROTOTYPE_STATUS: {"name": "Status", "type": "StateIssueCustomField"},
    PROTOTYPE_ASSIGNEE: {"name": "Assignee", "type": "SingleUserIssueCustomField"},
    PROTOTYPE_DATE_ENTERED: {"name": "Date time entered", "type": "SimpleIssueCustomField"},
}


def die(msg):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def headers(token):
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def api_get(base_url, path, params, token):
    qs = urllib.parse.urlencode(params)
    url = f"{base_url.rstrip('/')}/{path}?{qs}"
    req = urllib.request.Request(url, headers=headers(token))
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")
        die(f"GET {url} -> {exc.code}: {body}")


def api_post(base_url, path, body, token):
    url = f"{base_url.rstrip('/')}/{path}"
    data = json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers=headers(token), method="POST")
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        body_text = exc.read().decode(errors="replace")
        if exc.code == 404:
            die(
                f"POST {url} -> 404: {body_text}\n"
                f"Claude_Code may not be on the {PROJECT_SHORT_NAME} project's team "
                "yet -- ask Kevin to add it."
            )
        die(f"POST {url} -> {exc.code}: {body_text}")


def read_alert_block():
    print("Paste the alert(s) below, as one block.")
    print(f"When finished, type a line containing only {TERMINATOR} and press Enter.\n")
    lines = []
    while True:
        try:
            line = input()
        except EOFError:
            break
        if line.strip() == TERMINATOR:
            break
        lines.append(line)
    text = "\n".join(lines).strip()
    if not text:
        die("no alert text was entered")
    return text


def iter_projects(base_url, token):
    skip = 0
    while True:
        page = api_get(base_url, "api/admin/projects", {
            "fields": PROJECT_FIELDS,
            "$top": str(PAGE_SIZE),
            "$skip": str(skip),
        }, token)
        if not page:
            break
        yield from page
        if len(page) < PAGE_SIZE:
            break
        skip += PAGE_SIZE


def resolve_project(base_url, token):
    """Resolve the fixed target project to its live internal id.

    The project is never asked for -- see PROJECT_SHORT_NAME. The live list
    is still read rather than the id being hardcoded, because the create
    call needs the internal id ("0-46") and that is an instance detail this
    script has no business pinning.
    """
    match = next(
        (
            p for p in iter_projects(base_url, token)
            if (p.get("shortName") or "").upper() == PROJECT_SHORT_NAME
        ),
        None,
    )
    if not match:
        die(f"project {PROJECT_SHORT_NAME!r} not found on the live instance")
    if match.get("archived"):
        die(
            f"project {PROJECT_SHORT_NAME!r} is archived -- ask Kevin which "
            "project alert tickets should go to now"
        )
    return match


def resolve_project_fields(base_url, token, project_short_name, prototype_ids):
    # GET /api/admin/projects/{id}/customFields silently returns [] for the
    # Claude_Code token -- 200 OK, no error, but a permissions truncation
    # rather than a real "no fields attached" answer (measured 2026-09-02).
    # Read the live schema off an existing issue instead, per
    # reference/custom-fields.md's "$type trap" section -- issue-level reads
    # work fine for a token that only has project-team access, not admin
    # access. Fall back to the known stock name/$type when the project has
    # no issue yet to sample.
    issues = api_get(base_url, "api/issues", {
        "query": f"project: {project_short_name}",
        "fields": "customFields(name,$type,projectCustomField(field(id)))",
        "$top": "1",
    }, token)

    by_proto = {}
    if issues:
        for cf in issues[0].get("customFields", []):
            proto_id = ((cf.get("projectCustomField") or {}).get("field") or {}).get("id")
            if proto_id:
                by_proto[proto_id] = {"name": cf.get("name"), "type": cf.get("$type")}

    resolved = {}
    missing = []
    for proto_id in prototype_ids:
        entry = by_proto.get(proto_id) or STOCK_FIELD_FALLBACK.get(proto_id)
        if not entry:
            missing.append(proto_id)
            continue
        resolved[proto_id] = entry

    if missing:
        die(
            "could not resolve required custom field(s) (prototype id): "
            f"{', '.join(missing)} on project {project_short_name!r}"
        )
    return resolved


def resolve_claude_code_id(base_url, token):
    users = api_get(base_url, "api/users", {
        "fields": "id,login,fullName",
        "$top": "1000",
    }, token)
    matches = [u for u in users if u.get("login") == ASSIGNEE_LOGIN]
    if not matches:
        die(f"YouTrack user {ASSIGNEE_LOGIN!r} not found")
    return matches[0]["id"]


def derive_summary(alert_text):
    first_line = next(
        (l.strip() for l in alert_text.splitlines() if l.strip()),
        alert_text.strip(),
    )
    summary = f"Alert(s): {first_line}"
    if len(summary) > 120:
        summary = summary[:117] + "..."
    return summary


def create_issue(base_url, token, project_id, summary, description, field_map, claude_code_id):
    now_ms = int(time.time() * 1000)
    type_f = field_map[PROTOTYPE_TYPE]
    status_f = field_map[PROTOTYPE_STATUS]
    assignee_f = field_map[PROTOTYPE_ASSIGNEE]
    entered_f = field_map[PROTOTYPE_DATE_ENTERED]

    body = {
        "project": {"id": project_id},
        "summary": summary,
        "description": description,
        "customFields": [
            {"name": type_f["name"], "$type": type_f["type"], "value": {"name": "Problem"}},
            {"name": status_f["name"], "$type": status_f["type"], "value": {"name": "To do"}},
            {"name": assignee_f["name"], "$type": assignee_f["type"],
             "value": {"id": claude_code_id, "$type": "User"}},
            {"name": entered_f["name"], "$type": entered_f["type"], "value": now_ms},
        ],
    }
    return api_post(base_url, "api/issues?fields=id,idReadable", body, token)


def build_description(alert_text):
    return f"{DESCRIPTION_PREFIX}\n\n{alert_text}\n\n{REQUIRED_WORK}"


def _normalize(text):
    # YouTrack may store CRLF as LF and drop trailing whitespace at the very
    # end; neither loses alert content, so neither counts as a mismatch.
    return (text or "").replace("\r\n", "\n").rstrip()


def _first_difference(expected, actual):
    for i, (a, b) in enumerate(zip(expected, actual)):
        if a != b:
            return i
    return min(len(expected), len(actual))


def fetch_issue(base_url, idr, token):
    """Read the issue back. Returns (issue, None) or (None, error text).

    Unlike api_get this never exits: a failed read after a successful create
    must still be reported as NOT VERIFIED with the issue key.
    """
    qs = urllib.parse.urlencode({"fields": "idReadable,summary,description"})
    url = f"{base_url.rstrip('/')}/api/issues/{urllib.parse.quote(idr)}?{qs}"
    req = urllib.request.Request(url, headers=headers(token))
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read()), None
    except urllib.error.HTTPError as exc:
        return None, f"GET {url} -> {exc.code}: {exc.read().decode(errors='replace')}"
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return None, f"GET {url} failed: {exc}"


def verify_issue(issue, summary, description, alert_text):
    """Compare what YouTrack stored with what was sent. Returns problem list."""
    problems = []
    stored_summary = issue.get("summary") or ""
    stored_desc = _normalize(issue.get("description"))
    want_desc = _normalize(description)

    if stored_summary != summary:
        problems.append(f"summary differs: sent {summary!r}, stored {stored_summary!r}")
    if not stored_desc:
        problems.append("description is empty")
    elif stored_desc != want_desc:
        pos = _first_difference(want_desc, stored_desc)
        problems.append(
            f"description differs: sent {len(want_desc)} chars, stored {len(stored_desc)}; "
            f"first difference at char {pos}: sent {want_desc[pos:pos + 60]!r}, "
            f"stored {stored_desc[pos:pos + 60]!r}"
        )
    if _normalize(alert_text) not in stored_desc:
        problems.append("the pasted alert text is not present unmodified in the description")
    if REQUIRED_WORK_HEADING not in stored_desc:
        problems.append(f"the {REQUIRED_WORK_HEADING!r} block is missing")
    return problems


def report_verification(idr, issue, error, summary, description, alert_text):
    """Print VERIFIED / NOT VERIFIED. Returns the process exit code."""
    problems = [error] if error else verify_issue(issue, summary, description, alert_text)
    if problems:
        print(f"NOT VERIFIED: {idr}", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        print(
            "Do NOT delete the original alert messages: the ticket may not hold them. "
            f"Compare {idr} by hand, or re-file.",
            file=sys.stderr,
        )
        return EXIT_NOT_VERIFIED
    alert_lines = sum(1 for l in alert_text.splitlines() if l.strip())
    print(f"VERIFIED: {idr} ({len(_normalize(description))} chars, {alert_lines} alert lines "
          "stored exactly as sent, Required ticket work block present)")
    return 0


def main():
    token = os.environ.get("YOUTRACK_TOKEN")
    if not token:
        die("YOUTRACK_TOKEN is not set. Run via run.sh or export it manually.")
    base_url = os.environ.get("YOUTRACK_BASE_URL", "https://youtrack.kevininscoe.com")

    alert_text = read_alert_block()
    project = resolve_project(base_url, token)

    print(f"\n>>> Resolving fields on {project['shortName']}...")
    field_map = resolve_project_fields(
        base_url, token, project["shortName"],
        [PROTOTYPE_TYPE, PROTOTYPE_STATUS, PROTOTYPE_ASSIGNEE, PROTOTYPE_DATE_ENTERED],
    )

    print(">>> Resolving Claude_Code user id...")
    claude_code_id = resolve_claude_code_id(base_url, token)

    summary = derive_summary(alert_text)
    description = build_description(alert_text)

    print(f">>> Creating issue in {project['shortName']}...")
    issue = create_issue(
        base_url, token, project["id"], summary, description, field_map, claude_code_id,
    )

    idr = issue.get("idReadable") or issue.get("id")
    url = f"{base_url.rstrip('/')}/issue/{idr}"
    print(f"CREATED: {idr} in {project['shortName']}")
    print(f"URL: {url}")

    print(f">>> Reading {idr} back to verify what was saved...")
    stored, error = fetch_issue(base_url, idr, token)
    return report_verification(idr, stored, error, summary, description, alert_text)


if __name__ == "__main__":
    sys.exit(main())
