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
        n = len(list(self.root.glob("work/*")))  # several repositories in one test
        bare = self.root / f"remotes{n or ''}" / f"{owner_repo}.git"
        bare.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True,
                       env=dict(os.environ, **GIT_ENV))
        work = self.root / "work" / (owner_repo.replace("/", "_") + (f"-{n}" if n else ""))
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
        self.assertRegex(repo_sync.render(info), r"PROTECTED OUTGOING: unpushed commit [0-9a-f]{12} changes git/.gitconfig")
        self.assertIn("do not push this repository",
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

    # --- outgoing history, commit by commit (review of PR #70) ------------------------------
    def push_check(self, repo, *extra):
        import contextlib, io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = repo_sync.main(["push-check", str(repo), *extra])
        return rc, buf.getvalue()

    def test_protected_commit_then_revert_still_blocks(self):
        repo = self.dotfiles()
        (repo / "git/.gitconfig").write_text(SETUP_GIT)
        git(repo, "commit", "-qam", "accidental")
        git(repo, "revert", "--no-edit", "HEAD")
        self.assertEqual(git(repo, "diff", "--name-only", "@{u}", "HEAD"), "")  # net diff is empty
        info = self.classify(repo)
        self.assertEqual(len(info["outgoing_protected"]), 2)
        rc, out = self.push_check(repo, "--no-fetch")
        self.assertEqual(rc, 3)
        self.assertIn("REFUSED: 2 protected change(s) in the 2 commit(s)", out)

    def test_merge_resolution_touching_a_protected_path_blocks(self):
        repo = self.dotfiles()
        git(repo, "checkout", "-q", "-b", "side")
        (repo / "README.md").write_text("side\n")
        git(repo, "commit", "-qam", "side")
        git(repo, "checkout", "-q", "main")
        (repo / "tmux/.tmux.conf").write_text("main\n")
        git(repo, "commit", "-qam", "main")
        git(repo, "merge", "-q", "--no-ff", "--no-commit", "side")
        (repo / "git/.gitconfig").write_text(SETUP_GIT)  # an "evil" merge: changed against both parents
        git(repo, "add", "git/.gitconfig")
        git(repo, "commit", "-qm", "merge")
        out = self.classify(repo)["outgoing_protected"]
        self.assertEqual([o["path"] for o in out], ["git/.gitconfig"])
        self.assertEqual(self.push_check(repo, "--no-fetch")[0], 3)

    def test_merge_of_already_pushed_protected_history_does_not_block(self):
        repo = self.dotfiles()
        other = self.root / "other"
        subprocess.run(["git", "clone", "-q", git(repo, "remote", "get-url", "origin").strip(), str(other)],
                       check=True, env=dict(os.environ, **GIT_ENV))
        (other / "git/.gitconfig").write_text(MANAGED + "# reviewed upstream change\n")
        git(other, "commit", "-qam", "reviewed")
        git(other, "push", "-q")
        (repo / "README.md").write_text("local\n")
        git(repo, "commit", "-qam", "local")
        git(repo, "fetch", "-q")
        git(repo, "merge", "-q", "--no-edit", "@{u}")
        self.assertEqual(self.classify(repo)["outgoing_protected"], [])
        rc, out = self.push_check(repo, "--no-fetch")
        self.assertEqual(rc, 0, out)
        self.assertIn("PUSH WITH: git push --no-follow-tags --recurse-submodules=no origin refs/heads/main:refs/heads/main", out)

    def test_failed_history_inspection_refuses_the_push(self):
        repo = self.dotfiles()
        (repo / "README.md").write_text("x\n")
        git(repo, "commit", "-qam", "ordinary")
        real = repo_sync.git

        def broken(r, *args, **kw):
            if args and args[0] == "diff-tree":
                return subprocess.CompletedProcess(args, 128, "", "fatal: bad object")
            return real(r, *args, **kw)
        with unittest.mock.patch.object(repo_sync, "git", broken):
            info = self.classify(repo)
            rc, out = self.push_check(repo, "--no-fetch")
        self.assertEqual(info["outgoing"]["status"], "failed")
        self.assertIn("OUTGOING NOT INSPECTED", repo_sync.render(info))
        self.assertEqual(rc, 4)
        self.assertIn("could not be inspected, so it is not pushed", out)

    def test_undeterminable_destination_refuses_the_push(self):
        for setup in (("config", "push.default", "matching"),
                      ("config", "remote.origin.push", "refs/heads/*:refs/heads/*"),
                      ("branch", "--unset-upstream")):
            with self.subTest(setup=setup):
                repo = self.dotfiles()
                (repo / "README.md").write_text("x\n")
                git(repo, "commit", "-qam", "ordinary")
                git(repo, *setup)
                rc, out = self.push_check(repo, "--no-fetch")
                self.assertEqual(rc, 4, out)
                self.assertIn("REFUSED:", out)

    def test_push_check_uses_the_real_push_destination(self):
        repo = self.dotfiles()
        bare2 = self.root / "remotes" / "backup.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare2)], check=True)
        git(repo, "remote", "add", "backup", str(bare2))
        git(repo, "push", "-q", "backup", "main")
        git(repo, "config", "branch.main.pushRemote", "backup")
        git(repo, "fetch", "-q", "backup")
        (repo / "tmux/.tmux.conf").write_text("x\n")
        git(repo, "commit", "-qam", "ordinary")
        rc, out = self.push_check(repo, "--no-fetch")
        # Whether simple + branch.<b>.pushRemote yields a usable @{push} depends on the Git version:
        # it resolves on 2.98 (this Mac), while the reviewer's 2.56.1 run of this test failed. A
        # SAFE for the real push remote and a conservative REFUSED are both correct; SAFE for the
        # fetch remote never is.
        if rc == 0:
            self.assertIn("for backup/main", out)
            self.assertIn("PUSH WITH: git push --no-follow-tags --recurse-submodules=no backup "
                          "refs/heads/main:refs/heads/main", out)
        else:
            self.assertEqual(rc, 4, out)
            self.assertIn("REFUSED:", out)
        self.assertNotIn("origin/main", out)

    def test_push_check_refreshes_a_rewound_destination(self):
        repo = self.dotfiles()
        (repo / "git/.gitconfig").write_text(SETUP_GIT)
        git(repo, "commit", "-qam", "accidental")
        git(repo, "push", "-q")                       # it got out once, by another route
        bare = Path(git(repo, "remote", "get-url", "origin").strip())
        subprocess.run(["git", "-C", str(bare), "update-ref", "refs/heads/main", "HEAD~1"], check=True)
        (repo / "README.md").write_text("later\n")
        git(repo, "commit", "-qam", "ordinary")
        self.assertEqual(self.push_check(repo, "--no-fetch")[0], 0)   # the stale ref hides it
        rc, out = self.push_check(repo)                               # refreshed: it would go again
        self.assertEqual(rc, 3, out)

    def test_different_push_url_is_refused(self):
        """Fetch remote already has the protected commit; the push remote does not (review of PR #70)."""
        repo = self.dotfiles()
        fetch_url = git(repo, "remote", "get-url", "origin").strip()
        push_bare = self.root / "remotes-push" / "dotfiles.git"
        push_bare.parent.mkdir(parents=True)
        subprocess.run(["git", "clone", "-q", "--bare", fetch_url, str(push_bare)], check=True,
                       env=dict(os.environ, **GIT_ENV))
        (repo / "git/.gitconfig").write_text(SETUP_GIT)
        git(repo, "commit", "-qam", "accidental")
        git(repo, "push", "-q")                                  # now on the FETCH destination only
        git(repo, "remote", "set-url", "--push", "origin", str(push_bare))
        (repo / "README.md").write_text("later\n")
        git(repo, "commit", "-qam", "ordinary")
        self.assertNotIn(git(repo, "rev-parse", "HEAD~1").strip(),
                         git(push_bare, "rev-list", "--all"))      # the push destination lacks it
        for extra in (["--no-fetch"], []):
            rc, out = self.push_check(repo, *extra)
            self.assertEqual(rc, 4, out)
            self.assertIn("pushes to a different URL than it fetches from", out)
            self.assertNotIn("SAFE", out)

    def test_several_push_urls_and_no_push_are_refused(self):
        repo = self.dotfiles()
        (repo / "README.md").write_text("x\n")
        git(repo, "commit", "-qam", "ordinary")
        url = git(repo, "remote", "get-url", "origin").strip()
        git(repo, "remote", "set-url", "--add", "--push", "origin", url)
        git(repo, "remote", "set-url", "--add", "--push", "origin", str(self.root / "elsewhere.git"))
        rc, out = self.push_check(repo, "--no-fetch")
        self.assertEqual(rc, 4, out)
        self.assertIn("push URL(s)", out)
        git(repo, "config", "--unset-all", "remote.origin.pushurl")
        git(repo, "remote", "set-url", "--push", "origin", "no_push")
        rc, out = self.push_check(repo, "--no-fetch")
        self.assertEqual(rc, 4, out)
        self.assertIn("no_push", out)

    def test_push_command_is_quoted_and_pushes_nothing_implicit(self):
        repo = self.dotfiles()
        git(repo, "config", "push.followTags", "true")
        git(repo, "config", "push.recurseSubmodules", "on-demand")
        (repo / "README.md").write_text("x\n")
        git(repo, "commit", "-qam", "ordinary")
        git(repo, "tag", "-a", "-m", "t", "v-uninspected")
        rc, out = self.push_check(repo, "--no-fetch")
        self.assertEqual(rc, 0, out)
        cmd = out.split("PUSH WITH: ", 1)[1].strip()
        import shlex as _shlex
        argv = _shlex.split(cmd)
        self.assertEqual(argv[:4], ["git", "push", "--no-follow-tags", "--recurse-submodules=no"])
        subprocess.run(argv, cwd=repo, check=True, capture_output=True, env=dict(os.environ, **GIT_ENV))
        bare = git(repo, "remote", "get-url", "origin").strip()
        self.assertNotIn("v-uninspected", git(bare, "tag"))       # followTags did not apply
        self.assertEqual(git(bare, "rev-parse", "main"), git(repo, "rev-parse", "HEAD"))

    # --- committing beside an already-staged protected file --------------------------------
    def test_ordinary_commit_never_takes_a_staged_protected_file(self):
        repo = self.dotfiles()
        (repo / "git/.gitconfig").write_text(SETUP_GIT)
        git(repo, "add", "git/.gitconfig")
        (repo / "tmux/.tmux.conf").write_text("set -g mouse off\n")
        info = self.classify(repo)
        self.assertEqual(info["staged_protected"], ["git/.gitconfig"])
        self.assertIn("STAGED PROTECTED: git/.gitconfig", repo_sync.render(info))
        # the skill's procedure: add the path, commit --only that path, verify
        git(repo, "add", "--", "tmux/.tmux.conf")
        git(repo, "commit", "-q", "--only", "-m", "tmux", "--", "tmux/.tmux.conf")
        self.assertEqual(git(repo, "show", "--name-only", "--format=", "HEAD").split(), ["tmux/.tmux.conf"])
        self.assertEqual(git(repo, "diff", "--cached", "--name-only").split(), ["git/.gitconfig"])
        self.assertEqual((repo / "git/.gitconfig").read_text(), SETUP_GIT)  # untouched, still staged
        self.assertEqual(repo_sync.main(["verify-commit", str(repo), "tmux/.tmux.conf"]), 0)
        rc, _ = self.push_check(repo, "--no-fetch")
        self.assertEqual(rc, 0)

    def test_a_plain_commit_that_swept_it_in_is_caught(self):
        repo = self.dotfiles()
        (repo / "git/.gitconfig").write_text(SETUP_GIT)
        git(repo, "add", "git/.gitconfig")
        (repo / "README.md").write_text("x\n")
        git(repo, "add", "README.md")
        git(repo, "commit", "-qm", "oops")                 # without --only
        self.assertEqual(repo_sync.main(["verify-commit", str(repo), "README.md"]), 3)
        self.assertEqual(self.push_check(repo, "--no-fetch")[0], 3)

    def test_commit_only_handles_a_deletion_beside_staged_protected(self):
        repo = self.dotfiles()
        (repo / "git/.gitconfig").write_text(SETUP_GIT)
        git(repo, "add", "git/.gitconfig")
        (repo / "README.md").unlink()
        git(repo, "commit", "-q", "--only", "-m", "drop readme", "--", "README.md")
        self.assertEqual(git(repo, "show", "--name-status", "--format=", "HEAD").split(), ["D", "README.md"])
        self.assertEqual(git(repo, "diff", "--cached", "--name-only").split(), ["git/.gitconfig"])

    # --- the rules file -------------------------------------------------------------------
    def test_invalid_rules_fail_closed(self):
        repo = self.dotfiles()
        bad = self.root / "bad.json"
        for text in ("", "[]", '{"global": []}', '{"global": [], "repos": {}}',
                     '{"global": [{"pattern": "x"}], "repos": {}}',
                     '{"global": [{"pattern": "x", "reason": ""}], "repos": {}}',
                     '{"global": [{"pattern": "x", "reason": "r", "extra": 1}], "repos": {}}',
                     '{"global": [{"pattern": "/abs", "reason": "r"}], "repos": {}}',
                     '{"global": [{"pattern": "x", "reason": "r"}], "repos": {"a/b": "x"}}',
                     '{"global": [{"pattern": "x", "reason": "r"}], "repos": {}, "typo": 1}'):
            with self.subTest(text=text):
                bad.write_text(text)
                with unittest.mock.patch.dict(os.environ, {"REPO_SYNC_PROTECTED": str(bad)}):
                    with self.assertRaises(repo_sync.RepoSyncError) as cm:
                        self.classify(repo)
                    self.assertIn("treat every change as protected", str(cm.exception))
                    rc, out = self.push_check(repo, "--no-fetch")
                    self.assertEqual(rc, 4, out)

    def test_the_rules_file_itself_is_protected(self):
        repo = self.make("kevinpinscoe/skills", {"daily-today/protected-paths.json": "{}\n",
                                                 "daily-today/SKILL.md": "x\n"})
        (repo / "daily-today/protected-paths.json").write_text('{"global": []}\n')
        (repo / "daily-today/SKILL.md").write_text("y\n")
        info = self.classify(repo)
        self.assertTrue(self.change(info, "daily-today/protected-paths.json")["protected"])
        self.assertFalse(self.change(info, "daily-today/SKILL.md")["protected"])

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
