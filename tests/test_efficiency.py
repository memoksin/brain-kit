"""Offline cost and recall contracts at the public Brain Kit entry points."""
import json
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
                dict(t=1, input=900), dict(t="invalid", input=42)]
        log = self.base / ".state/spend.jsonl"
        log.write_text("\n".join(map(json.dumps, rows)) + "\n{")
        result = run("benchmark", "--observed-only", root=self.base, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertNotIn("replay", report)
        self.assertNotIn("private", result.stdout)
        self.assertEqual(report["observed"]["ingest"]["successful_prompt_bytes"], 120)
        self.assertEqual(report["totals"], dict(calls=2, failures=1, retries=1, input=43, output=5,
                                                units=0, cache_read=11, successful_prompt_bytes=120))
