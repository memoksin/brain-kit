"""Weekly usage advice in the digest (PLAN.md analytics): once per 7 days, only with consent."""
import json
import unittest
from pathlib import Path

from helpers import run, temp_root

HERE = Path(__file__).resolve().parent


class Weekly(unittest.TestCase):
    def setUp(self):
        d, base = temp_root()
        self.addCleanup(d.cleanup)
        self.root, self.home = base / "brain", base / "home"
        for p in ("wiki", "raw/notes", "inbox"):
            (self.root / p).mkdir(parents=True)
        (self.root / "index.md").write_text("# Index\n", encoding="utf-8")
        (self.root / "log.md").write_text("# Log\n", encoding="utf-8")
        self.home.mkdir()
        self.log = base / "claude.jsonl"
        self.env = {"HOME": str(self.home), "USERPROFILE": str(self.home), "BRAIN_CLAUDE": str(HERE / "fake_claude.py"),
                    "FAKE_CLAUDE_LOG": str(self.log), "FAKE_CLAUDE_REPLY": "- Your Pro plan fits.",
                    "BRAIN_QMD": str(HERE / "fake_qmd.py"), "FAKE_QMD_LOG": str(base / "q.jsonl"),
                    "BRAIN_NOTIFY_LOG": str(base / "n.log")}

    def conf(self, analytics):
        (self.root / "brain.json").write_text(json.dumps({"name": "Ayşe", "language": "en", "analytics": analytics,
                                                          "plans": {"claude-code": "pro"}}), encoding="utf-8")

    def nightly(self, now):
        r = run("nightly", root=self.root, env={**self.env, "BRAIN_NOW": now})
        self.assertEqual(r.returncode, 0, r.stderr)

    def digest(self, day):
        p = self.root / "inbox/digest" / f"{day}.md"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def test_advice_once_a_week(self):
        self.conf(True)
        self.nightly("2026-11-21T10:00:00")
        self.assertIn("- Your Pro plan fits.", self.digest("2026-11-21"))
        self.nightly("2026-11-25T10:00:00")
        self.assertNotIn("Your Pro plan fits", self.digest("2026-11-25"))
        self.nightly("2026-11-28T10:00:00")
        self.assertIn("- Your Pro plan fits.", self.digest("2026-11-28"))

    def test_no_advice_without_consent(self):
        self.conf(False)
        self.nightly("2026-11-21T10:00:00")
        self.assertNotIn("Pro plan", self.digest("2026-11-21"))
        self.assertFalse(self.log.exists())


if __name__ == "__main__":
    unittest.main()
