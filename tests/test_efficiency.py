"""Offline cost and recall contracts at the public Brain Kit entry points."""
import io
import json
from contextlib import redirect_stdout
from unittest.mock import patch
import unittest
from pathlib import Path

from helpers import run, temp_root

HERE = Path(__file__).resolve().parent


class Efficiency(unittest.TestCase):
    def setUp(self):
        tmp, self.base = temp_root()
        self.addCleanup(tmp.cleanup)
        for folder in (".state", "wiki", "raw"):
            (self.base / folder).mkdir()
        self.env = dict(HOME=str(self.base), USERPROFILE=str(self.base), BRAIN_NOW="2026-12-16T00:00:00",
                        BRAIN_QMD=str(HERE / "fake_qmd.py"), FAKE_QMD_LOG=str(self.base / "qmd.log"))

    def test_observed_only_counts_tokens_and_successful_prompt_bytes_without_replay(self):
        rows = [dict(t=1797292800, stage="ingest", input=40, output=5, cache_read=11, attempt=2,
                     prompt_bytes=120, ok=True, text="private"),
                dict(t=1797292800, stage="ingest", input=3, prompt_bytes=120, ok=False),
                dict(t=1797292800, stage="harvest", input=0, output=0, ok=False),
                dict(t=1797292800, stage="harvest", input=70, output=9, units=115, prompt_bytes=211, ok=True),
                dict(t=1, input=900), dict(t="invalid", input=42)]
        log = self.base / ".state/spend.jsonl"
        log.write_text("\n".join(map(json.dumps, rows)) + "\n{")
        result = run("benchmark", "--observed-only", root=self.base, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertNotIn("replay", report)
        self.assertNotIn("private", result.stdout)
        self.assertEqual(report["observed"]["ingest"]["successful_prompt_bytes"], 120)
        self.assertEqual(report["observed"]["harvest"]["failures"], 1)
        self.assertEqual(report["totals"], dict(calls=4, failures=2, retries=1, input=113, output=14,
                                                units=115, cache_read=11, successful_prompt_bytes=331))

    def test_observed_only_never_opens_replay_or_journal_readers(self):
        from brainkit import benchmark
        with (patch.dict("os.environ", BRAIN_ROOT=str(self.base)), redirect_stdout(io.StringIO()),
              patch.object(benchmark, "collect", side_effect=AssertionError("session replay")),
              patch.object(benchmark, "recall", side_effect=AssertionError("journal read"))):
            self.assertEqual(benchmark.main(["--observed-only"]), 0)
