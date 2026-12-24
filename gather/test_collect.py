"""Tests for the /gather skill's collect.py (AI-209, AI-229). Scratch HOME only; the tools
and both forges are stubbed, with canned GitHub and Gitea API answers.

Run: python3 -I ~/.claude/skills/gather/test_collect.py
"""

import importlib.util
import io
import sys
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

    def test_symlinks_into_evidence_are_evidence(self):  # F4
        e = self.file("evidence/K/1/e.txt")
        self.file("evidence/K/2/f.txt")
        Path(self.home, "p").mkdir()
        os.symlink(e, f"{self.home}/p/innocent.txt")
        os.symlink(f"{self.home}/evidence/K/2", f"{self.home}/p/dir")
        shown = [f"{self.home}/p/innocent.txt", f"{self.home}/p/dir/f.txt"]
        self.log(*(("file", p) for p in shown))
        _, res, _ = self.run_main("list", "--session", SESSION)
        self.assertEqual((res["files"], res["evidence"]), ([], shown))

    def test_symlinks_to_earlier_output_are_not_rebundled(self):  # F4
        old = self.file("tmp/gather-AI-1-2026-12-24-07-00/AI-1-issue.md")
        Path(self.home, "p").mkdir()
        os.symlink(old, f"{self.home}/p/issue.md")
        self.log(("file", f"{self.home}/p/issue.md"), ("file", f"{self.home}/p/../tmp/gather-x.md"))
        self.file("tmp/gather-x.md")
        _, res, _ = self.run_main("list", "--session", SESSION)
        self.assertEqual(res["files"], [])
        self.assertEqual([d["reason"] for d in res["dropped"]], ["an earlier gather bundle"] * 2)

    def test_one_file_shown_by_two_paths_is_bundled_once(self):  # F5
        a = self.file("p/a.md")
        os.symlink(a, f"{self.home}/p/b.md")
        self.log(("file", a), ("file", f"{self.home}/p/b.md"))
        _, res, _ = self.run_main("list", "--session", SESSION)
        self.assertEqual(res["files"], [a])
        self.assertIn("the same file as", res["dropped"][0]["reason"])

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
GITEA = "git.kevininscoe.com"
GH, GT = "https://github.com/o/r/pull/", f"https://{GITEA}/k/s/pulls/"


class FakePrr:
    """prr's interface as collect.py uses it, over canned API answers keyed by (host, endpoint)."""
    GITEA_HOST = GITEA

    def __init__(self):
        self.answers = {(GITEA, "search"): [], ("github.com", "/repos/o/r/pulls"): [],
                        (GITEA, "/repos/k/s/pulls"): []}

    def PullRef(self, host, owner, repo, number):
        return mock.Mock(host=host, owner=owner, repo=repo, number=number)

    def check_supported(self, ref):
        if ref.host not in (GITEA, "github.com"):
            raise ValueError(f"only two forges are supported, not {ref.host}")

    def make_api(self, ref, mode, no_input):
        assert no_input
        self.check_supported(ref)

        def get(endpoint):
            path = "search" if "/issues/search" in endpoint else endpoint.split("?")[0]
            assert (mode == "auth") == (path == "search")
            if (ref.host, path) not in self.answers:
                raise ValueError("HTTP 404")
            return self.answers[ref.host, path]
        return mock.Mock(get=get)

    def gitea_approle_env(self, env):
        return dict(env), "tea", "label"

    def parzival_command(self, endpoint, identity):
        return ["parzival", "exec", "--as", identity, "tea", "--", "tea", "api", endpoint], "tea api"


def diff_of(n):
    return b"".join(b"diff --git a/%d b/%d\n+caf\xe9\n+diff --git x\n" % (i, i) for i in range(n))


