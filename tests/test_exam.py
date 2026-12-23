"""Private, read-only memory checks through the CLI."""
import json
import unittest
from datetime import datetime

from helpers import run, temp_root


class Exam(unittest.TestCase):
    def setUp(self):
        tmp, self.base = temp_root()
        self.addCleanup(tmp.cleanup)
        for folder in ("wiki", ".state"):
            (self.base / folder).mkdir()
        self.suite = self.base / ".state/exam.jsonl"
        (self.base / "index.md").write_text("- [[atlas]]: quota policy\n- [[other]]: quota policy\n")
        (self.base / "wiki/atlas.md").write_text("- Private quota policy requires approval.\n")
        (self.base / "wiki/other.md").write_text("- Secret unrelated evidence.\n")

    def test_requires_the_right_answer_on_the_right_page_and_checks_abstention(self):
        cases = [dict(prompt="quota policy", page="atlas", contains="requires approval"),
                 dict(prompt="quota policy", page="atlas", contains="secret"),
                 dict(prompt="xyzzy", page=None),
                 dict(prompt="quota policy", page="other", contains="secret", project="atlas"),
                 dict(prompt="quota policy", page=None)]
        self.suite.write_text("\n".join(map(json.dumps, cases)))
        r = run("exam", root=self.base)
        self.assertEqual(r.returncode, 1, r.stderr)
        summary = json.loads(r.stdout)
        self.assertEqual((summary["passed"], summary["total"], summary["failed"]), (2, 5, [2, 4, 5]))
        self.assertEqual(summary["top1"], 1)
        self.assertEqual(summary["comparable"], 2)
        self.assertEqual(summary["baseline_top1"], 1)
        self.assertEqual(summary["learned_top1"], 1)
        self.assertEqual(summary["missing_page"], [4])
        self.assertEqual(summary["missing_answer"], [2])
        self.assertNotIn("secret", r.stdout.lower())
        self.assertEqual(list(self.suite.parent.iterdir()), [self.suite])

    def test_malformed_input_is_not_a_pass_and_does_not_leak_answers(self):
        self.suite.write_text('{"prompt": "private question", "page": "../notes"}')
        r = run("exam", root=self.base)
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("private question", r.stderr + r.stdout)

    def test_nightly_checks_private_suite_once_a_week_without_blocking_ingest(self):
        from pathlib import Path
        from helpers import run
        self.suite.write_text(json.dumps(dict(prompt="quota policy", page="atlas", contains="private absent answer sentinel")))
        local = dict(HOME=str(self.base), USERPROFILE=str(self.base), BRAIN_QMD="no-such-qmd",
                     BRAIN_NOTIFY_LOG=str(self.base / "alerts"),
                     BRAIN_CLAUDE=str(Path(__file__).with_name("fake_claude.py")),
                     BRAIN_CODEX=str(Path(__file__).with_name("fake_codex.py")))
        pending = self.base / "raw/notes/2026-12-10-nightly-demo.md"
        pending.parent.mkdir(parents=True)
        pending.write_text("A synthetic update.")
        (self.base / "log.md").write_text("# Log\n")
        patch = dict(pages=[dict(slug="src-demo", type="source", title="Update", index_line="Change.",
                                 claims=["A synthetic update."])])
        local.update(BRAIN_PROVIDER="claude", FAKE_CLAUDE_LOG=str(self.base / "calls"),
                     FAKE_CLAUDE_REPLY=json.dumps(patch), FAKE_QMD_LOG=str(self.base / "search"))
        state = self.base / ".state/nightly.json"
        def check(day):
            r = run("nightly", root=self.base, env=dict(local, BRAIN_NOW=f"2026-12-{day}T08:00:00"))
            self.assertEqual(r.returncode, 0, r.stderr)
            return json.loads(state.read_text())["exam"]["failed"]
        self.assertEqual(check(10), [1])
        self.assertEqual(json.loads(state.read_text())["ingested"], 1)
        self.assertIn("A synthetic update.", (self.base / "wiki/src-demo.md").read_text())
        digest = (self.base / "inbox/digest/2026-12-10.md").read_text(encoding="utf-8")
        self.assertIn("Memory exam: 0/1", digest)
        self.assertNotIn("quota policy", digest)
        self.assertNotIn("private absent answer sentinel", digest)
        saved = state.read_text(encoding="utf-8")
        self.assertNotIn("quota policy", saved)
        self.assertNotIn("private absent answer sentinel", saved)
        self.suite.write_text(json.dumps(dict(prompt="quota policy", page="atlas", contains="approval")))
        self.assertEqual(check(11), [1])
        self.assertEqual(check(16), [1])
        for day in (11, 16):
            path = self.base / f"inbox/digest/2026-12-{day}.md"
            if path.exists():
                self.assertNotIn("Memory exam", path.read_text(encoding="utf-8"))
        self.assertEqual(json.loads(state.read_text())["exam_at"], int(
            datetime.fromisoformat("2026-12-10T08:00:00").timestamp()))
        self.assertEqual(check(17), [])

    def test_multiword_name_recovers_hyphenated_page_despite_generic_matches(self):
        names = ["a-engine-kit", "b-engine-kit", "c-engine-kit", "engine-kit"]
        (self.base / "index.md").write_text("".join(
            f"- [[{slug}]]: session cache limits\n" for slug in names))
        for slug in names:
            text = "Current decision." if slug == "engine-kit" else "Other."
            (self.base / "wiki" / (slug+".md")).write_text("- "+text)
        self.suite.write_text(json.dumps(dict(prompt="Engine Kit session cache limits", page="engine-kit",
                                              contains="Current decision.")))
        r = run("exam", root=self.base)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["top1"], 1)

    def test_broken_index_cannot_pass_an_abstention_case(self):
        self.suite.write_text(json.dumps(dict(prompt="nonsense", page=None)))
        (self.base / "index.md").unlink()
        self.assertEqual(run("exam", root=self.base).returncode, 2)

    def test_suite_size_boundaries(self):
        row = json.dumps(dict(prompt="quota policy", page="atlas", contains="approval"))
        for size in (0, 100, 101):
            with self.subTest(size=size):
                self.suite.write_text("\n".join([row]*size))
                r = run("exam", root=self.base)
                self.assertEqual(r.returncode, 0 if size == 100 else 2, r.stderr)
                if size == 100:
                    self.assertEqual(json.loads(r.stdout)["passed"], 100)
