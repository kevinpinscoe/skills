#!/usr/bin/env python3
"""test-youtrack-issue-step.py — AI-219 harness for the YouTrack issue step in install skills.

The skills that install a desktop application, install a command-line tool, or create a
self-hosted container must create (or reuse) and start a YouTrack issue before any substantive
work, choose its project by the policy in when-creating-a-youtrack-ticket.md §1 (Kevin's explicit
choice is final; the project name guide is advisory; AI-219), and stop if the issue cannot be
created or started.

A skill is a prompt, so what an agent does with it cannot be executed reliably here. This harness
checks the prompt text instead, offline, with no YouTrack call and no install:

  order      the issue step comes before the first step that changes anything
  preflight  every step before it is read-only (questions, detection, reading)
  override   an explicit human project choice is accepted after one note
  fc         the docker skill keeps the AI-103 FC standing assignment, without asking
  reuse      an existing issue is reused
  stop       a failed create or start stops the work
  closeout   the work period is stopped and closure waits for Kevin's approval
  directive  the directives the skills point at exist and carry the AI-219 policy
  guide      every project a skill recommends is an entry in the guide
  public     no employer-identifying text in these public skills
  frontmatter, sync   valid frontmatter, and sync-skill-overrides.sh --check passes

It then runs the same checks against deliberately broken copies, in a temporary directory, and
requires each one to fail. That proves the checks catch the regressions they exist for.

Usage:  python3 -I scripts/test-youtrack-issue-step.py [EVIDENCE_DIR]
        DIRECTIVES=<dir> to check a directives worktree instead of ~/ai/directives.
Exit:   0 when every check passes, 1 when any fails.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DIRECTIVES = Path(os.environ.get("DIRECTIVES", Path.home() / "ai/directives"))
TICKET = "when-creating-a-youtrack-ticket.md"
GUIDE = "youtrack-project-name-guide.md"

# skill -> (regex for the first state-changing step's title, projects it may recommend)
SKILLS = {
    "app-install-desktop-app": (r"\*\*Create the runbook\*\*", ["APP", "KSA"]),
    "command-line-install-command-line-command": (r"\*\*Install on the current host\*\*", ["KTA", "KSA"]),
    "app-create-new-external-webapp": (r"\*\*Create the Cloudflare zone", ["KW"]),
    "docker-create-a-self-hosted-docker-container": (r"Follow the directive's Steps", ["FC"]),
}
ISSUE_TITLE = re.compile(r"YouTrack issue|FC issue")
# Words that mean a step changes state. Pre-issue steps must contain none of them.
CHANGING = re.compile(r"\b(install the|curl |chmod |dnf install|brew install|apt install|"
                      r"git commit|git push|create (?:the|an?) (?:zone|record|repo|runbook|directory)|"
                      r"write `|append )", re.I)

results = []


def check(name, skill, ok, detail=""):
    results.append((ok, name, skill, detail))


def steps(text):
    """Top-level numbered steps of the Instructions section: [(number, body)]."""
    body = text[text.index("## Instructions"):text.index("## Success Criteria")]
    parts = re.split(r"(?m)^(\d+)\. ", body)
    return [(int(parts[i]), parts[i + 1]) for i in range(1, len(parts), 2)]


def frontmatter(text):
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    return dict(re.findall(r"(?m)^([\w-]+):\s*(.*)$", m.group(1))) if m else None


def flat(text):
    return re.sub(r"\s+", " ", text)


def check_skill(root, skill, directives, record=check):
    first_change, projects = SKILLS[skill]
    path = root / skill / "SKILL.md"
    text = path.read_text(encoding="utf-8")
    fm = frontmatter(text)
    record("frontmatter", skill, bool(fm) and fm.get("name") == skill and bool(fm.get("category"))
           and bool(fm.get("description")) and fm.get("disable-model-invocation") == "true", str(fm))

    st = steps(text)
    issue = next((n for n, b in st if ISSUE_TITLE.search(b.split("\n", 1)[0])), None)
    change = next((n for n, b in st if re.search(first_change, b.split("\n", 1)[0])), None)
    record("order", skill, issue is not None and change is not None and issue < change,
           f"issue step {issue}, first change step {change}")
    pre = [n for n, b in st if issue is not None and n < issue and CHANGING.search(b)]
    record("preflight", skill, issue is not None and not pre, f"changing words in steps {pre}")

    istep = flat(next((b for n, b in st if n == issue), ""))
    record("reuse", skill, "already exists" in istep and re.search(r"reuse it|use it and do not create", istep) is not None)
    record("stop", skill, re.search(r"fails?[^.]*?, stop|fails[^.]*\bstop\b", istep) is not None)
    if skill.startswith("docker-"):
        record("fc", skill, "**FC**" in istep and "standing assignment" in istep
               and "do not ask which project" in istep and "FC stays the default" in istep)
        record("override", skill, "explicitly names a different project, use theirs" in istep
               and "say once" in istep and "no second confirmation" in istep)
    else:
        record("override", skill, "say so once and then proceed with their choice" in istep
               and "no second confirmation" in istep and "Never choose a project yourself" in istep)
        record("no-silent-default", skill, "do not ask which project" not in istep)
        record("closeout", skill, "Never close it without their approval" in flat(text))
        record("directive-ref", skill, "~/ai/directives/" + TICKET in istep and "~/ai/directives/" + GUIDE in istep)
        record("work-host", skill, "Work host" in istep and "employer" in istep
               if skill != "app-create-new-external-webapp" else True)

    guide = (directives / GUIDE).read_text(encoding="utf-8")
    missing = [p for p in projects if not re.search(rf"(?m)^- {p}: ", guide)]
    record("guide", skill, not missing, f"not in guide: {missing}")
    record("public", skill, re.search(r"vanco|\bacst\b|jumpcloud", text, re.I) is None)


def check_directives(directives, record=check):
    t = flat((directives / TICKET).read_text(encoding="utf-8"))
    g = flat((directives / GUIDE).read_text(encoding="utf-8"))
    record("directive", TICKET, "Then proceed with his selection" in t.replace("**", "")
           and "A standing assignment is a default, not a restriction" in t
           and "superseded AI-150" in t and "Naming A does not authorize" not in t)
    record("directive-fc", TICKET, re.search(r"`FC`\s*\|\s*Creating a new self-hosted container on the FLDW", t) is not None)
    record("directive", GUIDE, "The guide is advisory" in g and "or the guide is changed first" not in g)
    record("directive-tool-vs-app", GUIDE, "Installing a software tool goes to the KTA project, and installing a software application goes to the APP project" in g)


def mutations(directives):
    """Broken copies that the checks must reject: (label, skill, edit function, check expected to fail)."""
    def move_issue_after_install(t):
        # swap the issue step's text with the install step's title line
        return t.replace("**Create or reuse, and start, the YouTrack issue", "**Later: the tracker note", 1)
    return [
        ("issue step removed", "command-line-install-command-line-command", move_issue_after_install, "order"),
        ("install before issue", "app-install-desktop-app",
         lambda t: t.replace("3. **Gather information** —", "3. **Gather information** — first run dnf install for the app, then", 1), "preflight"),
        ("override refused", "app-install-desktop-app",
         lambda t: t.replace("say so once and then proceed with their choice", "refuse it until the guide is changed", 1), "override"),
        ("FC standing assignment dropped", "docker-create-a-self-hosted-docker-container",
         lambda t: t.replace("so do not ask which project", "so ask which project", 1), "fc"),
        ("reuse dropped", "command-line-install-command-line-command",
         lambda t: t.replace("If the user names one that fits, reuse it and create nothing.", "", 1), "reuse"),
        ("stop-on-failure dropped", "app-create-new-external-webapp",
         lambda t: t.replace("**If creating, reusing or starting the issue fails, stop.**", "**Carry on regardless.**", 1), "stop"),
        ("frontmatter broken", "app-install-desktop-app",
         lambda t: t.replace("disable-model-invocation: true", "disable-model-invocation: false", 1), "frontmatter"),
        ("employer name leaked", "command-line-install-command-line-command",
         lambda t: t.replace("## Notes", "## Notes\n\n- See the Vanco runbook.", 1), "public"),
    ]


def run_mutations(directives):
    for label, skill, edit, expect in mutations(directives):
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / skill
            shutil.copytree(REPO / skill, dst)
            p = dst / "SKILL.md"
            before = p.read_text(encoding="utf-8")
            after = edit(before)
            got = []
            if after == before:
                check("mutation", f"{label}", False, "mutation did not apply")
                continue
            p.write_text(after, encoding="utf-8")
            check_skill(Path(tmp), skill, directives, record=lambda n, s, ok, d="": got.append((n, ok)))
            caught = any(n == expect and not ok for n, ok in got)
            check("mutation", f"{label} -> {expect} fails", caught)
    # a directive that still carries AI-150's override ban must be rejected
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        for f in (TICKET, GUIDE):
            shutil.copy(directives / f, d / f)
        t = (d / TICKET).read_text(encoding="utf-8")
        (d / TICKET).write_text(t + "\n**Naming A does not authorize putting out-of-scope work in A.**\n", encoding="utf-8")
        got = []
        check_directives(d, record=lambda n, s, ok, dt="": got.append((n, ok)))
        check("mutation", "AI-150 ban reintroduced -> directive fails", any(n == "directive" and not ok for n, ok in got))


def run_sync():
    r = subprocess.run(["bash", str(REPO / "sync-skill-overrides.sh"), "--check"],
                       capture_output=True, text=True)
    check("sync", "sync-skill-overrides.sh --check", r.returncode == 0, (r.stdout + r.stderr).strip()[-300:])


def main():
    ev = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    for s in SKILLS:
        check_skill(REPO, s, DIRECTIVES)
    check_directives(DIRECTIVES)
    run_sync()
    run_mutations(DIRECTIVES)
    lines = [f"{'PASS' if ok else 'FAIL'}  {name:<20} {skill}" + (f"  ({d})" if (d and not ok) else "")
             for ok, name, skill, d in results]
    failed = sum(1 for r in results if not r[0])
    lines.append(f"\n{len(results) - failed}/{len(results)} checks passed "
                 f"(skills: {REPO}, directives: {DIRECTIVES})")
    report = "\n".join(lines)
    print(report)
    if ev:
        ev.mkdir(parents=True, exist_ok=True)
        (ev / "harness.log").write_text(report + "\n", encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
