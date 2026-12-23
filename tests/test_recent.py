"""Stop evidence is private, bounded and short lived."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from brainkit.recent import capture, recent, unseen


class Recent(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.project = self.base / "one" / "demo"
        self.project.mkdir(parents=True)
        self.data = dict(session_id="test", hook_event_name="Stop", cwd=str(self.project),
                         last_assistant_message="Tried A. Failed. Next use B.")

    def test_roundtrip_is_idempotent(self):
        capture(self.base, self.project, self.data)
        capture(self.base, self.project, self.data)
        self.assertEqual(recent(self.base, self.project).count("Next use B."), 1)

    def test_a_session_does_not_get_its_own_replies_back(self):
        capture(self.base, self.project, self.data)
        capture(self.base, self.project, dict(self.data, session_id="other", last_assistant_message="From another chat."))
        shown = recent(self.base, self.project, skip="test")
        self.assertIn("From another chat.", shown)
        self.assertNotIn("Next use B.", shown)
        self.assertIn("Next use B.", recent(self.base, self.project))

    def test_each_piece_is_shown_once_per_session(self):
        self.assertEqual(unseen(self.base, "s1", ["a", "b"]), ["a", "b"])
        self.assertEqual(unseen(self.base, "s1", ["b", "c"]), ["c"])
        self.assertEqual(unseen(self.base, "s2", ["b"]), ["b"])
        unseen(self.base, "s1", [], reset=True)
        self.assertEqual(unseen(self.base, "s1", ["a"]), ["a"])
        self.assertEqual(unseen(self.base, None, ["a"]), ["a"])
        self.assertEqual(unseen(self.base, None, ["a"]), ["a"])

    def test_same_basename_is_not_same_project(self):
        other = self.base / "two" / "demo"
        other.mkdir(parents=True)
        capture(self.base, self.project, self.data)
        self.assertIn("Next use B.", recent(self.base, self.project))
        self.assertEqual(recent(self.base, other), "")

    def test_expires_after_seven_days(self):
        with patch.dict("os.environ", BRAIN_NOW="2026-01-01T10:00:00"):
            capture(self.base, self.project, self.data)
        with patch.dict("os.environ", BRAIN_NOW="2026-01-08T09:59:59"):
            self.assertIn("Next use B.", recent(self.base, self.project))
        with patch.dict("os.environ", BRAIN_NOW="2026-01-08T10:00:00"):
            self.assertEqual(recent(self.base, self.project), "")

    def test_no_secret_on_disk(self):
        value = "sk-" + "x" * 36
        capture(self.base, self.project, dict(self.data, last_assistant_message="Done. key=" + value))
        self.assertIn("Done.", recent(self.base, self.project))
        for file in self.base.rglob("*"):
            if file.is_file():
                self.assertNotIn(value.encode(), file.read_bytes())

    def test_long_turn_preserves_conclusion(self):
        capture(self.base, self.project, dict(self.data, last_assistant_message="Start " + "a" * 6000 + " Final decision"))
        result = recent(self.base, self.project)
        self.assertIn("Start ", result)
        self.assertIn("Final decision", result)
        self.assertLessEqual(len(result), 1800)

    def test_malformed_message_ignored(self):
        capture(self.base, self.project, dict(self.data, last_assistant_message=["not text"]))
        self.assertEqual(recent(self.base, self.project), "")

    def test_newest_first_and_expired_file_pruned_on_write(self):
        for day in (1, 8, 9):
            with patch.dict("os.environ", BRAIN_NOW=f"2026-01-0{day}T10:00:00"):
                capture(self.base, self.project, dict(self.data, last_assistant_message=f"answer-{day}"))
                result = recent(self.base, self.project)
        self.assertLess(result.index("answer-9"), result.index("answer-8"))
        for file in self.base.rglob("*"):
            if file.is_file():
                self.assertNotIn(b"answer-1", file.read_bytes())

    def test_only_the_newest_five_replies_are_kept(self):
        for i in range(6):
            capture(self.base, self.project, dict(self.data, last_assistant_message=f"reply-{i}"))
        stored = "".join(p.read_text(encoding="utf-8") for p in self.base.rglob("*.json"))
        for text in (stored, recent(self.base, self.project)):
            self.assertEqual([i for i in range(6) if f"reply-{i}" in text], [1, 2, 3, 4, 5])

    def test_latest_decision_survives_multiple_large_answers(self):
        capture(self.base, self.project, dict(self.data, last_assistant_message="x" * 2500 + " superseded"))
        capture(self.base, self.project, dict(self.data, last_assistant_message="y" * 2500 + " new decision"))
        self.assertIn("new decision", recent(self.base, self.project))

    def test_foreign_file_survives_cleanup(self):
        folder = self.base / ".state/recent"
        folder.mkdir(parents=True)
        other = folder / "settings.json"
        other.write_text("{}")
        old = self.base / "old"
        old.mkdir()
        with patch.dict("os.environ", BRAIN_NOW="2026-01-01T10:00:00"):
            capture(self.base, old, self.data)
        self.assertEqual(len(list(folder.glob("*.json"))), 2)
        with patch.dict("os.environ", BRAIN_NOW="2026-02-01T10:00:00"):
            capture(self.base, self.project, self.data)
            self.assertIn("Next use B.", recent(self.base, self.project))
        self.assertEqual(len(list(folder.glob("*.json"))), 2)
        self.assertEqual(other.read_text(), "{}")

    def test_long_turn_keeps_mid_message_decision_and_next_action(self):
        message = "p" * 2500 + "\n- Karar: Bu modeli bırak.\nNext: measure on B.\n" + "z" * 2500
        capture(self.base, self.project, dict(self.data, last_assistant_message=message))
        out = recent(self.base, self.project)
        self.assertIn("Bu modeli bırak", out)
        self.assertIn("measure on B", out)
