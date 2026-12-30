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


SYNTHETIC = b"SYNTHETIC-CREDENTIAL-kta149-not-a-real-secret\n"


class CredentialTests(Base):
    """KTA-149: a credential file is recognised from its path and never opened."""

    def opened_during_list(self, *paths):
        self.log(*(("file", p) for p in paths))
        opened, real = [], Path.read_bytes
        real_open = open
        def spy_open(f, *a, **k):
            opened.append(str(f)); return real_open(f, *a, **k)
        with mock.patch.object(Path, "read_bytes", lambda p: opened.append(str(p)) or real(p)), \
                mock.patch("builtins.open", spy_open):
            rc, res, err = self.run_main("list", "--session", SESSION)
        self.assertEqual(rc, 0, err)
        return res, opened

    def assert_excluded(self, res, opened, paths, category=None):
        reasons = {d["path"]: d["reason"] for d in res["dropped"]}
        for p in paths:
            self.assertIn(p, reasons, p)
            self.assertIn("credential file", reasons[p])
            self.assertIn("never opened", reasons[p])
            if category:
                self.assertIn(category, reasons[p])
            self.assertNotIn(p, res["files"] + res["evidence"])
            self.assertFalse([o for o in opened if os.path.realpath(o) == os.path.realpath(p)],
                             f"{p} was opened")
        self.assertNotIn(SYNTHETIC.decode().strip(), json.dumps(res))

    def test_the_two_files_of_2026_12_30(self):
        hosts, netrc = self.file(".config/gh/hosts.yml", SYNTHETIC), self.file(".netrc", SYNTHETIC)
        ok = self.file("p/notes.md")
        res, opened = self.opened_during_list(hosts, netrc, ok)
        self.assert_excluded(res, opened, [hosts, netrc])
        self.assertEqual(res["files"], [ok])

    def test_every_category(self):
        rels = [".ssh/config", ".ssh/id_ed25519", ".gnupg/pubring.kbx", ".secrets/CREDENTIAL-MAP.md",
                ".aws/credentials", ".aws/sso/cache/x.json", ".azure/msal_token_cache.json",
                ".config/gcloud/application_default_credentials.json", ".kube/config", ".docker/config.json",
                ".config/op/config", ".password-store/a.gpg", "Library/Keychains/login.keychain-db",
                ".terraform.d/credentials.tfrc.json", ".bao", ".environment/.vault-token", ".vault-token",
                ".git-credentials", ".config/git/credentials", ".pgpass", ".npmrc", ".pypirc", ".my.cnf",
                "p/repo/.env", "p/repo/.env.production", "p/repo/.env.example", "p/server.pem",
                "p/tls.key", "p/a.p12", "p/vault.kdbx", "p/export.1pux", "p/x.secret-id", "p/app.secret",
                "p/terraform.tfstate", "p/terraform.tfstate.backup", "p/keys/id_rsa", "p/_netrc"]
        paths = [self.file(r, SYNTHETIC) for r in rels]
        res, opened = self.opened_during_list(*paths)
        self.assert_excluded(res, opened, paths)
        self.assertEqual(res["files"], [])

    def test_ordinary_look_alikes_are_still_bundled(self):
        rels = ["p/id_rsa.pub", "p/keys.md", "p/environment.md", "p/README.key.md", "p/tfstate-notes.md",
                "p/netrc-howto.md", "p/.envrc", "p/config/gh-notes.md"]
        paths = [self.file(r) for r in rels]
        res, opened = self.opened_during_list(*paths)
        self.assertEqual(res["files"], paths)

    def test_symlink_to_a_credential_file_is_excluded_without_opening_either(self):
        netrc = self.file(".netrc", SYNTHETIC)
        Path(self.home, "p").mkdir()
        link = f"{self.home}/p/innocent.md"
        os.symlink(netrc, link)
        dirlink = f"{self.home}/p/cfg"
        os.symlink(f"{self.home}/.config", dirlink)
        hosts = self.file(".config/gh/hosts.yml", SYNTHETIC)
        via_dir = f"{dirlink}/gh/hosts.yml"
        res, opened = self.opened_during_list(link, via_dir)
        self.assert_excluded(res, opened, [link, via_dir])

    def test_dotdot_and_case_do_not_hide_one(self):
        self.file(".netrc", SYNTHETIC)
        self.file("p/x.md")
        dotted = f"{self.home}/p/../.netrc"
        upper = self.file(".SSH/ID_ED25519", SYNTHETIC)
        res, opened = self.opened_during_list(dotted, upper)
        self.assert_excluded(res, opened, [dotted, upper])

    def test_hard_link_to_a_known_credential_file(self):
        netrc = self.file(".netrc", SYNTHETIC)
        Path(self.home, "p").mkdir()
        hard = f"{self.home}/p/copy.txt"
        os.link(netrc, hard)
        res, opened = self.opened_during_list(hard)
        self.assert_excluded(res, opened, [hard], "hard link")

    def test_parzival_directories_and_break_glass(self):
        p1 = self.file("tmp-x/parzival-AbC123/gh/hosts.yml", SYNTHETIC)
        p2 = self.file("tmp-x/parzival-Zz9/token", SYNTHETIC)
        res, opened = self.opened_during_list(p1, p2)
        self.assert_excluded(res, opened, [p1, p2])
        self.assertEqual(collect.credential_category("/Volumes/parzival 1/x"), "Parzival credential directory")
        self.assertEqual(collect.credential_category("/usr/local/etc/bao-breakglass/openbao-breakglass.secret-id"),
                         "break-glass SecretID")

    def test_home_from_the_user_database_counts_too(self):
        import pwd
        real = pwd.getpwuid(os.getuid()).pw_dir
        for rel in (".netrc", ".config/gh/hosts.yml", ".ssh/known_hosts"):
            self.assertTrue(collect.credential_category(os.path.join(real, rel)), rel)

    def test_evidence_directory_walk_excludes_them_too(self):
        ev = self.file("evidence/K/1/ok.txt")
        bad = self.file("evidence/K/1/.netrc", SYNTHETIC)
        self.log(("dir", f"{self.home}/evidence/K/1"))
        res, opened = self.opened_during_list()
        self.assertEqual(res["evidence"], [ev])
        self.assert_excluded(res, opened, [bad])

    def test_the_file_netrc_names_is_never_bundled(self):  # KTA-149, consistent with KSA-371
        named = self.file("conf/my-credentials.txt", SYNTHETIC)
        with mock.patch.dict(os.environ, {"NETRC": named}):
            res, opened = self.opened_during_list(named)
        self.assertNotIn(named, res["files"])
        self.assertNotIn(named, opened)


