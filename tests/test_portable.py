"""Hand-written cases the old Mac-only system never had: Windows project dirs, another user name, English reports.
Expected values come from PLAN.md, not from the old scripts."""
import json
import unittest

from helpers import run, temp_root

NOW = "2026-11-20T20:00:00"


def user_line(uuid, text, ts="2026-11-20T09:00:00.000Z", cwd="C:\\Users\\ayse\\Developer\\demo"):
    return json.dumps({"type": "user", "uuid": uuid, "timestamp": ts, "entrypoint": "cli", "cwd": cwd,
                       "message": {"role": "user", "content": text}}, ensure_ascii=False) + "\n"


class Portable(unittest.TestCase):
    def setUp(self):
        d, base = temp_root()
        self.addCleanup(d.cleanup)
        self.root, self.home = base / "brain", base / "home"
        self.root.mkdir()
        self.home.mkdir()
        (self.root / "brain.json").write_text(json.dumps({"name": "Ayşe", "language": "en"}), encoding="utf-8")
        self.env = {"HOME": str(self.home), "USERPROFILE": str(self.home), "BRAIN_NOW": NOW}

    def session(self, folder, sid="abcdef12-0000-0000-0000-000000000001", text="Ödev planı", cwd="C:\\Users\\ayse\\Developer\\demo"):
        p = self.home / ".claude" / "projects" / folder / f"{sid}.jsonl"
        p.parent.mkdir(parents=True)
        p.write_text(user_line("u1", text, cwd=cwd), encoding="utf-8")
        return p

    def test_sessions_strip_windows_home_prefix(self):
        self.session("C--Users-ayse-Developer-demo")
        r = run("sessions", str(self.root / "out"), "@1794700800", "@1795194000", root=self.root, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        files = list((self.root / "out").glob("*.txt"))
        self.assertEqual(len(files), 1, r.stdout)
        text = files[0].read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Developer-demo | "), text)
        self.assertIn("USER: Ödev planı", text)
        self.assertNotIn("ayse", files[0].name)

    def test_sessions_strip_linux_home_prefix(self):
        self.session("-home-ayse-proj")
        run("sessions", str(self.root / "out"), "@1794700800", "@1795194000", root=self.root, env=self.env)
        text = next((self.root / "out").glob("*.txt")).read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# proj | "), text)

    def test_recall_project_from_windows_dir(self):
        self.session("C--Users-ayse-Developer-demo", text="zürafa notu")
        r = run("recall", "zürafa", "-p", "demo", root=self.root, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(" demo abcdef12 USER: ", r.stdout)

    def rollout(self, name, sid, text, **meta):
        p = self.home / ".codex" / "sessions" / "2026" / "11" / "20" / f"rollout-{name}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        rows = [{"type": "session_meta", "payload": {"id": sid, "cwd": "/Users/ayse/Developer/codexproj", **meta}},
                {"type": "response_item", "timestamp": "2026-11-20T09:00:00Z",
                 "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}}]
        p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        return p

    def test_recall_codex_interactive_only(self):
        self.rollout("a", "11111111-aaaa", "kaplumbağa planı")
        self.rollout("b", "22222222-bbbb", "kaplumbağa headless", originator="codex_exec", source="exec")
        r = run("recall", "kaplumbağa", root=self.root, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(" codexproj 11111111 USER: ", r.stdout)
        self.assertNotIn("22222222", r.stdout)
        r = run("recall", "--update", root=self.root, env=self.env)
        r = run("recall", "kaplumbağa", root=self.root, env=self.env)
        self.assertEqual(len(r.stdout.splitlines()), 1, r.stdout)

    def test_recall_skips_codex_subagents(self):
        # Codex Desktop approval reviewers (guardian) replay the parent's whole history as USER text.
        self.rollout("a", "11111111-aaaa", "kaplumbağa planı")
        self.rollout("g", "33333333-cccc", "kaplumbağa guardian", source={"subagent": {"other": "guardian"}},
                     thread_source="guardian_review", parent_thread_id="11111111-aaaa")
        self.rollout("w", "44444444-dddd", "kaplumbağa worker", source={"subagent": {"thread_spawn": {}}},
                     parent_thread_id="11111111-aaaa")
        r = run("recall", "kaplumbağa", root=self.root, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("11111111", r.stdout)
        self.assertNotIn("33333333", r.stdout)
        self.assertNotIn("44444444", r.stdout)

    def test_promote_slug_from_windows_dir(self):
        # Windows cwd with backslashes must give the folder name on any OS.
        self.session("C--Users-ayse-Developer-pf-3d", sid="ffff0001-aaaa", cwd="C:\\Users\\ayse\\Developer\\pf_3d")
        (self.root / "report.md").write_text(
            "DONE harvest: 1 items from 1 files\n\n### A fact\n- kind: lesson\n- source: ffff0001.txt (2026-11-20)\n"
            "- confidence: high\n- Fact.\n", encoding="utf-8")
        r = run("promote", "report.md", root=self.root, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("raw/notes/2026-11-20-nightly-pf-3d.md", r.stdout.replace("\\", "/"))

    def test_dump_note_names_the_user(self):
        (self.root / "inbox").mkdir()
        (self.root / "inbox" / "dump.md").write_text("bir not\n", encoding="utf-8")
        r = run("dump", root=self.root, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        note = (self.root / "raw" / "notes" / "2026-11-20-nightly-dump.md").read_text(encoding="utf-8")
        self.assertIn("Ayşe's", note)
        self.assertNotIn("Memo", note)

    def test_doctor_reports_in_english(self):
        (self.root / "wiki").mkdir()
        (self.root / "wiki" / "a.md").write_text("---\nconfirmed: 2026-11-01\n---\n# A\n[[gone]]\n", encoding="utf-8")
        (self.root / "index.md").write_text("- [[a]]: x\n", encoding="utf-8")
        r = run("doctor", root=self.root, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("**Health**"), r.stdout)
        self.assertIn("- Broken link: 1 (gone)", r.stdout)

    def test_skill_usage_reports_in_english(self):
        sk = self.home / ".claude" / "skills" / "old"
        sk.mkdir(parents=True)
        (sk / "SKILL.md").write_text("x", encoding="utf-8")
        import os
        t = 1795194000 - 100 * 86400
        os.utime(sk / "SKILL.md", (t, t))
        (self.home / ".claude" / "projects").mkdir(parents=True, exist_ok=True)
        r = run("skill-usage", root=self.root, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("**Skill usage**"), r.stdout)
        self.assertIn("- Unused 30+ days (archive candidates): 1 (old)", r.stdout)


if __name__ == "__main__":
    unittest.main()
