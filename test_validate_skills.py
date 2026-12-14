#!/usr/bin/env python3
"""Offline tests for validate_skills.py. Every case builds its own temporary
repository; nothing outside it is read or written.

Run: python3 test_validate_skills.py
"""

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
# Importing the validator would otherwise write __pycache__/ into the repo root,
# which the RUNBOOK's discovery check then reports as a non-skill directory.
sys.dont_write_bytecode = True
import validate_skills as vs  # noqa: E402

GOOD = """---
name: {name}
category: {category}
description: Does one thing.
disable-model-invocation: true
---

# A Skill

> Does one thing.

## Prerequisites

- none

## Parameters

| Name | Description | Default |
|------|-------------|---------|

## Instructions

1. **Do it.**

## Success Criteria

- It is done.

## Notes

- None.
"""


class Repo:
    """A throwaway repository root holding skill directories."""

    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="validate-skills-")

    def skill(self, name, text=None, run_sh=True, executable=True, category=None):
        d = os.path.join(self.root, name)
        os.makedirs(d, exist_ok=True)
        if text is not False:
            category = category or name.split("-")[0]
            with open(os.path.join(d, "SKILL.md"), "w") as fh:
                fh.write(text if text is not None else GOOD.format(name=name, category=category))
        if run_sh:
            p = os.path.join(d, "run.sh")
            with open(p, "w") as fh:
                fh.write("#!/usr/bin/env bash\n")
            os.chmod(p, 0o755 if executable else 0o644)
        return d

    def problems(self, name):
        return vs.check_skill(self.root, name)

    def run(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = vs.main(["--root", self.root])
        return code, out.getvalue()


class ValidatorTests(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.addCleanup(shutil.rmtree, self.repo.root)

    def assertProblem(self, name, fragment):
        problems = self.repo.problems(name)
        self.assertTrue(any(fragment in p for p in problems), f"{fragment!r} not in {problems}")

    def test_compliant_skill_passes(self):
        self.repo.skill("food-make-tea")
        self.assertEqual(self.repo.problems("food-make-tea"), [])
        code, out = self.repo.run()
        self.assertEqual(code, 0)
        self.assertIn("1 of 1 owned skills comply", out)

    def test_multi_hyphen_category(self):
        self.repo.skill("raspberry-pi-5-reboot", category="raspberry-pi-5")
        self.assertEqual(self.repo.problems("raspberry-pi-5-reboot"), [])

    def test_additional_sections_anywhere_are_allowed(self):
        text = GOOD.format(name="food-make-tea", category="food")
        text = text.replace("## Prerequisites", "## Scope\n\nOnly tea.\n\n## Prerequisites")
        text = text.replace("## Instructions", "## Unattended invocation\n\nNo questions.\n\n## Instructions")
        text = text.replace("## Success Criteria", "## Guardrails\n\nNone.\n\n## Success Criteria")
        self.repo.skill("food-make-tea", text)
        self.assertEqual(self.repo.problems("food-make-tea"), [])

    def test_optional_sections_may_be_absent(self):
        text = GOOD.format(name="food-make-tea", category="food")
        text = text.split("## Parameters")[0] + "## Instructions" + text.split("## Instructions")[1]
        text = text.split("## Notes")[0]
        self.repo.skill("food-make-tea", text)
        self.assertEqual(self.repo.problems("food-make-tea"), [])

    def test_missing_run_sh(self):
        self.repo.skill("food-make-tea", run_sh=False)
        self.assertProblem("food-make-tea", "missing run.sh")

    def test_run_sh_not_executable(self):
        self.repo.skill("food-make-tea", executable=False)
        self.assertProblem("food-make-tea", "run.sh is not executable")

    def test_missing_skill_md(self):
        self.repo.skill("food-make-tea", text=False)
        self.assertProblem("food-make-tea", "missing SKILL.md")

    def test_directory_with_neither_file_fails(self):
        os.makedirs(os.path.join(self.repo.root, "food-empty"))
        code, out = self.repo.run()
        self.assertEqual(code, 1)
        self.assertIn("FAIL food-empty", out)

    def test_no_frontmatter(self):
        self.repo.skill("food-make-tea", "# A Skill\n\n> x\n")
        self.assertProblem("food-make-tea", "no YAML frontmatter")

    def test_missing_frontmatter_keys_and_flag(self):
        text = GOOD.format(name="food-make-tea", category="food")
        text = text.replace("description: Does one thing.\n", "").replace("disable-model-invocation: true\n", "")
        self.repo.skill("food-make-tea", text)
        self.assertProblem("food-make-tea", "missing description:")
        self.assertProblem("food-make-tea", "disable-model-invocation: true is missing")

    def test_flag_must_be_true(self):
        text = GOOD.format(name="food-make-tea", category="food").replace(
            "disable-model-invocation: true", "disable-model-invocation: false")
        self.repo.skill("food-make-tea", text)
        self.assertProblem("food-make-tea", "disable-model-invocation: true is missing")

    def test_name_must_equal_directory(self):
        self.repo.skill("food-make-tea", GOOD.format(name="food-make-coffee", category="food"))
        self.assertProblem("food-make-tea", "does not equal the directory name")

    def test_category_must_be_a_slug(self):
        self.repo.skill("food-make-tea", GOOD.format(name="food-make-tea", category="Food"))
        self.assertProblem("food-make-tea", "not a lowercase hyphenated slug")

    def test_category_must_prefix_directory(self):
        self.repo.skill("food-make-tea", GOOD.format(name="food-make-tea", category="drink"))
        self.assertProblem("food-make-tea", "not the directory-name prefix")

    def test_exceptions_lift_only_the_named_rules(self):
        text = GOOD.format(name="gather", category="project").replace(
            "disable-model-invocation: true\n", "")
        self.repo.skill("gather", text)
        with mock.patch.dict(vs.EXCEPTIONS, {"gather": {"model-invocable": "AI-209",
                                                        "unprefixed-name": "AI-209"}}, clear=True):
            self.assertEqual(self.repo.problems("gather"), [])
            code, out = self.repo.run()
        self.assertEqual(code, 0)
        self.assertIn("ok   gather  (exceptions: model-invocable AI-209, unprefixed-name AI-209)", out)

    def test_exceptions_do_not_reach_other_rules_or_skills(self):
        text = GOOD.format(name="gather", category="project").replace(
            "disable-model-invocation: true\n", "")
        self.repo.skill("gather", text, run_sh=False)
        self.repo.skill("food-make-tea", GOOD.format(name="food-make-tea", category="food").replace(
            "disable-model-invocation: true\n", ""))
        with mock.patch.dict(vs.EXCEPTIONS, {"gather": {"model-invocable": "AI-209"}}, clear=True):
            self.assertProblem("gather", "missing run.sh")
            self.assertProblem("gather", "not the directory-name prefix")
            self.assertProblem("food-make-tea", "disable-model-invocation: true is missing")

    def test_missing_h1(self):
        text = GOOD.format(name="food-make-tea", category="food").replace("# A Skill\n", "")
        self.repo.skill("food-make-tea", text)
        self.assertProblem("food-make-tea", "not an H1 title")

    def test_missing_blockquote(self):
        text = GOOD.format(name="food-make-tea", category="food").replace("> Does one thing.\n", "")
        self.repo.skill("food-make-tea", text)
        self.assertProblem("food-make-tea", "no > blockquote")

    def test_missing_required_section(self):
        text = GOOD.format(name="food-make-tea", category="food").replace("## Success Criteria", "## Done when")
        self.repo.skill("food-make-tea", text)
        self.assertProblem("food-make-tea", "missing ## Success Criteria")

    def test_required_sections_out_of_order(self):
        text = GOOD.format(name="food-make-tea", category="food")
        text = text.replace("## Prerequisites", "## TMP").replace("## Instructions", "## Prerequisites") \
                   .replace("## TMP", "## Instructions")
        self.repo.skill("food-make-tea", text)
        self.assertProblem("food-make-tea", "out of order")

    def test_headings_in_code_fences_do_not_count(self):
        text = GOOD.format(name="food-make-tea", category="food").replace(
            "1. **Do it.**", "1. **Do it.**\n\n````markdown\n## Notes\n```\n## Prerequisites\n```\n````\n")
        self.repo.skill("food-make-tea", text)
        self.assertEqual(self.repo.problems("food-make-tea"), [])
        hidden = GOOD.format(name="food-make-tea", category="food").replace(
            "## Instructions", "~~~\n## Instructions\n~~~")
        self.repo.skill("food-make-tea", hidden)
        self.assertProblem("food-make-tea", "missing ## Instructions")

    def test_excluded_directories_are_skipped(self):
        for name in ("synced", "ai-wt", "gsd-plan", ".git-ish"):
            os.makedirs(os.path.join(self.repo.root, name))
        self.repo.skill("food-make-tea")
        code, out = self.repo.run()
        self.assertEqual(code, 0)
        self.assertIn("Owned skills (1)", out)

    def test_scripts_directory_is_skipped(self):
        # AI-189 decision D: repo tooling lives in scripts/, which is not a skill.
        os.makedirs(os.path.join(self.repo.root, "scripts"))
        with open(os.path.join(self.repo.root, "scripts", "migrate-synced-untrack.sh"), "w") as fh:
            fh.write("#!/usr/bin/env bash\n")
        self.repo.skill("food-make-tea")
        code, out = self.repo.run()
        self.assertEqual(code, 0)
        self.assertIn("Owned skills (1)", out)
        self.assertNotIn("scripts", out)

    def test_gitignored_directories_are_skipped(self):
        if shutil.which("git") is None:
            self.skipTest("git not installed")
        subprocess.run(["git", "init", "-q", self.repo.root], check=True)
        with open(os.path.join(self.repo.root, ".gitignore"), "w") as fh:
            fh.write("/synced/\nscratch-dir/\n")
        os.makedirs(os.path.join(self.repo.root, "scratch-dir"))
        self.repo.skill("food-make-tea")
        code, out = self.repo.run()
        self.assertEqual(code, 0)
        self.assertNotIn("scratch-dir", out)

    # --- synced/ is Claude Code's and is never committed (AI-189 PR3) ---

    def git_repo(self, gitignore="/synced/\n"):
        if shutil.which("git") is None:
            self.skipTest("git not installed")
        subprocess.run(["git", "init", "-q", self.repo.root], check=True)
        if gitignore is not None:
            with open(os.path.join(self.repo.root, ".gitignore"), "w") as fh:
                fh.write(gitignore)
        self.repo.skill("food-make-tea")

    def synced_file(self, rel="acct_org/manifest.json"):
        path = os.path.join(self.repo.root, "synced", rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write("{}\n")
        return os.path.join("synced", rel)

    def git(self, *args):
        subprocess.run(["git", "-C", self.repo.root, *args], check=True,
                       capture_output=True)

    def test_ignored_synced_passes(self):
        self.git_repo()
        self.synced_file()
        code, out = self.repo.run()
        self.assertEqual(code, 0, out)
        self.assertIn("ok   not tracked, ignored by the root-anchored /synced/ rule", out)

    def test_tracked_synced_fails(self):
        # harness S10: a deliberate `git add -f synced/...` must make the run fail
        self.git_repo()
        self.git("add", "-f", self.synced_file())
        code, out = self.repo.run()
        self.assertEqual(code, 1, out)
        self.assertIn("under synced/ are tracked by Git", out)
        self.assertIn("git rm -r --cached synced", out)

    def test_unignored_synced_fails(self):
        self.git_repo(gitignore=None)
        self.synced_file()
        code, out = self.repo.run()
        self.assertEqual(code, 1, out)
        self.assertIn("under synced/ are not ignored", out)

    def test_nested_synced_is_unaffected(self):
        self.git_repo()
        nested = os.path.join(self.repo.root, "food-make-tea", "synced")
        os.makedirs(nested)
        with open(os.path.join(nested, "data.txt"), "w") as fh:
            fh.write("x\n")
        self.git("add", "food-make-tea/synced/data.txt")
        code, out = self.repo.run()
        self.assertEqual(code, 0, out)
        self.assertIn("ok   not tracked", out)

    # --- the ignore rule itself, checked even before synced/ exists ---

    def test_fresh_clone_without_synced_passes_with_rule(self):
        self.git_repo()
        self.assertFalse(os.path.exists(os.path.join(self.repo.root, "synced")))
        code, out = self.repo.run()
        self.assertEqual(code, 0, out)
        self.assertIn("ignored by the root-anchored /synced/ rule", out)

    def test_missing_rule_fails_without_synced_dir(self):
        self.git_repo(gitignore="scratch-dir/\n")
        code, out = self.repo.run()
        self.assertEqual(code, 1, out)
        self.assertIn("synced/ is not ignored (checked even when the directory does not exist", out)

    def test_negated_rule_is_ineffective(self):
        self.git_repo(gitignore="/synced/\n!/synced/\n")
        code, out = self.repo.run()
        self.assertEqual(code, 1, out)
        self.assertIn("synced/ is not ignored", out)

    def test_files_reincluded_under_synced_fail(self):
        self.git_repo(gitignore="/synced/*\n!/synced/*/\n")
        code, out = self.repo.run()
        self.assertEqual(code, 1, out)
        self.assertIn("synced/ is not ignored", out)

    def test_unanchored_rule_is_not_accepted(self):
        self.git_repo(gitignore="synced/\n")
        code, out = self.repo.run()
        self.assertEqual(code, 1, out)
        self.assertIn("not by the root-anchored /synced/ rule", out)

    def test_rule_only_in_info_exclude_is_not_accepted(self):
        self.git_repo(gitignore=None)
        with open(os.path.join(self.repo.root, ".git", "info", "exclude"), "a") as fh:
            fh.write("/synced/\n")
        code, out = self.repo.run()
        self.assertEqual(code, 1, out)
        self.assertIn("not by the root-anchored /synced/ rule", out)

    def test_nested_synced_ignore_rules_do_not_matter(self):
        # a nested foo/synced/ is neither required nor forbidden to be ignored
        self.git_repo(gitignore="/synced/\nfood-make-tea/synced/\n")
        code, out = self.repo.run()
        self.assertEqual(code, 0, out)

    # --- fail closed inside a checkout; skip only outside one ---

    def test_broken_dot_git_fails_closed(self):
        self.repo.skill("food-make-tea")
        with open(os.path.join(self.repo.root, ".git"), "w") as fh:
            fh.write("gitdir: /nonexistent/ai-196-test\n")
        code, out = self.repo.run()
        self.assertEqual(code, 1, out)
        self.assertIn("failing closed", out)

    def test_git_missing_inside_checkout_fails_closed(self):
        self.git_repo()
        real = subprocess.run

        def no_git(cmd, *a, **kw):
            if cmd and cmd[0] == "git":
                raise FileNotFoundError("git")
            return real(cmd, *a, **kw)

        with mock.patch.object(vs.subprocess, "run", side_effect=no_git):
            code, out = self.repo.run()
        self.assertEqual(code, 1, out)
        self.assertIn("git could not run", out)
        self.assertIn("failing closed", out)

    def test_git_missing_outside_checkout_skips(self):
        self.repo.skill("food-make-tea")
        with mock.patch.object(vs.subprocess, "run", side_effect=FileNotFoundError("git")):
            code, out = self.repo.run()
        self.assertEqual(code, 0, out)
        self.assertIn("skipped", out)

    def test_inventory_command_failure_fails_closed(self):
        self.git_repo()
        real = subprocess.run
        for failing in ("ls-files", "check-ignore"):
            with self.subTest(failing=failing):
                def broken(cmd, *a, **kw):
                    if cmd and cmd[0] == "git" and failing in cmd \
                            and "--show-toplevel" not in cmd:
                        return subprocess.CompletedProcess(cmd, 128, "", "fatal: simulated failure\n")
                    return real(cmd, *a, **kw)

                with mock.patch.object(vs.subprocess, "run", side_effect=broken):
                    code, out = self.repo.run()
                self.assertEqual(code, 1, out)
                self.assertIn(f"git {failing}", out)
                self.assertIn("simulated failure", out)
                self.assertIn("failing closed", out)

    def test_synced_check_skipped_outside_git(self):
        self.repo.skill("food-make-tea")
        self.synced_file()
        code, out = self.repo.run()
        self.assertEqual(code, 0, out)
        self.assertIn("skipped: --root is not the top of a Git checkout", out)

    def test_linked_skills_are_reported_and_never_fail(self):
        other = tempfile.mkdtemp(prefix="other-repo-")
        self.addCleanup(shutil.rmtree, other)
        target = os.path.join(other, "jira-make-ticket")
        os.makedirs(target)
        with open(os.path.join(target, "SKILL.md"), "w") as fh:
            fh.write("---\nname: jira-make-ticket\n---\n\n# No blockquote\n")  # no flag, no sections
        os.symlink(target, os.path.join(self.repo.root, "jira-make-ticket"))
        os.symlink("../nowhere/jira-gone", os.path.join(self.repo.root, "jira-gone"))
        self.repo.skill("food-make-tea")
        code, out = self.repo.run()
        self.assertEqual(code, 0)
        self.assertIn("Owned skills (1)", out)
        self.assertIn("Linked skills (2)", out)
        self.assertIn("jira-make-ticket", out)
        self.assertIn("no frontmatter flag", out)
        self.assertIn("jira-gone -> ../nowhere/jira-gone: does not resolve here", out)

    def test_one_failure_makes_the_run_fail(self):
        self.repo.skill("food-make-tea")
        self.repo.skill("food-make-toast", executable=False)
        code, out = self.repo.run()
        self.assertEqual(code, 1)
        self.assertIn("1 of 2 owned skills comply", out)

    def test_validator_writes_nothing(self):
        self.repo.skill("food-make-tea")
        self.repo.skill("food-make-toast", run_sh=False)

        def snapshot():
            state = {}
            for dirpath, dirnames, filenames in os.walk(self.repo.root):
                for n in dirnames + filenames:
                    p = os.path.join(dirpath, n)
                    st = os.lstat(p)
                    state[p] = (st.st_mode, st.st_size, st.st_mtime_ns)
            return state

        before = snapshot()
        self.repo.run()
        self.assertEqual(before, snapshot())

    def test_missing_root_is_a_usage_error(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(vs.main(["--root", os.path.join(self.repo.root, "absent")]), 2)


if __name__ == "__main__":
    unittest.main()
