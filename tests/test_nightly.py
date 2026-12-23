"""Daily job end to end with fake claude and qmd. Truth: old bin/nightly + PLAN.md (light mode, lock, notify)."""
import json
from contextlib import closing
import os
import re
import sqlite3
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

    def ledger(self):
        with closing(sqlite3.connect(self.root / ".state/memory.sqlite3")) as db:
            return dict(db.execute("SELECT packet,status FROM messages"))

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

    def test_bad_report_is_repaired_not_resent(self):
        # A malformed report costs one small repair call, never a second pass over the session text.
        self.session()
        self.reply({"Harvest the inlined session files": "Here you go:\n### Widgets need Windows\n- kind: lesson\n",
                    "Repair the harvest report": REPORT, "Write the summary": DIGEST,
                    "Make the wiki patch": json.dumps(PATCH)})
        r = self.nightly()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sum("Harvest the inlined" in p for p in self.prompts()), 1, "no resend")
        repair = [p for p in self.prompts() if "Repair the harvest report" in p]
        self.assertEqual(len(repair), 1)
        self.assertIn("Here you go:", repair[0])
        self.assertNotIn("Widget'lar Windows'ta", repair[0], "the session text is not sent again")
        self.assertIn("### Widgets need Windows", (self.root / "inbox/journal/2026-11-21.md").read_text(encoding="utf-8"))

    def test_unrepairable_batch_waits_as_pending(self):
        self.session()
        self.reply({"Harvest the inlined session files": "### only one\n- no DONE line\n",
                    "Repair the harvest report": "still not a report"})
        r = self.nightly()
        self.assertNotEqual(r.returncode, 0, "no batch succeeded")
        self.assertNotIn("last_success", self.state())
        self.assertFalse((self.root / "inbox/journal").exists() and any((self.root / "inbox/journal").iterdir()))
        self.assertFalse((self.root / ".state/nightly.lock").exists())
        self.assertEqual(sum("Harvest the inlined" in p for p in self.prompts()), 1)
        self.assertTrue((self.root / ".patches/nightly/pending" / TXT).is_file(), "kept for the next run")
        self.assertTrue(any(self.root.glob(".patches/nightly/2*/batch-1.bad.md")), "bad reply kept for diagnosis")
        self.assertTrue(self.notes.is_file(), "the user is told")

    def test_pending_session_is_harvested_by_the_next_run(self):
        self.session()
        self.reply({"Harvest the inlined session files": "nope", "Repair the harvest report": "nope"})
        self.nightly()
        self.reply({"Harvest the inlined session files": REPORT, "Write the summary": DIGEST,
                    "Make the wiki patch": json.dumps(PATCH)})
        self.env["BRAIN_NOW"] = "2026-11-21T16:00:00"
        before = len(self.prompts())
        r = self.nightly()
        self.assertEqual(r.returncode, 0, r.stderr)
        harvest = [p for p in self.prompts()[before:] if "Harvest the inlined" in p]
        self.assertEqual(len(harvest), 1)
        self.assertEqual(harvest[0].count("Widget'lar Windows'ta"), 1, "pending and rescanned copies are not doubled")
        self.assertFalse((self.root / ".patches/nightly/pending" / TXT).exists())
        self.assertEqual(self.state().get("pending", 0), 0)

    def test_session_failing_twice_is_quarantined(self):
        self.session()
        self.reply({"Harvest the inlined session files": "nope", "Repair the harvest report": "nope"})
        self.nightly()
        self.env["BRAIN_NOW"] = "2026-11-21T16:00:00"
        r = self.nightly()
        self.assertFalse((self.root / ".patches/nightly/pending" / TXT).exists())
        self.assertIn(TXT, r.stderr)
        self.assertIn("Widget", (self.root / ".patches/nightly/errors" / TXT).read_text(encoding="utf-8"))
        self.env["BRAIN_NOW"] = "2026-11-21T17:00:00"
        before = len(self.prompts())
        self.assertEqual(self.nightly().returncode, 0)
        self.assertEqual(self.ledger(), {TXT: "error"})
        self.assertTrue((self.root / ".patches/nightly/errors" / TXT).exists())
        self.assertEqual(len(self.prompts()), before)
        self.reply({"Harvest the inlined session files": REPORT, "Write the summary": DIGEST,
                    "Make the wiki patch": json.dumps(PATCH)})
        self.assertIn("batches: 1", self.nightly("--retry-errors", "--dry-run").stdout)
        self.assertEqual(len(self.prompts()), before)
        self.assertTrue((self.root / ".patches/nightly/errors" / TXT).exists())
        self.assertEqual(self.ledger(), {TXT: "error"})
        self.conf({"name": "Ayşe", "language": "en", "nightly_units_per_pct": 10})  # too small to harvest: the text must survive
        self.assertEqual(self.nightly("--retry-errors").returncode, 0)
        self.assertEqual(len(self.prompts()), before)
        self.assertIn("Widget'lar", (self.root / ".patches/nightly/pending" / TXT).read_text(encoding="utf-8"))
        self.assertEqual(self.ledger(), {TXT: "queued"})
        self.conf({"name": "Ayşe", "language": "en"})
        self.env["BRAIN_NOW"] = "2026-11-21T22:00:00"
        self.assertEqual(self.nightly().returncode, 0)
        self.assertFalse((self.root / ".patches/nightly/errors" / TXT).exists())
        self.assertTrue(any("Widget'lar" in p for p in self.prompts()[before:]))
        with closing(sqlite3.connect(self.root / ".state/memory.sqlite3")) as db:
            self.assertEqual(db.execute("SELECT packet,status,body FROM messages").fetchall(), [(TXT, "done", None)])

    def test_run_after_a_crash_publishes_the_saved_report_without_a_second_harvest(self):
        self.session()
        journal = self.root / "inbox/journal"
        journal.write_text("in the way", encoding="utf-8")  # publishing fails after the harvest reply is saved
        self.assertNotEqual(self.nightly().returncode, 0)
        self.assertEqual(self.ledger(), {TXT: "queued"})
        journal.unlink()
        self.env["BRAIN_NOW"] = "2026-11-21T16:00:00"
        r = self.nightly()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sum("Harvest the inlined" in p for p in self.prompts()), 1)
        self.assertEqual((journal / "2026-11-21.md").read_text(encoding="utf-8").count("### Widgets need Windows"), 1)
        self.assertEqual(len(list((self.root / "raw/notes").glob("*.md"))), 1)
        self.assertEqual(self.ledger(), {TXT: "done"})

    def test_pending_older_than_a_week_is_dropped(self):
        old = self.root / ".patches/nightly/pending/2026-11-10-Developer-old-aaaa1111.txt"
        old.parent.mkdir(parents=True)
        old.write_text("# old | 2026-11-10 | aaaa1111\n# \n\nUSER: eski iş\n", encoding="utf-8")
        self.session()
        r = self.nightly()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(any("eski iş" in p for p in self.prompts()))
        self.assertFalse(old.exists())
        self.assertTrue((old.parent.parent / "errors" / old.name).exists())

    # Budget: a run stops before it passes its cap and resumes in a later window.
    def test_partial_run_defers_due_exam(self):
        self.session()
        self.conf({"name": "Test", "language": "en", "nightly_units_per_pct": 10})
        (self.root / "index.md").write_text("- [[atlas]]: quota policy\n", encoding="utf-8")
        (self.root / "wiki/atlas.md").write_text("- Approved.\n", encoding="utf-8")
        suite = self.root / ".state/exam.jsonl"
        suite.parent.mkdir(exist_ok=True)
        suite.write_text(json.dumps(dict(prompt="quota policy", page="atlas", contains="Approved.")))
        result = self.nightly()
        self.assertEqual(result.returncode, 0, result.stderr)
        state = self.state()
        self.assertTrue(state["partial"])
        self.assertNotIn("exam_at", state)
        self.assertNotIn("exam", state)
        for digest in (self.root / "inbox/digest").glob("*.md"):
            self.assertNotIn("Memory exam", digest.read_text(encoding="utf-8"))

        self.conf({"name": "Test", "language": "en"})
        self.env["BRAIN_NOW"] = "2026-11-21T16:00:00"
        resumed = self.nightly()
        self.assertEqual(resumed.returncode, 0, resumed.stderr)
        state = self.state()
        self.assertFalse(state["partial"])
        self.assertEqual(state["exam"]["passed"], 1)
        self.assertEqual(state["exam_at"], int(datetime.fromisoformat(self.env["BRAIN_NOW"]).timestamp()))

    def test_budget_stops_the_run_and_keeps_the_rest_pending(self):
        self.session()
        self.conf({"name": "Ayşe", "language": "en", "nightly_units_per_pct": 10})
        r = self.nightly()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(any("Harvest the inlined" in p for p in self.prompts()))
        s = self.state()
        self.assertTrue(s["partial"])
        self.assertEqual(s["pending"], 1)
        self.assertEqual(s["last_start"], int(datetime.fromisoformat(NOW).timestamp()))
        self.assertTrue((self.root / ".patches/nightly/pending" / TXT).is_file())
        self.conf({"name": "Ayşe", "language": "en"})
        self.env["BRAIN_NOW"] = "2026-11-21T16:00:00"
        self.assertEqual(self.nightly().returncode, 0)
        self.assertTrue(any("Widget'lar Windows'ta" in p for p in self.prompts()))

    def test_limits_off_harvests_past_the_budget_that_stops_a_limited_run(self):
        self.session()
        tiny = {"name": "Ayşe", "language": "en", "nightly_units_per_pct": 10}
        self.conf(tiny)
        self.assertEqual(self.nightly().returncode, 0)
        self.assertEqual((self.state()["partial"], self.state()["pending"], self.prompts()), (True, 1, []))
        self.conf({**tiny, "nightly_limits": False})
        self.env["BRAIN_NOW"] = "2026-11-21T16:00:00"
        self.assertEqual(self.nightly().returncode, 0)
        self.assertEqual((self.state()["partial"], self.state()["pending"], self.state()["items"]), (False, 0, 1))

    def test_harvest_is_cheap(self):
        self.session()
        (self.root / "inbox/open.md").write_text(
            "- [demo] 2026-11-20 Fix the widget :: long private detail about the widget fix\n", encoding="utf-8")
        self.nightly()
        calls = [json.loads(l) for l in self.calls.read_text(encoding="utf-8").splitlines()]
        harvest = next(c for c in calls if "Harvest the inlined" in c["stdin"])
        argv = harvest["argv"]
        pairs = {argv[i]: argv[i + 1] for i in range(len(argv) - 1) if argv[i].startswith("--")}
        self.assertEqual(pairs["--tools"], "", "files are inlined, so no tool turns")
        self.assertEqual(pairs["--model"], "haiku")
        self.assertIn("Fix the widget", harvest["stdin"])
        self.assertNotIn("long private detail", harvest["stdin"], "open work goes in as titles only")

    def test_harvest_model_from_conf(self):
        self.session()
        self.conf({"name": "Ayşe", "language": "en", "harvest_model": "sonnet"})
        self.nightly()
        calls = [json.loads(l) for l in self.calls.read_text(encoding="utf-8").splitlines()]
        argv = next(c for c in calls if "Harvest the inlined" in c["stdin"])["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], "sonnet")

    def test_codex_harvest_double_checks_every_kind(self):
        self.session()
        self.conf({"name": "Ayşe", "language": "en", "llm": ["codex"], "harvest_model": "sonnet", "ingest_model": "opus"})
        log = self.root.parent / "codex.jsonl"
        self.env.update(BRAIN_CODEX=str(HERE / "fake_codex.py"), FAKE_CODEX_LOG=str(log), FAKE_CODEX_REPLY=REPORT)
        models = self.home / ".codex/models_cache.json"
        models.parent.mkdir(parents=True, exist_ok=True)
        models.write_text(json.dumps({"models": [{"slug": f"gpt-9-{t}", "visibility": "list"} for t in ("sol", "luna", "astra")]}))
        self.nightly()
        calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        harvest = next(c for c in calls if "Harvest the inlined" in c["stdin"])
        for part in ("kind by kind", "each choice with its reason", "each gotcha with its cause", "each stated preference",
                     "each unfinished task", "each finished `open.md` line"):
            self.assertIn(part, harvest["stdin"])
        ingest = next(c for c in calls if "Make the wiki patch" in c["stdin"])
        self.assertEqual([c["argv"][c["argv"].index("-m") + 1] for c in (harvest, ingest)], ["gpt-9-sol", "gpt-9-astra"])
        self.assertIn("medium", " ".join(harvest["argv"]))
        self.assertFalse(self.calls.exists(), "Claude is not called")

    def test_unaccounted_session_is_not_marked_done(self):
        self.session()
        self.reply({"Harvest the inlined session files": "DONE harvest: 0 items from 1 files"})
        self.assertNotEqual(self.nightly().returncode, 0)
        self.assertTrue((self.root / ".patches/nightly/pending" / TXT).exists())
        with closing(sqlite3.connect(self.root / ".state/memory.sqlite3")) as db:
            status, body = db.execute("SELECT status,body FROM messages WHERE packet=?", (TXT,)).fetchone()
        self.assertEqual(status, "queued")
        self.assertIn("Widget'lar", body)

    def test_lookalike_filename_does_not_acknowledge_the_packet(self):
        self.session()
        self.reply({"Harvest the inlined session files": REPORT.replace(TXT, "x-" + TXT)})
        self.assertNotEqual(self.nightly().returncode, 0)
        self.assertEqual(self.ledger(), {TXT: "queued"})

    def test_batch_with_one_uncited_packet_is_not_acknowledged(self):
        self.session()
        first = next(self.home.rglob("*.jsonl"))
        second = first.with_name("ffff5678-0000-0000-0000-000000000002.jsonl")
        second.write_text(first.read_text(encoding="utf-8").replace('"u1"', '"u2"'), encoding="utf-8")
        t = datetime.fromisoformat(NOW).timestamp() - 7200
        os.utime(second, (t, t))
        self.assertNotEqual(self.nightly().returncode, 0)  # REPORT cites the first packet only
        self.assertEqual(self.ledger(), {TXT: "queued", TXT.replace("abcd1234", "ffff5678"): "queued"})

    def test_last_thirty_minutes_wait_for_the_next_run(self):
        self.session()
        path = next(self.home.rglob("*.jsonl"))
        row = json.loads(path.read_text(encoding="utf-8"))
        with path.open("a", encoding="utf-8") as f:
            for minutes, text in ((31, "OLD ENOUGH"), (29, "TOO FRESH")):
                t = datetime.fromisoformat(NOW) - timedelta(minutes=minutes)
                row.update(uuid=text, timestamp=t.astimezone(timezone.utc).isoformat(), message={"role": "user", "content": text})
                f.write(json.dumps(row) + "\n")
        os.utime(path, (t.timestamp(), t.timestamp()))
        self.assertEqual(self.nightly().returncode, 0)
        self.env.update(BRAIN_NOW="2026-11-21T15:00:00", FAKE_EMPTY_PACKETS="1")
        self.assertEqual(self.nightly().returncode, 0)
        calls = [p for p in self.prompts() if "Harvest the inlined" in p]
        self.assertEqual([(c.count("OLD ENOUGH"), c.count("TOO FRESH")) for c in calls], [(1, 0), (0, 1)])

    def test_stop_capture_and_scan_harvest_a_message_once(self):
        self.session()
        work = self.root.parent / "work"
        work.mkdir()
        self.conf({"name": "Ayşe", "language": "en", "context_roots": [str(work)]})
        lock = self.root / ".state/nightly.lock"
        lock.parent.mkdir(exist_ok=True)
        lock.touch()  # the gate captures but does not start a run
        os.utime(lock, (datetime.fromisoformat(NOW).timestamp(),) * 2)
        path = next(self.home.rglob("*.jsonl"))
        stat, row = path.stat(), json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({**row, "cwd": str(work)}) + "\n", encoding="utf-8")
        os.utime(path, (stat.st_atime, stat.st_mtime))
        payload = dict(hook_event_name="Stop", session_id=SID, cwd=str(work), last_assistant_message="Done.", transcript_path=str(path))
        r = run("gate", root=self.root, env=self.env, stdin=json.dumps(payload))
        self.assertIn("skip running", r.stdout)
        self.assertEqual(len(self.ledger()), 1, "Stop queued it")
        t = datetime.fromisoformat(NOW) - timedelta(hours=1)
        row.update(uuid="u2", timestamp=t.astimezone(timezone.utc).isoformat(), message={"role": "user", "content": "AFTER STOP"})
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        os.utime(path, (t.timestamp(), t.timestamp()))
        lock.unlink()
        self.env["FAKE_EMPTY_PACKETS"] = "1"
        self.assertEqual(self.nightly().returncode, 0)
        harvest = "".join(p for p in self.prompts() if "Harvest the inlined" in p)
        self.assertEqual((harvest.count("Widget'lar"), harvest.count("AFTER STOP")), (1, 1))

    def test_first_queue_run_starts_at_the_old_checkpoint(self):
        self.session()
        path = next(self.home.rglob("*.jsonl"))
        row = json.loads(path.read_text(encoding="utf-8"))
        t = datetime.fromisoformat(NOW) - timedelta(hours=5)
        row.update(uuid="old", timestamp=t.astimezone(timezone.utc).isoformat(), message={"role": "user", "content": "ALREADY HARVESTED"})
        stat = path.stat()
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        os.utime(path, (stat.st_atime, stat.st_mtime))
        (self.root / ".state").mkdir(exist_ok=True)
        (self.root / ".state/nightly.json").write_text(json.dumps({"last_success": int(t.timestamp()) + 7200}), encoding="utf-8")
        self.assertEqual(self.nightly().returncode, 0)
        harvest = next(p for p in self.prompts() if "Harvest the inlined" in p)
        self.assertIn("Widget'lar", harvest)
        self.assertNotIn("ALREADY HARVESTED", harvest)

    def test_long_session_is_split_losslessly(self):
        t = datetime.fromisoformat(NOW) - timedelta(hours=2)
        ts = t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        p = self.home / ".claude/projects/-Users-ayse-Developer-demo" / f"{SID}.jsonl"
        p.parent.mkdir(parents=True)
        rows = [{"type": "user", "uuid": f"u{i}", "timestamp": ts, "entrypoint": "cli",
                 "message": {"role": "user", "content": f"soru {i} " + "ğüşıöç" * 230}} for i in range(60)]
        rows.append({"type": "user", "uuid": "last", "timestamp": ts, "entrypoint": "cli",
                     "message": {"role": "user", "content": "SON KARAR: widget kalsın"}})
        p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        os.utime(p, (t.timestamp(), t.timestamp()))
        self.env["FAKE_EMPTY_PACKETS"] = "1"
        result = self.nightly()
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = [p for p in self.prompts() if "Harvest the inlined" in p]
        self.assertGreater(len(calls), 1)
        for call in calls:
            sizes = [len(text.encode("utf-8")) for name, text in re.findall(
                r'<file path="([^"]+)">\n(.*?)\n</file>', call, re.S) if name.endswith(".txt")]
            self.assertTrue(sizes)
            self.assertLessEqual(max(sizes), 30_000)
            self.assertLessEqual(sum(sizes), 60_000)
        harvest = "".join(calls)
        for i in range(60):
            self.assertEqual(harvest.count(f"soru {i} "), 1)
        self.assertEqual(harvest.count("ğüşıöç" * 230), 60)
        self.assertIn("SON KARAR: widget kalsın", harvest)
        self.assertLess(harvest.index("soru 0 "), harvest.index("SON KARAR:"))
        self.assertNotIn("bytes cut", harvest)

    def test_resume_replay_and_structured_evidence(self):
        self.session()
        self.assertEqual(self.nightly().returncode, 0)
        self.env["BRAIN_NOW"] = "2026-11-21T13:00:00"
        self.env["FAKE_EMPTY_PACKETS"] = "1"
        path = next(self.home.rglob("*.jsonl"))
        row = json.loads(path.read_text(encoding="utf-8"))
        t = datetime.fromisoformat(NOW) + timedelta(hours=1)
        row.update(type="assistant", uuid="a1", timestamp=t.astimezone(timezone.utc).isoformat(),
                   message={"role": "assistant", "content": "ü" * 2000 + "MIDDLE" + "ş" * 2000})
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
            # Written late: its own time is well before the first run's scan.
            late = datetime.fromisoformat(NOW) - timedelta(hours=30)
            row.update(uuid="a0", timestamp=late.astimezone(timezone.utc).isoformat(), message={"role": "assistant", "content": "LATE ARRIVAL"})
            f.write(json.dumps(row) + "\n")
        os.utime(path, (t.timestamp(), t.timestamp()))
        self.assertEqual(self.nightly().returncode, 0)
        calls = [p for p in self.prompts() if "Harvest the inlined" in p]
        self.assertEqual(len(calls), 2)
        self.assertNotIn("Widget'lar", calls[1])
        self.assertIn("MIDDLE", calls[1])
        self.assertEqual([c.count("LATE ARRIVAL") for c in calls], [0, 1])
        with closing(sqlite3.connect(self.root / ".state/memory.sqlite3")) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM messages WHERE status='done'").fetchone()[0], 3)
            sources = json.loads(db.execute("SELECT sources FROM facts WHERE kind='lesson'").fetchone()[0])
            packets = {}
            for packet, key in db.execute("SELECT packet,id FROM messages"):
                packets.setdefault(packet, []).append(key)
            self.assertEqual(list(sources), [TXT])
            for packet, keys in sources.items():
                self.assertEqual(sorted(keys), sorted(packets[packet]))
        stages = {json.loads(line)["stage"] for line in (self.root / ".state/spend.jsonl").read_text().splitlines()}
        self.assertTrue({"harvest", "digest", "ingest"} <= stages)

    def test_newest_sessions_go_first(self):
        from unittest import mock
        from brainkit import nightly
        d = self.root / "texts"
        d.mkdir()
        for name in ("2026-11-19-a-1.txt", "2026-11-21-c-3.txt", "2026-11-20-b-2.txt"):
            (d / name).write_text("USER: " + "y" * 100 + "\n", encoding="utf-8")
        with mock.patch.object(nightly, "BATCH_BYTES", 150):
            order = [p.name for batch, _ in nightly.batches(d) for p in batch]
        self.assertEqual(order, ["2026-11-21-c-3.txt", "2026-11-20-b-2.txt", "2026-11-19-a-1.txt"])

    def test_run_learns_the_plan_size_and_quiet_hours(self):
        self.session()
        seq = self.root.parent / "limits.json"
        seq.write_text(json.dumps([{"five_hour": {"utilization": u, "resetsAt": 1795000000}} for u in (0.10, 0.12, 0.15)]),
                       encoding="utf-8")
        self.env["FAKE_CLAUDE_LIMITS_SEQ"] = str(seq)
        # Busy at 02:00, 03:00 and 08:00 local on earlier days: the quiet hours must move off the default.
        busy = self.home / ".claude/projects/-Users-ayse-Developer-busy" / "bbbb0000-0000-0000-0000-000000000002.jsonl"
        busy.parent.mkdir(parents=True)
        rows = []
        for day in (2, 3, 4):
            for hour in (2, 3, 8):
                local = datetime.fromisoformat(NOW).replace(hour=hour) - timedelta(days=day)
                ts = local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
                rows.append({"type": "assistant", "uuid": f"a{day}{hour}", "timestamp": ts,
                             "message": {"role": "assistant", "model": "claude-sonnet-5-5", "content": "ok",
                                         "usage": {"input_tokens": 5000, "output_tokens": 500}}})
        busy.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        r = self.nightly()
        self.assertEqual(r.returncode, 0, r.stderr)
        samples = json.loads((self.root / ".state/calibration.json").read_text(encoding="utf-8"))["claude"]
        self.assertEqual(len(samples), 1)
        self.assertGreater(samples[0], 0)
        quiet = self.state()["quiet_hours"]
        self.assertEqual(len(quiet), 5)
        for hour in (2, 3, 8):
            self.assertNotIn(hour, quiet, f"{hour}:00 was busy")
        self.assertTrue(all(0 <= h < 24 for h in quiet))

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
        self.reply({"Harvest the inlined session files": "DONE harvest: 3 items from 1 files\n",
                    "Repair the harvest report": "DONE harvest: 3 items from 1 files\n"})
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

    def test_consolidation_once_per_page_after_four_notes(self):
        for i in range(4):
            path = self.root / "raw/notes" / f"2026-11-2{i}-nightly-app.md"
            path.write_text("# Note", encoding="utf-8")
        self.reply({"Make the wiki patch": json.dumps(PATCH),
                    "Arrange the items": json.dumps({"sections": [{"items": [1, 2, 3, 4]}]})})
        r = self.nightly()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.state()["ingested"], 4)
        self.assertEqual(sum("Arrange the items" in p for p in self.prompts()), 2)
        for slug in ("widget", "src-nightly-demo"):
            body = (self.root / f"wiki/{slug}.md").read_text(encoding="utf-8")
            self.assertNotIn("<!-- box:", body)
            for i in range(4):
                self.assertIn(f"2026-11-2{i}-nightly-app.md", body)

    def test_consolidation_budget_only_alerts_on_real_errors(self):
        self.conf({"nightly_units_per_pct": 1})
        page = "---\ntype: project\n---\n# Page\n<!-- box:a -->\n- One.\n<!-- box:b -->\n- Two.\n"
        (self.root / "wiki/wait.md").write_text(page)
        result = self.nightly()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.notes.exists())
        self.assertTrue(self.state()["partial"])
        self.assertEqual(self.state()["unmerged"], 1)
        self.assertEqual(self.state()["merge_failed"], 0)

        (self.root / "wiki/broken.md").write_text(page.replace("# Page", ""))
        self.env["BRAIN_NOW"] = "2026-11-21T16:00:00"
        result = self.nightly()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.state()["merge_failed"], 1)
        self.assertEqual(self.state()["unmerged"], 2)
        self.assertIn("1 wiki sayfası", self.notes.read_text(encoding="utf-8"))
        log = (self.root / ".state/ingest.log").read_text()
        self.assertIn("FAIL broken", log)
        self.assertNotIn("FAIL wait", log)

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
        self.assertRegex(r.stdout, r"estimate: [0-9]+ units")
        self.assertRegex(r.stdout, r"cap: [0-9]+ units")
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
