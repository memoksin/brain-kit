"""Surface possible conflicting current decisions without modifying wiki text."""
import json
import unittest

from helpers import run, temp_root


class Conflicts(unittest.TestCase):
    def setUp(self):
        tmp, self.base = temp_root()
        self.addCleanup(tmp.cleanup)
        (self.base / "wiki").mkdir()
        (self.base / "index.md").write_text("- [[atlas]]: project\n")
        self.page = self.base / "wiki/atlas.md"

    def test_doctor_points_to_both_lines_but_does_not_quote_claims(self):
        original = ("# Atlas\n- Enable external sync. (raw/a.md)\n- Do not enable external sync. (raw/b.md)\n"
                    "- Daily limit: 50 calls. (raw/c.md)\n- Daily limit: 5 calls. (raw/d.md)\n"
                    "- Local mode is disabled.\n- Local mode is enabled.\n")
        self.page.write_text(original)
        check = run("doctor", root=self.base)
        self.assertEqual(check.returncode, 0, check.stderr)
        self.assertIn("Possible conflicting decisions: 3", check.stdout)
        for loc in ("atlas:2/3", "atlas:4/5", "atlas:6/7"):
            self.assertIn(loc, check.stdout)
        self.assertNotIn("external sync", check.stdout)
        self.assertEqual(self.page.read_text(), original)
        (self.base / "brain.json").write_text(json.dumps(dict(language="tr")))
        self.assertIn("Olası karar çelişkileri", run("doctor", root=self.base).stdout)

    def test_old_code_and_unrelated_numbers_are_not_current_decisions(self):
        self.page.write_text("# Atlas\n- Earlier (2025-01-01): Do not enable sync.\n- Enable sync.\n"
                             "```\n- Disable sync.\n```\n- Ran 10 tests.\n- Ran 15 tests.\n"
                             "- Default model: basic.\n- Default model: basic.\n")
        with self.page.open("a", encoding="utf-8") as page:
            page.write("- Quota: 5 calls.\n- Quota: 50 calls.\n")
        result = run("doctor", "--conflicts", root=self.base)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["atlas:11/12"])

    def test_conflicting_switch_cannot_be_merged_away_before_doctor(self):
        from brainkit.consolidate import assemble
        items = ["- The project sync is enabled. (raw/a.md)", "- The project sync is disabled. (raw/b.md)"]
        plan = {"sections": [{"items": [
            {"ids": [1, 2], "text": "The project sync is enabled. (raw/a.md; raw/b.md)"}]}]}
        text, merged = assemble("Sync", items, plan)
        self.assertEqual(merged, [])
        self.assertTrue(all(item in text for item in items))

    def test_conflict_listing_includes_turkish_switch_and_default_model(self):
        self.page.write_text("# Atlas\n- Gece bütçesi açık.\n- Gece bütçesi kapalı.\n"
                             "- Default model: basic.\n- Default model: premium.\n", encoding="utf-8")
        r = run("doctor", "--conflicts", root=self.base)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.splitlines(), ["atlas:2/3", "atlas:4/5"])

    def test_modal_rules_and_inline_values_without_crossing_page_boundaries(self):
        self.page.write_text("# Atlas\n- Always use local storage.\n- Never use local storage.\n"
                             "- The worker must publish drafts.\n- The worker must not publish drafts.\n"
                             "- Apply `max_jobs=4` to exports.\n- Apply `max_jobs=8` to exports.\n"
                             "- Use staging.\n- Earlier (2025-03-01): Do not use staging.\n"
                             "- Uploads are allowed.\n- Uploads are prohibited.\n")
        (self.base / "wiki/other.md").write_text("- Never use staging.\n")
        r = run("doctor", "--conflicts", root=self.base)
        self.assertEqual(r.stdout.splitlines(), ["atlas:2/3", "atlas:4/5", "atlas:6/7", "atlas:10/11"])

    def test_modal_opposites_and_historical_claims_remain_separate(self):
        from brainkit.consolidate import assemble
        pairs = [("The worker must enable external sync.", "The worker must disable external sync."),
                 ("Earlier (2025-01-01): The project sync is enabled.", "The project sync is disabled.")]
        for a,b in pairs:
            with self.subTest(a=a):
                items = [f"- {a} (raw/a.md)", f"- {b} (raw/b.md)"]
                plan = {"sections": [{"items": [
                    {"ids": [1, 2], "text": f"{a} (raw/a.md; raw/b.md)"}]}]}
                text, merged = assemble("Sync", items, plan)
                self.assertEqual(merged, [])
                self.assertTrue(all(item in text for item in items))