class FakePrr:
    """prr's interface as collect.py uses it, over canned API answers keyed by (host, endpoint)."""
    GITEA_HOST = GITEA
    GITHUB_FILES_CAP = 3000

    def __init__(self):
        self.answers = {(GITEA, "search"): [], ("github.com", "/repos/o/r/pulls"): [],
                        (GITEA, "/repos/k/s/pulls"): []}
        self.files = {}          # (host, pulls/N endpoint) -> the files API's list
        self.file_reads = 0

    def fetch_pull(self, api, ref):
        base = f"/repos/{ref.owner}/{ref.repo}/pulls/{ref.number}"
        self.file_reads += 1
        meta = api.get(base)
        return meta, self.files.get((ref.host, base), [])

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
    """A whole patch of n files, each with 2 additions and 1 deletion."""
    return b"".join(b"diff --git a/%d b/%d\nindex 1111111..2222222 100644\n--- a/%d\n+++ b/%d\n"
                    b"@@ -1 +1,2 @@\n-old\n+caf\xe9\n+diff --git x\n" % (i, i, i, i) for i in range(n))


# Stands in for prgather and prdiff: like them it writes OUT_DIR/<name> over whatever is there.
FAKE_TOOL = """#!/usr/bin/env python3
import os, sys
OUT_DIR = os.path.join(os.path.expanduser("~"), "tmp")
NAME, MODE = {name!r}, {mode!r}
def main():
    assert sys.argv[1] == "--no-input" and sys.argv[2].startswith("https://")
    if MODE != "silent":
        with open(os.path.join(OUT_DIR, NAME), "w") as fh:
            fh.write("" if MODE == "empty" else "fresh " + NAME)
    print("tool: wrote " + os.path.join(os.path.expanduser("~"), "tmp", NAME) + " (1 file)", file=sys.stderr)
    return 0
if __name__ == "__main__":
    sys.exit(main())
"""
EXTRAS = {"prgather": "gather-AI-229-r-pr1-x.md", "prdiff": "gather-AI-229-r-pr1-x.diff"}
REAL_RUN = collect.subprocess.run


