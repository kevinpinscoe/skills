#!/usr/bin/env python3
"""Tests for the menu table in daily-today's SKILL.md (AI-231).

Offline: reads SKILL.md only. Run from the daily-today directory:

    python3 -m unittest discover -s tests -v
"""

import re
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / "SKILL.md"
MAX_OPTIONS = 4  # AskUserQuestion's limit; it adds "Other" itself


def section(text):
    return text.split("## How to ask: menus", 1)[1].split("\n## ", 1)[0]


def menus(text):
    """Return {question: [options]} from the section's table."""
    rows = [[c.strip() for c in line.strip("|").split("|")]
            for line in section(text).splitlines() if line.startswith("|")]
    return {q: [o.strip() for o in opts.split(" / ")] for q, _step, opts in rows[2:]}


class MenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = SKILL.read_text(encoding="utf-8")
        cls.menus = menus(cls.text)

    def test_each_menu_fits_the_tool(self):
        self.assertGreaterEqual(len(self.menus), 12)
        for question, options in self.menus.items():
            with self.subTest(question):
                self.assertGreaterEqual(len(options), 2)
                self.assertLessEqual(len(options), MAX_OPTIONS)
                self.assertEqual(len(options), len(set(options)))

    def test_every_local_change_choice_is_available(self):
        rows = [o for q, o in self.menus.items() if q.startswith("Local change")]
        self.assertEqual(len(rows), 2)
        for options in rows:
            for choice in ("View diff", "Restore", "Skip"):
                self.assertIn(choice, options)
        offered = {o for options in rows for o in options}
        self.assertIn("Commit and push", offered)
        self.assertIn("Commit, rebase and push", offered)

    def test_protected_change_offers_nothing_that_changes_it(self):
        self.assertEqual(self.menus["Protected change"],
                         ["View diff", "Route to change workflow", "Skip"])

    def test_stash_is_never_an_option(self):
        for question, options in self.menus.items():
            self.assertNotIn("stash", " ".join(options).lower(), question)

    def test_text_fallback_is_documented(self):
        self.assertRegex(section(self.text), r"menu is not available")
        for line in (r"Local change <n> .*: commit-and-push, restore, view diff, rebase or skip",
                     r"Protected change <n> .*: view diff, route to change workflow or skip",
                     r"Remote changes: merge, rebase, view diff or skip"):
            self.assertTrue(re.search(line, self.text), line)


if __name__ == "__main__":
    unittest.main()
