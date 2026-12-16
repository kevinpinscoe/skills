#!/usr/bin/env python3
"""Offline tests for review_bundle.py (AI-213).

    python3 -I ~/.claude/skills/review-bundle/test_review_bundle.py

Everything runs in a scratch HOME. yt-export, prgather, prdiff and gather are stub scripts
on PATH; pull requests are real Git repositories built per test; the forge is an in-process
fake that reads the same fixture file the stubs do. Nothing touches the network, the real
~/tmp, or the real ~/.local/state. The last test runs the /gather skill's own tests.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import review_bundle as rb  # noqa: E402

SESSION = "11111111-2222-4333-8444-555555555555"
SESSION2 = "66666666-7777-4888-9999-aaaaaaaaaaaa"
KEY = "DEMO-1"
GITEA = "https://git.kevininscoe.com/example/alpha/pulls/7"
GITHUB = "https://github.com/example/beta/pull/3"

STUB_COMMON = r'''
import json, os, sys, subprocess, time
FIX = os.environ["RB_FIXTURE"]
def load():
    with open(FIX) as fh: return json.load(fh)
def save(d):
    tmp = FIX + ".tmp"
    with open(tmp, "w") as fh: json.dump(d, fh)
    os.replace(tmp, FIX)
def log(name, argv):
    with open(os.environ["RB_CALLS"], "a") as fh: fh.write(json.dumps([name] + argv) + "\n")
def git(repo, *a):
    return subprocess.run(["git", "-C", repo, *a], capture_output=True, check=True).stdout
def find(d, url):
    for p in d["prs"].values():
        if p["url"] == url: return p
    sys.exit("stub: unknown PR " + url)
def stamp(): return time.strftime("%Y-%m-%d-%H-%M")
def maybe_move(d, p):
    if p.get("move_head", 0) > 0:
        p["move_head"] -= 1
        repo = p["repo_dir"]
        with open(os.path.join(repo, "moved.txt"), "a") as fh: fh.write("x\n")
        git(repo, "add", "moved.txt"); git(repo, "commit", "-qm", "moved")
        p["head"] = git(repo, "rev-parse", "HEAD").decode().strip()
        save(d)
'''

STUBS = {
    "yt-export": STUB_COMMON + r'''
args = sys.argv[1:]; log("yt-export", args)
if os.environ.get("RB_YT_FAIL"): sys.exit("yt-export: 401 Unauthorized")
key, out = args[0], args[args.index("-o") + 1]
n = sum(1 for ln in open(os.environ["RB_CALLS"]) if ln.startswith('["yt-export"'))
open(out, "w").write(f"# {key}: Example issue\n\nExport number {n}.\n")
''',
    "prgather": STUB_COMMON + r'''
args = sys.argv[1:]; log("prgather", args)
key, url = args[args.index("--ticket") + 1], args[-1]
d = load(); p = find(d, url)
if p.get("prgather_fail"): sys.exit("prgather: " + p["prgather_fail"])
repo, head = p["repo_dir"], p["head"]
names = git(repo, "diff", "--name-only", p["merge_base"], head).decode().split()
body = [f"# {p.get('pg_title', key)}", ""]
for name in names:
    if p.get("dirty_read"):
        text = open(os.path.join(repo, name)).read()
    else:
        text = git(repo, "show", f"{head}:{name}").decode()
    if text and not text.endswith("\n"): text += "\n"
    body += [f"## {os.path.join(repo, name)}", "", "````text", text.rstrip("\n") if text else ""]
    if not text: body.pop()
    body += ["````", ""]
slug = p["slug"]
out = os.path.join(os.environ["HOME"], "tmp", f"gather-{key}-{slug}-{stamp()}.md")
open(out, "w").write("\n".join(body))
if p.get("stale_mtime"): os.utime(out, (1, 1))
maybe_move(d, p)
print(f"prgather: wrote {out} ({len(names)} files)", file=sys.stderr)
''',
    "prdiff": STUB_COMMON + r'''
args = sys.argv[1:]; log("prdiff", args)
key, since, url = args[args.index("--ticket") + 1], args[args.index("--since") + 1], args[-1]
d = load(); p = find(d, url)
if p.get("prdiff_fail"): sys.exit("prdiff: " + p["prdiff_fail"])
repo, head = p["repo_dir"], p["head"]
commits = git(repo, "rev-list", f"{since}..{head}").decode().split()
hdr = [f"# prdiff: {key} — {p['owner']}/{p['repo']} pull request {p['number']}", f"# {url}",
       f"# {since[:10]}..{head[:10]} — {len(commits)} commits, 1 files:", ""]
diff = git(repo, "diff", since, head).decode()
out = os.path.join(os.environ["HOME"], "tmp", f"gather-{key}-{p['slug']}-{stamp()}.diff")
open(out, "w").write("\n".join(hdr) + "\n" + diff)
maybe_move(d, p)
print(f"prdiff: wrote {out} ({len(commits)} commits, 1 files)", file=sys.stderr)
''',
    "gather": STUB_COMMON + r'''
import re
a = sys.argv[1:]; log("gather", a)
if os.environ.get("RB_GATHER_FAIL"): sys.exit("gather: disk full")
def opt(n): return a[a.index(n) + 1]
src, name, title = opt("--dir"), opt("--output"), opt("--title")
files = [a[i + 1] for i, x in enumerate(a) if x == "--file"]
out = os.path.join(os.environ["HOME"], "tmp", name)
if os.path.exists(out) and "--overwrite" not in a: sys.exit("gather: exists")
lines = [f"# {title}", ""]
for f in files:
    path = os.path.join(src, f); text = open(path).read()
    runs = [len(m) for m in re.findall(r"`+", text)] or [0]
    fence = "`" * max(3, max(runs) + 1)
    lines += [f"## {path}", "", fence + "text"]
    if text: lines.append(text[:-1] if text.endswith("\n") else text)
    lines += [fence, ""]
open(out, "w").write("\n".join(lines))
print(out)
''',
}


def sh(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          check=True).stdout.strip()


class FakeForge:
    """The forge, read from the same fixture file the stub tools use."""

    def __init__(self, fixture, hook=None):
        self.fixture, self.hook = fixture, hook

    def _p(self, pr):
        d = json.loads(Path(self.fixture).read_text())
        p = d["prs"].get(pr.ident)
        if p is None or p.get("inaccessible"):
            raise rb.ForgeError((p or {}).get("inaccessible") or "404 Not Found")
        return p

    def pull(self, pr):
        if self.hook:
            self.hook(pr)
        p = self._p(pr)
        return {"state": p.get("state", "open"), "merged": p.get("merged", False),
                "head": p["head"], "branch": p["branch"], "title": p.get("title", ""),
                "commits": None}

    def commits(self, pr, meta):
        p = self._p(pr)
        if p.get("commits_fail"):
            raise rb.ForgeError(p["commits_fail"])
        return set(sh(p["repo_dir"], "rev-list", f"{p['merge_base']}..{p['head']}").split())

    def files(self, pr):
        p = self._p(pr)
        out = sh(p["repo_dir"], "diff", "--name-status", p["merge_base"], p["head"])
        return [{"filename": ln.split("\t")[-1],
                 "status": "deleted" if ln.startswith("D") else "modified"}
                for ln in out.splitlines() if ln]

    def branch_key(self, branch):
        if re.fullmatch(r"[A-Z][A-Z0-9]*-[1-9][0-9]*", branch or ""):
            return branch
        m = re.fullmatch(r"[a-z0-9][a-z0-9._-]*/([A-Z][A-Z0-9]*-[1-9][0-9]*)(?:-[a-z][a-z0-9-]*)?",
                         branch or "")
        return m.group(1) if m else None

    def title_keys(self, title):
        return sorted(set(re.findall(r"(?<![A-Za-z0-9-])[A-Z][A-Z0-9]*-[1-9][0-9]*(?![A-Za-z0-9])",
                                     title or "")))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rb-test-"))
        self.home = self.tmp / "home"
        (self.home / "tmp").mkdir(parents=True)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for name, body in STUBS.items():
            p = self.bin / name
            p.write_text("#!/usr/bin/env python3\n" + body)
            p.chmod(0o755)
        self.fixture = self.tmp / "fixture.json"
        self.calls = self.tmp / "calls.jsonl"
        self.calls.touch()
        self.fixture.write_text(json.dumps({"prs": {}}))
        self.env = {k: os.environ.get(k) for k in ("HOME", "PATH", "RB_FIXTURE", "RB_CALLS",
                                                   "RB_YT_FAIL", "RB_GATHER_FAIL",
                                                   "YOUTRACK_BASE_URL", "GIT_CONFIG_GLOBAL",
                                                   "GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE")}
        gitcfg = self.tmp / "gitconfig"
        gitcfg.write_text("[user]\n\tname = Test\n\temail = test@example.invalid\n"
                          "[commit]\n\tgpgsign = false\n[init]\n\tdefaultBranch = main\n")
        os.environ.update(HOME=str(self.home), PATH=f"{self.bin}:{os.environ['PATH']}",
                          RB_FIXTURE=str(self.fixture), RB_CALLS=str(self.calls),
                          GIT_CONFIG_GLOBAL=str(gitcfg),
                          # fixed dates: identical content gives identical commit hashes
                          GIT_AUTHOR_DATE="2026-01-01T00:00:00Z",
                          GIT_COMMITTER_DATE="2026-01-01T00:00:00Z")
        for k in ("RB_YT_FAIL", "RB_GATHER_FAIL", "YOUTRACK_BASE_URL"):
            os.environ.pop(k, None)
        self.hook = None
        self.show()  # the session has a log (no pull requests) unless a test removes it

    def tearDown(self):
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    # --- fixtures ---------------------------------------------------------------

    def make_pr(self, url, branch=KEY, title="", **extra):
        pr = rb.PR.parse(url)
        repo = self.tmp / "repos" / pr.host / pr.owner / pr.repo
        repo.mkdir(parents=True)
        sh(repo, "init", "-q")
        (repo / "README.md").write_text("base\n")
        sh(repo, "add", ".")
        sh(repo, "commit", "-qm", "base")
        base = sh(repo, "rev-parse", "HEAD")
        sh(repo, "checkout", "-qb", "feature")
        (repo / "app.py").write_text("print('one')\n")
        (repo / "notes.md").write_text("```\ninner fence\n```\n")
        sh(repo, "add", ".")
        sh(repo, "commit", "-qm", "first")
        d = json.loads(self.fixture.read_text())
        d["prs"][pr.ident] = {"url": pr.url, "repo_dir": str(repo), "merge_base": base,
                              "head": sh(repo, "rev-parse", "HEAD"), "branch": branch,
                              "title": title, "owner": pr.owner, "repo": pr.repo,
                              "number": pr.number, "slug": pr.slug, **extra}
        self.fixture.write_text(json.dumps(d))
        return pr

    def set_pr(self, url, **kv):
        pr = rb.PR.parse(url)
        d = json.loads(self.fixture.read_text())
        d["prs"][pr.ident].update(kv)
        self.fixture.write_text(json.dumps(d))

    def pr_fix(self, url):
        return json.loads(self.fixture.read_text())["prs"][rb.PR.parse(url).ident]

    def commit(self, url, n=1, name="app.py"):
        p = self.pr_fix(url)
        repo = Path(p["repo_dir"])
        for i in range(n):
            with open(repo / name, "a") as fh:
                fh.write(f"change {i}\n")
            sh(repo, "commit", "-qam", f"change {i}")
        self.set_pr(url, head=sh(repo, "rev-parse", "HEAD"))

    def show(self, *urls, session=SESSION):
        d = self.home / ".local/state/ai-presented-paths"
        d.mkdir(parents=True, exist_ok=True)
        with open(d / f"{session}.jsonl", "a") as fh:
            for u in urls:
                fh.write(json.dumps({"ts": 1, "kind": "pr", "value": u}) + "\n")
            fh.write(json.dumps({"ts": 1, "kind": "file", "value": "/etc/hostname"}) + "\n")

    def run_rb(self, *args, session=SESSION, key=KEY, action="run"):
        argv = [action, "--session", session] + (["--key", key] if key else []) + list(args)
        buf = StringIO()
        with redirect_stdout(buf):
            rc = rb.main(argv, forge_factory=lambda: FakeForge(self.fixture, self.hook))
        return rc, json.loads(buf.getvalue())

    def called(self, name):
        return [json.loads(ln) for ln in self.calls.read_text().splitlines()
                if json.loads(ln)[0] == name]

    def registry(self):
        p = self.home / ".local/state/ai-review-bundle/registry.json"
        return json.loads(p.read_text()) if p.exists() else None

    def bundle(self, res):
        return Path(res["output"].replace("~", str(self.home), 1)).read_text()

    def outcome(self, res, url):
        return next(p for p in res["prs"] if p["url"] == url)


class IssueIdentification(Base):
    def test_rejects_bad_key_and_session(self):
        self.assertEqual(self.run_rb(key="demo-1")[0], 2)
        self.assertEqual(self.run_rb(session="not-a-uuid")[0], 2)
        self.assertEqual(self.run_rb(key=None)[0], 2)

    def test_association_by_branch_prefix_and_title(self):
        self.make_pr(GITEA, branch="someone/DEMO-1-polish")
        self.make_pr(GITHUB, branch="feature-x", title="DEMO-1: tidy")
        self.show(GITEA, GITHUB)
        rc, res = self.run_rb()
        self.assertEqual(rc, 0)
        self.assertEqual({p["outcome"] for p in res["prs"]}, {"full"})

    def test_ambiguous_pr_asks_and_writes_nothing(self):
        self.make_pr(GITEA, branch="feature-x", title="no key here")
        self.show(GITEA)
        rc, res = self.run_rb()
        self.assertEqual(rc, 3)
        self.assertEqual(res["decisions"][0]["url"], GITEA)
        self.assertEqual(list((self.home / "tmp").glob("review-*")), [])
        self.assertEqual(self.called("yt-export"), [])
        rc, res = self.run_rb("--include", GITEA)
        self.assertEqual((rc, res["prs"][0]["outcome"]), (0, "full"))

    def test_plan_reports_without_exporting(self):
        self.make_pr(GITEA)
        self.show(GITEA)
        rc, res = self.run_rb(action="plan")
        self.assertEqual((rc, res["prs"][0]["url"]), (0, GITEA))
        self.assertEqual(self.called("prgather") + self.called("yt-export"), [])


class Exports(Base):
    def test_fresh_issue_export_every_run(self):
        self.run_rb()
        rc, res = self.run_rb()
        self.assertEqual(len(self.called("yt-export")), 2)
        self.assertIn("Export number 2", self.bundle(res))

    def test_issue_with_no_prs_is_a_valid_bundle(self):
        rc, res = self.run_rb()
        self.assertEqual(rc, 0)
        self.assertTrue(res["complete"])
        text = self.bundle(res)
        self.assertTrue(text.startswith(f"# Review bundle {KEY} ("))
        self.assertIn("# DEMO-1: Example issue", text)
        self.assertIn("No pull request associated", text)
        self.assertIn("issue only", res["review_type"])
        self.assertRegex(res["output"], r"^~/tmp/review-DEMO-1-\d{4}(-\d\d){5}\.md$")

    def test_first_then_incremental_then_unchanged(self):
        self.make_pr(GITEA)
        self.show(GITEA)
        rc, res = self.run_rb()
        first = self.pr_fix(GITEA)["head"]
        self.assertEqual((rc, self.outcome(res, GITEA)["method"]), (0, "prgather"))
        self.assertEqual(res["review_type"], "initial")
        state = self.registry()["prs"][f"youtrack.kevininscoe.com/{KEY}|{rb.PR.parse(GITEA).ident}"]
        self.assertEqual((state["last_head"], state["method"]), (first, "prgather"))
        self.assertEqual(set(state), {"youtrack", "issue", "forge", "repository", "number", "url",
                                      "last_head", "previous_head", "exported_at", "bundle_id",
                                      "method"})

        self.commit(GITEA, n=3)
        rc, res = self.run_rb()
        o = self.outcome(res, GITEA)
        self.assertEqual((rc, o["method"], o["previous_head"]), (0, "prdiff --since", first))
        self.assertEqual(res["review_type"], "incremental")
        self.assertEqual(self.called("prdiff")[-1][4], first)
        text = self.bundle(res)
        self.assertIn("3 commits", text)
        self.assertIn(f"Previous exported head: {first}", text)
        self.assertIn("Previous bundle: RB-DEMO-1-", text)

        rc, res = self.run_rb()
        self.assertEqual(self.outcome(res, GITEA)["outcome"], "unchanged")
        self.assertEqual(len(self.called("prgather")) + len(self.called("prdiff")), 2)
        self.assertIn("head unchanged since the last export", self.bundle(res))

    def test_multiple_prs_across_repos_github_and_gitea(self):
        self.make_pr(GITEA)
        self.make_pr(GITHUB, branch="someone/DEMO-1")
        self.show(GITEA, GITHUB, GITEA)
        rc, res = self.run_rb()
        self.assertEqual(rc, 0)
        self.assertEqual(len(res["prs"]), 2)
        self.assertEqual(len(self.called("prgather")), 2)
        self.assertEqual(len(self.registry()["prs"]), 2)
        text = self.bundle(res)
        self.assertIn("(gitea)", text)
        self.assertIn("(github)", text)

    def test_unrelated_issue_in_same_session_is_left_out(self):
        self.make_pr(GITEA)
        self.make_pr(GITHUB, branch="OTHER-9")
        self.show(GITEA, GITHUB)
        rc, res = self.run_rb()
        self.assertEqual([p["url"] for p in res["prs"]], [GITEA])
        self.assertEqual(res["excluded"][0]["url"], GITHUB)
        self.assertNotIn("example/beta", self.bundle(res))
        self.assertEqual(len(self.called("prgather")), 1)

    def test_session_restart_keeps_state(self):
        self.make_pr(GITEA)
        self.show(GITEA)
        self.run_rb()
        first = self.pr_fix(GITEA)["head"]
        self.commit(GITEA)
        self.show(GITEA, session=SESSION2)
        rc, res = self.run_rb(session=SESSION2)
        o = self.outcome(res, GITEA)
        self.assertEqual((o["method"], o["previous_head"]), ("prdiff --since", first))
        self.assertIn(SESSION2, self.bundle(res))

    def test_rebase_falls_back_to_full_export(self):
        self.make_pr(GITEA)
        self.show(GITEA)
        self.run_rb()
        p = self.pr_fix(GITEA)
        repo = Path(p["repo_dir"])
        sh(repo, "reset", "-q", "--hard", p["merge_base"])
        (repo / "app.py").write_text("print('rewritten')\n")
        sh(repo, "add", ".")
        sh(repo, "commit", "-qm", "rewritten")
        self.set_pr(GITEA, head=sh(repo, "rev-parse", "HEAD"))
        rc, res = self.run_rb()
        o = self.outcome(res, GITEA)
        self.assertEqual((rc, o["method"]), (0, "prgather"))
        self.assertIn("rebase or force push", o["note"])
        self.assertEqual(self.called("prdiff"), [])
        self.assertIn("rebase or force push", self.bundle(res))

    def test_forced_full_export(self):
        self.make_pr(GITEA)
        self.show(GITEA)
        self.run_rb()
        self.commit(GITEA)
        rc, res = self.run_rb("--full")
        self.assertEqual((self.outcome(res, GITEA)["method"], res["review_type"]),
                         ("prgather", "forced full"))
        self.assertEqual(self.called("prdiff"), [])

    def test_merged_pr_is_listed_not_exported(self):
        self.make_pr(GITEA, state="closed", merged=True)
        self.show(GITEA)
        rc, res = self.run_rb()
        self.assertEqual((rc, self.outcome(res, GITEA)["outcome"]), (0, "skipped"))
        self.assertIn("merged: not exported", self.bundle(res))


class Integrity(Base):
    def test_head_moving_once_is_retried(self):
        self.make_pr(GITEA, move_head=1)
        self.show(GITEA)
        rc, res = self.run_rb()
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.called("prgather")), 2)
        self.assertEqual(self.outcome(res, GITEA)["head"], self.pr_fix(GITEA)["head"])

    def test_head_that_keeps_moving_fails(self):
        self.make_pr(GITEA, move_head=9)
        self.show(GITEA)
        rc, res = self.run_rb()
        self.assertEqual(rc, 1)
        self.assertIn("head moved", self.outcome(res, GITEA)["note"])

    def test_uncommitted_change_in_worktree_is_caught(self):
        self.make_pr(GITEA, dirty_read=True)
        (Path(self.pr_fix(GITEA)["repo_dir"]) / "app.py").write_text("print('local edit')\n")
        self.show(GITEA)
        rc, res = self.run_rb()
        self.assertEqual(rc, 1)
        self.assertIn("differs from its content at head", self.outcome(res, GITEA)["note"])
        self.assertIsNone(self.registry())

    def test_export_with_wrong_title_or_stale_file_is_refused(self):
        self.make_pr(GITEA, pg_title="OTHER-2")
        self.show(GITEA)
        rc, res = self.run_rb()
        self.assertIn("is not DEMO-1", self.outcome(res, GITEA)["note"])
        self.set_pr(GITEA, pg_title=KEY, stale_mtime=True)
        rc, res = self.run_rb()
        self.assertIn("predates this export", self.outcome(res, GITEA)["note"])

    def test_claim_rejects_foreign_paths(self):
        with self.assertRaises(rb.ExportError):
            rb.claim_output("prgather: wrote /etc/passwd (1 file)", "prgather", r".*", 0,
                            self.tmp / "x")
        with self.assertRaises(rb.ExportError):
            rb.claim_output("nothing", "prgather", r".*", 0, self.tmp / "x")

    def test_prdiff_auth_failure_is_not_a_fallback(self):
        self.make_pr(GITEA)
        self.show(GITEA)
        self.run_rb()
        before = self.registry()
        self.commit(GITEA)
        self.set_pr(GITEA, prdiff_fail="gh: HTTP 401 Bad credentials")
        rc, res = self.run_rb()
        self.assertEqual(rc, 1)
        self.assertIn("401", self.outcome(res, GITEA)["note"])
        self.assertEqual(len(self.called("prgather")), 1)
        self.assertEqual(self.registry(), before)

    def test_commit_list_failure_is_not_a_fallback(self):
        self.make_pr(GITEA)
        self.show(GITEA)
        self.run_rb()
        self.commit(GITEA)
        self.set_pr(GITEA, commits_fail="connection refused")
        rc, res = self.run_rb()
        self.assertEqual(rc, 1)
        self.assertEqual(len(self.called("prgather")), 1)
        self.assertEqual(self.called("prdiff"), [])

    def test_inaccessible_pr_makes_bundle_incomplete(self):
        self.make_pr(GITEA, inaccessible="403 Forbidden")
        self.show(GITEA)
        rc, res = self.run_rb()
        self.assertEqual((rc, res["complete"]), (1, False))
        self.assertIn("403", self.bundle(res))


class FailuresAndState(Base):
    def test_failed_pr_export_keeps_every_baseline(self):
        self.make_pr(GITEA)
        self.make_pr(GITHUB, branch=KEY)
        self.show(GITEA, GITHUB)
        self.run_rb()
        before = self.registry()
        self.commit(GITEA)
        self.commit(GITHUB)
        self.set_pr(GITHUB, prdiff_fail="clone not found")
        rc, res = self.run_rb()
        self.assertEqual((rc, res["complete"], res["state_advanced"]), (1, False, False))
        self.assertEqual(self.outcome(res, GITEA)["outcome"], "incremental")
        self.assertEqual(self.registry(), before)
        self.assertTrue(res["output"].endswith("-INCOMPLETE.md"))
        text = self.bundle(res)
        self.assertTrue(text.startswith("# INCOMPLETE review bundle"))
        self.assertIn("Status: INCOMPLETE", text)

    def test_failed_final_bundle_does_not_advance_state(self):
        self.make_pr(GITEA)
        self.show(GITEA)
        os.environ["RB_GATHER_FAIL"] = "1"
        rc, res = self.run_rb()
        self.assertEqual(rc, 2)
        self.assertIn("gather failed", res["error"])
        self.assertIn("staged exports are kept", res["error"])
        self.assertIsNone(self.registry())
        self.assertEqual(list((self.home / "tmp").glob("review-*")), [])

    def test_failed_issue_export_writes_nothing(self):
        os.environ["RB_YT_FAIL"] = "1"
        rc, res = self.run_rb()
        self.assertEqual(rc, 2)
        self.assertIn("401", res["error"])
        self.assertEqual(list((self.home / "tmp").glob("review-*")), [])
        self.assertEqual(list((self.home / "tmp/.review-bundle").iterdir()), [])

    def test_corrupt_registry_stops_the_run(self):
        d = self.home / ".local/state/ai-review-bundle"
        d.mkdir(parents=True)
        (d / "registry.json").write_text("{not json")
        rc, res = self.run_rb()
        self.assertEqual(rc, 2)
        self.assertIn("move it aside", res["error"])

    def test_lock_held_elsewhere_times_out(self):
        import fcntl
        d = self.home / ".local/state/ai-review-bundle"
        d.mkdir(parents=True)
        fd = os.open(d / "lock", os.O_RDWR | os.O_CREAT)
        fcntl.flock(fd, fcntl.LOCK_EX)
        old, rb.LOCK_WAIT = rb.LOCK_WAIT, 0.5
        try:
            rc, res = self.run_rb()
        finally:
            rb.LOCK_WAIT = old
            os.close(fd)
        self.assertEqual(rc, 2)
        self.assertIn("another review-bundle run", res["error"])

    def test_concurrent_change_to_same_baseline_is_not_overwritten(self):
        self.make_pr(GITEA)
        self.show(GITEA)
        self.run_rb()
        self.commit(GITEA)
        reg_path = self.home / ".local/state/ai-review-bundle/registry.json"

        def meddle(pr):
            if self.called("prdiff"):
                data = json.loads(reg_path.read_text())
                for v in data["prs"].values():
                    v["bundle_id"] = "RB-elsewhere"
                reg_path.write_text(json.dumps(data))
                self.hook = None
        self.hook = meddle
        rc, res = self.run_rb()
        self.assertEqual((rc, res["state_advanced"]), (0, False))
        self.assertIn("another run changed", res["state_note"])
        self.assertEqual(next(iter(self.registry()["prs"].values()))["bundle_id"], "RB-elsewhere")

    def test_parallel_runs_keep_registry_valid(self):
        self.make_pr(GITEA)
        self.make_pr(GITHUB, branch="DEMO-2")
        self.show(GITEA, GITHUB)
        results = {}

        def go(key, url):
            argv = ["run", "--session", SESSION, "--key", key]
            results[key] = rb.main(argv, forge_factory=lambda: FakeForge(self.fixture))
        ts = [threading.Thread(target=go, args=a) for a in (("DEMO-1", GITEA), ("DEMO-2", GITHUB))]
        with redirect_stdout(StringIO()):
            for t in ts:
                t.start()
            for t in ts:
                t.join()
        self.assertEqual(results, {"DEMO-1": 0, "DEMO-2": 0})
        self.assertEqual(len(self.registry()["prs"]), 2)
        self.assertEqual(len(self.registry()["issues"]), 2)


class SessionLog(Base):
    def drop_log(self):
        (self.home / f".local/state/ai-presented-paths/{SESSION}.jsonl").unlink()

    def test_missing_log_requires_confirmation_and_writes_nothing(self):
        self.drop_log()
        rc, res = self.run_rb()
        self.assertEqual((rc, res["confirm"]["reason"]), (3, "no_session_log"))
        self.assertEqual(list((self.home / "tmp").glob("review-*")), [])
        self.assertEqual(self.called("yt-export"), [])
        self.assertIsNone(self.registry())

    def test_confirmed_missing_log_is_flagged_prominently(self):
        self.drop_log()
        self.make_pr(GITEA)
        rc, res = self.run_rb("--without-session-log", "--include", GITEA)
        self.assertEqual((rc, res["pr_discovery"]), (0, "unavailable (confirmed)"))
        text = self.bundle(res)
        self.assertTrue(text.splitlines()[0].endswith("— PR discovery unavailable"))
        self.assertIn("WARNING: pull requests were NOT discovered automatically", text)
        self.assertIn("Pull request discovery: UNAVAILABLE", text)
        self.assertIn("PULL REQUEST DISCOVERY UNAVAILABLE", " ".join(res["problems"]))

    def test_present_log_reports_discovery(self):
        rc, res = self.run_rb()
        self.assertEqual(res["pr_discovery"], "session log")
        self.assertIn("Pull request discovery: from this session's presented-paths log",
                      self.bundle(res))


class StagingNames(Base):
    def test_same_repo_name_number_and_sha_on_other_forges_and_owners(self):
        urls = ["https://github.com/one/same/pull/5", "https://github.com/two/same/pull/5",
                "https://git.kevininscoe.com/one/same/pulls/5"]
        for u in urls:
            self.make_pr(u)
        heads = {self.pr_fix(u)["head"] for u in urls}
        self.assertEqual(len(heads), 1)  # byte-identical commits: same hash in all three
        self.show(*urls)
        rc, res = self.run_rb()
        self.assertEqual(rc, 0)
        self.assertEqual([p["outcome"] for p in res["prs"]], ["full"] * 3)
        sections = re.findall(r"^## .*/(20-[^/]+\.md)$", self.bundle(res), re.M)
        self.assertEqual(len(set(sections)), 3)
        self.assertEqual(len(self.registry()["prs"]), 3)
        slugs = {rb.PR.parse(u).stage_slug for u in urls}
        self.assertEqual(slugs, {"github-com-one-same-pr5", "github-com-two-same-pr5",
                                 "git-kevininscoe-com-one-same-pr5"})


class Output(Base):
    def test_names_never_collide(self):
        stamp = "2026-01-01-00-00-00"
        (self.home / "tmp" / f"review-{KEY}-{stamp}.md").write_text("someone else's")
        self.assertEqual(rb.output_name(KEY, stamp, True), f"review-{KEY}-{stamp}-2.md")
        self.assertEqual(rb.output_name(KEY, stamp, False), f"review-{KEY}-{stamp}-INCOMPLETE.md")

    def test_two_runs_in_one_second_both_survive(self):
        rc1, a = self.run_rb()
        rc2, b = self.run_rb()
        self.assertNotEqual(a["output"], b["output"])
        self.assertEqual(len(list((self.home / "tmp").glob("review-*"))), 2)

    def test_verify_bundle_rejects_a_missing_section(self):
        stage = self.tmp / "stage"
        stage.mkdir()
        f = stage / "00-manifest.md"
        f.write_text("x\n")
        out = self.tmp / "b.md"
        out.write_text("# T\n\nRB-1\n")
        with self.assertRaises(rb.Fatal):
            rb.verify_bundle(out, [f], "T", "RB-1")
        out.write_text(f"# T\n\n## {f}\n\n```text\nRB-1\n```\n")
        rb.verify_bundle(out, [f], "T", "RB-1")

    def test_staging_is_removed_after_success(self):
        rc, res = self.run_rb()
        self.assertEqual(list((self.home / "tmp/.review-bundle").iterdir()), [])
        self.assertEqual(self.called("gather")[0][0], "gather")


REAL_GATHER = shutil.which("gather")  # resolved before any test puts its stub first on PATH


class RealGatherFormat(Base):
    """The integrity parser against bundles the installed gather really writes."""

    def setUp(self):
        if not REAL_GATHER:
            self.skipTest("gather is not installed")
        super().setUp()

    def gather(self, src, title, files):
        argv = [REAL_GATHER, "--non-interactive", "--dir", str(src), "--output", "g.md",
                "--title", title]
        for f in files:
            argv += ["--file", f]
        subprocess.run(argv, check=True, capture_output=True)
        return self.home / "tmp" / "g.md"

    def test_prgather_style_bundle_verifies_and_detects_edits(self):
        self.make_pr(GITEA)
        p = self.pr_fix(GITEA)
        repo = Path(p["repo_dir"])
        (repo / "empty.txt").write_text("")
        (repo / "tail.txt").write_text("no newline")
        sh(repo, "add", ".")
        sh(repo, "commit", "-qm", "edge cases")
        self.set_pr(GITEA, head=sh(repo, "rev-parse", "HEAD"))
        files = ["app.py", "notes.md", "empty.txt", "tail.txt"]
        out = self.gather(repo, KEY, files)
        pr = rb.PR.parse(GITEA)
        forge = FakeForge(self.fixture)
        self.assertEqual(rb.verify_full(out, pr, KEY, self.pr_fix(GITEA)["head"], forge), 4)
        (repo / "app.py").write_text("print('local edit')\n")
        out.unlink()
        out = self.gather(repo, KEY, files)
        with self.assertRaises(rb.ExportError):
            rb.verify_full(out, pr, KEY, self.pr_fix(GITEA)["head"], forge)

    def test_final_bundle_from_real_gather_verifies(self):
        stage = self.tmp / "stage"
        stage.mkdir()
        files = [stage / "00-manifest.md", stage / "30-x.diff"]
        files[0].write_text("RB-XYZ\n````\nnested\n````\n")
        files[1].write_text("# prdiff\n")
        out = self.gather(stage, "Review bundle", [f.name for f in files])
        rb.verify_bundle(out, files, "Review bundle", "RB-XYZ")


class GatherUnchanged(unittest.TestCase):
    def test_gather_skill_tests_still_pass(self):
        t = HERE.parent / "gather" / "test_collect.py"
        if not t.exists():
            self.skipTest("gather skill not present")
        proc = subprocess.run([sys.executable, "-I", str(t)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
