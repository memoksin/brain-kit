"""Model calls may be avoided only with verifiable local evidence."""
import hashlib
import json
import unittest
from pathlib import Path

from helpers import run, temp_root

HERE = Path(__file__).resolve().parent
OLD = "The archive requires manual approval before every export."
CONTROL = "Local administrators retain the audit history for thirty days."
NEW = "The archive permits automatic approval for internal exports."


class Novelty(unittest.TestCase):
    def setUp(self):
        tmp, self.root = temp_root()
        self.addCleanup(tmp.cleanup)
        for folder in ("wiki", "raw/notes"):
            (self.root / folder).mkdir(parents=True)
        (self.root / "index.md").write_text("- [[atlas]]: archive settings\n")
        (self.root / "log.md").write_text("# Log\n")
        (self.root / "wiki/atlas.md").write_text("# Atlas\n## Choice 0\n- "+OLD+" (raw/notes/first.md)\n")
        (self.root / "raw/notes/first.md").write_text(OLD)
        self.file = self.root / "raw/notes/2026-12-20-nightly-atlas.md"
        self.calls = self.root / "calls"
        self.patch = dict(pages=[dict(slug="src-second", type="source", title="Update", index_line="Change.",
                                      claims=[NEW])])
        self.local = dict(BRAIN_PROVIDER="claude", BRAIN_CLAUDE=str(HERE / "fake_claude.py"),
                          FAKE_CLAUDE_LOG=str(self.calls), FAKE_CLAUDE_REPLY=json.dumps(self.patch),
                          BRAIN_QMD=str(HERE / "fake_qmd.py"), FAKE_QMD_LOG=str(self.root / "search"))

    def note(self, *facts):
        from brainkit.promote import step_report
        items = [dict(project="atlas", title=f"Choice {i}", kind="decision", conf="high",
                      date="2026-12-20", sid="abcd1234", bullets=["- "+fact]) for i,fact in enumerate(facts)]
        step_report(self.root, items, "2026-12-20")
        return self.file.read_bytes()

    def ingest(self):
        r = run("ingest", self.file.relative_to(self.root).as_posix(), root=self.root, env=self.local)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def add_control(self, position):
        with (self.root / "wiki/atlas.md").open("a", encoding="utf-8") as page:
            page.write(f"## Choice {position}\n- {CONTROL} (raw/notes/first.md)\n")
        with (self.root / "raw/notes/first.md").open("a", encoding="utf-8") as cited:
            cited.write("\n"+CONTROL)

    def assert_control_reused(self, position):
        prompt = json.loads(self.calls.read_text(encoding="utf-8"))["stdin"]
        self.assertNotIn(CONTROL, prompt)
        receipt = json.loads((self.root / ".patches/merge.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(receipt["reused"], [position])

    def assert_reuse_after_repair(self):
        self.note(OLD)
        self.file = self.file.with_name(self.file.stem + "-2.md")
        self.ingest()
        self.assertEqual(len(self.calls.read_text(encoding="utf-8").splitlines()), 1)
        rows = (self.root / ".patches/merge.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual([json.loads(r)["reused"] for r in rows], [[], [0]])

    def test_same_source_replay_needs_no_search_or_model_but_lost_page_is_rebuilt(self):
        self.note(NEW)
        self.ingest()
        log = (self.root / "search").read_bytes()
        self.ingest()
        self.assertEqual(len(self.calls.read_text().splitlines()), 1)
        self.assertEqual((self.root / "search").read_bytes(), log)
        (self.root / "wiki/src-second.md").unlink()
        self.ingest()
        self.assertEqual(len(self.calls.read_text().splitlines()), 2)
        self.assertTrue((self.root / "wiki/src-second.md").exists())

    def test_all_known_creates_a_cited_source_without_search_or_provider(self):
        before = self.note(OLD)
        self.ingest()
        self.assertFalse(self.calls.exists())
        self.assertFalse((self.root / "search").exists())
        self.assertEqual(self.file.read_bytes(), before)
        source, = (self.root / "wiki").glob("src-*.md")
        self.assertIn("[[atlas]]", source.read_text())
        self.assertIn("(raw/notes/2026-12-20-nightly-atlas.md)", source.read_text())
        self.assertIn("ingest | raw/notes/2026-12-20-nightly-atlas.md", (self.root / "log.md").read_text())

    def test_only_exact_known_claims_are_removed_from_a_mixed_note(self):
        with (self.root / "wiki/atlas.md").open("a", encoding="utf-8") as page:
            page.write(f"## Choice 2\n- {OLD} (raw/notes/first.md)\n")
        before = self.note(OLD, NEW, OLD.replace("every", "each"))
        self.ingest()
        prompt = json.loads(self.calls.read_text())["stdin"]
        self.assertNotIn(OLD, prompt)
        self.assertIn(NEW, prompt)
        self.assertIn(OLD.replace("every", "each"), prompt)
        self.assertEqual(self.file.read_bytes(), before)
        receipt = json.loads((self.root / ".patches/merge.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(receipt["sha256"], hashlib.sha256(before).hexdigest())
        self.assertEqual(receipt["reused"], [0])
        page = (self.root / "wiki/src-second.md").read_text()
        self.assertIn("[[atlas]]", page)
        self.assertIn(NEW, page)

    def test_historical_and_medium_confidence_claims_stay_in_the_prompt(self):
        self.note(OLD, NEW, CONTROL)
        heading = "Earlier (2025-01-01): Choice 0"
        (self.root / "wiki/atlas.md").write_text(
            f"# Atlas\n## {heading}\n- {OLD} (raw/notes/first.md)\n"
            f"## Choice 1\n- {NEW} (raw/notes/first.md)\n", encoding="utf-8")
        self.add_control(2)
        text = self.file.read_text(encoding="utf-8").replace("## Choice 0", "## "+heading)
        text = text.replace("## Choice 1\n- decision · confidence high", "## Choice 1\n- decision · confidence medium")
        self.assertEqual(text.count("confidence medium"), 1)
        self.assertEqual(text.count("confidence high"), 2)
        self.file.write_text(text, encoding="utf-8")
        self.ingest()
        prompt = json.loads(self.calls.read_text())["stdin"]
        self.assertIn(NEW, prompt)
        self.assertIn(OLD, prompt)
        self.assert_control_reused(2)

    def test_equal_bullets_with_different_titles_are_not_the_same_decision(self):
        self.note(OLD, CONTROL)
        self.add_control(1)
        self.file.write_text(self.file.read_text(encoding="utf-8").replace("Choice 0", "Another deployment"), encoding="utf-8")
        self.ingest()
        self.assertIn(OLD, json.loads(self.calls.read_text())["stdin"])
        self.assert_control_reused(1)

    def test_bad_mixed_patch_cannot_mark_new_information_as_done(self):
        self.note(OLD, NEW)
        ledger = self.root / ".patches/merge.jsonl"
        ledger.parent.mkdir()
        ledger.write_text('{"source":"raw/notes/first.md"}\n')
        before = ledger.read_bytes()
        for reply in ("", '{"pages":[null]}', '{"pages":[{"slug":"x","type":[]}]}'):
            with self.subTest(reply=reply):
                self.local["FAKE_CLAUDE_REPLY"] = reply
                result = run("ingest", self.file.relative_to(self.root).as_posix(), root=self.root, env=self.local)
                self.assertEqual(result.returncode, 1)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual((self.root / "log.md").read_text(), "# Log\n")

                self.assertEqual(ledger.read_bytes(), before)
        self.local["FAKE_CLAUDE_REPLY"] = json.dumps(self.patch)
        self.ingest()
        requests = self.calls.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(requests), 4)
        for request in requests:
            prompt = json.loads(request)["stdin"]
            self.assertNotIn(OLD, prompt)
            self.assertIn(NEW, prompt)
        self.assertIn(NEW, (self.root / "wiki/src-second.md").read_text())
        receipts = ledger.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(receipts), 2)
        self.assertEqual(json.loads(receipts[-1])["reused"], [0])

    def test_conflicting_project_cannot_suppress_an_exact_claim(self):
        self.note(OLD)
        original = (self.root / "wiki/atlas.md").read_bytes()
        with (self.root / "wiki/atlas.md").open("a", encoding="utf-8") as page:
            page.write("- Enable sync.\n- Disable sync.\n")
        self.ingest()
        self.assertIn(OLD, json.loads(self.calls.read_text(encoding="utf-8"))["stdin"])

        (self.root / "wiki/atlas.md").write_bytes(original)
        self.assert_reuse_after_repair()

    def test_frontmatter_is_not_proof_and_immutable_source_changes_are_flagged(self):
        self.note(NEW)
        self.ingest()
        page = self.root / "wiki/src-second.md"
        page.write_text(page.read_text().split("<!-- box:")[0])
        self.ingest()
        self.assertIn(NEW, page.read_text())
        self.file.write_text(self.file.read_text(encoding="utf-8").replace(NEW, "A new condition."), encoding="utf-8")
        r = run("ingest", self.file.relative_to(self.root).as_posix(), root=self.root, env=self.local)
        self.assertEqual(r.returncode, 1)
        self.assertIn("new source", r.stderr)

    def test_failed_consolidation_is_reported_then_retried_without_reingesting(self):
        self.note(NEW)
        existing = self.root / "wiki/src-second.md"
        existing.write_text("---\ntype: source\nsources: [raw/notes/first.md]\n---\n# Update\n"
                            "<!-- box:first -->\n- First. (raw/notes/first.md)\n<!-- /box -->\n")
        replies = self.root / "answers.json"
        replies.write_text(json.dumps({"Make the wiki patch": json.dumps(self.patch),
                                       "Arrange the items": "malformed plan"}))
        self.local["FAKE_CLAUDE_REPLIES"] = str(replies)
        result = run("ingest", self.file.relative_to(self.root).as_posix(), root=self.root, env=self.local)
        self.assertEqual(result.returncode, 1)
        replies.write_text(json.dumps({"Arrange the items": '{"sections":[{"items":[1,2]}]}'}))
        self.ingest()
        self.assertEqual(self.calls.read_text().count("Make the wiki patch"), 1)
        self.assertNotIn("<!-- box:", existing.read_text())
        self.assertIn("First.", existing.read_text())
        self.assertIn(NEW, existing.read_text())

    def test_removed_known_claim_invalidates_receipt(self):
        self.note(OLD)
        self.ingest()
        self.assertFalse(self.calls.exists())
        (self.root / "wiki/atlas.md").write_text("# Atlas\n")
        self.ingest()
        self.assertTrue(self.calls.exists())
        self.assertIn(OLD, json.loads(self.calls.read_text())["stdin"])

    def test_orphan_box_marker_is_not_a_successful_merge(self):
        self.note(NEW)
        self.ingest()
        page = self.root / "wiki/src-second.md"
        text = page.read_text()
        page.write_text("\n".join(line for line in text.splitlines() if not line.startswith("- ")))
        result = run("ingest", self.file.relative_to(self.root).as_posix(), root=self.root, env=self.local)
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing", result.stderr)

    def test_partial_match_preserves_the_whole_decision(self):
        self.note(OLD+"\n- "+NEW, CONTROL)
        self.add_control(1)
        self.ingest()
        prompt = json.loads(self.calls.read_text(encoding="utf-8"))["stdin"]
        self.assertIn("- "+OLD+"\n- "+NEW, prompt)
        self.assert_control_reused(1)

    def test_missing_cited_raw_file_prevents_reuse(self):
        self.note(OLD)
        (self.root / "raw/notes/first.md").unlink()
        self.ingest()
        self.assertIn(OLD, json.loads(self.calls.read_text(encoding="utf-8"))["stdin"])
        self.assertEqual(json.loads((self.root / ".patches/merge.jsonl").read_text())["reused"], [])
        (self.root / "raw/notes/first.md").write_text(OLD)
        self.assert_reuse_after_repair()

    def test_receipt_requires_the_same_reused_positions(self):
        self.note(OLD, NEW)
        self.ingest()
        (self.root / "wiki/atlas.md").write_text(f"# Atlas\n## Choice 1\n- {NEW} (raw/notes/first.md)\n")
        restored = dict(slug="atlas", type="project", title="Atlas", index_line="Archive settings", claims=[OLD])
        self.local["FAKE_CLAUDE_REPLY"] = json.dumps(dict(pages=[*self.patch["pages"], restored]))
        self.ingest()
        page = (self.root / "wiki/atlas.md").read_text(encoding="utf-8")
        self.assertIn(f"{OLD} (raw/notes/2026-12-20-nightly-atlas.md)", page)
        self.assertIn(NEW, page)
        first, second = [json.loads(row)["stdin"] for row in self.calls.read_text(encoding="utf-8").splitlines()]
        self.assertIn(NEW, first)
        self.assertNotIn(OLD, first)
        self.assertIn(OLD, second)
        self.assertNotIn(NEW, second)
        rows = (self.root / ".patches/merge.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual([json.loads(r)["reused"] for r in rows], [[0], [1]])
