#!/usr/bin/env python3
"""Read-only compliance check for the skills this repo owns (AI-93).

An owned skill is a real top-level directory of the repo: not a symlink, not
gitignored, and not one of the non-skill directories below. Each one must have:

  - SKILL.md and an executable run.sh
  - YAML frontmatter with name:, category:, description: and
    disable-model-invocation: true
  - name: equal to the directory name; category: a lowercase hyphenated slug
    that prefixes the directory name
  - an H1 title, then a one-sentence > blockquote
  - ## Prerequisites, ## Instructions and ## Success Criteria, with
    ## Parameters and ## Notes optional, in template.md's relative order

Additional sections are allowed anywhere. Headings inside fenced code blocks
do not count.

EXCEPTIONS names the owned skills Kevin has explicitly exempted from a rule, each
with its issue: "model-invocable" lifts the disable-model-invocation requirement
(when-creating-a-new-skill.md step 5), and "unprefixed-name" lets a skill keep a
bare name, such as gather for /gather, with a category that does not prefix it.
Every other rule still applies to them, and the report says which exception was used.

Symlinked skills (the vanco-skills bridges) are owned by another repository and
are excluded from the owned-skill compliance checks: they are reported in their
own section and never fail the run. Where a link resolves, the report still
reads through it, to say which of SKILL.md and run.sh are present and whether
the SKILL.md frontmatter sets disable-model-invocation; that is informational
only. A link that does not resolve is reported as host-specific: the committed
relative links resolve only when this repo is checked out at ~/.claude/skills.

synced/ belongs to Claude Code, which writes the skills synced in from
claude.ai there (AI-189). It must never be committed: the run also fails when
`git ls-files -- synced` is non-empty or when a file under the top-level
synced/ is not ignored, and also when the repository .gitignore lacks the
root-anchored /synced/ rule, even before the directory exists. A nested
foo/synced/ is not affected. The check is skipped only when --root is genuinely
outside a Git checkout (or below its top); inside one, any Git failure fails the
run rather than skipping it.

The script only reads. It runs no skill, changes no setting and writes no file.

Usage:
  python3 validate_skills.py [--root DIR]

Exit status: 0 when every owned skill complies and synced/ is neither tracked
nor unignored, 1 otherwise, 2 on a usage error.
"""

import argparse
import os
import re
import subprocess
import sys

# Top-level directories that are part of the repo but are not skills.
NON_SKILL_DIRS = {"synced", "ai-wt", "scripts"}  # scripts/: repo tooling (AI-189 decision D)
REQUIRED_KEYS = ("name", "category", "description")
SECTION_ORDER = ["Prerequisites", "Parameters", "Instructions", "Success Criteria", "Notes"]
REQUIRED_SECTIONS = {"Prerequisites", "Instructions", "Success Criteria"}
# Kevin's explicit exceptions, by skill: {rule: issue}. Each skill's ## Notes says why.
EXCEPTIONS = {
    "gather": {"model-invocable": "AI-209", "unprefixed-name": "AI-209"},
    "review-bundle": {"unprefixed-name": "AI-213"},
}
SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def gitignored(root, names):
    """Return the subset of names git ignores under root; empty outside git."""
    if not names:
        return set()
    try:
        out = subprocess.run(["git", "-C", root, "check-ignore", "--stdin"],
                             input="\n".join(names), capture_output=True, text=True)
    except OSError:
        return set()
    if out.returncode not in (0, 1):  # 128: not a git repository
        return set()
    return {line.strip().rstrip("/") for line in out.stdout.splitlines() if line.strip()}


SYNCED_RULES = ("/synced/", "/synced")  # root-anchored: a nested foo/synced/ stays unaffected


class GitFailure(Exception):
    """git could not run, or failed unexpectedly, inside a Git checkout."""


def run_git(root, *args, ok=(0,)):
    """Run git in root; return (returncode, stdout). Raise GitFailure on any other outcome."""
    try:
        out = subprocess.run(["git", "--no-optional-locks", "-C", root, *args],
                             capture_output=True, text=True)
    except OSError as exc:
        raise GitFailure(f"git could not run: {exc}") from exc
    if out.returncode not in ok:
        detail = (out.stderr or out.stdout).strip().splitlines()
        raise GitFailure(f"git {' '.join(args)} exited {out.returncode}"
                         + (f": {detail[-1]}" if detail else ""))
    return out.returncode, out.stdout


