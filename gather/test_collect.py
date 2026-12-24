"""Tests for the /gather skill's collect.py (AI-209, AI-229). Scratch HOME only; gather and
yt-export are stubbed.

Run: python3 -I ~/.claude/skills/gather/test_collect.py
"""

import importlib.util
import sys
import io
import json
import os
import stat
import tarfile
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

    def test_transcripts_and_tool_results_are_never_opened(self):
        proj = ".claude/projects/-home-x"
        own = self.file(f"{proj}/{SESSION}.jsonl")
        sub = self.file(f"{proj}/{SESSION}/subagents/agent-1.jsonl")
        tool = self.file(f"{proj}/{SESSION}/tool-results/abc.txt")
        note = self.file(f"{proj}/memory/note.md")
        link = str(Path(self.home, "p/link.md"))
        Path(link).parent.mkdir()
        os.symlink(own, link)
        dotted = f"{self.home}/p/../{proj}/{SESSION}.jsonl"
        other = self.file("p/data.jsonl")  # a .jsonl elsewhere is an ordinary file
        self.log(*(("file", f) for f in (own, sub, tool, note, link, dotted, other)))
        opened, real = [], Path.read_bytes
        with mock.patch.object(Path, "read_bytes", lambda p: opened.append(str(p)) or real(p)):
            rc, res, _ = self.run_main("list", "--session", SESSION)
        self.assertEqual(res["files"], [note, other])
        self.assertEqual(opened, [note, other])
        self.assertEqual({d["path"]: d["reason"] for d in res["dropped"]},
                         dict.fromkeys((own, sub, tool, link, dotted),
                                       "Claude Code session transcript or tool result"))

    def test_earlier_archive_and_kept_stage_are_not_rebundled(self):
        paths = [self.file("tmp/gather-AI-1-2026-12-24-07-00.tar.gz"),
                 self.file("tmp/gather-AI-1-2026-12-24-07-00/AI-1-issue.md")]
        self.log(*(("file", p) for p in paths))
        rc, res, _ = self.run_main("list", "--session", SESSION)
        self.assertEqual(res["files"], [])
        self.assertEqual({d["reason"] for d in res["dropped"]}, {"an earlier gather bundle"})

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


NOW = "2026-12-24 07:05"
STAGE = "gather-AI-229-2026-12-24-07-05"


class RunBase(Base):
    def setUp(self):
        super().setUp()
        self.calls, self.gather_rc, self.export_rc, self.export_text = [], 0, 0, "# AI-229: title\n"
        clock = collect.time.strptime(NOW, "%Y-%m-%d %H:%M")
        for p in (mock.patch.object(collect.subprocess, "run", side_effect=self.fake_run),
                  mock.patch.object(collect.time, "localtime", return_value=clock)):
            p.start()
            self.addCleanup(p.stop)

    def fake_run(self, cmd, **kwargs):
        self.calls.append(cmd)
        rc = self.gather_rc if cmd[0] == "gather" else self.export_rc
        if rc == 0 and cmd[0] == "gather":
            self.file("tmp/" + cmd[cmd.index("--output") + 1], b"# bundle\n")
        elif rc == 0:
            Path(cmd[cmd.index("-o") + 1]).write_text(self.export_text)
        return mock.Mock(returncode=rc, stdout="", stderr=f"{cmd[0]} broke" if rc else "")

    def bundle(self, *extra):
        return self.run_main("bundle", "--session", SESSION, "--key", "AI-229", *extra)

    def tmp_names(self):
        return sorted(os.listdir(Path(self.home, "tmp")))

    def gathered(self):
        cmd = next(c for c in self.calls if c[0] == "gather")
        return [cmd[i + 1] for i, x in enumerate(cmd) if x == "--file"]


class BundleTests(RunBase):
    def test_bundle_and_export_go_to_the_stage(self):
        a, b = self.file("p/a.md"), self.file("p/b.md")
        e = self.file("evidence/K/1/e.txt")
        self.log(("file", a), ("file", e), ("file", b))
        rc, res, _ = self.bundle()
        stage = f"{self.home}/tmp/{STAGE}"
        self.assertEqual((rc, res["stage"], res["problems"]), (0, stage, []))
        self.assertEqual(res["outputs"], [f"{stage}/AI-229-session-bundle.md", f"{stage}/AI-229-issue.md"])
        self.assertEqual(stat.S_IMODE(os.stat(stage).st_mode), 0o700)
        self.assertEqual(self.gathered(), [a, b])  # evidence left out by default
        self.assertIn("AI-229 session bundle", self.calls[0])
        self.assertEqual(self.calls[1], ["yt-export", "AI-229", "-o", f"{stage}/AI-229-issue.md"])
        self.assertEqual(self.tmp_names(), [STAGE])  # nothing loose

    def test_bundle_with_evidence(self):
        a, e = self.file("p/a.md"), self.file("evidence/K/1/e.txt")
        self.log(("file", a), ("file", e))
        self.bundle("--evidence")
        self.assertEqual(self.gathered(), [a, e])

    def test_nothing_to_bundle_still_exports(self):
        rc, res, _ = self.bundle()  # no log at all
        self.assertEqual((rc, res["log_found"], len(res["outputs"])), (0, False, 1))
        self.assertTrue(res["outputs"][0].endswith("AI-229-issue.md"))
        self.assertIn("nothing to bundle", res["problems"][0]["reason"])
        self.assertEqual([c[0] for c in self.calls], ["yt-export"])

    def test_gather_failure_still_exports(self):
        self.log(("file", self.file("p/a.md")))
        self.gather_rc = 2
        rc, res, _ = self.bundle()
        self.assertEqual(res["problems"], [{"what": "session bundle", "reason": "gather broke"}])
        self.assertEqual((rc, res["bundled"], len(res["outputs"])), (0, [], 1))

    def test_export_failure_keeps_the_bundle(self):
        self.log(("file", self.file("p/a.md")))
        self.export_rc = 1
        rc, res, _ = self.bundle()
        self.assertEqual(res["problems"], [{"what": "issue export", "reason": "yt-export broke"}])
        self.assertEqual(os.listdir(res["stage"]), ["AI-229-session-bundle.md"])

    def test_export_of_something_else_is_refused(self):
        self.export_text = "# KTA-1\n"
        _, res, _ = self.bundle()
        self.assertIn("does not name AI-229", res["problems"][1]["reason"])
        self.assertEqual(os.listdir(res["stage"]), [])

    def test_a_taken_name_gets_a_suffix(self):
        old = self.file(f"tmp/{STAGE}.tar.gz", b"old")
        _, res, _ = self.bundle()
        self.assertTrue(res["stage"].endswith(STAGE + "-2"))
        self.assertEqual(Path(old).read_bytes(), b"old")

    def test_bundle_needs_a_valid_key(self):
        self.assertEqual(self.run_main("bundle", "--session", SESSION)[0], 2)
        self.assertEqual(self.run_main("bundle", "--session", SESSION, "--key", "a/b")[0], 2)


