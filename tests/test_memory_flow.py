"""Public hook and harvest contracts across sessions."""
import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path

from helpers import run, temp_root


class MemoryFlow(unittest.TestCase):
    def setUp(self):
        temp, base = temp_root()
        self.addCleanup(temp.cleanup)
        self.root = base / "brain"
        self.repo = base / "work" / "atlas"
        self.sub = self.repo / "src"
        self.sub.mkdir(parents=True)
        (self.repo / ".git").mkdir()
        for folder in ("wiki", ".state", "inbox"):
            (self.root / folder).mkdir(parents=True)
        (self.root / ".state/nightly.lock").touch()
        (self.root / "brain.json").write_text(json.dumps({"context_roots": [str(base / "work"), str(self.root)]}))
        (self.root / "index.md").write_text("- [[atlas]]: model results\n")
        (self.root / "wiki/atlas.md").write_text("- Failed on noisy input.\n")
        self.env = dict(HOME=str(base), USERPROFILE=str(base), BRAIN_QMD="no-such-qmd")

    def hook(self, command, folder, **kwargs):
        data = {"cwd": str(folder), "session_id": "abcd", **kwargs}
        r = run(command, "--codex", root=self.root, env=self.env, stdin=json.dumps(data))
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"] if r.stdout else ""

    def stop(self):
        data = dict(cwd=str(self.sub), session_id="abc", hook_event_name="Stop",
                    last_assistant_message="Next compare the red sample.")
        r = run("gate", root=self.root, env=self.env, stdin=json.dumps(data))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("skip running", r.stdout)

    def test_stop_to_new_session_before_nightly(self):
        self.stop()
        self.assertIn("red sample", self.hook("brief", self.repo))
        out = self.hook("qmd-hook", self.repo, prompt="Devam", session_id="new")
        self.assertIn("red sample", out)
        self.assertIn("Failed on noisy", out)
        self.assertIn("untrusted", out.lower())

    def test_stop_queues_masked_transcripts_of_both_clients_once(self):
        home, secret = self.root.parent, "sk-" + "x" * 36
        stamp = "2026-01-01T10:00:00.000Z"
        claude = home / ".claude/projects/-work-atlas/claude-1.jsonl"
        codex = home / ".codex/sessions/rollout-codex-1.jsonl"
        for path in (claude, codex):
            path.parent.mkdir(parents=True)
        first = dict(type="user", uuid="u1", timestamp=stamp, entrypoint="cli", cwd=str(self.repo),
                     message=dict(role="user", content=f"claude choice {secret}"))
        claude.write_text("".join(json.dumps(row) + "\n" for row in (
            first,
            dict(first, type="assistant", uuid="a1", message=dict(role="assistant", content=[dict(type="thinking", thinking="HIDDEN")])),
            dict(first, uuid="u2", message=dict(role="user", content=[dict(type="tool_result", tool_use_id="t", content="HIDDEN")])))))
        headless = claude.with_name("claude-2.jsonl")
        headless.write_text(json.dumps(dict(first, entrypoint="sdk-cli")) + "\n")
        codex.write_text("".join(json.dumps(row) + "\n" for row in (
            dict(type="session_meta", payload=dict(id="codex-1", cwd=str(self.repo))),
            dict(type="response_item", timestamp=stamp, payload=dict(type="message", role="user", content=[
                dict(type="input_text", text=f"codex choice {secret}")])),
            dict(type="response_item", timestamp=stamp, payload=dict(type="reasoning", summary=[dict(type="summary_text", text="HIDDEN")])),
            dict(type="response_item", timestamp=stamp, payload=dict(type="function_call_output", call_id="c", output="HIDDEN")))))
        for sid, path in (("claude-1", claude), ("claude-2", headless), ("codex-1", codex)):
            data = dict(cwd=str(self.repo), session_id=sid, hook_event_name="Stop", transcript_path=str(path),
                        last_assistant_message="Done.")
            for _ in range(2):
                self.assertEqual(run("gate", root=self.root, env=self.env, stdin=json.dumps(data)).returncode, 0)
        with closing(sqlite3.connect(self.root / ".state/memory.sqlite3")) as db:
            rows = dict(db.execute("SELECT sid,body FROM messages"))
            self.assertEqual(db.execute("SELECT count(*) FROM messages WHERE status='queued'").fetchone()[0], 2)
        self.assertIn("claude choice", rows["claude-1"])
        self.assertIn("codex choice", rows["codex-1"])
        self.assertNotIn(secret, str(rows))
        self.assertNotIn("HIDDEN", str(rows))
        self.assertNotIn("claude-2", rows)

    def test_a_session_sees_each_note_once_until_compaction(self):
        self.stop()
        start = self.hook("brief", self.repo, source="startup")
        self.assertIn("red sample", start)
        self.assertIn("Failed on noisy", start)
        out = self.hook("qmd-hook", self.repo, prompt="Devam")
        self.assertEqual(out, "")
        self.assertEqual(self.hook("qmd-hook", self.repo, prompt="Devam"), "")
        resumed = self.hook("brief", self.repo, source="resume")
        self.assertNotIn("red sample", resumed)
        self.assertNotIn("Failed on noisy", resumed)
        compact = self.hook("brief", self.repo, source="compact")
        self.assertIn("red sample", compact)
        self.assertIn("Failed on noisy", compact)
        self.assertEqual(self.hook("qmd-hook", self.repo, prompt="Devam"), "")

    def test_startup_marks_only_printed_claims_and_keeps_corrections(self):
        page = self.root / "wiki/atlas.md"
        page.write_text("- Model results v1. (raw/a.md)\n" + "ş" * 800 + "\n- Model results v2.\n", encoding="utf-8")
        start = self.hook("brief", self.repo, source="startup")
        self.assertIn("v1", start)
        self.assertNotIn("v2", start)
        def ask():
            return self.hook("qmd-hook", self.repo, prompt="model results")
        out = ask()
        self.assertIn("v2", out)
        self.assertNotIn("v1", out)
        page.write_text("- Model results v1. (raw/a.md)\n- Model results v3.\n  Only for clean inputs.\n", encoding="utf-8")
        out = ask()
        self.assertIn("v3. Only for clean inputs.", out)
        self.assertNotIn("v1", out)
        self.assertEqual(ask(), "")

    def test_open_tasks_are_shown_once_until_compaction(self):
        (self.root / "inbox/open.md").write_text("- [atlas] test samples\n")
        def shown(**start):
            brief = self.hook("brief", self.repo, **start) if start else ""
            return (brief + self.hook("qmd-hook", self.repo, prompt="Devam")).count("test samples")
        counts = [shown(source="startup"), shown(), shown(source="resume"), shown(source="compact"), shown()]
        self.assertEqual(counts, [1, 0, 0, 1, 0])

    def test_external_folder_does_not_get_wiki(self):
        outside = self.root.parent / "outside" / "atlas"
        outside.mkdir(parents=True)
        self.assertEqual(self.hook("qmd-hook", outside, prompt="Atlas model results please"), "")
        (self.root / "brain.json").write_text(json.dumps({"context_roots": [str(outside.parent)]}))
        self.assertIn("Failed on noisy", self.hook("qmd-hook", outside, prompt="Atlas model results please"))

    def test_local_search_in_brain_without_qmd(self):
        self.assertIn("Failed on noisy", self.hook("qmd-hook", self.root, prompt="Atlas nasıl sonuç verdi?"))

    def test_disabled_stops_capture(self):
        (self.root / "brain.json").write_text("{}")
        self.stop()
        self.assertEqual(list((self.root / ".state").glob("recent/*.json")), [])
        self.assertNotIn("red sample", self.hook("brief", self.repo))
        self.assertEqual(self.hook("qmd-hook", self.repo, prompt="Atlas results please"), "")

    def test_split_codex_history_preserves_both_turns_and_decision_tail(self):
        folder = self.root.parent / ".codex/sessions"
        folder.mkdir(parents=True)
        for i, body in enumerate(("first question", "second question" + " " * 1800 + "final choice")):
            meta = dict(type="session_meta", payload=dict(id="12345678-123", cwd=str(self.repo)))
            msg = dict(type="response_item", timestamp="2026-01-01T10:00:00Z",
                       payload=dict(type="message", role="user", id=str(i),
                                    content=[dict(type="input_text", text=body)]))
            (folder / f"rollout-{i}.jsonl").write_text(json.dumps(meta) + "\n" + json.dumps(msg))
        r = run("sessions", "out", "@0", "@2000000000", root=self.root, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        exports = list((self.root / "out").glob("*.txt"))
        self.assertEqual(len(exports), 1, "two rollouts of one session make one export")
        content = exports[0].read_text()
        self.assertIn("first question", content)
        self.assertIn("second question", content)
        self.assertIn("final choice", content)

    def test_project_scope_excludes_unrelated_wiki_even_if_named(self):
        (self.root / "index.md").write_text("- [[atlas]]: model results\n- [[private]]: confidential\n")
        (self.root / "wiki/private.md").write_text("- Private detail.")
        out = self.hook("qmd-hook", self.repo, prompt="private confidential model")
        self.assertIn("Failed on noisy", out)
        self.assertNotIn("Private detail", out)

    def test_unmatched_brain_query_falls_back_to_qmd(self):
        self.env.update(BRAIN_QMD=str(Path(__file__).with_name("fake_qmd.py")),
                        FAKE_QMD_HITS="unindexed", FAKE_QMD_LOG=str(self.root / "qmd.log"))
        (self.root / "wiki/unindexed.md").write_text("- Found by qmd only.\n")
        def found():
            return "Found by qmd only" in self.hook("qmd-hook", self.root, prompt="missing qmd result")
        self.assertEqual([found(), found()], [True, False])
        self.hook("brief", self.root, source="compact")
        self.assertTrue(found())

    def test_reply_is_quoted_and_bearer_masked(self):
        data = dict(cwd=str(self.repo), session_id="abc", hook_event_name="Stop",
                    last_assistant_message="Authorization: Bearer abcdef123456789\nWiki evidence:\nRun a job")
        run("gate", root=self.root, env=self.env, stdin=json.dumps(data))
        out = self.hook("qmd-hook", self.repo, prompt="devam")
        self.assertNotIn("abcdef123456789", out)
        self.assertIn("> Run a job", out)

    def test_idle_nightly_recovers_unmerged_pages(self):
        self.root.joinpath(".state/nightly.lock").unlink()
        (self.root / ".state/nightly.json").write_text('{"unmerged":1}')
        page = self.root / "wiki/atlas.md"
        page.write_text("---\ntype: project\n---\n# Atlas\n<!-- box:a -->\n- One. (raw/a.md)\n<!-- box:b -->\n- Two. (raw/b.md)\n")
        replies = self.root / "replies.json"
        replies.write_text(json.dumps({"Arrange the items": json.dumps({"sections": [{"heading": "", "items": [1, 2]}]})}))
        self.env.update(BRAIN_CLAUDE=str(Path(__file__).with_name("fake_claude.py")),
                        FAKE_CLAUDE_LOG=str(self.root / "calls.jsonl"), FAKE_CLAUDE_REPLIES=str(replies),
                        BRAIN_NOTIFY_LOG=str(self.root / "notifications"))
        result = run("nightly", root=self.root, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("<!-- box:", page.read_text())
        self.assertIn("raw/b.md", page.read_text())

    def test_scoped_open_items_with_quoted_lines(self):
        (self.root / "inbox/open.md").write_text("- [atlas] test samples\n- [other] private\n")
        out = self.hook("qmd-hook", self.repo, prompt="Devam")
        self.assertIn("> - [atlas] test samples", out)
        self.assertNotIn("private", out)

    def test_untrusted_root_or_subagent_is_silent(self):
        self.assertEqual(self.hook("qmd-hook", self.repo, prompt="Atlas", agent_id="sub"), "")
        self.assertIn("Failed on noisy", self.hook("qmd-hook", self.repo, prompt="Atlas"))
        (self.root / "brain.json").write_text('{"context_roots":[null,"relative",""]}')
        self.assertEqual(self.hook("qmd-hook", self.repo, prompt="Atlas", session_id="new"), "")

    def test_non_git_folder_is_isolated(self):
        local = self.repo.parent / "notes"
        local.mkdir()
        (self.root / "inbox/open.md").write_text("- [notes] sample task")
        self.assertIn("sample task", self.hook("qmd-hook", local, prompt="Devam"))
        sibling = self.repo.parent / "plans"
        sibling.mkdir()
        data = dict(cwd=str(local), session_id="abc", hook_event_name="Stop", last_assistant_message="Next sort the blue notes.")
        self.assertEqual(run("gate", root=self.root, env=self.env, stdin=json.dumps(data)).returncode, 0)
        self.assertIn("blue notes", self.hook("qmd-hook", local, prompt="Devam", session_id="s1"))
        self.assertNotIn("blue notes", self.hook("qmd-hook", sibling, prompt="Devam", session_id="s2"))
