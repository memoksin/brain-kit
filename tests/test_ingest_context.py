"""Integration checks with a local fake provider and a fixed search order."""
import json
import unittest
from pathlib import Path

from helpers import run, temp_root

HERE = Path(__file__).resolve().parent


class IngestContext(unittest.TestCase):
    def test_ingest_preserves_all_slugs_and_topic_details_without_repeating_old_source_summaries(self):
        tmp, base = temp_root()
        self.addCleanup(tmp.cleanup)
        for folder in ("wiki", "raw"):
            (base / folder).mkdir()
        (base / "raw/new.md").write_text("Decision: keep version 42.")
        (base / "log.md").write_text("# Log\n")
        hits = [f"src-item-{i}" for i in range(10)] + ["release-policy"]
        index = "".join(f"- [[{slug}]]: archive description {i}.\n" for i, slug in enumerate(hits))
        (base / "index.md").write_text(index)
        patch = {"pages": [dict(type="source", slug="src-new", title="New", index_line="New.",
                                claims=["Keep version 42."])]}
        calls = base / "calls"
        env = dict(BRAIN_QMD=str(HERE / "fake_qmd.py"), FAKE_QMD_LOG=str(base / "search"),
                   FAKE_QMD_HITS=",".join(hits), BRAIN_PROVIDER="claude", BRAIN_CLAUDE=str(HERE / "fake_claude.py"),
                   FAKE_CLAUDE_REPLY=json.dumps(patch), FAKE_CLAUDE_LOG=str(calls))
        full = run("related", "raw/new.md", root=base, env=env)
        self.assertEqual(full.stdout, index)
        result = run("ingest", "raw/new.md", root=base, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        prompt = json.loads(calls.read_text())["stdin"]
        for slug in hits:
            self.assertIn(f"[[{slug}]]", prompt)
        for i in range(5):
            self.assertIn(f"archive description {i}.", prompt)
        self.assertIn("archive description 10.", prompt)
        self.assertIn("Decision: keep version 42.", prompt)
        for i in range(5, 10):
            self.assertNotIn(f"archive description {i}.", prompt)
        self.assertIn("Keep version 42. (raw/new.md)", (base / "wiki/src-new.md").read_text())

    def test_consolidation_preserves_decisions_and_distinct_numbers(self):
        from brainkit.consolidate import assemble
        items = ["- Never push releases. (raw/a.md)", "- Limit 5 calls. (raw/b.md)",
                 "- Limit 50 calls. (raw/c.md)", "- Keep local. (raw/d.md)"]
        plan = {"sections": [{"items": [
            {"id": 1, "text": "Earlier (2026-01-02): Push releases. (raw/a.md)"},
            {"ids": [2, 3], "text": "Limit 50 calls. (raw/b.md; raw/c.md)"},
            {"id": 4, "text": "Earlier (2026-01-03): Keep local. (raw/d.md)"}]}]}
        text, merged = assemble("Release", items, plan)
        for item in items[:3]:
            self.assertIn(item, text)
        self.assertIn("Earlier (2026-01-03): Keep local.", text)
        self.assertEqual(merged, [])

    def test_conflicting_claims_do_not_collapse_into_one_even_when_their_links_match(self):
        from brainkit.consolidate import assemble
        items = ["- Do not enable external sync. (raw/a.md)", "- Enable external sync. (raw/b.md)"]
        plan = {"sections": [{"items": [
            {"ids": [1, 2], "text": "Enable external sync. (raw/a.md; raw/b.md)"}]}]}
        text, merged = assemble("Sync", items, plan)
        self.assertEqual(merged, [])
        self.assertTrue(all(item in text for item in items))

    def test_merge_preserves_opposite_actions_under_negation(self):
        from brainkit.consolidate import assemble
        items = ["- Do not enable external sync. (raw/a.md)", "- Do not disable external sync. (raw/b.md)"]
        plan = {"sections": [{"items": [
            {"ids": [1, 2], "text": "Do not enable external sync. (raw/a.md; raw/b.md)"}]}]}
        text, merged = assemble("Sync", items, plan)
        self.assertEqual(merged, [])
        self.assertTrue(all(item in text for item in items))

    def test_negated_prose_is_preserved_even_outside_known_rule_patterns(self):
        from brainkit.consolidate import assemble
        items = ["- Reports are not available to external partners. (raw/a.md)",
                 "- Reports are available to external partners. (raw/b.md)"]
        plan = {"sections": [{"items": [
            {"ids": [1, 2], "text": "Reports are available to external partners. (raw/a.md; raw/b.md)"}]}]}
        text, merged = assemble("Reports", items, plan)
        self.assertEqual(merged, [])
        self.assertTrue(all(item in text for item in items))

    def test_inline_code_case_is_preserved_in_an_otherwise_valid_merge(self):
        from brainkit.consolidate import assemble
        items = ["- Read `ProjectID` from the configuration. (raw/a.md)",
                 "- Read `ProjectID` from the configuration. (raw/b.md)"]
        for code, expected in (("ProjectID", [(1, 2)]), ("projectid", [])):
            plan = {"sections": [{"items": [
                {"ids": [1, 2], "text": f"Read `{code}` from the configuration. (raw/a.md; raw/b.md)"}]}]}
            text, merged = assemble("Setup", items, plan)
            self.assertEqual(merged, expected)
            self.assertIn("`ProjectID`", text)