class RunBase(Base):
    def setUp(self):
        super().setUp()
        self.calls, self.broken, self.diffs = [], {}, {}
        self.export_text = "# AI-229 \u2014 title\n"
        self.prr = FakePrr()
        self.log()  # an empty log: the hook ran, and nothing has been presented yet
        clock = collect.time.strptime(NOW, "%Y-%m-%d %H:%M")
        for p in (mock.patch.object(collect.subprocess, "run", side_effect=self.fake_run),
                  mock.patch.object(collect.time, "localtime", return_value=clock),
                  mock.patch.object(collect, "load_prr", return_value=self.prr)):
            p.start()
            self.addCleanup(p.stop)

    def fake_run(self, cmd, **kwargs):
        self.calls.append(cmd)
        tool = cmd[0]
        if tool in self.broken:
            return mock.Mock(returncode=1, stdout="", stderr=self.broken[tool])
        out, err = "", ""
        if tool == "gather":
            files = [cmd[i + 1] for i, x in enumerate(cmd) if x == "--file"]
            body = "# bundle\n" + "".join(f"\n## {f}\n" for f in files)
            self.file("tmp/" + cmd[cmd.index("--output") + 1], body.encode())
        elif tool == "yt-export":
            out = self.export_text
        elif tool in ("prgather", "prdiff"):
            path = self.file(f"tmp/gather-AI-229-r-pr1-x.{'md' if tool == 'prgather' else 'diff'}", tool.encode())
            err = f"{tool}: wrote {path} (1 file)\n"
        elif tool == "gh":
            out = self.diffs.get(cmd[3])
        elif tool == "parzival":
            _, _, owner, repo, _, n = cmd[-1].split("/")
            out = self.diffs[f"https://{GITEA}/{owner}/{repo}/pulls/{n.removesuffix('.diff')}"]
        return mock.Mock(returncode=1 if out is None else 0, stdout=out, stderr=err)

    def pr(self, url, state="open", merged=False, title="AI-229: x", ref="AI-229", files=1, listed=False, **more):
        """Put one pull request on its forge, in the shape that forge answers with."""
        p = collect.parse_pr(url)
        d = {"number": p["number"], "state": state, "merged": merged, "draft": False, "changed_files": files,
             "merged_at": "2026-12-24T00:00:00Z" if merged else None, "html_url": url, "title": title,
             "created_at": "2026-12-24T00:00:00Z", "head": {"ref": ref, "label": ref}, **more}
        base = f"/repos/{p['owner']}/{p['repo']}/pulls"
        self.prr.answers[p["host"], f"{base}/{p['number']}"] = d
        self.prr.answers.setdefault((p["host"], base), [])
        if listed:  # GitHub's list has no "merged", and neither list has changed_files
            self.prr.answers[p["host"], base].append(
                {k: v for k, v in d.items() if k not in ("merged", "changed_files")})
        self.diffs[p["url"]] = diff_of(files)
        return url

    def go(self, *extra, action="run", context="--context-complete"):
        return self.run_main(action, "--session", SESSION, "--key", "AI-229",
                             *([context] if context else []), *extra)

    def tmp_names(self):
        return sorted(os.listdir(Path(self.home, "tmp")))

    def members(self, res):
        with tarfile.open(res["archive"], "r:gz") as tar:
            return {m.name.partition("/")[2]: tar.extractfile(m).read() for m in tar if m.isfile()}


