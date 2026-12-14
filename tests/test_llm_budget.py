"""llm.ask is the one choke point: every attempt is logged, the run budget is enforced, live limits are kept."""
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from brainkit import budget, llm
from helpers import temp_root

HERE = Path(__file__).resolve().parent
MODELS = {"models": [{"slug": "gpt-9-luna", "visibility": "list"}, {"slug": "gpt-9-sol", "visibility": "list"}]}
FAKE_USAGE = {"input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 3000, "cache_creation_input_tokens": 50}
FAKE_USAGE_UNITS = budget.units(FAKE_USAGE)  # sonnet: weight 1
HAIKU_USAGE_UNITS = budget.units(FAKE_USAGE, "haiku")
CODEX_USAGE_UNITS = budget.units({"input_tokens": 400, "output_tokens": 30, "cache_read_input_tokens": 600}, "gpt-9-luna")


class LlmBudget(unittest.TestCase):
    def setUp(self):
        d, self.root = temp_root()
        self.addCleanup(d.cleanup)
        self.home = self.root / "home"
        (self.home / ".codex").mkdir(parents=True)
        (self.home / ".codex" / "models_cache.json").write_text(json.dumps(MODELS), encoding="utf-8")
        self.state = self.root / ".state"
        self.claude_log, self.codex_log = self.root / "claude.jsonl", self.root / "codex.jsonl"
        env = {"BRAIN_ROOT": str(self.root), "HOME": str(self.home), "USERPROFILE": str(self.home),
               "BRAIN_NOW": "2026-12-14T10:00:00",
               "BRAIN_CLAUDE": str(HERE / "fake_claude.py"), "FAKE_CLAUDE_LOG": str(self.claude_log),
               "FAKE_CLAUDE_REPLY": "from claude",
               "BRAIN_CODEX": str(HERE / "fake_codex.py"), "FAKE_CODEX_LOG": str(self.codex_log),
               "FAKE_CODEX_REPLY": "from codex"}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        for key in ("BRAIN_PROVIDER", "FAKE_CLAUDE_FAIL", "FAKE_CLAUDE_LIMITS", "FAKE_CODEX_FAIL", "BRAIN_API_KEY",
                    "ANTHROPIC_API_KEY"):
            os.environ.pop(key, None)
        llm.set_budget(None)
        self.addCleanup(llm.set_budget, None)

    def conf(self, **values):
        (self.root / "brain.json").write_text(json.dumps(values), encoding="utf-8")

    def rows(self, name):
        path = self.state / name
        return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def calls(self, log):
        return [json.loads(l) for l in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []

    # Ledger: always on, it is the budget's memory (usage.jsonl stays opt-in analytics).
    def test_success_is_in_the_ledger_without_analytics(self):
        self.conf(llm=["claude"])
        self.assertEqual(llm.ask("Hi.", model="haiku", effort="low"), "from claude")
        rows = self.rows("spend.jsonl")
        self.assertEqual(len(rows), 1)
        self.assertEqual({k: rows[0][k] for k in ("provider", "model", "units", "ok")},
                         {"provider": "claude", "model": "haiku", "units": HAIKU_USAGE_UNITS, "ok": True})
        self.assertFalse((self.state / "usage.jsonl").exists())
        self.assertEqual(llm.spent(), HAIKU_USAGE_UNITS)

    def test_failed_attempt_is_logged_with_its_usage(self):
        self.conf(llm=["claude"], analytics=True)
        os.environ["FAKE_CLAUDE_FAIL"] = "1"
        with self.assertRaises(RuntimeError):
            llm.ask("Hi.", model="sonnet")
        for name in ("spend.jsonl", "usage.jsonl"):
            rows = self.rows(name)
            self.assertEqual(len(rows), 1, name)
            self.assertEqual((rows[0]["provider"], rows[0]["model"], rows[0]["ok"]), ("claude", "sonnet", False))
        self.assertEqual(self.rows("spend.jsonl")[0]["units"], FAKE_USAGE_UNITS)
        self.assertEqual(llm.spent(), FAKE_USAGE_UNITS)

    def test_codex_attempts_are_logged_too(self):
        self.conf(llm=["codex"], analytics=True)
        self.assertEqual(llm.ask("Hi.", model="haiku"), "from codex")
        os.environ["FAKE_CODEX_FAIL"] = "error"
        with self.assertRaises(RuntimeError):
            llm.ask("Hi.", model="haiku")
        rows = self.rows("spend.jsonl")
        self.assertEqual([(r["provider"], r["model"], r["ok"]) for r in rows],
                         [("codex", "gpt-9-luna", True), ("codex", "gpt-9-luna", False)])
        self.assertEqual(rows[0]["units"], CODEX_USAGE_UNITS)
        self.assertEqual(len(self.rows("usage.jsonl")), 2)

    def test_provider_out_of_quota_falls_back_and_both_are_logged(self):
        self.conf(llm=["codex", "claude"])
        os.environ["FAKE_CODEX_FAIL"] = "limit"
        self.assertEqual(llm.ask("Hi.", model="haiku"), "from claude")
        rows = self.rows("spend.jsonl")
        self.assertEqual([(r["provider"], r["ok"]) for r in rows], [("codex", False), ("claude", True)])

    def test_provider_that_never_ran_writes_no_row(self):
        self.conf(llm=["api", "claude"])
        llm.ask("Hi.")
        self.assertEqual([r["provider"] for r in self.rows("spend.jsonl")], ["claude"])

    # Budget: one cap for every provider.
    def test_call_over_budget_is_refused_before_any_model_call(self):
        self.conf(llm=["claude"])
        llm.set_budget(1000)
        with self.assertRaises(llm.BudgetExceeded):
            llm.ask("x" * 6000)
        self.assertEqual(self.calls(self.claude_log), [])
        self.assertEqual(self.rows("spend.jsonl"), [])

    def test_budget_counts_what_was_spent(self):
        self.conf(llm=["codex"])
        llm.set_budget(budget.units({"input_tokens": 400, "output_tokens": 30, "cache_read_input_tokens": 600}) + 2)
        # Default model sonnet maps to gpt-9-sol (weight 1); "Hi again." is 9 bytes: estimate 3.
        llm.ask("Hi.")
        with self.assertRaises(llm.BudgetExceeded):
            llm.ask("Hi again.")
        self.assertEqual(len(self.calls(self.codex_log)), 1)

    def test_budget_exceeded_is_a_runtime_error(self):
        self.assertTrue(issubclass(llm.BudgetExceeded, RuntimeError))

    def test_set_budget_starts_a_new_count(self):
        self.conf(llm=["claude"])
        llm.ask("Hi.")
        llm.set_budget(None)
        self.assertEqual(llm.spent(), 0)

    # Live limits: every claude call reports the plan's windows; no statusline needed.
    def test_rate_limit_event_is_recorded(self):
        self.conf(llm=["claude"])
        os.environ["FAKE_CLAUDE_LIMITS"] = json.dumps({
            "five_hour": {"utilization": 0.36, "resetsAt": 1797255000, "status": "allowed"},
            "seven_day": {"utilization": 0.43, "resetsAt": 1797447600, "status": "allowed"}})
        llm.ask("Hi.")
        expected = {"five_hour": {"used_percentage": 36, "resets_at": 1797255000},
                    "seven_day": {"used_percentage": 43, "resets_at": 1797447600}}
        self.assertEqual(llm.limits(), expected)
        snap = self.rows("limits.jsonl")[-1]
        self.assertEqual({k: snap[k] for k in ("five_hour", "seven_day")}, expected)
        self.assertIsInstance(snap["t"], int)

    def test_no_event_means_no_limits(self):
        self.conf(llm=["claude"])
        llm.ask("Hi.")
        self.assertIsNone(llm.limits())
        self.assertFalse((self.state / "limits.jsonl").exists())

    def test_partial_or_odd_event_is_ignored_not_fatal(self):
        self.conf(llm=["claude"])
        os.environ["FAKE_CLAUDE_LIMITS"] = json.dumps({"five_hour": {"utilization": "high"}, "weird": 1})
        self.assertEqual(llm.ask("Hi."), "from claude")
        self.assertIsNone(llm.limits())

    def test_api_key_calls_do_not_record_plan_limits(self):
        self.conf(llm=["api"])
        os.environ["BRAIN_API_KEY"] = "sk-test"
        os.environ["FAKE_CLAUDE_LIMITS"] = json.dumps({"five_hour": {"utilization": 0.5, "resetsAt": 1}})
        llm.ask("Hi.")
        self.assertIsNone(llm.limits())
        self.assertEqual(self.rows("spend.jsonl")[0]["provider"], "api")

    # Harvest inlines its files: no tool turns that resend the whole prompt.
    def test_tools_can_be_turned_off(self):
        self.conf(llm=["claude"])
        llm.ask("Hi.", tools=())
        argv = self.calls(self.claude_log)[0]["argv"]
        pairs = {argv[i]: argv[i + 1] for i in range(len(argv) - 1) if argv[i].startswith("--")}
        self.assertEqual(pairs["--tools"], "")
        self.assertNotIn("--allowedTools", argv)

    def test_read_tool_stays_the_default(self):
        self.conf(llm=["claude"])
        llm.ask("Hi.")
        argv = self.calls(self.claude_log)[0]["argv"]
        pairs = {argv[i]: argv[i + 1] for i in range(len(argv) - 1) if argv[i].startswith("--")}
        self.assertEqual(pairs["--tools"], "Read")


if __name__ == "__main__":
    unittest.main()
