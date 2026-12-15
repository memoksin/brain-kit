"""Ingest one source: related -> llm patch -> merge -> consolidate. Truth: old bin/ingest-one and bin/consolidate."""
import json
import unittest
from pathlib import Path

from helpers import run, temp_root

HERE = Path(__file__).resolve().parent
PATCH = {"takeaways": ["t"], "pages": [
    {"slug": "src-demo", "type": "source", "title": "Demo note", "index_line": "A demo note.", "claims": ["It is about [[widget]]."]},
    {"slug": "widget", "type": "tool", "title": "Widget", "index_line": "A widget.", "claims": ["Widgets run on Windows."]}]}
PLAN = {"sections": [{"heading": "", "items": [1, 2]}]}


class Ingest(unittest.TestCase):
    def setUp(self):
        d, base = temp_root()
        self.addCleanup(d.cleanup)
        self.root = base / "brain"
        for p in ("wiki", "raw/clips"):
            (self.root / p).mkdir(parents=True)
        (self.root / "index.md").write_text("# Index\n", encoding="utf-8")
        (self.root / "log.md").write_text("# Log\n", encoding="utf-8")
        (self.root / "brain.json").write_text(json.dumps({"name": "Ayşe", "language": "en"}), encoding="utf-8")
        (self.root / "raw/clips/2026-11-20-demo.md").write_text("# Demo\nWidgets run on Windows.\n", encoding="utf-8")
        self.calls = base / "claude.jsonl"
        self.replies = base / "replies.json"
        self.set_replies({"Make the wiki patch": json.dumps(PATCH), "Arrange the items": json.dumps(PLAN)})
        self.env = {"BRAIN_CLAUDE": str(HERE / "fake_claude.py"), "FAKE_CLAUDE_LOG": str(self.calls),
                    "FAKE_CLAUDE_REPLIES": str(self.replies), "BRAIN_QMD": str(HERE / "fake_qmd.py"),
                    "FAKE_QMD_LOG": str(base / "qmd.jsonl"), "BRAIN_NOW": "2026-11-21T10:00:00"}

    def set_replies(self, m):
        self.replies.write_text(json.dumps(m), encoding="utf-8")

    def prompts(self):
        return [json.loads(l)["stdin"] for l in self.calls.read_text(encoding="utf-8").splitlines()] if self.calls.exists() else []

    def test_ingest_creates_pages_index_and_log(self):
        r = run("ingest", "raw/clips/2026-11-20-demo.md", root=self.root, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        page = (self.root / "wiki/widget.md").read_text(encoding="utf-8")
        self.assertIn("- Widgets run on Windows. (raw/clips/2026-11-20-demo.md)", page)
        self.assertIn("- [[widget]]: A widget.", (self.root / "index.md").read_text(encoding="utf-8"))
        self.assertIn("## [2026-11-21] ingest | raw/clips/2026-11-20-demo.md", (self.root / "log.md").read_text(encoding="utf-8"))
        p = self.prompts()
        self.assertEqual(len(p), 1, "no page has 2+ boxes yet, so no rewrite call")
        self.assertIn("Make the wiki patch for `raw/clips/2026-11-20-demo.md`", p[0])
        self.assertIn("Widgets run on Windows.", p[0], "source is inlined")
        self.assertIn("Ayşe", p[0])
        self.assertNotIn("Memo", p[0])

    def test_second_source_on_a_page_triggers_rewrite(self):
        run("ingest", "raw/clips/2026-11-20-demo.md", root=self.root, env=self.env)
        (self.root / "raw/clips/2026-11-21-more.md").write_text("# More\n", encoding="utf-8")
        more = {"takeaways": ["t"], "pages": [
            {"slug": "src-more", "type": "source", "title": "More", "index_line": "More.", "claims": ["More on [[widget]]."]},
            {"slug": "widget", "type": "tool", "title": "Widget", "index_line": "A widget.", "claims": ["Widgets are cheap."]}]}
        self.set_replies({"Make the wiki patch": json.dumps(more), "Arrange the items": json.dumps(PLAN)})
        r = run("ingest", "raw/clips/2026-11-21-more.md", root=self.root, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(any("Arrange the items" in p for p in self.prompts()))
        page = (self.root / "wiki/widget.md").read_text(encoding="utf-8")
        self.assertNotIn("<!-- box:", page, "rewritten into one body")
        self.assertIn("Widgets run on Windows. (raw/clips/2026-11-20-demo.md)", page)
        self.assertIn("Widgets are cheap. (raw/clips/2026-11-21-more.md)", page)

    def test_ingest_defaults_to_haiku_and_rewrites_stay_on_sonnet(self):
        (self.root / "wiki/widget.md").write_text(
            "---\ntype: tool\nsources: [raw/old.md]\nconfirmed: 2026-11-01\n---\n# Widget\n"
            "<!-- box:old -->\n- Old fact. (raw/old.md)\n<!-- /box -->\n", encoding="utf-8")
        result = run("ingest", "raw/clips/2026-11-20-demo.md", root=self.root, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = [json.loads(line)["argv"] for line in self.calls.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([args[args.index("--model") + 1] for args in calls], ["haiku", "sonnet"])

    def test_bad_patch_changes_nothing(self):
        self.set_replies({"Make the wiki patch": "not json at all"})
        r = run("ingest", "raw/clips/2026-11-20-demo.md", root=self.root, env=self.env)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(list((self.root / "wiki").iterdir()), [])
        self.assertEqual((self.root / "log.md").read_text(encoding="utf-8"), "# Log\n")

    def test_missing_source(self):
        r = run("ingest", "raw/clips/nope.md", root=self.root, env=self.env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("not found", r.stderr)
        self.assertEqual(self.prompts(), [])

    def test_consolidate_pure_logic(self):
        r = run("consolidate", "self-test", root=self.root, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("self-test ok", r.stdout)


if __name__ == "__main__":
    unittest.main()
