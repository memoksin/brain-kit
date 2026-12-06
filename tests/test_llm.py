"""LLM boundary (seam 4): `brain llm` must call claude the cheap way cw does. Truth: cw's call (PLAN.md "LLM calls")."""
import json
import unittest
from pathlib import Path

from helpers import run, temp_root

FAKE = str(Path(__file__).resolve().parent / "fake_claude.py")


class Llm(unittest.TestCase):
    def setUp(self):
        d, self.root = temp_root()
        self.addCleanup(d.cleanup)
        self.log = self.root / "calls.jsonl"
        (self.root / "note.md").write_text("Not içeriği ğüş\n", encoding="utf-8")
        self.env = {"BRAIN_CLAUDE": FAKE, "FAKE_CLAUDE_LOG": str(self.log), "FAKE_CLAUDE_REPLY": "cevap: tamam",
                    "CLAUDECODE": "1", "CLAUDE_CODE_ENTRYPOINT": "cli", "CLAUDE_CODE_SESSION_ID": "parent"}

    def call(self, *args, env=None, stdin="Summarize the file."):
        r = run("llm", *args, root=self.root, env={**self.env, **(env or {})}, stdin=stdin)
        calls = [json.loads(l) for l in self.log.read_text(encoding="utf-8").splitlines()] if self.log.exists() else []
        return r, calls

    def test_cheap_headless_call(self):
        r, calls = self.call("--model", "sonnet", "--effort", "medium", "-f", "note.md")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(calls), 1)
        a = calls[0]["argv"]
        for flag in ("-p", "--safe-mode", "--verbose"):
            self.assertIn(flag, a)
        pairs = {a[i]: a[i + 1] for i in range(len(a) - 1) if a[i].startswith("--")}
        self.assertEqual(pairs["--model"], "sonnet")
        self.assertEqual(pairs["--effort"], "medium")
        self.assertEqual(pairs["--output-format"], "stream-json")
        self.assertEqual(pairs["--permission-mode"], "dontAsk")
        self.assertEqual(pairs["--tools"], "Read")
        self.assertTrue(0 < len(pairs["--system-prompt"]) < 2000, "short role prompt replaces the default one")
        settings = json.loads(pairs["--settings"])
        self.assertTrue(any(d.startswith("Read(") for d in settings["permissions"]["deny"]), "secret paths denied")

    def test_parent_session_env_is_scrubbed(self):
        _, calls = self.call("-f", "note.md")
        env = calls[0]["env"]
        for k in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID"):
            self.assertNotIn(k, env)

    def test_files_inlined_after_task(self):
        _, calls = self.call("-f", "note.md")
        s = calls[0]["stdin"]
        self.assertTrue(s.startswith("Summarize the file."), s)
        self.assertIn('<file path="note.md">\nNot içeriği ğüş\n', s)
        self.assertIn("</file>", s)

    def test_prints_result_text(self):
        r, _ = self.call()
        self.assertEqual(r.stdout.strip(), "cevap: tamam")

    def test_error_result_fails(self):
        r, _ = self.call(env={"FAKE_CLAUDE_FAIL": "1"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("error_during_execution", r.stderr)
        self.assertEqual(r.stdout.strip(), "")

    def test_missing_file_fails_before_any_call(self):
        r, calls = self.call("-f", "nope.md")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(calls, [])

    def test_usage_logged_only_with_analytics_consent(self):
        self.call()
        self.assertFalse((self.root / ".state" / "usage.jsonl").exists())
        (self.root / "brain.json").write_text(json.dumps({"analytics": True}), encoding="utf-8")
        self.call("--model", "haiku")
        rows = [json.loads(l) for l in (self.root / ".state" / "usage.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["source"], "brain")
        self.assertEqual(rows[0]["model"], "haiku")
        self.assertEqual((rows[0]["input"], rows[0]["output"], rows[0]["cache_read"]), (150, 20, 3000))


if __name__ == "__main__":
    unittest.main()
