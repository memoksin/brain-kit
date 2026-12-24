"""Hooks (seam 5): SessionStart brief and the statusline wrapper. Truth: old bin/brief (minus Memo-only parts) + PLAN.md."""
import json
import os
import subprocess
import sys
import unittest
from datetime import datetime
from pathlib import Path

from helpers import KIT, run, temp_root

NOW = "2026-11-21T10:00:00"


class Hooks(unittest.TestCase):
    def setUp(self):
        d, base = temp_root()
        self.addCleanup(d.cleanup)
        self.base, self.root, self.home = base, base / "brain", base / "home"
        for p in ("wiki", "inbox", ".state"):
            (self.root / p).mkdir(parents=True)
        self.home.mkdir()
        (self.home / ".brain-kit.json").write_text(json.dumps({"root": str(self.root)}), encoding="utf-8")
        (self.root / "brain.json").write_text(json.dumps({"name": "Ayşe", "language": "en"}), encoding="utf-8")
        self.env = {"HOME": str(self.home), "USERPROFILE": str(self.home), "BRAIN_NOW": NOW, "BRAIN_ROOT": ""}
        self.repo = base / "Demo App"
        self.repo.mkdir()

    def ep(self, s):
        return int(datetime.fromisoformat(s).timestamp())

    def brief(self, cwd, extra=None):
        r = run("brief", env={**self.env, **(extra or {})}, stdin=json.dumps({"cwd": str(cwd)}))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_silent_before_setup(self):
        (self.home / ".brain-kit.json").unlink()
        self.assertEqual(self.brief(self.repo), "")

    def test_silent_for_headless_workers(self):
        (self.root / ".state/nightly.json").write_text(json.dumps({"last_success": 0}), encoding="utf-8")
        self.assertEqual(self.brief(self.repo, {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}), "")

    def test_late_job_warning(self):
        (self.root / ".state/nightly.json").write_text(json.dumps({"last_success": self.ep("2026-11-19T08:00:00")}), encoding="utf-8")
        out = self.brief(self.repo)
        self.assertIn("Brain nightly job last succeeded 50h ago", out)

    def test_brief_does_not_flag_deferred_pages(self):
        job = {"last_success": self.ep("2026-11-21T03:00:00"), "unmerged": 3, "merge_failed": 0}
        (self.root / ".state/nightly.json").write_text(json.dumps(job))
        out = self.brief(self.root)
        self.assertIn("3 pages pending", out)
        self.assertNotIn("tell Ayşe", out)

    def test_brain_session_gets_digest_plan_and_open_work(self):
        (self.root / ".state/nightly.json").write_text(json.dumps(
            {"last_success": self.ep("2026-11-21T03:00:00"), "sessions": 4, "items": 6, "ingested": 2, "ingest_failed": 1}), encoding="utf-8")
        (self.root / "inbox/plan.md").write_text("## 2026-11-20\n- old\n## 2026-11-21\n- today item\n## 2026-11-22\n- tomorrow item\n## 2026-11-23\n- later\n", encoding="utf-8")
        (self.root / "inbox/open.md").write_text("- [brain] 2026-11-20 Fix A :: x\n- [general] 2026-11-20 Call B :: y\n- [demo-app] 2026-11-20 Ship C :: z\n", encoding="utf-8")
        out = self.brief(self.root)
        self.assertIn("4 sessions, 6 items, 2 notes ingested, 1 failed", out)
        self.assertIn("tell Ayşe", out)
        self.assertNotIn("Memo", out)
        self.assertIn("- today item", out)
        self.assertIn("- tomorrow item", out)
        self.assertNotIn("- old", out)
        self.assertNotIn("- later", out)
        self.assertIn("Fix A", out)
        self.assertIn("Call B", out)
        self.assertNotIn("Ship C", out)

    def test_other_repo_gets_its_page_rules_and_open_work(self):
        (self.root / "inbox/open.md").write_text("- [brain] 2026-11-20 Fix A :: x\n- [demo-app] 2026-11-20 Ship C :: z\n", encoding="utf-8")
        (self.root / "wiki/me.md").write_text("---\ntype: person\n---\n# Ayşe\n\n## Rules\n- Short answers. (raw/notes/x.md)\n- In demo-app use tabs.\n\n## Projects\n- [[demo-app]]\n", encoding="utf-8")
        (self.root / "wiki/demo-app.md").write_text("---\ntype: project\n---\n# Demo App\n<!-- box:a -->\n- Uses Python 3.12. (raw/notes/y.md)\n<!-- /box -->\n", encoding="utf-8")
        out = self.brief(self.repo)
        self.assertIn("Ship C", out)
        self.assertNotIn("Fix A", out)
        rules = out[out.index("Rules"):]
        self.assertLess(rules.index("In demo-app use tabs."), rules.index("Short answers."), "rules naming the repo come first")
        self.assertNotIn("(raw/notes/x.md)", out)
        self.assertNotIn("[[demo-app]]", rules.split("Brain notes")[0], "project list is not a rule")
        self.assertIn("- Uses Python 3.12.", out)
        self.assertNotIn("<!-- box", out)
        self.assertIn("search more with brain find", out, "point at the CLI, not a script path")

    # Statusline wrapper: records limits, then shows the user's own statusline.
    def statusline(self, payload, prev=True):
        conf = {"name": "Ayşe"}
        if prev:
            conf["statusline_prev"] = f'"{sys.executable}" -c "import sys; print(\'PREV:\' + str(len(sys.stdin.read())))"'
        (self.root / "brain.json").write_text(json.dumps(conf), encoding="utf-8")
        stdin = payload if isinstance(payload, str) else json.dumps(payload)
        r = run("statusline", env=self.env, stdin=stdin)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout, stdin

    def snaps(self):
        p = self.root / ".state/limits.jsonl"
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []

    def test_statusline_records_limits_and_passes_through(self):
        payload = {"model": {"id": "x"}, "rate_limits": {"five_hour": {"used_percentage": 42, "resets_at": 1795300000},
                                                          "seven_day": {"used_percentage": 10, "resets_at": 1795900000}}}
        out, stdin = self.statusline(payload)
        self.assertEqual(out.strip(), f"PREV:{len(stdin)}")
        s = self.snaps()
        self.assertEqual(len(s), 1)
        self.assertEqual(s[0]["t"], self.ep(NOW))
        self.assertEqual(s[0]["five_hour"]["used_percentage"], 42)
        self.assertEqual(s[0]["seven_day"]["used_percentage"], 10)

    def test_statusline_throttles_to_one_snapshot_a_minute(self):
        payload = {"rate_limits": {"five_hour": {"used_percentage": 1, "resets_at": 1}}}
        self.statusline(payload)
        self.statusline(payload)
        self.assertEqual(len(self.snaps()), 1)

    def test_unconfigured_statusline_ignores_working_directory(self):
        (self.home / ".brain-kit.json").unlink()
        (self.repo / "brain.json").write_text(json.dumps({"statusline_prev": "echo unexpected"}))
        r = subprocess.run([sys.executable, str(KIT / "brain.py"), "statusline"], cwd=self.repo,
                           env={**os.environ, **self.env}, input="{}", text=True, capture_output=True)
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_statusline_without_limits_or_prev(self):
        out, _ = self.statusline({"model": {"id": "x"}}, prev=False)
        self.assertEqual(out, "")
        self.assertEqual(self.snaps(), [])

    def test_statusline_never_breaks_on_bad_input(self):
        out, _ = self.statusline("not json")
        self.assertTrue(out.startswith("PREV:"))


if __name__ == "__main__":
    unittest.main()
