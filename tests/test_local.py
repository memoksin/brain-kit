"""Existing brains: a custom profile page and local extension scripts (bin/local/*.py) in the data repo. Truth: PLAN.md."""
import json
import sys
import unittest
from pathlib import Path

from helpers import run, temp_root

HERE = Path(__file__).resolve().parent


class Local(unittest.TestCase):
    def setUp(self):
        d, base = temp_root()
        self.addCleanup(d.cleanup)
        self.home, self.root = base / "home", base / "brain"
        (self.root / "wiki").mkdir(parents=True)
        self.home.mkdir()
        (self.root / "AGENTS.md").write_text("# my schema\n", encoding="utf-8")
        (self.root / "index.md").write_text("# Index\n- [[memo]]: Memo's profile.\n", encoding="utf-8")
        (self.root / "wiki/memo.md").write_text("---\ntype: person\n---\n# Memo\n\n## Rules\n- Answer in Turkish.\n", encoding="utf-8")
        (self.root / "brain.json").write_text(json.dumps({"name": "Memo", "language": "tr", "profile": "memo"}), encoding="utf-8")
        self.env = {"HOME": str(self.home), "USERPROFILE": str(self.home), "BRAIN_ROOT": "", "BRAIN_NOW": "2026-11-21T10:00:00",
                    "BRAIN_QMD": str(HERE / "fake_qmd.py"), "FAKE_QMD_LOG": str(base / "q.jsonl"),
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}

    def setup_(self):
        f = self.home / "a.json"
        f.write_text(json.dumps({"name": "Memo", "language": "tr", "folder": str(self.root), "agents": [{"name": "claude-code", "plan": "pro"}],
                                 "subscriptions": [], "analytics": True, "statusline": False}), encoding="utf-8")
        r = run("setup", "--answers", str(f), env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_setup_respects_existing_profile_and_schema(self):
        self.setup_()
        self.assertFalse((self.root / "wiki/me.md").exists())
        self.assertFalse((self.root / "CLAUDE.md").exists(), "AGENTS.md already holds the schema")
        self.assertNotIn("[[me]]", (self.root / "index.md").read_text(encoding="utf-8"))
        self.assertIn("Answer in Turkish.", (self.root / "wiki/memo.md").read_text(encoding="utf-8"))
        self.assertEqual(json.loads((self.root / "brain.json").read_text(encoding="utf-8"))["profile"], "memo")

    def test_brief_reads_rules_from_the_profile_page(self):
        (self.home / ".brain-kit.json").write_text(json.dumps({"root": str(self.root)}), encoding="utf-8")
        other = self.root.parent / "proj"
        other.mkdir()
        r = run("brief", env=self.env, stdin=json.dumps({"cwd": str(other)}))
        self.assertIn("Answer in Turkish.", r.stdout)

    def test_brief_runs_local_extension(self):
        (self.home / ".brain-kit.json").write_text(json.dumps({"root": str(self.root)}), encoding="utf-8")
        (self.root / "bin/local").mkdir(parents=True)
        (self.root / "bin/local/brief.py").write_text(
            "import json, sys\nprint('LOCAL cwd=' + json.load(sys.stdin)['cwd'][-4:])\n", encoding="utf-8")
        other = self.root.parent / "proj"
        other.mkdir()
        r = run("brief", env=self.env, stdin=json.dumps({"cwd": str(other)}))
        self.assertIn("LOCAL cwd=proj", r.stdout)

    def test_broken_local_extension_does_not_break_brief(self):
        (self.home / ".brain-kit.json").write_text(json.dumps({"root": str(self.root)}), encoding="utf-8")
        (self.root / "bin/local").mkdir(parents=True)
        (self.root / "bin/local/brief.py").write_text("raise SystemExit(3)\n", encoding="utf-8")
        r = run("brief", env=self.env, stdin=json.dumps({"cwd": str(self.root.parent)}))
        self.assertEqual(r.returncode, 0)

    def test_nightly_appends_local_extension_to_digest(self):
        (self.root / "bin/local").mkdir(parents=True)
        (self.root / "bin/local/nightly.py").write_text("print('**Local**\\n- plugin is fresh')\n", encoding="utf-8")
        (self.root / "log.md").write_text("# Log\n", encoding="utf-8")
        r = run("nightly", root=self.root, env={**self.env, "BRAIN_NOTIFY_LOG": str(self.home / "n.log")})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("- plugin is fresh", (self.root / "inbox/digest/2026-11-21.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