class RunBase(Base):
    def setUp(self):
        super().setUp()
        self.calls, self.broken, self.diffs = [], {}, {}
        self.gather_writes = True
        self.export_text = "# AI-229 \u2014 title\n"
        self.prr = FakePrr()
        self.bin = Path(self.home, "bin")
        self.bin.mkdir()
        for tool in EXTRAS:
            self.tool(tool)
        path = mock.patch.dict(os.environ, PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}")
        path.start()
        self.addCleanup(path.stop)
        self.log()  # an empty log: the hook ran, and nothing has been presented yet
        clock = collect.time.strptime(NOW, "%Y-%m-%d %H:%M")
        for p in (mock.patch.object(collect.subprocess, "run", side_effect=self.fake_run),
                  mock.patch.object(collect.time, "localtime", return_value=clock),
                  mock.patch.object(collect, "load_prr", return_value=self.prr)):
            p.start()
            self.addCleanup(p.stop)

    def tool(self, name, mode="", text=FAKE_TOOL):
        path = self.bin / name
        path.write_text(text.format(name=EXTRAS[name], mode=mode))
        path.chmod(0o755)

    def fake_run(self, cmd, **kwargs):
        if cmd[0] in ("git", sys.executable):  # the real git, and the real launcher over FAKE_TOOL
            return REAL_RUN(cmd, **kwargs)
        self.calls.append(cmd)
        tool = cmd[0]
        if tool in self.broken:
            return mock.Mock(returncode=1, stdout="", stderr=self.broken[tool])
        out, err = "", ""
        if tool == "gather":
            files = [cmd[i + 1] for i, x in enumerate(cmd) if x == "--file"]
            body = "# bundle\n" + "".join(f"\n## {f}\n" for f in files)
            if self.gather_writes:  # over whatever is there, which the real one refuses to do
                Path(kwargs["env"]["HOME"], "tmp", cmd[cmd.index("--output") + 1]).write_text(body)
        elif tool == "yt-export":
            out = self.export_text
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
             "additions": 2 * files, "deletions": files,
             "merged_at": "2026-12-24T00:00:00Z" if merged else None, "html_url": url, "title": title,
             "created_at": "2026-12-24T00:00:00Z", "head": {"ref": ref, "label": ref}, **more}
        base = f"/repos/{p['owner']}/{p['repo']}/pulls"
        self.prr.answers[p["host"], f"{base}/{p['number']}"] = d
        self.prr.files[p["host"], f"{base}/{p['number']}"] = [{"filename": str(i)} for i in range(files)]
        self.prr.answers.setdefault((p["host"], base), [])
        if listed:  # GitHub's list has no "merged", and neither list has the counts
            self.prr.answers[p["host"], base].append(
                {k: v for k, v in d.items() if k not in ("merged", "changed_files", "additions", "deletions")})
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
                         (b"fresh gather-AI-229-r-pr1-x.md", b"fresh gather-AI-229-r-pr1-x.diff"))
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

    def test_credential_files_never_reach_the_archive(self):  # KTA-149
        netrc = self.file(".netrc", SYNTHETIC)
        ev = self.file("evidence/K/1/.git-credentials", SYNTHETIC)
        self.log(("file", netrc), ("file", ev))
        rc, res, err = self.go("--evidence")
        self.assertEqual((rc, res["status"]), (0, "COMPLETE"), err)
        gathered = [c for c in self.calls if c[0] == "gather"]
        self.assertTrue(gathered)
        self.assertFalse([c for c in gathered if netrc in c or ev in c], "never passed to gather")
        got = self.members(res)
        self.assertFalse([n for n, b in got.items() if SYNTHETIC.strip() in b])
        text = got["MANIFEST.md"].decode()
        self.assertIn("~/.netrc: credential file (netrc credentials): never opened (KTA-149)", text)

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
        for data, why in ((b'{"message":"not found"}', "not a Git diff"), (b"", "the diff is empty"),
                          (diff_of(1), "has 1 files and the pull request has 2")):
            with self.subTest(why):
                self.diffs[GH + "1"] = data
                rc, res, _ = self.go("--created", GH + "1")
                self.assertEqual((rc, "github.com+o+r+pr1-full.diff" in res["members"]), (3, False))
                self.assertIn(why, res["required"][-1]["reason"])
        self.export_text = "# KTA-1, which mentions AI-229\n"
        self.assertIn("not an export of AI-229", self.go()[1]["required"][0]["reason"])

    def test_a_diff_touching_a_credential_file_is_never_collected(self):  # KTA-149
        def one(old, new, extra=b""):
            return (b"diff --git %s %s\n%sindex 1111111..2222222 100644\n--- %s\n+++ %s\n@@ -1 +1,2 @@\n-x\n"
                    b"+" % (old, new, extra, old if old != b"a/dev/null" else b"/dev/null",
                            new if new != b"b/dev/null" else b"/dev/null") + SYNTHETIC.strip() + b"\n+y\n")
        cases = (
            ("added", one(b"a/.env", b"b/.env").replace(b"--- a/.env", b"--- /dev/null"), ".env"),
            ("modified", one(b"a/deploy/.netrc", b"b/deploy/.netrc"), "deploy/.netrc"),
            ("deleted", one(b"a/certs/site.key", b"b/certs/site.key").replace(b"+++ b/certs/site.key", b"+++ /dev/null"),
             "certs/site.key"),
            ("renamed", b"diff --git a/.aws/credentials b/notes.txt\nsimilarity index 90%\nrename from .aws/credentials\n"
                        b"rename to notes.txt\n", ".aws/credentials"),
            ("template", one(b"a/.env.example", b"b/.env.example"), ".env.example"),
            ("quoted", one(b'"a/sp ace/.NETRC"', b'"b/sp ace/.NETRC"'), "sp ace/.NETRC"),
            ("octal", one(b'"a/caf\\303\\251/id_rsa"', b'"b/caf\\303\\251/id_rsa"'), "caf\u00e9/id_rsa"),
        )
        self.pr(GH + "1", files=1)
        for what, data, path in cases:
            with self.subTest(what):
                self.diffs[GH + "1"] = diff_of(1) + data
                rc, res, _ = self.go("--created", GH + "1")
                self.assertEqual((rc, res["status"]), (3, "INCOMPLETE"))
                self.assertNotIn("github.com+o+r+pr1-full.diff", res["members"])
                reason = res["required"][-1]["reason"]
                self.assertIn("protected credential file", reason)
                self.assertIn(path, reason)
                got = self.members(res)
                self.assertFalse([n for n, b in got.items() if SYNTHETIC.strip() in b], "no content anywhere")
                self.assertNotIn(SYNTHETIC.strip().decode(), json.dumps(res))
        self.diffs[GH + "1"] = diff_of(1)
        self.assertEqual(self.go("--created", GH + "1")[1]["status"], "COMPLETE", "an ordinary diff is kept")

    def gh_diff_calls(self):
        return [c for c in self.calls if c and c[0] == "gh" and c[1:3] == ["pr", "diff"]]

    def test_preflight_refuses_before_any_raw_diff_is_fetched(self):  # KTA-149
        self.pr(GH + "1", files=2)
        key = ("github.com", "/repos/o/r/pulls/1")
        for what, files, want in (
            ("protected added", [{"filename": "0"}, {"filename": "conf/.netrc"}], "conf/.netrc"),
            ("protected renamed from", [{"filename": "0"}, {"filename": "notes.txt",
                                         "previous_filename": ".aws/credentials"}], ".aws/credentials"),
            ("incomplete", [{"filename": "0"}], "incomplete"),
            ("unnamed entry", [{"filename": "0"}, {"status": "added"}], "without a usable file name"),
        ):
            with self.subTest(what):
                self.prr.files[key] = files
                before = len(self.gh_diff_calls())
                rc, res, _ = self.go("--created", GH + "1")
                self.assertEqual((rc, res["status"]), (3, "INCOMPLETE"))
                self.assertIn(want, res["required"][-1]["reason"])
                self.assertEqual(len(self.gh_diff_calls()), before, "a raw diff was fetched")

    def test_missing_count_or_list_at_cap_is_refused(self):  # KTA-149
        self.pr(GH + "1", files=2)
        self.prr.answers["github.com", "/repos/o/r/pulls/1"].pop("changed_files")
        rc, res, _ = self.go("--created", GH + "1")
        self.assertIn("cannot be verified", res["required"][-1]["reason"])
        self.pr(GH + "2", files=2)
        with mock.patch.object(FakePrr, "GITHUB_FILES_CAP", 2):
            rc, res, _ = self.go("--created", GH + "2")
        self.assertIn("may be cut off", res["required"][-1]["reason"])

    def test_malformed_or_unlisted_diff_paths_fail_closed(self):  # KTA-149
        self.pr(GH + "1", files=1)
        for what, extra, want in (
            ("unterminated quote", b'diff --git "a/x b/x\n', "cannot be read unambiguously"),
            ("bad escape", b'diff --git "a/\\q" "b/\\q"\n', "cannot be read unambiguously"),
            ("text after quote", b'diff --git "a/x"y "b/x"\n', "cannot be read unambiguously"),
            ("no b/ path", b"diff --git a/x c/x\n", "cannot be read unambiguously"),
            ("unlisted file", b"diff --git a/zz b/zz\n--- a/zz\n+++ b/zz\n", "does not"),
            ("ambiguous split hides a credential", b"diff --git a/x b/.netrc b/x b/.netrc\n", "protected credential"),
        ):
            with self.subTest(what):
                self.diffs[GH + "1"] = diff_of(1) + extra
                rc, res, _ = self.go("--created", GH + "1")
                self.assertEqual((rc, res["status"]), (3, "INCOMPLETE"))
                self.assertNotIn("github.com+o+r+pr1-full.diff", res["members"])
                self.assertIn(want, res["required"][-1]["reason"])

    def test_rules_equal_private_tools_table_and_shared_cases(self):  # KTA-149
        table = os.path.expanduser("~/private-tools/gather-go/internal/gather/credential_paths.json")
        for cand in (os.environ.get("KTA149_CREDENTIAL_TABLE"), table):
            if cand and os.path.exists(cand):
                with open(cand) as fh:
                    want = json.load(fh)
                want.pop("_comment", None)
                if "template_suffixes" in want:  # the installed private-tools may predate KTA-149's table
                    self.assertEqual(collect.CREDENTIAL_RULES, want, cand)
                break
        here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "testdata", "credential_path_cases.tsv")
        n = 0
        with open(here) as fh:
            for line in fh:
                line = line.rstrip("\n")
                if not line or line.startswith("#"):
                    continue
                path, isdir, want = line.split("\t")
                with self.subTest(path=path):
                    self.assertEqual(collect.path_credential_category(path, isdir == "1"), None if want == "-" else want)
                n += 1
        self.assertGreaterEqual(n, 40)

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

    def snapshot(self):
        """Every file in ~/tmp as (bytes, inode, mtime)."""
        return {p.name: (p.read_bytes(), p.stat().st_ino, p.stat().st_mtime_ns)
                for p in Path(self.home, "tmp").iterdir()}

    def earlier_output(self):
        """A file already there under every name a tool would use, and unrelated ones."""
        for name in (*EXTRAS.values(), STAGE + "-session.md", "AI-229-session-bundle.md", "notes.md"):
            self.file("tmp/" + name, b"EARLIER " + name.encode())
        return self.snapshot()

    def run_with_extras(self):
        return self.go("--created", self.pr(GH + "1"), "--prgather", GH + "1", "--prdiff", GH + "1")

    def test_files_already_there_are_preserved_byte_for_byte(self):  # R2
        before = self.earlier_output()
        rc, res, _ = self.run_with_extras()
        self.assertEqual((rc, res["status"]), (0, "COMPLETE"))
        got, after = self.members(res), self.snapshot()
        after.pop(os.path.basename(res["archive"]))
        self.assertEqual(after, before)
        self.assertEqual(got["github.com+o+r+pr1-prgather.md"], b"fresh gather-AI-229-r-pr1-x.md")
        self.assertEqual(got["github.com+o+r+pr1-prdiff.diff"], b"fresh gather-AI-229-r-pr1-x.diff")
        self.assertNotIn(b"EARLIER", b"".join(got.values()))

    def test_stale_output_is_never_taken_for_new(self):  # R2
        before = self.earlier_output()
        self.gather_writes = False
        for mode, why in (("silent", "did not write exactly one new file"), ("empty", "wrote an empty file")):
            with self.subTest(mode):
                for tool in EXTRAS:
                    self.tool(tool, mode)
                rc, res, _ = self.run_with_extras()
                self.assertEqual((rc, res["status"]), (3, "INCOMPLETE"))
                lost = {x["name"]: x["reason"] for x in res["required"] if not x["collected"]}
                self.assertEqual(sorted(lost), ["AI-229-session-bundle.md", "github.com+o+r+pr1-prdiff.diff",
                                                "github.com+o+r+pr1-prgather.md"])
                self.assertIn(why, lost["github.com+o+r+pr1-prdiff.diff"])
                self.assertNotIn(b"EARLIER", b"".join(self.members(res).values()))
                os.unlink(res["archive"])
                self.assertEqual(self.snapshot(), before)

    def test_a_tool_that_cannot_be_redirected_is_not_run(self):  # R2
        before = self.earlier_output()
        for tool in EXTRAS:
            self.tool(tool, text=FAKE_TOOL.replace("OUT_DIR", "DEST"))
        rc, res, _ = self.run_with_extras()
        self.assertEqual(rc, 3)
        self.assertIn("cannot be set, so it was not run", res["required"][-1]["reason"])
        os.unlink(res["archive"])
        self.assertEqual(self.snapshot(), before)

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


