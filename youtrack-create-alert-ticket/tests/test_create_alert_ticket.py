#!/usr/bin/env python3
"""Harness for create_alert_ticket.py's read-back verification (AI-170)
and the ticket's working rules (AI-173).

Runs the real script end to end against a fake YouTrack served on 127.0.0.1,
which stores each created issue faithfully or damages it in a chosen way.
Python standard library only; never contacts a real YouTrack.

    python3 -m unittest discover -s youtrack-create-alert-ticket/tests -v
"""

import io
import json
import os
import subprocess
import sys
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
SCRIPT = os.path.join(SKILL_DIR, "create_alert_ticket.py")
sys.path.insert(0, SKILL_DIR)
import create_alert_ticket as cat  # noqa: E402

ALERT = (
    "[12/4/26 6:05 PM] fedora_kevin_workstation: [RESOLVED]\n"
    "\n"
    "Alert: FLDW Backup Source Warning\n"
    "Severity: warning\n"
    "[12/5/26 5:00 AM] fedora_kevin_workstation: 🔴 parzival policy integrity: stanza count dropped\n"
    "echo 65 > /home/kinscoe/.local/state/x.count"
)


class FakeYouTrack(BaseHTTPRequestHandler):
    """Minimal YouTrack: just the calls create_alert_ticket.py makes."""

    mode = "exact"      # exact | truncate | drop_block | summary | read_error | crlf
    issues = {}

    def log_message(self, *args):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/admin/projects":
            return self._send(200, [{"id": "0-46", "shortName": "PR", "name": "Problem reports",
                                     "archived": False}])
        if path == "/api/issues":
            return self._send(200, [])  # no sample issue: stock field fallback
        if path == "/api/users":
            return self._send(200, [{"id": "2-2", "login": "Claude_Code", "fullName": "Claude"}])
        if path.startswith("/api/issues/"):
            if self.mode == "read_error":
                return self._send(500, {"error": "server error"})
            key = path.rsplit("/", 1)[1]
            return self._send(200, self.issues[key])
        return self._send(404, {"error": "unknown path " + path})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        desc, summary = body["description"], body["summary"]
        if self.mode == "truncate":
            desc = desc[:40]
        elif self.mode == "drop_block":
            desc = desc.split(cat.REQUIRED_WORK_HEADING)[0]
        elif self.mode == "summary":
            summary = summary + " (edited)"
        elif self.mode == "crlf":
            desc = desc.replace("\n", "\r\n") + "\n\n"
        key = f"PR-{len(self.issues) + 1}"
        self.issues[key] = {"idReadable": key, "summary": summary, "description": desc}
        return self._send(200, {"id": "2-999", "idReadable": key})


class Harness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeYouTrack)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def run_script(self, mode, alert=ALERT):
        """Run the real script as a subprocess, pasting the alert then END."""
        FakeYouTrack.mode = mode
        env = dict(os.environ, YOUTRACK_TOKEN="test-token", YOUTRACK_BASE_URL=self.base)
        proc = subprocess.run([sys.executable, "-I", SCRIPT], input=alert + "\nEND\n",
                              capture_output=True, text=True, env=env, timeout=30)
        return proc.returncode, proc.stdout, proc.stderr

    def test_exact_store_is_verified(self):
        rc, out, err = self.run_script("exact")
        self.assertEqual(rc, 0, err)
        self.assertIn("CREATED: PR-", out)
        self.assertIn("VERIFIED: PR-", out)
        self.assertIn("5 alert lines", out)
        stored = list(FakeYouTrack.issues.values())[-1]["description"]
        self.assertIn(ALERT, stored)
        self.assertIn(cat.REQUIRED_WORK_HEADING, stored)

    def test_filed_description_carries_working_rules(self):
        """AI-173: the description YouTrack stores tells the agent how to work it."""
        rc, out, err = self.run_script("exact")
        self.assertEqual(rc, 0, err)
        stored = list(FakeYouTrack.issues.values())[-1]["description"]
        for rule in cat.PR_RULES:
            self.assertIn(rule, stored)
        # Each requirement, by substance, so a rewording cannot drop one silently.
        for phrase in (
            "GET /api/issues/<KEY>?fields=description",     # 1. full description read
            "inventory every pasted alert",
            "`yt-issue get` does not return the description",
            "**Explain every alert**",                       # 2. per-alert explanation
            "including the YouTrack issue that resolved it",
            "checked against live state",
            "the system is not broken with evidence",        # 3. evidence for "not broken"
            "`~/evidence/<KEY>/",
            "**Log all of it in this ticket.**",             # 4. logged in the issue
            "A chat summary does not count.",
            "Never close this ticket without Kevin's explicit permission",  # 5. no closure
            "treat anything ambiguous as no",
        ):
            self.assertIn(phrase, stored, phrase)

    def test_crlf_and_trailing_whitespace_still_verified(self):
        rc, out, err = self.run_script("crlf")
        self.assertEqual(rc, 0, err)
        self.assertIn("VERIFIED", out)

    def test_truncated_description_not_verified(self):
        rc, out, err = self.run_script("truncate")
        self.assertEqual(rc, cat.EXIT_NOT_VERIFIED)
        self.assertIn("CREATED: PR-", out)
        self.assertIn("NOT VERIFIED", err)
        self.assertIn("description differs", err)
        self.assertIn("Do NOT delete the original alert messages", err)

    def test_missing_instruction_block_not_verified(self):
        rc, _, err = self.run_script("drop_block")
        self.assertEqual(rc, cat.EXIT_NOT_VERIFIED)
        self.assertIn("block is missing", err)

    def test_summary_mismatch_not_verified(self):
        rc, _, err = self.run_script("summary")
        self.assertEqual(rc, cat.EXIT_NOT_VERIFIED)
        self.assertIn("summary differs", err)

    def test_failed_read_not_verified(self):
        rc, out, err = self.run_script("read_error")
        self.assertEqual(rc, cat.EXIT_NOT_VERIFIED)
        self.assertIn("CREATED: PR-", out)
        self.assertIn("-> 500", err)
        self.assertIn("Do NOT delete", err)

    def test_empty_paste_creates_nothing(self):
        before = len(FakeYouTrack.issues)
        rc, _, err = self.run_script("exact", alert="   ")
        self.assertEqual(rc, 1)
        self.assertIn("no alert text", err)
        self.assertEqual(len(FakeYouTrack.issues), before)


class Units(unittest.TestCase):
    def test_description_layout(self):
        d = cat.build_description(ALERT)
        self.assertTrue(d.startswith(cat.DESCRIPTION_PREFIX + "\n\n" + ALERT + "\n\n"))
        self.assertTrue(d.rstrip().endswith("tracked remediation."))

    def test_skill_md_rules_match_required_work(self):
        """AI-173: SKILL.md and REQUIRED_WORK carry the five rules worded the same."""
        with open(os.path.join(SKILL_DIR, "SKILL.md"), encoding="utf-8") as fh:
            skill_md = fh.read()
        self.assertEqual(len(cat.PR_RULES), 5)
        for rule in cat.PR_RULES:
            self.assertIn(rule, skill_md)
            self.assertIn(rule, cat.REQUIRED_WORK)

    def test_empty_description_reported(self):
        p = cat.verify_issue({"summary": "s", "description": None}, "s", "x", "x")
        self.assertTrue(any("empty" in x for x in p))


if __name__ == "__main__":
    unittest.main()
