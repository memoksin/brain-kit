"""Offline comparison and opt-in per-call usage."""
import json
import os
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from helpers import temp_root


class Metrics(unittest.TestCase):
    def test_compare(self):
        from brainkit.benchmark import compare
        rows = [("app", "a", 100), ("app", "b", 200), ("lib", "c", 500)]
        result = compare(rows, overhead=10, cap=600, short=300)
        self.assertEqual(set(result), {"nightly", "session", "hybrid"})
        for key, calls in (("nightly", 2), ("session", 3), ("hybrid", 2)):
            self.assertEqual(result[key]["calls"], calls)
            self.assertEqual(result[key]["input_bytes"], 800 + calls * 10)
        mixed = compare([("app", "a", 100), ("lib", "b", 100), ("app", "c", 100), ("lib", "d", 100)], 10, 600, 300)
        self.assertEqual({k: v["calls"] for k, v in mixed.items()}, {"nightly": 1, "session": 4, "hybrid": 2})
        self.assertEqual(compare([], 10, 600, 300)["nightly"]["calls"], 0)
        self.assertEqual(compare([("x", "s", 1201)], 10, 600, 300)["hybrid"]["calls"], 3)
        with self.assertRaises(ValueError):
            compare([("app", "id", -1)], 10, 600, 300)

    def test_stage(self):
        from brainkit import llm
        tmp, base = temp_root()
        self.addCleanup(tmp.cleanup)
        env = {"BRAIN_ROOT": str(base), "BRAIN_CLAUDE": str(Path(__file__).with_name("fake_claude.py")),
               "FAKE_CLAUDE_LOG": str(base / "log"), "BRAIN_PROVIDER": "claude",
               "BRAIN_CODEX": str(Path(__file__).with_name("fake_codex.py")), "FAKE_CODEX_LOG": str(base / "codex-log")}
        with patch.dict("os.environ", env), patch.object(llm, "_spent", 0):
            llm.ask("private content", stage="harvest")
        row = json.loads((base / ".state/spend.jsonl").read_text())
        self.assertEqual(row["stage"], "harvest")
        self.assertEqual(row["attempt"], 1)
        self.assertEqual(row["prompt_bytes"], 15)
        self.assertNotIn("private content", str(row))
        self.assertFalse((base / ".state/usage.jsonl").exists())

    def test_replay_scans_twice_and_queues_nothing_new(self):
        from brainkit import benchmark
        tmp, base = temp_root()
        self.addCleanup(tmp.cleanup)
        self.chat(base)
        found, scan = [], benchmark.memory.scan

        def spy(db, *args):
            scan(db, *args)
            found.append(db.execute("SELECT count(*) FROM messages WHERE status='queued'").fetchone()[0])

        with patch.object(benchmark.memory, "scan", spy), patch.object(benchmark.memory, "home", return_value=base):
            _, replay = benchmark.collect(7, datetime(2026, 12, 16))
        self.assertEqual(found, [1, 0])
        self.assertEqual(replay["repeat"], 0)

    def chat(self, base):
        path = base / ".claude/projects/-work-demo/abcd1234.jsonl"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"type": "user", "uuid": "u1", "timestamp": "2026-12-15T10:00:00.000Z", "entrypoint": "cli",
                                    "cwd": "/work/demo", "message": {"role": "user", "content": "Keep the widget"}}) + "\n")
        t = datetime(2026, 12, 15, 12).timestamp()
        os.utime(path, (t, t))

    def test_cli_separates_measured_calls_from_estimates(self):
        from helpers import run
        tmp, base = temp_root()
        self.addCleanup(tmp.cleanup)
        (base / ".state").mkdir()
        (base / ".state/spend.jsonl").write_text(json.dumps({
            "t": 1797292800, "stage": "repair", "attempt": 2, "input": 200, "ok": False}))
        journal = base / "inbox/journal"
        journal.mkdir(parents=True)
        (journal / "2026-12-15.md").write_text("Private finding")
        env = dict(HOME=str(base), USERPROFILE=str(base), BRAIN_NOW="2026-12-16T00:00:00")
        self.chat(base)
        fake = Path(__file__).parent
        env.update(BRAIN_CLAUDE=str(fake / "fake_claude.py"), BRAIN_CODEX=str(fake / "fake_codex.py"),
                   FAKE_CLAUDE_LOG=str(base / "calls"), FAKE_CODEX_LOG=str(base / "calls"))
        result = run("benchmark", "--decision", "found=private finding", root=base, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("private finding", result.stdout.lower())
        self.assertNotIn("keep the widget", result.stdout.lower())
        self.assertFalse((base / "calls").exists(), "no model runs")
        report = json.loads(result.stdout)
        self.assertTrue(report["recall"]["found"])
        self.assertEqual(report["observed"]["repair"]["retries"], 1)
        self.assertEqual(report["observed"]["repair"]["input"], 200)
        self.assertEqual(report["compare"]["nightly"]["calls"], 1)
        self.assertEqual((report["replay"]["fragments"], report["replay"]["calls"]), (1, 1))
        self.assertEqual((report["replay"]["unassigned"], report["replay"]["repeat"]), (0, 0))
        self.assertEqual(run("benchmark", "--cap", "0", root=base, env=env).returncode, 2)
