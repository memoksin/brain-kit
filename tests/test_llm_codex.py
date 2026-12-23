"""LLM boundary with Codex: `brain llm` runs on the ChatGPT plan through `codex exec`, and falls back between providers."""
import json
import unittest
from pathlib import Path

from helpers import run, temp_root

HERE = Path(__file__).resolve().parent
FAKE_CLAUDE = str(HERE / "fake_claude.py")
FAKE_CODEX = str(HERE / "fake_codex.py")
MODELS = {"models": [
    {"slug": "gpt-9-astra", "visibility": "list"},
    {"slug": "gpt-9-sol-hidden", "visibility": "hide"},
    {"slug": "gpt-9-sol", "visibility": "list"},
    {"slug": "gpt-8-sol", "visibility": "list"},
    {"slug": "gpt-9-luna", "visibility": "list"},
]}


def rows(path):
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


class LlmCodex(unittest.TestCase):
    def setUp(self):
        d, self.root = temp_root()
        self.addCleanup(d.cleanup)
        self.home = self.root / "home"
        (self.home / ".codex").mkdir(parents=True)
        (self.home / ".codex" / "models_cache.json").write_text(json.dumps(MODELS), encoding="utf-8")
        (self.root / "note.md").write_text("Not içeriği ğüş\n", encoding="utf-8")
        self.claude_log, self.codex_log = self.root / "claude.jsonl", self.root / "codex.jsonl"
        self.env = {"HOME": str(self.home), "USERPROFILE": str(self.home),
                    "BRAIN_CLAUDE": FAKE_CLAUDE, "FAKE_CLAUDE_LOG": str(self.claude_log), "FAKE_CLAUDE_REPLY": "from claude",
                    "BRAIN_CODEX": FAKE_CODEX, "FAKE_CODEX_LOG": str(self.codex_log), "FAKE_CODEX_REPLY": "from codex"}

    def conf(self, **values):
        (self.root / "brain.json").write_text(json.dumps(values), encoding="utf-8")

    def call(self, *args, env=None):
        return run("llm", *args, root=self.root, env={**self.env, **(env or {})}, stdin="Summarize the file.")

    def argv(self):
        return rows(self.codex_log)[-1]["argv"]

    def test_codex_read_only_headless_call(self):
        self.conf(llm=["codex"])
        r = self.call("-f", "note.md")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "from codex")
        self.assertEqual(rows(self.claude_log), [])
        a = self.argv()
        self.assertEqual(a[0], "exec")
        for flag in ("--json", "--skip-git-repo-check", "--ephemeral", "--ignore-user-config"):
            self.assertIn(flag, a)
        self.assertIn("read-only", " ".join(a), "sandbox must be read-only")
        self.assertTrue(any("model_reasoning_effort" in x and "medium" in x for x in a), a)

    def test_used_up_retries_go_to_the_next_provider(self):
        self.conf(llm=["codex", "claude"])
        r = self.call(env={"FAKE_CODEX_FAIL": "429"})
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "from claude"), r.stderr)
        self.assertEqual((len(rows(self.codex_log)), len(rows(self.claude_log))), (1, 1))

    def test_reply_after_a_reconnect_is_a_success(self):
        # 2026-12-23: a 429 that the CLI recovered from failed the call although the turn completed.
        self.conf(llm=["codex"])
        r = self.call(env={"FAKE_CODEX_FAIL": "reconnect"})
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "from codex"), r.stderr)

    def test_codex_prompt_carries_role_task_and_files(self):
        self.conf(llm=["codex"])
        self.call("-f", "note.md")
        s = rows(self.codex_log)[-1]["stdin"]
        self.assertIn("read-only brain worker", s)
        self.assertIn("Summarize the file.", s)
        self.assertIn('<file path="note.md">\nNot içeriği ğüş\n', s)

    def test_model_tier_maps_to_first_listed_codex_slug(self):
        self.conf(llm=["codex"])
        for tier, slug in (("sonnet", "gpt-9-sol"), ("haiku", "gpt-9-luna"), ("opus", "gpt-9-astra")):
            self.call("--model", tier)
            a = self.argv()
            self.assertEqual(a[a.index("-m") + 1], slug, tier)

    def test_codex_model_conf_overrides_mapping(self):
        self.conf(llm=["codex"], codex_model="gpt-custom")
        self.call("--model", "haiku")
        a = self.argv()
        self.assertEqual(a[a.index("-m") + 1], "gpt-custom")

    def test_no_models_cache_omits_model_flag(self):
        self.conf(llm=["codex"])
        (self.home / ".codex" / "models_cache.json").unlink()
        r = self.call()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("-m", self.argv())

    def test_order_from_conf(self):
        self.conf(llm=["codex", "claude"])
        r = self.call()
        self.assertEqual(r.stdout.strip(), "from codex")
        self.assertEqual(rows(self.claude_log), [])

    def test_env_provider_goes_first(self):
        self.conf(llm=["codex", "claude"])
        r = self.call(env={"BRAIN_PROVIDER": "claude"})
        self.assertEqual(r.stdout.strip(), "from claude")
        self.assertEqual(rows(self.codex_log), [])

    def test_usage_limit_falls_back_to_next_provider(self):
        self.conf(llm=["codex", "claude"])
        r = self.call(env={"FAKE_CODEX_FAIL": "limit"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "from claude")
        self.assertEqual(len(rows(self.codex_log)), 1)

    def test_other_error_does_not_fall_back(self):
        self.conf(llm=["codex", "claude"])
        r = self.call(env={"FAKE_CODEX_FAIL": "error"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("codex", r.stderr)
        self.assertEqual(r.stdout.strip(), "")
        self.assertEqual(rows(self.claude_log), [])

    def test_all_limited_fails(self):
        self.conf(llm=["codex"])
        r = self.call(env={"FAKE_CODEX_FAIL": "limit"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("limit", r.stderr)

    def test_missing_cli_falls_back(self):
        self.conf(llm=["codex", "claude"])
        r = self.call(env={"BRAIN_CODEX": str(self.root / "no-such-codex")})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "from claude")

    def test_default_order_without_conf_prefers_claude(self):
        r = self.call()
        self.assertEqual(r.stdout.strip(), "from claude")

    def test_codex_usage_logged_with_provider(self):
        self.conf(llm=["codex"], analytics=True)
        self.call("--model", "sonnet")
        log = rows(self.root / ".state" / "usage.jsonl")
        self.assertEqual(len(log), 1)
        self.assertEqual(log[0]["source"], "brain")
        self.assertEqual(log[0]["provider"], "codex")
        self.assertEqual(log[0]["model"], "gpt-9-sol")
        self.assertEqual((log[0]["input"], log[0]["output"], log[0]["cache_read"]), (400, 30, 600))


if __name__ == "__main__":
    unittest.main()
