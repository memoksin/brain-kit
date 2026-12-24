"""Local evidence retrieval without a model or query subprocess."""
import tempfile
import unittest
from pathlib import Path

from brainkit.selection import select


class Selection(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.wiki = self.base / "wiki"
        self.wiki.mkdir()
        (self.base / "index.md").write_text(
            "- [[brain-kit]]: Agent memory and nightly capture.\n"
            "- [[decode-gaze]]: DECODE gaze model comparison.\n"
            "- [[oranges]]: Citrus fruit.\n", encoding="utf-8")
        (self.wiki / "brain-kit.md").write_text("---\ntype: project\n---\n# Brain Kit\n- Capture uses hooks.")
        (self.wiki / "decode-gaze.md").write_text("- L2CS failed the baseline.")
        (self.wiki / "oranges.md").write_text("- Secret fruit.")

    def test_turkish_question_recovers_body_and_source(self):
        out = select(self.base, "brain", "Bu brain-kit ve brain kendi kendine context toplamıyor gibi.")
        self.assertIn("Capture uses hooks.", out)
        self.assertIn("brain-kit", out)
        self.assertNotIn("type: project", out)
        self.assertNotIn("Secret fruit", out)

    def test_project_resolves_generic_followup(self):
        out = select(self.base, "decode", "Başka bir model deneyelim")
        self.assertIn("L2CS failed", out)
        self.assertNotIn("Capture uses hooks", out)

    def test_project_membership_needs_topic_evidence_or_continuation(self):
        (self.base / "index.md").write_text("- [[atlas]]: map tools\n- [[atlas-web]]: map hosting\n")
        (self.wiki / "atlas.md").write_text("- Compass orientation.")
        (self.wiki / "atlas-web.md").write_text("- Uploads.")
        def ask(prompt):
            return select(self.base, "atlas", prompt, scoped=True)
        self.assertEqual(ask("Banana bread"), "")
        self.assertIn("Compass", ask("compass"))
        self.assertNotIn("Uploads", ask("compass"))
        self.assertIn("Compass", ask("Kaldığımız yerden devam edelim"))
        self.assertIn("Compass", ask("continue"))
        self.assertEqual(ask("continue banana bread recipe"), "")

    def test_unknown_topic_abstains(self):
        self.assertEqual(select(self.base, "other", "xyzzy quux"), "")

    def test_symlink_cannot_escape_wiki(self):
        private = self.base / "private"
        private.write_text("hidden text")
        page = self.wiki / "escape.md"
        (self.base / "index.md").write_text("- [[escape]]: unicornxyz\n")
        page.write_text("hidden text")
        self.assertIn("hidden text", select(self.base, "other", "escape"))
        page.unlink()
        page.symlink_to(private)
        self.assertNotIn("hidden text", select(self.base, "other", "escape"))

    def test_bounded_output(self):
        names = [f"capture-{'x' * 90}-{i}" for i in range(5)]
        (self.base / "index.md").write_text("".join(f"- [[{n}]]: capture notes\n" for n in names))
        for n in names:
            (self.wiki / f"{n}.md").write_text(("- Capture " + "abc " * 400 + "\n") * 6)
        out = select(self.base, "brain", "capture notes")
        self.assertEqual(out.count("[[capture-"), 3)
        self.assertEqual(len(out), 2400)

    def test_at_most_three_pages(self):
        names = [f"capture-{i}" for i in range(5)]
        (self.base / "index.md").write_text("".join(f"- [[{n}]]: capture notes\n" for n in names))
        for n in names:
            (self.wiki / f"{n}.md").write_text("- Capture works.")
        out = select(self.base, "brain", "capture notes")
        self.assertEqual(out.count("[[capture-"), 3)
        self.assertLess(len(out), 2400)

    def test_large_index_and_latest_claim(self):
        (self.base / "index.md").write_text("padding\n" * 4000 + "- [[atlas]]: measurements\n")
        (self.wiki / "atlas.md").write_text("- obsolete\n" * 2500 + "- Atlas accuracy improved.")
        self.assertIn("Atlas accuracy improved", select(self.base, "other", "Atlas accuracy"))

    def test_project_links_take_priority_over_other_project(self):
        (self.wiki / "atlas.md").write_text("- See [[decode-gaze]].")
        out = select(self.base, "atlas", "gaze model oranges", scoped=True)
        self.assertIn("L2CS", out)
        self.assertNotIn("Secret fruit", out)

    def test_turkish_search_finds_english_by_topic(self):
        (self.base / "index.md").write_text("- [[atlas]]: context collection\n- [[oranges]]: fruit\n")
        (self.wiki / "atlas.md").write_text("- Session collection is automatic.")
        self.assertIn("automatic", select(self.base, "", "Bağlam toplama nasıl çalışıyor?"))

    def test_windows_line_ends_keep_the_project_source(self):
        (self.base / "index.md").write_text("- [[gaze]]: model comparison\n")
        (self.wiki / "gaze.md").write_bytes(
            b"---\r\ntype: concept\r\nsources: [raw/notes/2026-12-01-nightly-atlas.md]\r\n---\r\n- Compared two models.\r\n")
        self.assertIn("Compared two models", select(self.base, "atlas", "model comparison", scoped=True))

    def test_project_matching_nightly_source_includes_topic_with_different_slug(self):
        (self.wiki / "decode-gaze.md").write_text(
            "---\nsources: [raw/notes/2026-12-14-nightly-atlas-2.md]\n---\n- Compared two models.")
        out = select(self.base, "atlas", "gaze model", scoped=True)
        self.assertIn("Compared two models", out)
        self.assertNotIn("Secret fruit", out)

    def test_alternative_model_query_prioritizes_project_comparisons(self):
        (self.base / "index.md").write_text(
            "- [[atlas]]: models overview\n- [[atlas-old]]: model\n- [[atlas-general]]: model\n"
            "- [[vision-model-comparison]]: model comparison\n")
        for key in ["atlas", "atlas-old", "atlas-general"]:
            (self.wiki / (key + ".md")).write_text("- An overview.")
        (self.wiki / "vision-model-comparison.md").write_text(
            "---\nsources: [raw/notes/2026-12-14-nightly-atlas.md]\n---\n- A outperformed B.")
        out = select(self.base, "atlas", "Başka bir model deneyelim", scoped=True)
        self.assertIn("A outperformed B", out)

    def test_missing_index_and_malformed_frontmatter(self):
        (self.wiki / "brain-kit.md").write_text("---\nnever shown")
        self.assertEqual(select(self.base, "", "brain-kit"), "")
        (self.wiki / "brain-kit.md").write_text("- Capture uses hooks.")
        self.assertIn("Capture uses hooks", select(self.base, "", "brain-kit"))
        (self.base / "index.md").unlink()
        self.assertEqual(select(self.base, "", "brain-kit"), "")

    def test_private_blocks_and_raw_instructions_are_omitted(self):
        (self.wiki / "atlas.md").write_text("# Atlas\n- Valid.\n```\nsecret code\n```\n<!-- hidden -->\n- Raw: topic rawmarker\n- Transcript topic talkmarker\n")
        (self.base / "index.md").write_text("- [[atlas]]: topic\n- [[../unsafe]]: topic\n")
        out = select(self.base, "atlas", "topic")
        self.assertIn("Valid.", out)
        self.assertNotIn("secret code", out)
        self.assertNotIn("hidden", out)
        self.assertNotIn("rawmarker", out)
        self.assertNotIn("talkmarker", out)
