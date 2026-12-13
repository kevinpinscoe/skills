#!/usr/bin/env python3
"""Tests for daily-today's repo-sync helper (AI-97).

Run from the daily-today directory:

    python3 -m unittest discover -s tests -v

The fixtures come from git-fixture-harness (KTA-119, in ~/private-tools). The
whole suite is skipped where it is not installed. Every test works in a
temporary directory, and HOME is pointed at it so view-diff's ~/tmp scripts
land there too.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / "repo-sync"
HARNESS = shutil.which("git-fixture-harness")

_loader = SourceFileLoader("repo_sync", str(TOOL))
_spec = importlib.util.spec_from_loader("repo_sync", _loader)
repo_sync = importlib.util.module_from_spec(_spec)
_loader.exec_module(repo_sync)

GIT_ENV = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}


def sh(*argv, cwd=None, check=True):
    env = dict(os.environ)
    env.update(GIT_ENV)
    return subprocess.run(list(argv), cwd=cwd, env=env, capture_output=True, text=True,
                          check=check)


@unittest.skipUnless(HARNESS, "git-fixture-harness not installed (~/private-tools, KTA-119)")
class RepoSyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.home = Path(cls.tmp.name)
        cls.old_home = os.environ.get("HOME")
        os.environ["HOME"] = str(cls.home)
        os.environ.update(GIT_ENV)
        cls.fx = cls.home / "fx"
        sh(HARNESS, "build", str(cls.fx))

    @classmethod
    def tearDownClass(cls):
        if cls.old_home is not None:
            os.environ["HOME"] = cls.old_home
        cls.tmp.cleanup()

    def repo(self, name):
        return self.fx / "repos" / name

    def copy(self, name):
        dst = self.home / "copies" / name
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(self.repo(name), dst, symlinks=True)
        return dst

    def snapshot(self, repo):
        return json.loads(sh(HARNESS, "snapshot", str(repo)).stdout)

    def classify(self, name, fetch=True):
        return repo_sync.classify(self.repo(name), fetch=fetch)

    # --- acceptance: behind and dirty, classified in one pass ---------------

    def test_behind_and_dirty(self):
        info = self.classify("behind-and-dirty")
        self.assertEqual((info["state"], info["behind"], info["dirty"]), ("behind", 1, True))
        self.assertEqual([(c["type"], c["paths"]) for c in info["changes"]],
                         [("modified", ["README.md"]), ("untracked", ["new-file.md"])])

    def test_states(self):
        expected = {"clean": "in-sync", "behind": "behind", "ahead": "ahead",
                    "diverged": "diverged", "rebase-conflict": "diverged"}
        for name, state in expected.items():
            with self.subTest(name=name):
                self.assertEqual(self.classify(name)["state"], state)
                self.assertFalse(self.classify(name)["dirty"])

    def test_dirty_kinds(self):
        for name, kind, staged in (("modified", "modified", False), ("deleted", "deleted", False),
                                   ("untracked", "untracked", False), ("staged", "modified", True)):
            with self.subTest(name=name):
                (change,) = self.classify(name)["changes"]
                self.assertEqual((change["type"], change["staged"]), (kind, staged))

    # --- acceptance: the 2026-10-18 rename pattern --------------------------

    def test_tool_rename_reported_with_restore_recommendation(self):
        (change,) = self.classify("tool-rename")["changes"]
        self.assertEqual(change["type"], "probable-rename")
        self.assertEqual((change["from"], change["to"]),
                         ("attachments/report.pdf", "attachments/report-20261018062931.pdf"))
        self.assertTrue(change["machine_generated"])
        self.assertEqual(change["recommendation"], "restore")
        self.assertIn("recommend restore", repo_sync.render(self.classify("tool-rename")))

    def test_identical_copy_with_ordinary_name_is_review_not_restore(self):
        repo = self.copy("tool-rename")
        (repo / "attachments" / "report-20261018062931.pdf").rename(
            repo / "attachments" / "quarterly.pdf")
        (change,) = repo_sync.classify(repo, fetch=False)["changes"]
        self.assertEqual((change["type"], change["machine_generated"], change["recommendation"]),
                         ("probable-rename", False, "review"))

    def test_different_content_is_not_a_rename(self):
        repo = self.copy("tool-rename")
        with open(repo / "attachments" / "report-20261018062931.pdf", "ab") as fh:
            fh.write(b"x")
        types = sorted(c["type"] for c in repo_sync.classify(repo, fetch=False)["changes"])
        self.assertEqual(types, ["deleted", "untracked"])

    def test_machine_generated_names(self):
        mg = repo_sync.machine_generated
        self.assertTrue(mg("a/report.pdf", "a/report-20261018062931.pdf"))
        self.assertTrue(mg("a/report.pdf", "a/report-20261018062931-1.pdf"))
        self.assertTrue(mg("note.md", "note-20261018.md"))
        self.assertFalse(mg("report.pdf", "report-final.pdf"))
        self.assertFalse(mg("report.pdf", "other-20261018062931.pdf"))
        self.assertFalse(mg("report.pdf", "report-20261018062931.png"))

    # --- the helper never changes a repository ---------------------------------

    def test_classify_and_previews_leave_every_fixture_unchanged(self):
        for name in sorted(p.name for p in (self.fx / "repos").iterdir()):
            with self.subTest(name=name):
                repo = self.repo(name)
                before = self.snapshot(repo)
                info = repo_sync.classify(repo, fetch=True)
                for change in info["changes"]:
                    repo_sync.restore_preview(repo, change["paths"])
                    repo_sync.diff_script(repo, change["paths"], incoming=False)
                after = self.snapshot(repo)
                self.assertEqual(before, after)

    def test_checkpoint_is_ignored_and_stash_is_counted(self):
        repo = self.copy("stash")
        (repo / "CHECKPOINT.md").write_text("another agent\n")
        info = repo_sync.classify(repo, fetch=False)
        self.assertEqual((info["changes"], info["checkpoint_files"], info["stashes"]),
                         ([], ["CHECKPOINT.md"], 1))

    # --- restore-preview -------------------------------------------------------

    def test_restore_of_rename_pair_loses_nothing_and_works(self):
        repo = self.copy("tool-rename")
        paths = ["attachments/report.pdf", "attachments/report-20261018062931.pdf"]
        summary, commands = repo_sync.restore_preview(repo, paths)
        self.assertIn("nothing is lost", summary[1])
        for command in commands:
            sh("bash", "-c", command, cwd=repo)
        self.assertEqual(sh("git", "status", "--porcelain", cwd=repo).stdout, "")

    def test_restore_preview_warns_for_untracked_and_counts_modified(self):
        summary, _ = repo_sync.restore_preview(self.repo("untracked"), ["new-file.md"])
        self.assertIn("cannot be recovered", summary[0])
        summary, commands = repo_sync.restore_preview(self.repo("modified"), ["README.md"])
        self.assertIn("1 file changed", summary[0])
        self.assertEqual(commands, ["git restore --source=HEAD --staged --worktree -- README.md"])

    # --- view-diff ---------------------------------------------------------------

    def run_view_diff(self, *args):
        out = sh(str(TOOL), "view-diff", *args).stdout.strip()
        self.assertTrue(out.startswith("bash ~/tmp/today-diff-"), out)
        script = self.home / out[len("bash ~/"):]
        self.assertTrue(script.is_file())
        return sh("bash", str(script), check=False)

    def test_view_diff_shows_local_change(self):
        result = self.run_view_diff(str(self.repo("modified")), "README.md")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("+edited locally", result.stdout)

    def test_view_diff_shows_untracked_file(self):
        result = self.run_view_diff(str(self.repo("untracked")), "new-file.md")
        self.assertIn("+not yet added", result.stdout)

    def test_view_diff_incoming(self):
        result = self.run_view_diff(str(self.repo("behind")), "--incoming")
        self.assertIn("+upstream line", result.stdout)

    def test_view_diff_script_changes_nothing(self):
        repo = self.repo("behind-and-dirty")
        before = self.snapshot(repo)
        self.run_view_diff(str(repo))
        self.assertEqual(self.snapshot(repo), before)


if __name__ == "__main__":
    unittest.main()
