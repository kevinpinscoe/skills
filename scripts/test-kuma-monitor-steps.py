#!/usr/bin/env python3
"""Skills that add an Uptime Kuma monitor follow the one procedure for it (AI-236).

Two skills carried their own copy of the sync steps, without the Parzival wrapper the sync script
needs. This scans every SKILL.md for an unwrapped sync command, and checks that both skills point
at the procedure and say who does the work.

Read-only and offline. Run: python3 scripts/test-kuma-monitor-steps.py
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROCEDURE = "~/Projects/private/observability/runbooks/uptime-kuma/ADDING-A-MONITOR.md"
SCRIPT = "sync-kuma-monitors.py"
WRAPPED = re.compile(r"parzival exec --?as ai uptime-kuma -- \S*python3? scripts/sync-kuma-monitors\.py")
STEPS = {
    "docker-create-a-self-hosted-docker-container":
        (r"^7\. \*\*Add the FQDN to Uptime Kuma", r"^## Success Criteria"),
    "app-create-new-external-webapp":
        (r"^19\. \*\*Add the site to Uptime Kuma", r"^20\. "),
}


def unwrapped(text):
    """Line numbers that name the sync script outside the wrapped command."""
    return [n for n, line in enumerate(text.splitlines(), 1) if SCRIPT in WRAPPED.sub("", line)]


class KumaMonitorSteps(unittest.TestCase):
    def step(self, skill):
        text = (ROOT / skill / "SKILL.md").read_text(encoding="utf-8")
        start, end = STEPS[skill]
        match = re.search(rf"{start}.*?(?={end})", text, re.M | re.S)
        self.assertIsNotNone(match, f"{skill}/SKILL.md has no Uptime Kuma step")
        return match.group(0)

    def test_no_skill_shows_an_unwrapped_sync_command(self):
        for path in sorted(ROOT.glob("*/SKILL.md")):
            with self.subTest(skill=path.parent.name):
                self.assertEqual(unwrapped(path.read_text(encoding="utf-8")), [])

    def test_steps_point_at_the_procedure_without_copying_it(self):
        for skill in STEPS:
            with self.subTest(skill=skill):
                step = self.step(skill)
                self.assertIn(PROCEDURE, step)
                for copied in ("--apply", "pip install", "git commit"):
                    self.assertNotIn(copied, step)

    def test_steps_say_who_does_the_work(self):
        for skill in STEPS:
            with self.subTest(skill=skill):
                step = self.step(skill)
                self.assertIn("Do this yourself; never ask Kevin", step)
                self.assertIn("get his approval before applying it", step)
                self.assertIn("If something blocks you, report", step)

    def test_check_tells_wrapped_from_unwrapped(self):
        bare = "./.venv/bin/python scripts/sync-kuma-monitors.py --apply"
        self.assertEqual(unwrapped(bare), [1])
        self.assertEqual(unwrapped("parzival exec -as ai uptime-kuma -- " + bare), [])


if __name__ == "__main__":
    unittest.main()
