"""Codex plugin: manifest, hook file, and the JSON envelope the hooks print under --codex."""
import json
import unittest
from pathlib import Path
from unittest import mock

from brainkit import gate

from helpers import KIT, run, temp_root

FAKE = str(Path(__file__).resolve().parent / "fake_qmd.py")


class CodexHooks(unittest.TestCase):
    def setUp(self):
        d, base = temp_root()
        self.addCleanup(d.cleanup)
        self.root, self.home = base / "brain", base / "home"
        for p in ("wiki", "inbox", ".state"):
            (self.root / p).mkdir(parents=True)
        self.home.mkdir()
        (self.root / "index.md").write_text("- [[qmd]]: local Markdown search.\n", encoding="utf-8")
        (self.root / "brain.json").write_text(json.dumps({"name": "Ayşe", "language": "en"}), encoding="utf-8")
        (self.root / "inbox/open.md").write_text("- [brain] finish the thing\n", encoding="utf-8")
        (self.home / ".brain-kit.json").write_text(json.dumps({"root": str(self.root)}), encoding="utf-8")
        self.env = {"HOME": str(self.home), "USERPROFILE": str(self.home), "BRAIN_ROOT": "",
                    "BRAIN_QMD": FAKE, "FAKE_QMD_HITS": "qmd", "FAKE_QMD_LOG": str(base / "q.jsonl")}

    def envelope(self, r, event):
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(list(out), ["hookSpecificOutput"])
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], event)
        return out["hookSpecificOutput"]["additionalContext"]

    def test_brief_envelope(self):
        r = run("brief", "--codex", env=self.env, stdin=json.dumps({"cwd": str(self.root)}))
        self.assertIn("finish the thing", self.envelope(r, "SessionStart"))

    def test_brief_plain_without_flag(self):
        r = run("brief", env=self.env, stdin=json.dumps({"cwd": str(self.root)}))
        self.assertTrue(r.stdout.startswith("Open work"), r.stdout)

    def test_brief_silent_without_text(self):
        (self.root / "inbox/open.md").write_text("", encoding="utf-8")
        r = run("brief", "--codex", env=self.env, stdin=json.dumps({"cwd": str(self.root)}))
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_qmd_hook_envelope(self):
        payload = json.dumps({"prompt": "how does the local search work", "cwd": str(self.root)})
        r = run("qmd-hook", "--codex", root=self.root, env=self.env, stdin=payload)
        text = self.envelope(r, "UserPromptSubmit")
        self.assertIn("qmd pages near this prompt", text)
        self.assertIn("- [[qmd]]: local Markdown search.", text)

    def test_qmd_hook_silent_without_text(self):
        payload = json.dumps({"prompt": "short", "cwd": str(self.root)})
        r = run("qmd-hook", "--codex", root=self.root, env=self.env, stdin=payload)
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_gate_stdout_silenced_in_codex_hook_file(self):
        hooks = json.loads((KIT / "hooks/codex-hooks.json").read_text(encoding="utf-8"))["hooks"]
        for event in ("SessionStart", "Stop"):
            cmds = [h["command"] for g in hooks[event] for h in g["hooks"] if " gate" in h["command"]]
            self.assertTrue(cmds and all(c.endswith("gate >/dev/null") for c in cmds), event)

    def test_damaged_pointer_cannot_start_jobs_or_break_prompt_hooks(self):
        payload = json.dumps({"cwd": str(self.root), "prompt": "what is the local search policy?"})
        path = self.home / ".brain-kit.json"
        log = Path(self.env["FAKE_QMD_LOG"])
        for pointer in ({}, {"root": "."}, {"root": str(self.root / "missing")}):
            path.write_text(json.dumps(pointer), encoding="utf-8")
            with self.subTest(pointer=pointer):
                for args in (("qmd-hook",), ("qmd-hook", "--codex"), ("gate", "--dry-run")):
                    # Run in a searchable wiki so "." would return a hit if accepted.
                    r = run(*args, root=self.root, env=self.env, stdin=payload)
                    self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)
                    self.assertNotIn("Traceback", r.stderr)
                    self.assertFalse(log.exists())
                with mock.patch.dict("os.environ", self.env), mock.patch.object(gate, "launch") as launch:
                    self.assertEqual(gate.main([]), 0)
                    launch.assert_not_called()
        path.write_text(json.dumps({"root": str(self.root)}), encoding="utf-8")
        for args in ((), ("--codex",)):
            r = run("qmd-hook", *args, root=self.root, env=self.env, stdin=payload)
            self.assertIn("[[qmd]]", r.stdout, r.stderr)
        self.assertTrue(log.exists())

    def test_prompt_hook_ignores_invalid_config_for_both_clients(self):
        (self.root / "brain.json").write_text("[]", encoding="utf-8")
        payload = json.dumps({"cwd": str(self.root), "prompt": "what is the local search policy?"})
        for args in ((), ("--codex",)):
            r = run("qmd-hook", *args, env=self.env, stdin=payload)
            self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)

    def test_manifest(self):
        m = json.loads((KIT / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))
        claude = json.loads((KIT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(m["name"], "brain-kit")
        self.assertEqual(m["version"], claude["version"])
        self.assertTrue((KIT / m["skills"]).is_dir())
        hooks = json.loads((KIT / m["hooks"]).read_text(encoding="utf-8"))["hooks"]
        cmds = {e: " ".join(h["command"] for g in hooks[e] for h in g["hooks"]) for e in hooks}
        self.assertIn(" brief", cmds["SessionStart"])
        self.assertIn(" gate", cmds["SessionStart"])
        self.assertIn(" gate", cmds["Stop"])
        self.assertIn(" qmd-hook", cmds["UserPromptSubmit"])
        self.assertNotIn("CLAUDE_PLUGIN_ROOT", json.dumps(hooks))


if __name__ == "__main__":
    unittest.main()
