"""Only machine-generated assistant footers are omitted from harvest packets."""
import unittest

from brainkit import memory
from helpers import temp_root


class HarvestText(unittest.TestCase):
    def test_packet_preserves_user_examples_decisions_and_queue_identity(self):
        tmp, base = temp_root()
        self.addCleanup(tmp.cleanup)
        footer = ("<oai-mem-citation>\n<citation_entries>\nMEMORY.md:1-2|note=[fixture]\n"
                  "</citation_entries>\n<rollout_ids>\n</rollout_ids>\n</oai-mem-citation>")
        messages = [("user", "Preserve this example.\n"+footer), ("assistant", "Decision: keep A.\n"+footer),
                    ("assistant", "Discussion\n"+footer+"\nDo not drop B."),
                    ("assistant", "Unclosed\n<oai-mem-citation>\nKeep C.")]
        rows = [dict(type=role, uuid=str(i), timestamp=memory.utc(1), message=dict(content=body))
                for i, (role, body) in enumerate(messages)]
        with memory.database(base) as db:
            memory.enqueue(db, "demo", "s1", 1, rows, "", "9999", set())
            out = base / "out"
            memory.packets(db, out, 2, 30000)
            path, = out.glob("*.txt")
            text = path.read_text(encoding="utf-8")
            self.assertIn("USER: Preserve this example.\n"+footer, text)
            self.assertIn("AI: Decision: keep A.\nAI: Discussion", text)
            self.assertIn(footer+"\nDo not drop B.", text)
            self.assertIn("Keep C.", text)
            old_id = memory.digest("s1", "1", 0, "AI: Decision: keep A.\n" + footer)
            self.assertEqual(db.execute("SELECT count(*) FROM messages WHERE id=?", (old_id,)).fetchone()[0], 1)
            memory.mark(db, [path], "done")
            memory.enqueue(db, "demo", "s1", 1, rows, "", "9999", set())
            self.assertEqual(memory.packets(db, out, 2, 30000), 0)

    def test_fragment_starting_with_ai_is_still_user_data_and_malformed_footers_survive(self):
        tmp, base = temp_root()
        self.addCleanup(tmp.cleanup)
        footer = ("\n<oai-mem-citation>\n<citation_entries>\nMEMORY.md:1-2|note=[fixture]\n"
                  "</citation_entries>\n<rollout_ids>\n</rollout_ids>\n</oai-mem-citation>")
        user = "x" * (24000 - len("USER: ")) + "AI: user example" + footer
        bad = "End" + footer.replace("MEMORY.md:1-2|note=[fixture]", "Retain this fact")
        rows = [dict(type=role, timestamp=memory.utc(1), message=dict(content=body))
                for role, body in [("user", user), ("assistant", bad), ("assistant", "Real answer" + footer)]]
        with memory.database(base) as db:
            memory.enqueue(db, "demo", "s1", 1, rows, "", "9999", set())
            out = base / "out"
            memory.packets(db, out, 2, 30000)
            text = next(out.glob("*.txt")).read_text(encoding="utf-8")
            self.assertTrue("AI: user example" + footer in text)
            self.assertIn(bad, text)
            self.assertEqual(text.count(footer), 1)
            self.assertTrue(text.endswith("AI: Real answer\n"))

    def test_fact_points_only_to_the_exact_packet(self):
        import json
        tmp, base = temp_root()
        self.addCleanup(tmp.cleanup)
        item = dict(kind="decision", project="demo", date="2026-12-20", source="long-sample.txt (2026-12-20)")
        with memory.database(base) as db:
            memory.store_facts(db, [item], [base / "sample.txt", base / "long-sample.txt"])
            sources, = db.execute("SELECT sources FROM facts").fetchone()
            self.assertEqual(list(json.loads(sources)), ["long-sample.txt"])