def checkout_top(root):
    """Return True when root is the top of a Git checkout, False when it is genuinely
    outside one (or a subdirectory of one), and raise GitFailure when Git is broken.

    Outside means: no .git entry at root and git itself says "not a git repository".
    A .git entry that git cannot use, or git missing where .git exists, fails closed.
    """
    has_dotgit = os.path.lexists(os.path.join(root, ".git"))
    try:
        out = subprocess.run(["git", "--no-optional-locks", "-C", root,
                              "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    except OSError as exc:
        if has_dotgit:
            raise GitFailure(f"{root}/.git exists but git could not run: {exc}") from exc
        return False
    if out.returncode != 0:
        if not has_dotgit and "not a git repository" in out.stderr:
            return False
        detail = out.stderr.strip().splitlines()
        raise GitFailure(f"git rev-parse --show-toplevel exited {out.returncode}"
                         + (f": {detail[-1]}" if detail else ""))
    top = out.stdout.strip()
    if top and os.path.realpath(top) == os.path.realpath(root):
        return True
    if has_dotgit:
        raise GitFailure(f"{root} has a .git entry but git reports the top as {top!r}")
    return False


def synced_problems(root):
    """Problems with the top-level synced/ (AI-189), or None outside a Git checkout.

    synced/ is Claude Code's: it must be neither tracked nor present-but-unignored, and
    the repository's own .gitignore must carry the root-anchored /synced/ rule whether
    or not the directory exists yet. Inside a checkout every Git failure is a problem
    (fail closed); only a genuinely non-Git root is skipped.
    """
    try:
        if not checkout_top(root):
            return None
        spec = ":(top,literal)synced"
        _, tracked = run_git(root, "ls-files", "-z", "--", spec)
        _, unignored = run_git(root, "ls-files", "-z", "--others", "--exclude-standard",
                               "--", spec)
        rc_dir, _ = run_git(root, "check-ignore", "-q", "--no-index", "synced/", ok=(0, 1))
        rc_file, _ = run_git(root, "check-ignore", "-q", "--no-index",
                             "synced/probe/manifest.json", ok=(0, 1))
        rc_v, verbose = run_git(root, "check-ignore", "-v", "--no-index", "synced/",
                                ok=(0, 1))
    except GitFailure as exc:
        return [f"Git check failed, so synced/ could not be verified (failing closed): {exc}"]

    problems = []
    tracked = [x for x in tracked.split("\0") if x]
    unignored = [x for x in unignored.split("\0") if x]
    if tracked:
        problems.append(f"{len(tracked)} file(s) under synced/ are tracked by Git "
                        f"(first: {tracked[0]}); synced/ is Claude Code's and is never "
                        "committed. Fix forward: git rm -r --cached synced (RUNBOOK.md)")
    if unignored:
        problems.append(f"{len(unignored)} file(s) under synced/ are not ignored "
                        f"(first: {unignored[0]}); .gitignore must keep /synced/")
    source = pattern = ""
    if rc_v == 0 and verbose.strip():
        source, _, pattern = verbose.split("\t", 1)[0].split(":", 2)
    if rc_dir != 0 or rc_file != 0:
        problems.append("synced/ is not ignored (checked even when the directory does not "
                        "exist yet): the repository .gitignore must carry the root-anchored "
                        "/synced/ rule, with no later rule re-including it")
    elif source != ".gitignore" or pattern not in SYNCED_RULES:
        problems.append(f"synced/ is ignored by {pattern!r} from {source or '?'}, not by the "
                        "root-anchored /synced/ rule in the repository .gitignore")
    return problems


def classify(root):
    """Split top-level entries into (owned skill dirs, linked skill names)."""
    candidates = []
    for name in sorted(os.listdir(root)):
        if name.startswith(".") or name.startswith("gsd-") or name in NON_SKILL_DIRS:
            continue
        path = os.path.join(root, name)
        if os.path.islink(path) or os.path.isdir(path):
            candidates.append(name)
    ignored = gitignored(root, candidates)
    owned, linked = [], []
    for name in candidates:
        if name in ignored:
            continue
        (linked if os.path.islink(os.path.join(root, name)) else owned).append(name)
    return owned, linked


def parse_frontmatter(text):
    """Return (dict of top-level keys, body after the closing ---) or (None, text)."""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return None, text
    for end in range(1, len(lines)):
        if lines[end].strip() == "---":
            break
    else:
        return None, text
    fm, key = {}, None
    for line in lines[1:end]:
        m = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if m:
            key = m.group(1)
            fm[key] = m.group(2).strip()
        elif key and line.startswith((" ", "\t")):
            fm[key] = (fm[key] + " " + line.strip()).strip()
    return fm, "\n".join(lines[end + 1:])


def outside_fences(body):
    """Yield the lines of body that are not inside a fenced code block."""
    fence = None
    for line in body.split("\n"):
        m = FENCE.match(line)
        if fence is None:
            if m:
                fence = m.group(1)
                continue
            yield line
        elif m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) \
                and not line.strip()[len(m.group(1)):].strip():
            fence = None


def check_skill(root, name):
    """Return the list of compliance problems for one owned skill directory."""
    d = os.path.join(root, name)
    problems = []
    skill_md = os.path.join(d, "SKILL.md")
    run_sh = os.path.join(d, "run.sh")
    if not os.path.isfile(run_sh):
        problems.append("missing run.sh")
    elif not os.access(run_sh, os.X_OK):
        problems.append("run.sh is not executable")
    if not os.path.isfile(skill_md):
        problems.append("missing SKILL.md")
        return problems

    with open(skill_md, encoding="utf-8") as fh:
        fm, body = parse_frontmatter(fh.read())
    if fm is None:
        problems.append("no YAML frontmatter")
        fm = {}
    else:
        for key in REQUIRED_KEYS:
            if not fm.get(key):
                problems.append(f"frontmatter: missing {key}:")
        exempt = EXCEPTIONS.get(name, {})
        if fm.get("disable-model-invocation") != "true" and "model-invocable" not in exempt:
            problems.append("frontmatter: disable-model-invocation: true is missing")
        if fm.get("name") and fm["name"] != name:
            problems.append(f"frontmatter: name: {fm['name']!r} does not equal the directory name")
        cat = fm.get("category")
        if cat:
            if not SLUG.match(cat):
                problems.append(f"frontmatter: category: {cat!r} is not a lowercase hyphenated slug")
            elif not name.startswith(cat + "-") and "unprefixed-name" not in exempt:
                problems.append(f"frontmatter: category: {cat!r} is not the directory-name prefix")

    lines = [l for l in outside_fences(body)]
    content = [l for l in lines if l.strip()]
    if not content or not re.match(r"^# \S", content[0]):
        problems.append("the first line after the frontmatter is not an H1 title")
    elif len(content) < 2 or not content[1].startswith(">"):
        problems.append("no > blockquote description after the H1")

    found = [l[3:].strip() for l in lines if l.startswith("## ")]
    for section in SECTION_ORDER:
        if section in REQUIRED_SECTIONS and section not in found:
            problems.append(f"missing ## {section}")
    known = [s for s in found if s in SECTION_ORDER]
    for section in set(known):
        if known.count(section) > 1:
            problems.append(f"## {section} appears {known.count(section)} times")
    firsts = [s for i, s in enumerate(known) if s not in known[:i]]
    if firsts != sorted(firsts, key=SECTION_ORDER.index):
        problems.append("required sections out of order: " + " → ".join(firsts))
    return problems


def describe_link(root, name):
    """One line about a symlinked skill; never a failure."""
    path = os.path.join(root, name)
    target = os.readlink(path)
    if not os.path.exists(path):
        return f"{name} -> {target}: does not resolve here (host-specific; see RUNBOOK.md)"
    has = [f for f in ("SKILL.md", "run.sh") if os.path.isfile(os.path.join(path, f))]
    line = f"{name} -> {target}: resolves; has {', '.join(has) or 'neither SKILL.md nor run.sh'}"
    if "SKILL.md" in has:
        with open(os.path.join(path, "SKILL.md"), encoding="utf-8") as fh:
            fm, _ = parse_frontmatter(fh.read())
        if (fm or {}).get("disable-model-invocation") != "true":
            line += "; no frontmatter flag (sync-skill-overrides.sh covers it per host)"
    return line


def main(argv=None):
    ap = argparse.ArgumentParser(description="Read-only compliance check for owned skills.")
    ap.add_argument("--root", default=os.path.dirname(os.path.abspath(__file__)),
                    help="repository root to check (default: this script's directory)")
    args = ap.parse_args(argv)
    root = os.path.abspath(args.root)
    if not os.path.isdir(root):
        print(f"not a directory: {root}", file=sys.stderr)
        return 2

    owned, linked = classify(root)
    failures = 0
    print(f"Owned skills ({len(owned)}):")
    for name in owned:
        problems = check_skill(root, name)
        if problems:
            failures += 1
            print(f"  FAIL {name}")
            for p in problems:
                print(f"       - {p}")
        else:
            used = EXCEPTIONS.get(name, {})
            note = ("  (exceptions: " + ", ".join(f"{r} {i}" for r, i in sorted(used.items())) + ")"
                    if used else "")
            print(f"  ok   {name}{note}")
    print(f"\nLinked skills ({len(linked)}), owned by another repository and not checked:")
    for name in linked:
        print(f"  link {describe_link(root, name)}")
    print(f"\n{len(owned) - failures} of {len(owned)} owned skills comply.")

    synced = synced_problems(root)
    print("\nsynced/ (Claude Code's, never committed):")
    if synced is None:
        print("  skipped: --root is not the top of a Git checkout")
    elif synced:
        for p in synced:
            print(f"  FAIL {p}")
    else:
        print("  ok   not tracked, ignored by the root-anchored /synced/ rule")
    return 1 if failures or synced else 0


if __name__ == "__main__":
    sys.exit(main())
