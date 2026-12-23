"""Only explicit references to delivered pages can affect later ranking."""
import json
import os
import unittest
from datetime import datetime

from helpers import run, temp_root


class Feedback(unittest.TestCase):
    def setUp(self):
        tmp, self.root = temp_root()
        self.addCleanup(tmp.cleanup)
        for folder in ("wiki", ".state"):
            (self.root / folder).mkdir()
        (self.root / ".state/nightly.lock").touch()
        (self.root / "index.md").write_text("- [[alpha]]: quota policy\n- [[bravo]]: quota policy\n")
        for slug in ("alpha", "bravo"):
            (self.root / f"wiki/{slug}.md").write_text(f"- {slug} policy choice.\n")
        self.local = dict(HOME=str(self.root), USERPROFILE=str(self.root), BRAIN_QMD="no-such-qmd")
        self.mode("shadow")

    def mode(self, mode):
        (self.root / "brain.json").write_text(json.dumps(
            dict(recall_learning=mode, context_roots=[str(self.root)])))

    def hook(self, sid, *, codex=False, prompt="what is the quota policy for this", reply=None, cwd=None):
        data = dict(cwd=str(cwd or self.root), session_id=sid)
        command = ["qmd-hook"] + (["--codex"] if codex else [])
        if reply is not None:
            if "BRAIN_NOW" in self.local:
                stamp = datetime.fromisoformat(self.local["BRAIN_NOW"]).timestamp()
                os.utime(self.root / ".state/nightly.lock", (stamp, stamp))
            data.update(hook_event_name="Stop", last_assistant_message=reply)
            command = ["gate"]
        else:
            data.update(prompt=prompt)
        r = run(*command, root=self.root, env=self.local, stdin=json.dumps(data))
        self.assertEqual(r.returncode, 0, r.stderr)
        if reply is not None:
            self.assertEqual(r.stdout.strip(), "skip running")
        else:
            text = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"] if codex else r.stdout
            return text.partition("Selected wiki excerpts:")[2]

    def assert_citations_promote(self):
        self.mode("on")
        for sid in ("positive-one", "positive-two"):
            self.assertIn("[[bravo]]", self.hook(sid))
            self.hook(sid, reply="[[bravo]]")
        shown = self.hook("positive-probe")
        self.assertLess(shown.index("[[bravo]]"), shown.index("[[alpha]]"))

    def test_shadow_then_learn_from_distinct_sessions_across_clients(self):
        self.assertIn("[[bravo]]", self.hook("private-session"))
        self.hook("private-session", reply="See [[bravo]].")
        self.hook("private-session", reply="See [[bravo]].")
        (self.root / "wiki/bravo.md").write_text("- Updated bravo policy choice.\n")
        self.assertIn("Updated bravo", self.hook("private-session"))
        self.hook("private-session", reply="Updated [[bravo]].")
        self.mode("on")
        self.assertTrue(self.hook("second", codex=True).strip().startswith("> [[alpha]]"))
        self.hook("second", codex=True, reply="See wiki/bravo.md")
        self.mode("shadow")
        self.assertTrue(self.hook("third").strip().startswith("> [[alpha]]"))
        suite = self.root / ".state/exam.jsonl"
        suite.write_text(json.dumps(dict(prompt="what is the quota policy for this", page="bravo", contains="choice")))
        report = json.loads(run("exam", root=self.root, env=self.local).stdout)
        self.assertEqual((report["top1"], report["learned_top1"]), (0, 1))
        self.mode("on")
        learned = self.hook("fourth", codex=True)
        self.assertLess(learned.index("[[bravo]]"), learned.index("[[alpha]]"))
        self.assertTrue(self.hook("fifth", prompt="what is the quota policy exception for this").strip().startswith("> [[alpha]]"))
        for path in (self.root / ".state/recent").glob("*.feedback"):
            for value in ("private-session", "quota", "bravo"):
                self.assertNotIn(value, path.read_text())

    def test_unshown_or_uncited_notes_cannot_earn_credit(self):
        self.mode("on")
        for i in ("one", "two"):
            self.hook(i, reply="[[bravo]]")
            self.hook(i)
            self.hook(i, reply="bravo is a common word")
        path, = (self.root / ".state/recent").glob("*.feedback")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), [])
        self.assertTrue(self.hook("third").strip().startswith("> [[alpha]]"))
        self.assert_citations_promote()

    def test_opposite_queries_and_expired_votes_keep_the_default(self):
        self.mode("on")
        self.local["BRAIN_NOW"] = "2026-10-10T09:00:00"
        for sid in ("one", "two"):
            self.hook(sid, prompt="do enable quota policy")
            self.hook(sid, reply="[[bravo]]")
        trained = self.hook("trained", prompt="do enable quota policy")
        self.assertLess(trained.index("[[bravo]]"), trained.index("[[alpha]]"))
        variant = self.hook("variant", prompt="  DO   enable  QUOTA policy  ")
        self.assertLess(variant.index("[[bravo]]"), variant.index("[[alpha]]"))
        reordered = self.hook("reordered", prompt="do enable policy quota")
        self.assertLess(reordered.index("[[alpha]]"), reordered.index("[[bravo]]"))
        first = self.hook("three", prompt="do not enable quota policy")
        self.assertTrue(first.strip().startswith("> [[alpha]]"))
        self.local["BRAIN_NOW"] = "2026-11-11T09:00:00"
        self.assertTrue(self.hook("four", prompt="do enable quota policy").strip().startswith("> [[alpha]]"))

        path, = (self.root / ".state/recent").glob("*.feedback")
        rows = json.loads(path.read_text())
        self.assertEqual(len(rows), 1)
        self.assertIs(rows[0][-1], False)

    def test_invalid_learning_state_is_not_trusted_or_rewritten(self):
        self.mode("on")
        for sid in ("one", "two"):
            self.assertIn("[[bravo]]", self.hook(sid))
            self.hook(sid, reply="[[bravo]]")
        path, = (self.root / ".state/recent").glob("*.feedback")
        rows = json.loads(path.read_text())
        self.assertEqual(len(rows), 2)
        trained = self.hook("control")
        self.assertLess(trained.index("[[bravo]]"), trained.index("[[alpha]]"))
        for row in rows:
            self.assertIs(row[-1], True)
            row[-1] = "false"
        path.write_text(json.dumps(rows))
        fallback = self.hook("another")
        self.assertLess(fallback.index("[[alpha]]"), fallback.index("[[bravo]]"))
        self.assertEqual(json.loads(path.read_text()), rows)

    def test_citing_a_page_not_delivered_for_the_pending_prompt_earns_no_vote(self):
        self.mode("on")
        index = self.root / "index.md"
        original = index.read_text()
        index.write_text("- [[alpha]]: quota policy\n")
        for sid in ("one", "two"):
            shown = self.hook(sid)
            self.assertIn("[[alpha]]", shown)
            self.assertNotIn("[[bravo]]", shown)
            self.hook(sid, reply="See [[bravo]].")
        index.write_text(original)
        order = self.hook("three")
        self.assertLess(order.index("[[alpha]]"), order.index("[[bravo]]"))
        self.assert_citations_promote()

    def test_late_stop_does_not_vote(self):
        self.mode("on")
        self.local["BRAIN_NOW"] = "2026-10-10T09:00:00"
        for sid in ("one", "two"):
            self.assertIn("[[bravo]]", self.hook(sid))
        self.local["BRAIN_NOW"] = "2026-10-10T10:00:01"
        for sid in ("one", "two"):
            self.hook(sid, reply="[[bravo]]")
        order = self.hook("new")
        self.assertLess(order.index("[[alpha]]"), order.index("[[bravo]]"))
        self.assert_citations_promote()

    def test_votes_do_not_cross_resolved_projects_with_the_same_name(self):
        a, b = [self.root / folder / "atlas" for folder in ("first", "second")]
        for project in (a, b):
            (project / ".git").mkdir(parents=True)
        (self.root / "wiki/atlas.md").write_text("- [[alpha]] and [[bravo]]")
        self.mode("on")
        for sid in ("one", "two"):
            self.assertIn("[[bravo]]", self.hook(sid, cwd=a))
            self.hook(sid, cwd=a, reply="[[bravo]]")
        trained = self.hook("three", cwd=a)
        other = self.hook("four", cwd=b)
        self.assertLess(trained.index("[[bravo]]"), trained.index("[[alpha]]"))
        self.assertLess(other.index("[[alpha]]"), other.index("[[bravo]]"))

    def test_empty_new_delivery_cancels_the_previous_pending_vote(self):
        self.mode("on")
        for sid in ("one", "two"):
            self.assertIn("[[bravo]]", self.hook(sid))
            self.assertEqual(self.hook(sid), "")
            self.hook(sid, reply="[[bravo]]")
        shown = self.hook("probe")
        self.assertLess(shown.index("[[alpha]]"), shown.index("[[bravo]]"))
        self.assert_citations_promote()

    def test_learning_is_opt_in(self):
        (self.root / "brain.json").write_text(json.dumps({"context_roots": [str(self.root)]}))
        for sid in ("one", "two", "three"):
            shown = self.hook(sid)
            self.assertLess(shown.index("[[alpha]]"), shown.index("[[bravo]]"))
            self.hook(sid, reply="[[bravo]]")
        self.assertEqual(list((self.root / ".state/recent").glob("*.feedback")), [])
        self.assert_citations_promote()

    def test_only_the_latest_prompt_can_earn_a_vote(self):
        self.mode("on")
        latest = "quota policy details"
        page = self.root / "wiki/bravo.md"
        for sid in ("one", "two"):
            self.assertIn("[[bravo]]", self.hook(sid))
            page.write_text(f"- Updated choice for {sid}.\n")
            self.assertIn("[[bravo]]", self.hook(sid, prompt=latest))
            self.hook(sid, reply="[[bravo]]")
        old = self.hook("old")
        new = self.hook("new", prompt=latest)
        self.assertLess(old.index("[[alpha]]"), old.index("[[bravo]]"))
        self.assertLess(new.index("[[bravo]]"), new.index("[[alpha]]"))

    def test_equal_qualifying_vote_counts_preserve_default_order(self):
        self.mode("on")
        for i, slug in enumerate(("bravo", "bravo", "alpha", "alpha")):
            order = self.hook(str(i))
            self.assertIn("[["+slug+"]]", order)
            if i == 2:
                self.assertLess(order.index("[[bravo]]"), order.index("[[alpha]]"))
            self.hook(str(i), reply="[["+slug+"]]")
        order = self.hook("probe")
        self.assertLess(order.index("[[alpha]]"), order.index("[[bravo]]"))

    def test_pending_storage_is_bounded_and_evicts_the_oldest_record(self):
        self.hook("seed")
        path, = (self.root / ".state/recent").glob("*.feedback")
        seed, = json.loads(path.read_text())
        rows = [[seed[0]-1000+i, f"{i:064x}", *seed[2:]] for i in range(1000)]
        path.write_text(json.dumps(rows))
        self.hook("new-session")
        kept = json.loads(path.read_text())
        self.assertEqual(len(kept), 1000)
        self.assertEqual(kept[:-1], rows[1:])
        self.assertNotIn(kept[-1][1], {r[1] for r in rows})
