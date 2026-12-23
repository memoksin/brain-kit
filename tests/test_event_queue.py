"""Private queue safety, idempotence and recovery."""
import json
import os
import subprocess
import unittest
from datetime import datetime
from unittest.mock import patch

from brainkit import memory, nightly
from helpers import temp_root


class Queue(unittest.TestCase):
    def setUp(self):
        tmp, self.base = temp_root()
        self.addCleanup(tmp.cleanup)
        ctx = memory.database(self.base)
        self.db = ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)
        self.out = self.base / "export"
        self.t = int(datetime(2026, 11, 20, 12).timestamp())

    def rows(self):
        return self.db.execute("SELECT id,body,status FROM messages ORDER BY rowid").fetchall()

    def queue(self, body, sid="abcdef01", stamp=None):
        row = dict(type="user", timestamp=memory.utc(stamp or self.t), message=dict(content=body))
        memory.enqueue(self.db, "demo", sid, self.t, [row], "", "9999", set())

    def test_fragment_identity_and_dry_run(self):
        text = "".join(f"İş😀{i} " for i in range(9000))  # no repeats: a fragment fits one packet only
        self.queue(text)
        self.queue(text)
        self.assertEqual("".join(r[1] for r in self.rows()), "USER: " + text)
        with memory.database(self.base, True) as copy:
            memory.packets(copy, self.out, self.t + 1, 30000)
        packets = [p.read_text(encoding="utf-8") for p in self.out.glob("*.txt")]
        self.assertGreater(len(packets), 1)
        self.assertTrue(all(len(p.encode()) <= 30000 for p in packets))
        for _, body, _ in self.rows():
            self.assertEqual(sum(body in p for p in packets), 1)
        self.assertEqual(self.db.execute("SELECT count(packet) FROM messages").fetchone()[0], 0)

    def test_stop_cutoff_and_idempotence(self):
        path = self.base / ".codex/sessions/rollout-demo.jsonl"
        path.parent.mkdir(parents=True)
        meta = dict(type="session_meta", payload=dict(id="demo", cwd="/work/demo"))
        msg = dict(type="response_item", timestamp=memory.utc(self.t),
                   payload=dict(type="message", role="user", content=[dict(type="input_text", text="Choice")]))
        path.write_text(json.dumps(meta) + "\n" + json.dumps(msg))
        payload = dict(session_id="demo", transcript_path=str(path), cwd="/work/demo")
        with patch("brainkit.memory.home", return_value=self.base):
            memory.capture(self.base, dict(payload, session_id="wrong"))
            memory.capture(self.base, dict(payload, cwd="/work/other"))
            self.assertFalse(self.rows())
            memory.capture(self.base, payload)
            memory.capture(self.base, payload)
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(memory.packets(self.db, self.out, self.t, 30000), 0)
        self.assertEqual(memory.packets(self.db, self.out, self.t + 1, 30000), 1)

    def test_database_is_private(self):
        path = self.base / ".state/memory.sqlite3"
        if os.name == "nt":  # no mode bits: the ACL inherited from the user profile must not name everyone
            for sid in ("*S-1-1-0", "*S-1-5-11", "*S-1-5-32-545"):  # Everyone, Authenticated Users, Users
                acl = subprocess.run(["icacls", str(path), "/findsid", sid], capture_output=True, text=True, check=True).stdout
                self.assertNotIn(path.name, acl)
        else:
            self.assertEqual(path.stat().st_mode & 0o077, 0)

    def test_crash_replay(self):
        self.queue("one")
        memory.packets(self.db, self.out, self.t + 1, 30000)
        path = next(self.out.glob("*.txt"))
        answer = ("DONE harvest: 1 items from 1 files\n### Choice\n- kind: decision\n"
                  f"- source: {path.name} (2026-11-20)\n- confidence: high\n- Keep one.")
        with patch.object(nightly, "today", return_value="2026-11-20"), patch.object(nightly.llm, "ask", return_value=answer) as ask:
            text, done, _, _ = nightly.harvest(self.base, self.out, list(nightly.batches(self.out)),
                                                "Test", lambda: None, self.db)
            with memory.database(self.base) as reopened:  # a second connection sees committed rows only
                self.assertEqual(reopened.execute("SELECT count(*) FROM reports").fetchone()[0], 1)
            self.queue("two", sid="abcdef01-extra")
            memory.packets(self.db, self.out, self.t + 1, 30000)
            self.assertEqual(len(list(self.out.glob("*.txt"))), 2)
            with patch.object(memory, "store_facts", side_effect=RuntimeError("power loss")):
                with self.assertRaises(RuntimeError):
                    nightly.publish(self.base, self.out, self.db, "2026-11-20", text, done)
            nightly.recover(self.base, self.out, self.db)
            self.assertEqual(ask.call_count, 1)
        self.assertEqual(len(list((self.base / "raw/notes").glob("*.md"))), 1)
        self.assertEqual((self.base / "inbox/journal/2026-11-20.md").read_text().count("### Choice"), 1)
        self.assertEqual([r[1:] for r in self.rows()], [(None, "done"), ("USER: two", "queued")])
        self.assertEqual(self.db.execute("SELECT count(*) FROM reports").fetchone()[0], 0)

    def test_distinct_messages_and_replay(self):
        self.queue("confirmed", stamp=self.t)
        self.queue("confirmed", stamp=self.t + 1)
        self.queue("confirmed", stamp=self.t)
        self.assertEqual(len(self.rows()), 2)
