#!/usr/bin/env python3
"""Tests for repo-sync's protected-path classification (KSA-367).

On 2026-12-23 `gh auth setup-git` overwrote ~/.dotfiles/git/.gitconfig. On 2026-12-28 the
daily-today skill offered it, like any other change, as "commit-and-push". These tests show
that such a change, and every way of carrying one, is now marked PROTECTED, while an
ordinary dotfile change is not.

Run from the daily-today directory:

    python3 -m unittest discover -s tests -v

Self-contained: plain git in a temporary directory, with no global or system git config.
Nothing is pushed anywhere but a local bare repository.
"""

import importlib.util
import json
import unittest.mock
import os
import subprocess
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / "repo-sync"

_loader = SourceFileLoader("repo_sync_protected", str(TOOL))
_spec = importlib.util.spec_from_loader("repo_sync_protected", _loader)
repo_sync = importlib.util.module_from_spec(_spec)
_loader.exec_module(repo_sync)

GIT_ENV = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}

MANAGED = ('[credential "https://github.com"]\n\thelper =\n'
           '\thelper = "!f() { \\"$HOME/.config/git/github-credential-helper\\" \\"$@\\"; }; f"\n')
SETUP_GIT = ('[credential "https://github.com"]\n\thelper = \n'
             '\thelper = !/opt/homebrew/bin/gh auth git-credential\n')


def git(repo, *args):
    env = dict(os.environ, **GIT_ENV)
    return subprocess.run(["git", "-C", str(repo), *args], env=env, capture_output=True,
                          text=True, check=True).stdout