class DiffTests(RunBase):
    """R1: a full diff counts only when it is whole. The patches come from the real git."""

    def git(self, *args):
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
        return REAL_RUN(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-C", self.repo, *args],
                        check=True, capture_output=True, env=env).stdout

    def git_patch(self, change, *options):
        """(diff, counts) after change(repo) on a repository with one file of each kind."""
        self.repo = Path(tempfile.mkdtemp(dir=self.home))
        self.git("init", "-q")
        text = "".join(f"{i}\n" for i in range(40))
        for name, data in (("text", text), ("two words \u00e9", "x\n"), ("moved", text + "m\n"),
                           ("edited", text + "e\n"), ("script", "s\n"), ("gone", "g\n"), ("void", "")):
            (self.repo / name).write_text(data)
        (self.repo / "bin").write_bytes(b"\0" + bytes(range(200)))
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        change(self.repo)
        self.git("add", "-A")
        diff = self.git("diff", "--cached", "-M", *options)
        counts = [x.split(b"\t")[:2] for x in self.git("diff", "--cached", "-M", "--numstat").splitlines()]
        add, gone = (sum(int(c[i]) for c in counts if c[i] != b"-") for i in (0, 1))
        return diff, {"changed_files": len(counts), "additions": add, "deletions": gone}

    CHANGES = {
        "hunks": lambda r: (r / "text").write_text((r / "text").read_text().replace("2\n", "two\n")),
        "no final newline": lambda r: (r / "text").write_text("a\nb"),
        "quoted name": lambda r: (r / "two words \u00e9").write_text("y\n"),
        "binary": lambda r: (r / "bin").write_bytes(b"\0" + bytes(range(100, 250))),
        "new binary": lambda r: (r / "bin2").write_bytes(b"\0\1\2"),
        "deleted binary": lambda r: (r / "bin").unlink(),
        "rename": lambda r: (r / "moved").rename(r / "renamed"),
        "rename and edit": lambda r: ((r / "edited").rename(r / "zz"), (r / "zz").write_text((r / "zz").read_text() + "more\n")),
        "mode only": lambda r: (r / "script").chmod(0o755),
        "mode and edit": lambda r: ((r / "script").chmod(0o755), (r / "script").write_text("t\n")),
        "new": lambda r: (r / "new").write_text("n\n"),
        "new and empty": lambda r: (r / "new").touch(),
        "deleted": lambda r: (r / "gone").unlink(),
        "deleted and empty": lambda r: (r / "void").unlink(),
    }

    def refused(self, data, counts):
        try:
            collect.check_diff(data, counts)
        except collect.ForgeError as exc:
            return str(exc)
        return None

    def test_every_kind_of_whole_patch_is_accepted_and_no_cut_is(self):
        for name, change in self.CHANGES.items():
            for options in ((), ("--binary",)):
                diff, counts = self.git_patch(change, *options)
                with self.subTest(name, options=options):
                    self.assertIsNone(self.refused(diff, counts))
                    # Every line boundary, and each place inside the first and last lines.
                    cuts = {i + 1 for i, c in enumerate(diff) if c == 10} | set(range(30)) | set(
                        range(len(diff) - 5, len(diff)))
                    whole = {len(diff), *([len(diff) - 1] if diff.endswith(b"\n\n") else [])}
                    passed = [i for i in sorted(cuts - whole) if not self.refused(diff[:i], counts)]
                    # The one exception: a last line that only says the file ends without a newline.
                    known = [diff.index(b"\\ No newline")] if name == "no final newline" else []
                    self.assertEqual(passed, known)

    def test_known_limit_binary_edit_with_mode_change(self):
        """Cut right after the mode lines, it is a valid mode-only patch and no count differs."""
        def change(repo):
            self.CHANGES["binary"](repo)
            (repo / "bin").chmod(0o755)
        diff, counts = self.git_patch(change)
        self.assertIsNone(self.refused(diff, counts))
        self.assertIsNone(self.refused(diff[:diff.index(b"index ")], counts))
        self.assertIn("lacks its content", self.refused(diff[:diff.index(b"Binary files")], counts))

    def test_all_kinds_in_one_patch(self):
        def change(repo):
            for name in ("hunks", "quoted name", "binary", "rename", "rename and edit", "mode only", "new",
                         "deleted", "deleted and empty"):
                self.CHANGES[name](repo)
        diff, counts = self.git_patch(change)
        self.assertEqual((counts["changed_files"], self.refused(diff, counts)), (9, None))
        starts = [m.start() for m in collect.re.finditer(rb"^diff --git ", diff, collect.re.M)]
        for i in starts[1:]:
            self.assertIn("files and the pull request has 9", self.refused(diff[:i], counts))

    def test_matching_headers_do_not_hide_a_truncated_patch(self):  # as the review reproduced it
        whole = diff_of(2)
        for base in (GH, GT):
            for data, why in ((whole[:-len(b"+diff --git x\n")], "not a whole patch"),
                              (whole[:-1], "cut off in its last line"),
                              (whole[:whole.rindex(b"--- a/1")], "has 2 additions"),
                              (whole.replace(b"+caf\xe9\n", b"").replace(b"+1,2", b"+1"), "additions")):
                with self.subTest(base=base, why=why):
                    url = self.pr(base + "1", files=2)
                    self.diffs[url] = data
                    self.assertEqual(len(collect.re.findall(rb"^diff --git ", data, collect.re.M)), 2)
                    rc, res, _ = self.go("--created", url)
                    self.assertEqual((rc, res["status"], res["required"][-1]["collected"]), (3, "INCOMPLETE", False))
                    self.assertFalse([n for n in res["members"] if n.endswith("full.diff")])
                    self.assertIn(why, res["required"][-1]["reason"])
                    self.assertIn(res["required"][-1]["reason"], self.members(res)["MANIFEST.md"].decode())

    def test_a_cut_between_hunks_is_found_by_the_counts(self):
        diff, counts = self.git_patch(self.CHANGES["hunks"])
        cut = diff[:diff.rindex(b"\n@@ ") + 1]
        self.assertGreater(diff.count(b"\n@@ "), 1)
        self.assertIn("additions and the pull request has", self.refused(cut, counts))
        for what in counts:  # each count is compared
            self.assertIn(what if what != "changed_files" else "files",
                          self.refused(diff, {**counts, what: counts[what] + 1}))

    def test_a_pull_request_that_changes_nothing_has_an_empty_diff(self):
        url = self.pr(GH + "1", files=0)
        self.log()
        rc, res, _ = self.go("--created", url)
        self.assertEqual((rc, self.members(res)["github.com+o+r+pr1-full.diff"]), (0, b""))

    def test_without_the_forges_counts_it_is_unverifiable(self):
        for missing in ("changed_files", "additions", "deletions"):
            with self.subTest(missing):
                rc, res, _ = self.go("--created", self.pr(GT + "1", **{missing: None}))
                self.assertEqual((rc, res["status"]), (3, "INCOMPLETE"))
                self.assertIn("cannot be verified", res["required"][-1]["reason"])

    def test_checking_changes_nothing(self):
        diff, counts = self.git_patch(self.CHANGES["hunks"])
        before = self.git("status", "--porcelain")
        here = os.getcwd()
        os.chdir(self.repo)
        self.addCleanup(os.chdir, here)
        with mock.patch.dict(os.environ, GIT_DIR=str(self.repo / ".git")):
            self.assertIsNone(self.refused(diff, counts))
        self.assertEqual(self.git("status", "--porcelain"), before)


if __name__ == "__main__":
    unittest.main()
