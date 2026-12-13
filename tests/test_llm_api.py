"""LLM boundary with the `api` provider: Claude through an Anthropic API key, tried before the plans when listed first."""
import json
import unittest
from pathlib import Path

from helpers import run, temp_root

HERE = Path(__file__).resolve().parent


def rows(path):
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


class LlmApi(unittest.TestCase):
    def setUp(self):
        d, self.root = temp_root()
        self.addCleanup(d.cleanup)
        self.home = self.root / "home"
        self.home.mkdir()
        self.claude_log, self.codex_log = self.root / "claude.jsonl", self.root / "codex.jsonl"
        self.env = {"HOME": str(self.home), "USERPROFILE": str(self.home), "ANTHROPIC_API_KEY": "",
                    "BRAIN_API_KEY": "sk-test-key",
                    "BRAIN_CLAUDE": str(HERE / "fake_claude.py"), "FAKE_CLAUDE_LOG": str(self.claude_log),
                    "FAKE_CLAUDE_REPLY": "from claude",
                    "BRAIN_CODEX": str(HERE / "fake_codex.py"), "FAKE_CODEX_LOG": str(self.codex_log),
                    "FAKE_CODEX_REPLY": "from codex"}

    def conf(self, **values):
        (self.root / "brain.json").write_text(json.dumps(values), encoding="utf-8")

    def call(self, env=None):
        return run("llm", root=self.root, env={**self.env, **(env or {})}, stdin="Summarize.")

    def test_api_runs_claude_cli_with_the_key(self):
        self.conf(llm=["api", "claude", "codex"])
        r = self.call()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "from claude")
        calls = rows(self.claude_log)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["env"].get("ANTHROPIC_API_KEY"), "sk-test-key")
        self.assertEqual(rows(self.codex_log), [])

    def test_claude_plan_never_gets_the_key(self):
        self.conf(llm=["claude", "api"])
        r = self.call(env={"ANTHROPIC_API_KEY": "sk-from-shell"})
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = rows(self.claude_log)
        self.assertEqual(len(calls), 1)
        self.assertNotIn("ANTHROPIC_API_KEY", calls[0]["env"])

    def test_no_key_skips_api(self):
        self.conf(llm=["api", "codex"])
        r = self.call(env={"BRAIN_API_KEY": ""})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "from codex")
        self.assertEqual(rows(self.claude_log), [])

    def test_shell_anthropic_key_counts_as_api_key(self):
        self.conf(llm=["api"])
        r = self.call(env={"BRAIN_API_KEY": "", "ANTHROPIC_API_KEY": "sk-from-shell"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(rows(self.claude_log)[0]["env"].get("ANTHROPIC_API_KEY"), "sk-from-shell")

    def test_out_of_credit_falls_back_to_plan(self):
        self.conf(llm=["api", "claude", "codex"])
        r = self.call(env={"FAKE_CLAUDE_FAIL_WITH_KEY": "1",
                           "FAKE_CLAUDE_FAIL_TEXT": "Credit balance is too low to access the Anthropic API."})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "from claude")
        calls = rows(self.claude_log)
        self.assertEqual(len(calls), 2)
        self.assertNotIn("ANTHROPIC_API_KEY", calls[1]["env"])

    def test_other_api_error_does_not_fall_back(self):
        self.conf(llm=["api", "claude"])
        r = self.call(env={"FAKE_CLAUDE_FAIL_WITH_KEY": "1", "FAKE_CLAUDE_FAIL_TEXT": "overloaded"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("api", r.stderr)
        self.assertEqual(len(rows(self.claude_log)), 1)
        self.assertNotIn("sk-test-key", r.stdout + r.stderr)

    def test_usage_limit_on_api_falls_back(self):
        self.conf(llm=["api", "claude"])
        r = self.call(env={"FAKE_CLAUDE_FAIL_WITH_KEY": "1", "FAKE_CLAUDE_FAIL_TEXT": "usage limit reached"})
        self.assertEqual(r.stdout.strip(), "from claude")

    def test_default_order_has_no_api(self):
        r = self.call()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("ANTHROPIC_API_KEY", rows(self.claude_log)[0]["env"])

    def test_api_usage_logged_with_provider(self):
        self.conf(llm=["api"], analytics=True)
        self.call()
        log = rows(self.root / ".state" / "usage.jsonl")
        self.assertEqual(log[0]["provider"], "api")


if __name__ == "__main__":
    unittest.main()