class ProtectedPaths(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.env = unittest.mock.patch.dict(os.environ, GIT_ENV)
        self.env.start()
        self.addCleanup(self.env.stop)

    def make(self, owner_repo, files):
        """A clone of a bare 'remotes/<owner>/<repo>.git', so origin names that repository."""
        bare = self.root / "remotes" / f"{owner_repo}.git"
        bare.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True,
                       env=dict(os.environ, **GIT_ENV))
        work = self.root / "work" / owner_repo.replace("/", "_")
        work.mkdir(parents=True)
        git(work, "init", "-q", "-b", "main")
        for rel, text in files.items():
            (work / rel).parent.mkdir(parents=True, exist_ok=True)
            (work / rel).write_text(text)
        git(work, "add", "-A")
        git(work, "commit", "-q", "-m", "init")
        git(work, "remote", "add", "origin", str(bare))
        git(work, "push", "-q", "-u", "origin", "main")
        return work

    def dotfiles(self):
        return self.make("kevinpinscoe/dotfiles", {
            "git/.gitconfig": MANAGED,
            "git/.config/git/github-credential-helper": "#!/bin/sh\nexit 1\n",
            "tmux/.tmux.conf": "set -g mouse on\n",
            "README.md": "dotfiles\n"})

    def classify(self, repo):
        return repo_sync.classify(repo, fetch=False)

    def change(self, info, path):
        return next(c for c in info["changes"] if path in c["paths"])

    # --- the 2026-12-23 change -----------------------------------------------------------
    def test_the_setup_git_overwrite_is_protected(self):
        repo = self.dotfiles()
        (repo / "git/.gitconfig").write_text(SETUP_GIT)
        info = self.classify(repo)
        c = self.change(info, "git/.gitconfig")
        self.assertTrue(c["protected"])
        self.assertIn("managed cross-host git and credential-helper configuration", c["reasons"][0])
        self.assertEqual(info["protected_changes"], 1)
        out = repo_sync.render(info)
        self.assertIn("modified git/.gitconfig  [PROTECTED: security-sensitive, change workflow only]", out)
        self.assertIn("why: git/.gitconfig:", out)
        # classify changed nothing: the file is left exactly as found, never restored
        self.assertEqual((repo / "git/.gitconfig").read_text(), SETUP_GIT)
        self.assertEqual(git(repo, "status", "--porcelain"), " M git/.gitconfig\n")

    def test_an_ordinary_dotfile_change_is_not_protected(self):
        repo = self.dotfiles()
        (repo / "tmux/.tmux.conf").write_text("set -g mouse off\n")
        (repo / "README.md").write_text("dotfiles, updated\n")
        info = self.classify(repo)
        self.assertEqual(info["protected_changes"], 0)
        for path in ("tmux/.tmux.conf", "README.md"):
            self.assertFalse(self.change(info, path)["protected"])
        self.assertNotIn("PROTECTED", repo_sync.render(info))

    def test_mixed_changes_are_marked_one_by_one(self):
        repo = self.dotfiles()
        (repo / "git/.gitconfig").write_text(SETUP_GIT)
        (repo / "tmux/.tmux.conf").write_text("set -g mouse off\n")
        info = self.classify(repo)
        self.assertTrue(self.change(info, "git/.gitconfig")["protected"])
        self.assertFalse(self.change(info, "tmux/.tmux.conf")["protected"])

    # --- every way a protected change can be carried ---------------------------------------
    def test_staged(self):
        repo = self.dotfiles()
        (repo / "git/.gitconfig").write_text(SETUP_GIT)
        git(repo, "add", "git/.gitconfig")
        c = self.change(self.classify(repo), "git/.gitconfig")
        self.assertTrue(c["staged"])
        self.assertTrue(c["protected"])

    def test_deleted_helper(self):
        repo = self.dotfiles()
        (repo / "git/.config/git/github-credential-helper").unlink()
        c = self.change(self.classify(repo), "git/.config/git/github-credential-helper")
        self.assertEqual(c["type"], "deleted")
        self.assertTrue(c["protected"])

    def test_added_untracked_helper(self):
        repo = self.dotfiles()
        (repo / "git/.config/git/another-helper").write_text("#!/bin/sh\n")
        c = self.change(self.classify(repo), "git/.config/git/another-helper")
        self.assertEqual(c["type"], "untracked")
        self.assertTrue(c["protected"])

    def test_rename_out_of_a_protected_path(self):
        repo = self.dotfiles()
        (repo / "old").mkdir()
        git(repo, "mv", "git/.gitconfig", "old/gitconfig.bak")
        info = self.classify(repo)
        c = self.change(info, "old/gitconfig.bak")
        self.assertEqual((c["type"], c["from"]), ("renamed", "git/.gitconfig"))
        self.assertTrue(c["protected"])
        self.assertTrue(any(r.startswith("git/.gitconfig:") for r in c["reasons"]))

    def test_rename_into_a_protected_path(self):
        repo = self.dotfiles()
        git(repo, "mv", "README.md", "git/README.md")
        self.assertTrue(self.change(self.classify(repo), "git/README.md")["protected"])

    def test_unstaged_rename_pair_is_protected(self):
        repo = self.dotfiles()
        os.rename(repo / "git/.gitconfig", repo / "git/.gitconfig-20261223160101")
        info = self.classify(repo)
        pair = next(c for c in info["changes"] if c["type"] == "probable-rename")
        self.assertTrue(pair["protected"])

    def test_outgoing_commit_is_flagged_before_a_push(self):
        repo = self.dotfiles()
        (repo / "git/.gitconfig").write_text(SETUP_GIT)
        git(repo, "commit", "-qam", "accidental")
        info = self.classify(repo)
        self.assertEqual(info["state"], "ahead")
        self.assertFalse(info["dirty"])
        self.assertEqual([(o["status"], o["path"]) for o in info["outgoing_protected"]],
                         [("M", "git/.gitconfig")])
        self.assertIn("PROTECTED OUTGOING: an unpushed commit changes git/.gitconfig",
                      repo_sync.render(info))

    def test_outgoing_protected_rename_names_both_paths(self):
        repo = self.dotfiles()
        (repo / "old").mkdir()
        git(repo, "mv", "git/.gitconfig", "old/gitconfig")
        git(repo, "commit", "-qm", "move")
        out = self.classify(repo)["outgoing_protected"]
        self.assertEqual((out[0]["path"], out[0]["from"]), ("old/gitconfig", "git/.gitconfig"))

    def test_ordinary_outgoing_commit_is_not_flagged(self):
        repo = self.dotfiles()
        (repo / "tmux/.tmux.conf").write_text("set -g mouse off\n")
        git(repo, "commit", "-qam", "tmux")
        info = self.classify(repo)
        self.assertEqual(info["state"], "ahead")
        self.assertEqual(info["outgoing_protected"], [])

    # --- scope ---------------------------------------------------------------------------
    def test_global_patterns_apply_to_any_repository(self):
        repo = self.make("someone/project", {"src/app.py": "x\n", "git/notes.txt": "n\n"})
        (repo / ".netrc").write_text("machine example.invalid\n")
        (repo / "deploy/.gitconfig").parent.mkdir()
        (repo / "deploy/.gitconfig").write_text("[user]\n")
        (repo / "git/notes.txt").write_text("changed\n")
        (repo / "src/app.py").write_text("y\n")
        info = self.classify(repo)
        self.assertTrue(self.change(info, ".netrc")["protected"])
        self.assertTrue(self.change(info, "deploy/.gitconfig")["protected"])
        # dotfiles' own git/** rule does not leak to other repositories
        self.assertFalse(self.change(info, "git/notes.txt")["protected"])
        self.assertFalse(self.change(info, "src/app.py")["protected"])

    def test_origin_url_forms(self):
        for url in ("git@github.com:kevinpinscoe/dotfiles.git", "https://github.com/kevinpinscoe/dotfiles",
                    "ssh://git@git.kevininscoe.com:2223/kevinpinscoe/dotfiles.git",
                    "/tmp/x/remotes/kevinpinscoe/dotfiles.git"):
            self.assertEqual(repo_sync._origin_key(url), "kevinpinscoe/dotfiles", url)

    def test_unreadable_list_fails_closed(self):
        repo = self.dotfiles()
        (repo / "tmux/.tmux.conf").write_text("changed\n")
        with unittest.mock.patch.dict(os.environ, {"REPO_SYNC_PROTECTED": str(self.root / "missing.json")}):
            with self.assertRaises(repo_sync.RepoSyncError) as cm:
                self.classify(repo)
        self.assertIn("treat every change as protected", str(cm.exception))

    def test_shipped_list_is_valid(self):
        data = json.loads((HERE.parent / "protected-paths.json").read_text())
        for rule in data["global"] + [r for rs in data["repos"].values() for r in rs]:
            self.assertTrue(rule["pattern"] and rule["reason"], rule)
            repo_sync._glob_regex(rule["pattern"])



if __name__ == "__main__":
    unittest.main()