class ArchiveTests(RunBase):
    def setUp(self):
        super().setUp()
        self.log(("file", self.file("p/a.md")))
        self.stage = self.bundle()[1]["stage"]

    def test_archive_holds_everything_and_clears_up(self):
        diff = b"diff --git a/x b/x\n+caf\xe9\n"
        self.file(f"tmp/{STAGE}/o-r-pr1-full.diff", diff)
        added = self.file("tmp/gather-AI-229-r-pr1-2026-12-24-07-05.md", b"pr\n")
        other = self.file("tmp/gather-AI-9-r-pr2-2026-12-24-07-05.md")
        rc, res, err = self.run_main("archive", "--stage", self.stage, "--add", added)
        self.assertEqual((rc, res["problems"], err), (0, [], ""))
        self.assertEqual(res["archive"], self.stage + ".tar.gz")
        names = ["AI-229-issue.md", "AI-229-session-bundle.md",
                 "gather-AI-229-r-pr1-2026-12-24-07-05.md", "o-r-pr1-full.diff"]
        self.assertEqual(res["members"], names)
        self.assertEqual(stat.S_IMODE(os.stat(res["archive"]).st_mode), 0o600)
        with tarfile.open(res["archive"], "r:gz") as tar:
            self.assertEqual(tar.getnames(), [STAGE] + [f"{STAGE}/{n}" for n in names])
            self.assertEqual(tar.extractfile(f"{STAGE}/o-r-pr1-full.diff").read(), diff)
        self.assertEqual(self.tmp_names(), sorted([STAGE + ".tar.gz", os.path.basename(other)]))

    def test_error_body_and_empty_file_are_not_diffs(self):
        self.file(f"tmp/{STAGE}/o-r-pr1-full.diff", b'{"message":"not found"}')
        self.file(f"tmp/{STAGE}/o-r-pr2-full.diff", b"")
        rc, res, _ = self.run_main("archive", "--stage", self.stage)
        self.assertEqual((rc, len(res["members"])), (0, 2))
        self.assertIn("not found", res["problems"][0]["reason"])
        self.assertIn("empty", res["problems"][1]["reason"])

    def test_bad_add_is_reported_and_left_alone(self):
        outside = self.file("p/gather-x.md")
        rc, res, _ = self.run_main("archive", "--stage", self.stage, "--add", outside,
                                   "--add", f"{self.home}/tmp/gather-gone.md")
        self.assertEqual((rc, len(res["problems"])), (0, 2))
        self.assertTrue(os.path.exists(outside))

    def assert_kept(self, rc, err):
        self.assertEqual(rc, 1)
        self.assertIn(self.stage, err)
        self.assertEqual(self.tmp_names(), [STAGE])  # no partial archive either
        self.assertEqual(len(os.listdir(self.stage)), 2)

    def test_write_failure_keeps_the_files(self):
        with mock.patch.object(collect.tarfile, "open", side_effect=OSError("disk full")):
            rc, _, err = self.run_main("archive", "--stage", self.stage)
        self.assert_kept(rc, err)

    def test_mismatch_keeps_the_files(self):
        with mock.patch.object(collect, "digest", side_effect=map(str, range(99))):
            rc, _, err = self.run_main("archive", "--stage", self.stage)
        self.assert_kept(rc, err)

    def test_an_existing_archive_is_never_replaced(self):
        old = self.file(f"tmp/{STAGE}.tar.gz", b"old")
        rc, _, err = self.run_main("archive", "--stage", self.stage)
        self.assertEqual((rc, Path(old).read_bytes()), (1, b"old"))
        self.assertTrue(os.path.isdir(self.stage))

    def test_only_a_stage_is_accepted(self):
        for bad in (f"{self.home}/p", f"{self.home}/tmp", f"{self.home}/tmp/gather-none"):
            self.assertEqual(self.run_main("archive", "--stage", bad)[0], 2)
        self.assertEqual(self.run_main("archive")[0], 2)
        self.assertTrue(os.path.exists(f"{self.home}/p/a.md"))

    def test_nothing_to_archive(self):
        for n in os.listdir(self.stage):
            os.unlink(os.path.join(self.stage, n))
        rc, res, err = self.run_main("archive", "--stage", self.stage)
        self.assertEqual((rc, self.tmp_names()), (1, []))
        self.assertIn("nothing to archive", err)


if __name__ == "__main__":
    unittest.main()
