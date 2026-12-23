"""`brain limits on|off`: one switch for the nightly budget and waiting rules."""
import json
import unittest

from helpers import run, temp_root


class Limits(unittest.TestCase):
    def setUp(self):
        d, self.root = temp_root()
        self.addCleanup(d.cleanup)
        self.file = self.root / "brain.json"
        self.file.write_text(json.dumps({"name": "Ada", "llm": ["codex"]}), encoding="utf-8")

    def test_switch_keeps_other_settings(self):
        self.assertEqual(run("limits", root=self.root).stdout.strip(), "nightly limits: on")
        self.assertEqual(run("limits", "off", root=self.root).stdout.strip(), "nightly limits: off")
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8")),
                         {"name": "Ada", "llm": ["codex"], "nightly_limits": False})
        self.assertEqual(run("limits", root=self.root).stdout.strip(), "nightly limits: off")
        self.assertEqual(run("limits", "on", root=self.root).stdout.strip(), "nightly limits: on")
        self.assertIs(json.loads(self.file.read_text(encoding="utf-8"))["nightly_limits"], True)

    def test_unknown_word_changes_nothing(self):
        before = self.file.read_text(encoding="utf-8")
        self.assertEqual(run("limits", "maybe", root=self.root).returncode, 2)
        self.assertEqual(self.file.read_text(encoding="utf-8"), before)

    def test_dry_run_shows_the_cap_state(self):
        env = {"HOME": str(self.root / "home"), "USERPROFILE": str(self.root / "home")}
        self.assertRegex(run("nightly", "--dry-run", root=self.root, env=env).stdout, r"cap: \d+ units")
        run("limits", "off", root=self.root)
        self.assertIn("cap: off", run("nightly", "--dry-run", root=self.root, env=env).stdout)


if __name__ == "__main__":
    unittest.main()
