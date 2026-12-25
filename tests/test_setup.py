"""Setup (seam 6): answers JSON -> data repo, settings, profile page, pointer, shim, search index, statusline. Truth: PLAN.md."""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from helpers import KIT, run, temp_root

HERE = Path(__file__).resolve().parent
ANSWERS = {"name": "Ayşe", "language": "tr", "folder": None,
           "agents": [{"name": "claude-code", "plan": "pro"}, {"name": "codex", "plan": "plus"}],
           "subscriptions": [{"name": "Todoist", "plan": "free"}, {"name": "Notion Calendar", "plan": "free"}],
           "analytics": True, "statusline": False}


class Setup(unittest.TestCase):
    def setUp(self):
        d, base = temp_root()
        self.addCleanup(d.cleanup)
        self.home, self.folder = base / "home", base / "home" / "brain"
        self.home.mkdir()
        self.qlog = base / "qmd.jsonl"
        self.env = {"HOME": str(self.home), "USERPROFILE": str(self.home), "BRAIN_ROOT": "", "BRAIN_NOW": "2026-11-21T10:00:00",
                    "BRAIN_QMD": str(HERE / "fake_qmd.py"), "FAKE_QMD_LOG": str(self.qlog),
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}

    def setup_(self, **over):
        a = {**ANSWERS, "folder": str(self.folder), **over}
        f = self.home / "answers.json"
        f.write_text(json.dumps(a), encoding="utf-8")
        r = run("setup", "--answers", str(f), env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def test_skeleton_and_settings(self):
        self.setup_()
        for p in ("wiki", "raw/clips", "raw/notes", "inbox"):
            self.assertTrue((self.folder / p).is_dir(), p)
        self.assertTrue((self.folder / "index.md").read_text(encoding="utf-8").startswith("# Index"))
        self.assertTrue((self.folder / "log.md").read_text(encoding="utf-8").startswith("# Log"))
        ign = (self.folder / ".gitignore").read_text(encoding="utf-8").split()
        for p in (".state/", ".patches/", ".qmd/"):
            self.assertIn(p, ign)
        conf = json.loads((self.folder / "brain.json").read_text(encoding="utf-8"))
        self.assertEqual((conf["name"], conf["language"], conf["analytics"]), ("Ayşe", "tr", True))
        self.assertEqual(conf["plans"], {"claude-code": "pro", "codex": "plus"})

    def test_profile_page_lists_agents_and_subscriptions(self):
        self.setup_()
        me = (self.folder / "wiki/me.md").read_text(encoding="utf-8")
        self.assertTrue(me.startswith("---\ntype: person\n"), me)
        self.assertIn("# Ayşe", me)
        for s in ("claude-code", "pro", "codex", "plus", "Todoist", "Notion Calendar"):
            self.assertIn(s, me)
        self.assertIn("- [[me]]:", (self.folder / "index.md").read_text(encoding="utf-8"))

    def test_pointer_and_shim(self):
        self.setup_()
        ptr = json.loads((self.home / ".brain-kit.json").read_text(encoding="utf-8"))
        self.assertEqual(Path(ptr["root"]).resolve(), self.folder.resolve())
        self.assertEqual(Path(ptr["kit"]).resolve(), KIT.resolve())
        shim = self.home / ".local/bin" / ("brain.cmd" if os.name == "nt" else "brain")
        self.assertTrue(shim.is_file())
        (self.folder / "inbox/dump.md").write_text("", encoding="utf-8")
        (self.home / "sitecustomize.py").write_text("from pathlib import Path\nPath('startup-marker').touch()\n", encoding="utf-8")
        env = {**os.environ, **self.env, "PYTHONPATH": str(self.home)}
        r = subprocess.run([str(shim), "clip", "shim", "works"], capture_output=True, text=True, env=env, cwd=str(self.home))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((self.home / "startup-marker").exists())
        self.assertIn("shim works", (self.folder / "inbox/dump.md").read_text(encoding="utf-8"))

    def test_git_repo_with_first_commit(self):
        self.setup_()
        log = subprocess.run(["git", "-C", str(self.folder), "log", "--oneline"], capture_output=True, text=True).stdout
        self.assertEqual(len(log.splitlines()), 1)

    def test_search_index_created(self):
        self.setup_()
        calls = [json.loads(l) for l in self.qlog.read_text(encoding="utf-8").splitlines()]
        argv = [c["argv"] for c in calls]
        self.assertIn(["init"], argv)
        self.assertIn(["collection", "add", "wiki", "--name", "wiki"], argv)
        # Found by a real qmd run: the index must live in the data repo, whatever cwd setup ran from.
        for c in calls:
            self.assertEqual(Path(c["cwd"]).resolve(), self.folder.resolve(), c)
            # qmd resolves relative paths against $PWD, not the process cwd.
            self.assertEqual(Path(c["pwd"]).resolve(), self.folder.resolve(), c)

    def test_rerun_keeps_data_and_updates_settings(self):
        self.setup_()
        (self.folder / "wiki/x.md").write_text("mine\n", encoding="utf-8")
        self.setup_(language="en", analytics=False)
        self.assertEqual((self.folder / "wiki/x.md").read_text(encoding="utf-8"), "mine\n")
        conf = json.loads((self.folder / "brain.json").read_text(encoding="utf-8"))
        self.assertEqual((conf["language"], conf["analytics"]), ("en", False))

    def test_statusline_wrap_keeps_the_old_one_and_unwraps(self):
        settings = self.home / ".claude/settings.json"
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps({"model": "x", "statusLine": {"type": "command", "command": "sh ~/my-status.sh", "padding": 0, "refreshInterval": 10}}), encoding="utf-8")
        self.setup_(statusline=True)
        s = json.loads(settings.read_text(encoding="utf-8"))
        self.assertEqual(s["model"], "x")
        self.assertIn("statusline", s["statusLine"]["command"])
        self.assertEqual((s["statusLine"]["padding"], s["statusLine"]["refreshInterval"]), (0, 10), "other statusLine keys kept")
        self.assertEqual(json.loads((self.folder / "brain.json").read_text(encoding="utf-8"))["statusline_prev"], "sh ~/my-status.sh")
        self.assertTrue(list(settings.parent.glob("settings.json.*bak*")), "backup kept")
        self.setup_(statusline=True)
        self.assertEqual(json.loads((self.folder / "brain.json").read_text(encoding="utf-8"))["statusline_prev"], "sh ~/my-status.sh",
                         "a second run does not wrap the wrapper")
        self.setup_(statusline=False)
        self.assertEqual(json.loads(settings.read_text(encoding="utf-8"))["statusLine"],
                         {"type": "command", "command": "sh ~/my-status.sh", "padding": 0, "refreshInterval": 10})

    def test_turns_on_auto_update_for_the_kit_marketplace(self):
        # Third-party marketplaces do not auto-update by default (docs: plugins/host-marketplace "Turn on auto-update").
        settings = self.home / ".claude/settings.json"
        settings.parent.mkdir(parents=True)
        src = {"source": "github", "repo": "memoksin/brain-kit"}
        settings.write_text(json.dumps({"extraKnownMarketplaces": {"brain-kit": {"source": src}, "other": {"source": {"source": "x"}}}}),
                            encoding="utf-8")
        self.setup_()
        m = json.loads(settings.read_text(encoding="utf-8"))["extraKnownMarketplaces"]
        self.assertEqual(m["brain-kit"], {"source": src, "autoUpdate": True})
        self.assertNotIn("autoUpdate", m["other"])

    def test_no_marketplace_entry_no_settings_change(self):
        self.setup_()
        self.assertFalse((self.home / ".claude/settings.json").exists())

    def test_plugin_has_a_release_version(self):
        # Users update only when this changes (Memo, 2026-12-06: releases, not every commit). tools/release.py bumps it.
        manifest = json.loads((KIT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        self.assertRegex(manifest.get("version", ""), r"^\d+\.\d+\.\d+$")

    def test_codex_manifest_version_matches_claude(self):
        claude = json.loads((KIT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        codex = json.loads((KIT / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(codex["version"], claude["version"])

    def test_release_bump(self):
        sys.path.insert(0, str(KIT / "tools"))
        from release import bump
        self.assertEqual(bump("0.1.9", "patch"), "0.1.10")
        self.assertEqual(bump("0.1.9", "minor"), "0.2.0")
        self.assertEqual(bump("1.4.2", "major"), "2.0.0")

    def test_setup_refuses_unrelated_nonempty_folder_before_writes(self):
        self.folder.mkdir()
        (self.folder / "existing").touch()
        answers = self.home / "answers.json"
        answers.write_text(json.dumps({**ANSWERS, "folder": str(self.folder)}), encoding="utf-8")
        r = run("setup", "--answers", str(answers), env=self.env)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(list(self.folder.iterdir()), [self.folder / "existing"])
        self.assertFalse((self.home / ".brain-kit.json").exists())

    def test_codex_setup_leaves_unrelated_claude_settings_alone(self):
        path = self.home / ".claude/settings.json"
        path.parent.mkdir()
        path.write_text('{"model":"custom"}', encoding="utf-8")
        self.setup_(llm=["codex"])
        self.assertEqual(path.read_text(encoding="utf-8"), '{"model":"custom"}')
        self.assertFalse(path.with_suffix(".json.brain-kit.bak").exists())

    def test_bad_answers_change_nothing(self):
        f = self.home / "answers.json"
        f.write_text(json.dumps({"name": "", "folder": str(self.folder)}), encoding="utf-8")
        r = run("setup", "--answers", str(f), env=self.env)
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(self.folder.exists())
        self.assertFalse((self.home / ".brain-kit.json").exists())

    def test_llm_order_saved_and_instructions_per_agent(self):
        self.setup_(llm=["codex", "claude"])
        conf = json.loads((self.folder / "brain.json").read_text(encoding="utf-8"))
        self.assertEqual(conf["llm"], ["codex", "claude"])
        self.assertIn("`brain` skill", (self.folder / "AGENTS.md").read_text(encoding="utf-8"))
        self.assertEqual((self.folder / "CLAUDE.md").read_text(encoding="utf-8"), "@AGENTS.md\n")

    def test_codex_only_gets_agents_md_only(self):
        self.setup_(llm=["codex"])
        self.assertTrue((self.folder / "AGENTS.md").is_file())
        self.assertFalse((self.folder / "CLAUDE.md").exists())

    def test_claude_only_keeps_claude_md(self):
        self.setup_(llm=["claude"])
        self.assertIn("`brain` skill", (self.folder / "CLAUDE.md").read_text(encoding="utf-8"))
        self.assertFalse((self.folder / "AGENTS.md").exists())

    def test_llm_with_api_accepted(self):
        self.setup_(llm=["api", "claude", "codex"])
        conf = json.loads((self.folder / "brain.json").read_text(encoding="utf-8"))
        self.assertEqual(conf["llm"], ["api", "claude", "codex"])

    def test_bad_llm_rejected(self):
        for bad in (["gemini"], [], ["codex", "codex"], "codex"):
            f = self.home / "answers.json"
            f.write_text(json.dumps({**ANSWERS, "folder": str(self.folder), "llm": bad}), encoding="utf-8")
            self.assertNotEqual(run("setup", "--answers", str(f), env=self.env).returncode, 0, bad)
        self.assertFalse(self.folder.exists())


if __name__ == "__main__":
    unittest.main()