class SelectionTests(RunBase):
    """F1: what is required follows from creation and the forge's merge status, on both forges."""

    def test_unmerged_are_required_and_merged_are_not(self):
        for base in (GH, GT):
            with self.subTest(base):
                made = [self.pr(base + "1"), self.pr(base + "2", draft=True), self.pr(base + "3", state="closed"),
                        self.pr(base + "4", state="closed", merged=True)]
                rc, res, _ = self.go(*(a for u in made for a in ("--created", u)), action="prs")
                self.assertEqual((rc, res["uncertain"]), (0, []))
                self.assertEqual([(p["status"], p["eligible"]) for p in res["prs"]],
                                 [("open", True), ("draft", True), ("closed, not merged", True), ("merged", False)])
                self.assertIn("merged", res["prs"][3]["excluded"])

    def test_diffs_are_made_without_asking_for_every_unmerged_one(self):
        made = [self.pr(GH + "1", files=3), self.pr(GH + "3", state="closed"),
                self.pr(GT + "2", files=2), self.pr(GT + "4", state="closed", merged=True)]
        self.log(("file", self.file("p/a.md")))
        rc, res, _ = self.go(*(a for u in made for a in ("--created", u)))
        self.assertEqual((rc, res["status"]), (0, "COMPLETE"))
        got = self.members(res)
        self.assertEqual({n: got[n] for n in got if n.endswith("full.diff")}, {
            "github.com+o+r+pr1-full.diff": diff_of(3), "github.com+o+r+pr3-full.diff": diff_of(1),
            f"{GITEA}+k+s+pr2-full.diff": diff_of(2)})

    def test_mentioned_are_excluded_with_the_reason(self):
        self.pr(GH + "7")
        self.log(("pr", GH + "7"))
        rc, res, _ = self.go("--mentioned", GH + "7=quoted from a review")
        self.assertEqual((rc, res["status"]), (0, "COMPLETE"))
        self.assertIn("quoted from a review", res["prs"][0]["excluded"])
        self.assertNotIn("gh", [c[0] for c in self.calls])

    def test_unknown_merge_status_is_kept_and_uncertain(self):
        for base in (GH, GT):
            for bad in ({"merged": None}, {"state": "odd"}, {"number": 99}, {"merged": True, "state": "open"}):
                with self.subTest(base=base, bad=bad):
                    self.pr(base + "1")
                    host = collect.parse_pr(base + "1")["host"]
                    key = next(k for k in self.prr.answers if k[0] == host and k[1].endswith("/1"))
                    self.prr.answers[key].update(bad)
                    _, res, _ = self.go("--created", base + "1", action="prs")
                    self.assertEqual((res["prs"][0]["eligible"], res["prs"][0]["merged"]), (True, None))
                    self.assertIn("merge status unknown", res["uncertain"][0])

    def test_unreadable_pull_request_is_incomplete_not_dropped(self):
        rc, res, _ = self.go("--created", GH + "404")
        self.assertEqual((rc, res["status"]), (3, "INCOMPLETE"))
        self.assertIn("HTTP 404", " ".join(res["uncertain"]))
        self.assertFalse(res["required"][-1]["collected"])

    def test_unsupported_forge_is_reported(self):
        url = "https://gitlab.example/o/r/pull/1"
        rc, res, _ = self.go("--created", url)
        self.assertEqual((rc, res["prs"][0]["eligible"]), (3, True))

    def test_extras_are_for_open_ones_only(self):
        self.pr(GH + "1")
        self.pr(GH + "3", state="closed")
        rc, res, _ = self.go("--created", GH + "1", "--created", GH + "3", "--prgather", GH + "1",
                             "--prdiff", GH + "1", "--prgather", GH + "3")
        self.assertEqual(rc, 3)
        got = self.members(res)
        self.assertEqual((got["github.com+o+r+pr1-prgather.md"], got["github.com+o+r+pr1-prdiff.diff"]),
                         (b"prgather", b"prdiff"))
        self.assertEqual([r["reason"] for r in res["required"] if not r["collected"]],
                         ["only for an open pull request this run includes"])
        self.assertEqual(self.tmp_names(), [STAGE + ".tar.gz"])


