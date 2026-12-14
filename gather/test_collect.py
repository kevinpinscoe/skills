"""Tests for the /gather skill's collect.py (AI-209). Scratch HOME only; gather is stubbed.

Run: python3 -I ~/.claude/skills/gather/test_collect.py
"""

import importlib.util
import sys
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True  # keep __pycache__/ out of the skill directory
spec = importlib.util.spec_from_file_location("collect", Path(__file__).resolve().parent / "collect.py")
collect = importlib.util.module_from_spec(spec)
spec.loader.exec_module(collect)

SESSION = "11111111-2222-3333-4444-555555555555"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name
        self.patch = mock.patch.dict(os.environ, {"HOME": self.home})
        self.patch.start()
        self.logdir = Path(self.home, ".local/state/ai-presented-paths")
        self.logdir.mkdir(parents=True)

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def file(self, rel, data=b"text\n"):
        p = Path(self.home, rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return str(p)

    def log(self, *recs):
        with open(self.logdir / f"{SESSION}.jsonl", "a") as f:
            for kind, value in recs:
                f.write(json.dumps({"ts": 1, "kind": kind, "value": value}) + "\n")

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = collect.main(list(argv))
        return rc, (json.loads(out.getvalue()) if out.getvalue() else None), err.getvalue()


class ListTests(Base):
    def test_files_in_order_deduplicated(self):
        a, b = self.file("p/a.md"), self.file("p/b.py")
        self.log(("file", b), ("file", a), ("file", b))
        rc, res, _ = self.run_main("list", "--session", SESSION)
        self.assertEqual((rc, res["files"]), (0, [b, a]))

    def test_evidence_is_kept_apart(self):
        a = self.file("p/a.md")
        e1 = self.file("evidence/AI-209/20261214T000000Z/out.txt")
        e2 = self.file("evidence/AI-209/20261214T000000Z/sub/more.log")
        self.log(("file", a), ("dir", str(Path(self.home, "evidence/AI-209/20261214T000000Z"))))
        rc, res, _ = self.run_main("list", "--session", SESSION)
        self.assertEqual(res["files"], [a])
        self.assertEqual(res["evidence"], [e1, e2])

    def test_evidence_file_logged_directly(self):
        e = self.file("evidence/X/1/f.txt")
        self.log(("file", e))
        rc, res, _ = self.run_main("list", "--session", SESSION)
        self.assertEqual((res["files"], res["evidence"]), ([], [e]))

    def test_non_evidence_directories_are_ignored(self):
        self.file("p/inside.md")
        self.log(("dir", str(Path(self.home, "p"))))
        rc, res, _ = self.run_main("list", "--session", SESSION)
        self.assertEqual((res["files"], res["evidence"], res["dropped"]), ([], [], []))

    def test_dropped_missing_binary_and_earlier_bundle(self):
        gone = self.file("p/gone.md")
        os.unlink(gone)
        binary = self.file("p/img.png", b"\x89PNG\r\n\x1a\n\x00")
        latin = self.file("p/latin.txt", b"caf\xe9\n")
        prior = self.file("tmp/gather-AI-1-session-2026-12-01-10-00.md")
        ok = self.file("p/ok.md", b"")  # empty counts as text
        self.log(("file", gone), ("file", binary), ("file", latin), ("file", prior), ("file", ok))
        rc, res, _ = self.run_main("list", "--session", SESSION)
        self.assertEqual(res["files"], [ok])
        self.assertEqual({d["path"]: d["reason"] for d in res["dropped"]},
                         {gone: "no longer present", binary: "not text", latin: "not text",
                          prior: "an earlier gather bundle"})

    def test_control_characters_follow_gathers_rule(self):
        tabs = self.file("p/tabs.txt", b"a\tb\r\n\x0cpage\n")
        esc = self.file("p/esc.txt", b"\x1b[0m\n")
        self.log(("file", tabs), ("file", esc))
        rc, res, _ = self.run_main("list", "--session", SESSION)
        self.assertEqual(res["files"], [tabs])

    def test_prs_listed_once(self):
        u = "https://github.com/kevinpinscoe/skills/pull/9"
        self.log(("pr", u), ("pr", u))
        rc, res, _ = self.run_main("list", "--session", SESSION)
        self.assertEqual(res["prs"], [u])

    def test_no_log(self):
        rc, res, _ = self.run_main("list", "--session", "no-such-session")
        self.assertEqual((rc, res["log_found"], res["files"]), (0, False, []))

    def test_bad_session_is_refused(self):
        rc, res, err = self.run_main("list", "--session", "../x")
        self.assertEqual(rc, 2)


class BundleTests(Base):
    def fake_gather(self, rc=0):
        calls = []

        def run(cmd, stdout=None, text=None):
            calls.append(cmd)
            return mock.Mock(returncode=rc, stdout=f"{self.home}/tmp/{cmd[cmd.index('--output') + 1]}\n")
        return calls, mock.patch.object(collect.subprocess, "run", side_effect=run)

    def test_bundle_command_and_name(self):
        a, b = self.file("p/a.md"), self.file("p/b.md")
        e = self.file("evidence/K/1/e.txt")
        self.log(("file", a), ("file", e), ("file", b))
        calls, p = self.fake_gather()
        with p, mock.patch.object(collect.time, "localtime", return_value=collect.time.strptime("2026-12-14 07:05", "%Y-%m-%d %H:%M")):
            rc, res, _ = self.run_main("bundle", "--session", SESSION, "--key", "AI-209")
        self.assertEqual(rc, 0)
        cmd = calls[0]
        self.assertEqual(cmd[:6], ["gather", "--non-interactive", "--dir", "/", "--output",
                                   "gather-AI-209-session-2026-12-14-07-05.md"])
        self.assertIn("AI-209 session bundle", cmd)
        self.assertIn("--overwrite", cmd)
        files = [cmd[i + 1] for i, x in enumerate(cmd) if x == "--file"]
        self.assertEqual(files, [a, b])  # evidence left out by default
        self.assertTrue(res["output"].endswith("gather-AI-209-session-2026-12-14-07-05.md"))

    def test_bundle_with_evidence(self):
        a, e = self.file("p/a.md"), self.file("evidence/K/1/e.txt")
        self.log(("file", a), ("file", e))
        calls, p = self.fake_gather()
        with p:
            self.run_main("bundle", "--session", SESSION, "--key", "AI-209", "--evidence")
        cmd = calls[0]
        self.assertEqual([cmd[i + 1] for i, x in enumerate(cmd) if x == "--file"], [a, e])

    def test_nothing_to_bundle(self):
        calls, p = self.fake_gather()
        with p:
            rc, res, err = self.run_main("bundle", "--session", SESSION, "--key", "AI-209")
        self.assertEqual((rc, calls), (1, []))
        self.assertIn("nothing to bundle", err)

    def test_gather_failure_is_exit_1(self):
        self.log(("file", self.file("p/a.md")))
        calls, p = self.fake_gather(rc=2)
        with p:
            rc, res, _ = self.run_main("bundle", "--session", SESSION, "--key", "AI-209")
        self.assertEqual(rc, 1)
        self.assertNotIn("output", res)

    def test_bundle_needs_a_valid_key(self):
        self.assertEqual(self.run_main("bundle", "--session", SESSION)[0], 2)
        self.assertEqual(self.run_main("bundle", "--session", SESSION, "--key", "a/b")[0], 2)


if __name__ == "__main__":
    unittest.main()
