"""Daily job end to end with fake claude and qmd. Truth: old bin/nightly + PLAN.md (light mode, lock, notify)."""
import json
import os
import subprocess
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from helpers import run, temp_root

HERE = Path(__file__).resolve().parent
NOW = "2026-11-21T10:00:00"
SID = "abcd1234-0000-0000-0000-000000000001"
TXT = "2026-11-21-Developer-demo-abcd1234.txt"
REPORT = (f"DONE harvest: 1 items from 1 files\n\n### Widgets need Windows\n- kind: lesson\n- source: {TXT} (2026-11-21)\n"
          "- confidence: high\n- Widgets run on Windows.\n")
PATCH = {"takeaways": ["t"], "pages": [
    {"slug": "src-nightly-demo", "type": "source", "title": "Nightly demo", "index_line": "Nightly note.", "claims": ["About [[widget]]."]},
    {"slug": "widget", "type": "tool", "title": "Widget", "index_line": "A widget.", "claims": ["Widgets run on Windows."]}]}
DIGEST = "**Learned**\n- Widgets run on Windows."


class Nightly(unittest.TestCase):
    def setUp(self):
        d, base = temp_root()
        self.addCleanup(d.cleanup)
        self.root, self.home = base / "brain", base / "home"
        for p in ("wiki", "raw/notes", "inbox"):
            (self.root / p).mkdir(parents=True)
        (self.root / "index.md").write_text("# Index\n", encoding="utf-8")
        (self.root / "log.md").write_text("# Log\n", encoding="utf-8")
        self.conf({"name": "Ayşe", "language": "en"})
        self.calls, self.replies, self.notes = base / "claude.jsonl", base / "replies.json", base / "notify.log"
        self.reply({"Harvest the inlined session files": REPORT, "Write the summary": DIGEST,
                    "Make the wiki patch": json.dumps(PATCH)})
        self.env = {"HOME": str(self.home), "USERPROFILE": str(self.home), "BRAIN_NOW": NOW,
                    "BRAIN_CLAUDE": str(HERE / "fake_claude.py"), "FAKE_CLAUDE_LOG": str(self.calls),
                    "FAKE_CLAUDE_REPLIES": str(self.replies), "BRAIN_QMD": str(HERE / "fake_qmd.py"),
                    "FAKE_QMD_LOG": str(base / "qmd.jsonl"), "BRAIN_NOTIFY_LOG": str(self.notes),
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}

    def conf(self, c):
        (self.root / "brain.json").write_text(json.dumps(c), encoding="utf-8")

    def reply(self, m):
        self.replies.write_text(json.dumps(m), encoding="utf-8")

    def session(self):
        t = datetime.fromisoformat(NOW) - timedelta(hours=2)
        ts = t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        p = self.home / ".claude/projects/-Users-ayse-Developer-demo" / f"{SID}.jsonl"
        p.parent.mkdir(parents=True)
        p.write_text(json.dumps({"type": "user", "uuid": "u1", "timestamp": ts, "entrypoint": "cli", "cwd": "/nonexistent/demo_app",
                                 "message": {"role": "user", "content": "Widget'lar Windows'ta çalışıyor mu?"}}) + "\n", encoding="utf-8")
        os.utime(p, (t.timestamp(), t.timestamp()))

    def prompts(self):
        return [json.loads(l)["stdin"] for l in self.calls.read_text(encoding="utf-8").splitlines()] if self.calls.exists() else []

    def state(self):
        return json.loads((self.root / ".state/nightly.json").read_text(encoding="utf-8"))

    def nightly(self, *args):
        return run("nightly", *args, root=self.root, env=self.env)

    def test_full_run(self):
        self.session()
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        r = self.nightly()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("### Widgets need Windows", (self.root / "inbox/journal/2026-11-21.md").read_text(encoding="utf-8"))
        self.assertTrue((self.root / "raw/notes/2026-11-21-nightly-demo-app.md").is_file())
        self.assertIn("ingest | raw/notes/2026-11-21-nightly-demo-app.md", (self.root / "log.md").read_text(encoding="utf-8"))
        self.assertTrue((self.root / "wiki/widget.md").is_file())
        self.assertIn(DIGEST, (self.root / "inbox/digest/2026-11-21.md").read_text(encoding="utf-8"))
        s = self.state()
        self.assertEqual(s["last_success"], int(datetime.fromisoformat(NOW).timestamp()))
        self.assertEqual((s["sessions"], s["items"], s["ingested"], s["ingest_failed"]), (1, 1, 1, 0))
        self.assertFalse((self.root / ".state/nightly.lock").exists())
        self.assertFalse(self.notes.exists(), "no alert on a good run")
        harvest = next(p for p in self.prompts() if "Harvest the inlined session files" in p)
        self.assertIn("Ayşe", harvest)
        self.assertNotIn("Memo", harvest)
        self.assertIn(f'{TXT}">', harvest, "session file is inlined")
        digest = next(p for p in self.prompts() if "Write the summary" in p)
        self.assertIn("English", digest)
        log = subprocess.run(["git", "-C", str(self.root), "log", "--oneline"], capture_output=True, text=True).stdout
        self.assertGreaterEqual(len(log.splitlines()), 1)
        dirty = subprocess.run(["git", "-C", str(self.root), "status", "--porcelain", "wiki", "inbox", "raw"],
                               capture_output=True, text=True).stdout
        self.assertEqual(dirty, "", "job output is committed")

    def test_works_without_git(self):
        self.session()
        r = self.nightly()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.state()["items"], 1)

    def test_bad_report_fails_without_side_effects(self):
        self.session()
        self.reply({"Harvest the inlined session files": "### only one\n- no DONE line\n"})
        r = self.nightly()
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((self.root / "inbox/journal").exists() and any((self.root / "inbox/journal").iterdir()))
        self.assertNotIn("last_success", self.state())
        self.assertFalse((self.root / ".state/nightly.lock").exists())
        self.assertEqual(sum("Harvest the inlined" in p for p in self.prompts()), 2, "one retry")
        self.assertTrue(self.notes.is_file(), "the user is told")

    def test_miscounted_header_is_normalized(self):
        self.session()
        self.reply({"Harvest the inlined session files": REPORT.replace("DONE harvest: 1 items", "DONE harvest: 13 items"),
                    "Write the summary": DIGEST, "Make the wiki patch": json.dumps(PATCH)})
        r = self.nightly()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sum("Harvest the inlined" in p for p in self.prompts()), 1, "no retry on a miscount")
        self.assertIn("DONE harvest: 1 items", (self.root / "inbox/journal/2026-11-21.md").read_text(encoding="utf-8"))

    def test_claimed_items_without_blocks_fail(self):
        self.session()
        self.reply({"Harvest the inlined session files": "DONE harvest: 3 items from 1 files\n"})
        self.assertNotEqual(self.nightly().returncode, 0)

    def test_failed_run_records_attempt_and_success_clears_it(self):
        self.session()
        self.reply({"Harvest the inlined session files": ""})
        self.assertNotEqual(self.nightly().returncode, 0)
        self.assertEqual(self.state()["last_failed"], int(datetime.fromisoformat(NOW).timestamp()))
        self.reply({"Harvest the inlined session files": REPORT, "Write the summary": DIGEST,
                    "Make the wiki patch": json.dumps(PATCH)})
        self.assertEqual(self.nightly().returncode, 0)
        self.assertNotIn("last_failed", self.state())

    def test_quiet_day(self):
        r = self.nightly()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.prompts(), [])
        self.assertEqual((self.state()["sessions"], self.state()["items"]), (0, 0))

    def test_light_mode_defers_extra_ingests(self):
        for n in ("2026-11-19-nightly-a.md", "2026-11-20-nightly-b.md"):
            (self.root / "raw/notes" / n).write_text("# Note\nWidgets run on Windows.\n", encoding="utf-8")
        self.conf({"name": "Ayşe", "language": "en", "light_ingest": 1})
        r = self.nightly("--mode", "light")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.state()["ingested"], 1)
        log = (self.root / "log.md").read_text(encoding="utf-8")
        self.assertIn("ingest | raw/notes/2026-11-19-nightly-a.md", log, "oldest first")
        self.assertNotIn("2026-11-20-nightly-b.md", log, "waits for the next run")

    def test_dry_run_calls_no_model(self):
        self.session()
        r = self.nightly("--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("sessions: 1, batches: 1", r.stdout)
        self.assertEqual(self.prompts(), [])
        self.assertFalse((self.root / ".state/nightly.json").exists())

    def test_old_journals_and_digests_expire(self):
        for p in ("inbox/journal/2026-10-01.md", "inbox/digest/2026-10-01.md", "inbox/journal/2026-11-01.md"):
            (self.root / p).parent.mkdir(parents=True, exist_ok=True)
            (self.root / p).write_text("x\n", encoding="utf-8")
        self.nightly()
        self.assertFalse((self.root / "inbox/journal/2026-10-01.md").exists())
        self.assertFalse((self.root / "inbox/digest/2026-10-01.md").exists())
        self.assertTrue((self.root / "inbox/journal/2026-11-01.md").exists())

    def test_held_lock_blocks_a_second_run(self):
        (self.root / ".state").mkdir()
        (self.root / ".state/nightly.lock").write_text("1", encoding="utf-8")
        r = self.nightly()
        self.assertEqual(r.returncode, 0)
        self.assertIn("running", r.stdout + r.stderr)
        self.assertFalse((self.root / ".state/nightly.json").exists())


if __name__ == "__main__":
    unittest.main()