class DiscoveryTests(RunBase):
    """F2: the log is one source, creation is stated, and what cannot be placed is reported."""

    def test_created_but_never_presented_is_included(self):
        rc, res, _ = self.go("--created", self.pr(GH + "1"))
        self.assertEqual((rc, res["prs"][0]["provenance"]), (0, "created"))

    def test_presented_but_unplaced_is_included_and_uncertain(self):
        self.log(("pr", self.pr(GH + "1")))
        rc, res, _ = self.go()
        self.assertEqual((rc, res["status"], res["prs"][0]["provenance"]), (3, "INCOMPLETE", "unknown"))
        self.assertIn("github.com+o+r+pr1-full.diff", res["members"])
        self.assertIn("not known whether this session created it", res["uncertain"][0])

    def test_unplaced_but_merged_is_no_uncertainty(self):
        self.log(("pr", self.pr(GT + "1", state="closed", merged=True)))
        self.assertEqual(self.go()[0], 0)

    def test_repository_lists_find_forgotten_ones(self):
        gh = self.pr(GH + "5", title="no key", listed=True)
        gt = self.pr(GT + "6", ref="refs/pull/6/head", listed=True)
        self.pr(GH + "8", title="AI-22: other", ref="AI-22", listed=True)
        self.pr(GH + "9", title="AI-2291", ref="XAI-229", listed=True)
        rc, res, _ = self.go("--repo", "github.com/o/r", "--repo", f"https://{GITEA}/k/s", action="prs")
        self.assertEqual([p["url"] for p in res["prs"]], [gh, gt])
        self.assertEqual({p["provenance"] for p in res["prs"]}, {"unknown"})

    def test_repository_of_a_known_one_is_checked_too(self):
        self.pr(GH + "1")
        self.pr(GH + "2", listed=True)
        _, res, _ = self.go("--created", GH + "1", action="prs")
        self.assertEqual([p["number"] for p in res["prs"]], [1, 2])

    def test_gitea_search_covers_every_issue_worked(self):
        self.pr(f"https://{GITEA}/k/other/pulls/3", title="KTA-5: y", ref="KTA-5")
        self.prr.answers[GITEA, "search"] = [
            {"title": "KTA-5: y", "html_url": f"https://{GITEA}/k/other/pulls/3"},
            {"title": "KTA-55: z", "html_url": f"https://{GITEA}/k/other/pulls/4"}]
        _, res, _ = self.go("--issue", "KTA-5", action="prs")
        self.assertEqual([p["number"] for p in res["prs"]], [3])

    def test_issue_export_is_a_source(self):
        self.export_text += f"see {self.pr(GH + '1')}/files.\n"
        _, res, _ = self.go(action="prs")
        self.assertEqual(res["prs"][0]["sources"], ["AI-229 export"])

    def test_one_pull_request_in_many_forms_is_one(self):
        self.pr(GH + "1")
        self.log(("pr", GH + "1"), ("pr", "https://github.com/O/R/pull/1/files#x"))
        _, res, _ = self.go("--created", GH + "1", action="prs")
        self.assertEqual(len(res["prs"]), 1)

    def test_what_cannot_be_established_is_said(self):
        for why, setup, args, context in (
                ("may not be complete: summarised", lambda: None, (), None),
                ("did not say whether", lambda: None, (), None),
                ("could not be searched", lambda: self.prr.answers.pop((GITEA, "search")), (), "--context-complete"),
                ("could not be listed", lambda: None, ("--repo", "github.com/o/none"), "--context-complete"),
                ("log does not exist", lambda: os.unlink(self.logdir / f"{SESSION}.jsonl"), (), "--context-complete")):
            with self.subTest(why):
                setup()
                if "summarised" in why:
                    args = ("--context-incomplete", "summarised")
                rc, res, _ = self.go(*args, context=context)
                self.assertEqual((rc, res["status"]), (3, "INCOMPLETE"))
                self.assertIn(why, " ".join(res["uncertain"]))

    def test_bad_options_are_refused(self):
        for bad in (["--created", "https://github.com/o/r"], ["--mentioned", GH + "1"], ["--repo", "r"],
                    ["--issue", "x"], ["--created", GH + "1", "--mentioned", GH + "1=why"],
                    ["--created", "https://github.com/../r/pull/1"]):
            with self.subTest(bad):
                self.assertEqual(self.go(*bad)[0], 2)
        self.assertEqual(self.run_main("run", "--session", SESSION)[0], 2)
        self.assertEqual(self.run_main("run", "--session", SESSION, "--key", "a/b")[0], 2)
        self.assertFalse(Path(self.home, "tmp").exists())


class ArchiveTests(RunBase):
    """F3 and F5: status, manifest, verification and names."""

    def setUp(self):
        super().setUp()
        self.a = self.file("p/a.md")
        self.log(("file", self.a))

    def test_complete_run(self):
        e, other = self.file("evidence/K/1/e.txt"), self.file("tmp/unrelated.md")
        self.log(("file", e), ("pr", self.pr(GH + "1")), ("pr", self.pr(GT + "2", state="closed", merged=True)))
        rc, res, err = self.go("--created", GH + "1")
        self.assertEqual((rc, res["status"], err), (0, "COMPLETE", ""))
        self.assertEqual(res["archive"], f"{self.home}/tmp/{STAGE}.tar.gz")
        self.assertEqual(stat.S_IMODE(os.stat(res["archive"]).st_mode), 0o600)
        self.assertEqual(self.tmp_names(), [STAGE + ".tar.gz", os.path.basename(other)])
        with tarfile.open(res["archive"]) as tar:
            self.assertEqual({n.split("/")[0] for n in tar.getnames()}, {STAGE})
        got = self.members(res)
        self.assertEqual(sorted(got), res["members"])
        self.assertEqual(got["AI-229-issue.md"].decode(), self.export_text)
        self.assertNotIn(b"e.txt", got["AI-229-session-bundle.md"])
        text = got["MANIFEST.md"].decode()
        for part in ("**Status: COMPLETE**", "issue/AI-229", SESSION, "`github.com+o+r+pr1-full.diff`",
                     f"{GT}2: merged", "~/evidence/K/1/e.txt: evidence, not approved"):
            self.assertIn(part, text)

    def test_evidence_only_when_approved_even_through_a_link(self):  # F4
        os.symlink(self.file("evidence/K/1/e.txt", b"EVIDENCE"), f"{self.home}/p/link.txt")
        self.log(("file", f"{self.home}/p/link.txt"))
        _, res, _ = self.go()
        self.assertEqual((res["bundled"], res["evidence_included"]), ([self.a], False))
        _, res, _ = self.go("--evidence")
        self.assertEqual((res["bundled"], res["evidence_included"]), ([self.a, f"{self.home}/p/link.txt"], True))
        self.assertTrue(res["archive"].endswith(STAGE + "-2.tar.gz"))

    def test_each_failure_is_incomplete_and_stops_nothing_else(self):
        self.pr(GH + "1")
        for tool, lost in (("yt-export", "AI-229-issue.md"), ("gather", "AI-229-session-bundle.md"),
                           ("gh", "github.com+o+r+pr1-full.diff")):
            with self.subTest(tool):
                self.broken = {tool: f"{tool} broke"}
                rc, res, _ = self.go("--created", GH + "1")
                self.assertEqual((rc, res["status"]), (3, "INCOMPLETE"))
                self.assertEqual([r["name"] for r in res["required"] if not r["collected"]], [lost])
                self.assertEqual(len(res["members"]), 3)
                text = self.members(res)["MANIFEST.md"].decode()
                self.assertIn("**Status: INCOMPLETE**", text)
                self.assertIn(res["required"][[r["name"] for r in res["required"]].index(lost)]["reason"], text)

    def test_bad_content_is_not_collected(self):
        self.pr(GH + "1", files=2)
        for data, why in ((b'{"message":"not found"}', "not a Git diff"), (b"", "has 0 files"),
                          (diff_of(1), "has 1 files and the pull request changes 2")):
            with self.subTest(why):
                self.diffs[GH + "1"] = data
                rc, res, _ = self.go("--created", GH + "1")
                self.assertEqual((rc, "github.com+o+r+pr1-full.diff" in res["members"]), (3, False))
                self.assertIn(why, res["required"][-1]["reason"])
        self.export_text = "# KTA-1, which mentions AI-229\n"
        self.assertIn("not an export of AI-229", self.go()[1]["required"][0]["reason"])

    def test_nothing_presented_is_still_complete(self):
        os.unlink(self.a)
        rc, res, _ = self.go()
        self.assertEqual((rc, res["members"]), (0, ["AI-229-issue.md", "MANIFEST.md"]))

    def test_names_tell_forges_owners_and_repositories_apart(self):  # F5
        urls = [GH + "1", f"https://{GITEA}/o/r/pulls/1", "https://github.com/o-r/x/pull/1",
                "https://github.com/o/r-x/pull/1"]
        rc, res, _ = self.go(*(a for u in urls for a in ("--created", self.pr(u))))
        diffs = [n for n in res["members"] if n.endswith("full.diff")]
        self.assertEqual((rc, len(diffs)), (0, 4))
        self.assertIn(f"{GITEA}+o+r+pr1-full.diff", diffs)

    def test_an_artifact_never_replaces_another(self):  # F5
        with mock.patch.object(collect, "file_name", return_value="same"):
            rc, res, _ = self.go("--created", self.pr(GH + "1"), "--created", self.pr(GH + "2", files=2))
        self.assertEqual((rc, self.members(res)["same"]), (3, diff_of(1)))
        self.assertIn("already taken", res["required"][-1]["reason"])

    def test_a_tools_earlier_output_is_left_in_place(self):
        old = self.file("tmp/gather-AI-229-r-pr1-x.md")
        self.go("--created", self.pr(GH + "1"), "--prgather", GH + "1")
        self.assertTrue(os.path.exists(old))

    def assert_failed(self, rc, res):
        self.assertEqual((rc, res["status"], res["archive"]), (1, "FAILED", None))
        self.assertEqual(self.tmp_names(), [STAGE])  # no partial archive
        self.assertEqual(res["kept"], f"{self.home}/tmp/{STAGE}")
        self.assertEqual(sorted(os.listdir(res["kept"])),
                         ["AI-229-issue.md", "AI-229-session-bundle.md", "MANIFEST.md"])
        self.assertIn("**Status: FAILED**", Path(res["kept"], "MANIFEST.md").read_text())

    def test_write_failure_keeps_the_files(self):
        with mock.patch.object(collect.tarfile, "open", side_effect=OSError("disk full")):
            self.assert_failed(*self.go()[:2])

    def test_changed_file_fails_verification(self):
        real = collect.write_archive

        def change(stage, *rest):
            Path(stage, "AI-229-issue.md").write_text("changed")
            return real(stage, *rest)
        with mock.patch.object(collect, "write_archive", change):
            self.assert_failed(*self.go()[:2])

    def test_verification_asks_for_what_is_required(self):
        real = collect.write_archive

        def drop(stage, digests, needed):  # collected and archive agree, but a required one is gone
            return real(stage, {n: d for n, d in digests.items() if n != "AI-229-issue.md"}, needed)
        with mock.patch.object(collect, "write_archive", drop):
            rc, res, _ = self.go()
        self.assert_failed(rc, res)
        self.assertIn("lacks AI-229-issue.md", res["note"])

    def test_an_existing_archive_is_never_replaced(self):
        old = self.file(f"tmp/{STAGE}.tar.gz", b"old")
        _, res, _ = self.go()
        self.assertTrue(res["archive"].endswith(STAGE + "-2.tar.gz"))
        with mock.patch.object(collect, "make_stage", side_effect=lambda key: os.mkdir(old[:-7]) or old[:-7]):
            rc, res, _ = self.go()
        self.assertEqual((rc, res["status"], Path(old).read_bytes()), (1, "FAILED", b"old"))


if __name__ == "__main__":
    unittest.main()
