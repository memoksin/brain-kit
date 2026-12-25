"""Search layer over qmd: find, the per-prompt hook, related. Truth: old bin/q, bin/qmd-hook, bin/related."""
import json
import os
import unittest
from pathlib import Path

from helpers import run, temp_root

FAKE = str(Path(__file__).resolve().parent / "fake_qmd.py")
INDEX = """# Index

## Tools
- [[qmd]]: local Markdown search with BM25 and vectors.
- [[brain-kit]]: second brain plugin for Claude Code.
- [[zotero]]: reference manager for papers.
"""


class Search(unittest.TestCase):
    def setUp(self):
        d, base = temp_root()
        self.addCleanup(d.cleanup)
        self.root = base / "brain"
        (self.root / "wiki").mkdir(parents=True)
        (self.root / "index.md").write_text(INDEX, encoding="utf-8")
        self.log = base / "qmd.jsonl"
        self.env = {"BRAIN_QMD": FAKE, "FAKE_QMD_LOG": str(self.log)}

    def calls(self):
        return [json.loads(l) for l in self.log.read_text(encoding="utf-8").splitlines()] if self.log.exists() else []

    def test_find_refreshes_then_prints_index_lines(self):
        r = run("find", "--all", "local search tool", root=self.root, env={**self.env, "FAKE_QMD_HITS": "qmd,ghost"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), ["- [[qmd]]: local Markdown search with BM25 and vectors.",
                                                 "- [[ghost]]: (not in index.md)"])
        c = self.calls()
        self.assertEqual([x["argv"][0] for x in c], ["update", "embed", "query"])
        self.assertEqual(c[2]["argv"], ["query", "local search tool", "-n", "40", "--files", "--no-rerank"])
        self.assertEqual(Path(c[2]["cwd"]).resolve(), self.root.resolve())

    def test_find_filters_before_limiting_and_keeps_discovery(self):
        names = [f"store-{i}" for i in range(10)]
        (self.root / "index.md").write_text(
            "".join(f"- [[{key}]]: local Turkish stores\n" for key in names)
            + "- [[radio]]: speech synthesis\n- [[studio]]: TTS samples\n")
        env = dict(self.env, FAKE_QMD_HITS=",".join(names + ["radio", "studio"]))
        query = "Turkish local TTS"
        focused = run("find", query, root=self.root, env=env)
        calls = self.calls()
        self.assertEqual([c["argv"][0] for c in calls], ["update", "embed", "query"])
        self.assertEqual(calls[-1]["argv"], ["query", query, "-n", "40", "--files", "--no-rerank"])
        self.assertEqual(Path(calls[-1]["cwd"]).resolve(), self.root.resolve())
        self.assertEqual(focused.stdout.splitlines(), ["- [[radio]]: speech synthesis", "- [[studio]]: TTS samples"])
        self.assertEqual(len(run("find", "--all", query, root=self.root, env=env).stdout.splitlines()), 12)
        self.assertEqual(len(run("find", "stores", root=self.root, env=env).stdout.splitlines()), 8)
        missing = run("find", "unknown", root=self.root, env=env)
        self.assertEqual((missing.returncode, missing.stdout), (0, ""))
        self.assertIn("brain find --all", missing.stderr)
        calls = self.calls()
        self.assertNotEqual(run("find", "  ", root=self.root, env=env).returncode, 0)
        self.assertEqual(self.calls(), calls)

    def test_find_distinguishes_search_failure_from_no_match(self):
        failed = run("find", "local search tool", root=self.root, env=dict(self.env, FAKE_QMD_FAIL="1"))
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("qmd search failed", failed.stderr)
        self.assertNotIn("No focused matches", failed.stderr)

    def test_common_hits_do_not_crowd_out_a_specific_late_hit(self):
        names = [f"gpu-{i}" for i in range(10)]
        (self.root / "index.md").write_text(
            "".join(f"- [[{key}]]: performance results\n" for key in names)
            + "- [[metal]]: custom kernel configuration\n")
        env = dict(self.env, FAKE_QMD_HITS=",".join(names + ["metal"]))
        focused = run("find", "Metal performance", root=self.root, env=env)
        self.assertIn("[[metal]]", focused.stdout)
        self.assertEqual(len(focused.stdout.splitlines()), 8)
        self.assertEqual(len(run("find", "Metal performance", "40", root=self.root, env=env).stdout.splitlines()), 11)

    def test_exact_terms_survive_prefix_matches(self):
        names = [f"weather-{i}" for i in range(9)]
        (self.root / "index.md").write_text(
            "".join(f"- [[{key}]]: cloudburst detection\n" for key in names)
            + "- [[server]]: cloud infrastructure\n")
        env = dict(self.env, FAKE_QMD_HITS=",".join(names + ["server"]))
        result = run("find", "cloud", root=self.root, env=env)
        expected = [f"- [[{key}]]: cloudburst detection" for key in names[:7]]
        self.assertEqual(result.stdout.splitlines(), expected + ["- [[server]]: cloud infrastructure"])

    def test_find_takes_count(self):
        run("find", "x", "5", root=self.root, env=self.env)
        self.assertEqual(self.calls()[-1]["argv"][3], "5")

    def hook(self, prompt, cwd=None, extra=None):
        payload = json.dumps({"prompt": prompt, "cwd": str(cwd or self.root)})
        return run("qmd-hook", root=self.root, env={**self.env, "FAKE_QMD_HITS": "qmd", **(extra or {})}, stdin=payload)

    def test_hook_adds_hits_for_a_real_prompt(self):
        r = self.hook("how does the local search\nwork in my wiki", extra={"FAKE_QMD_HITS": "zotero,qmd"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("qmd pages near this prompt"), r.stdout)
        self.assertIn("- [[qmd]]: local Markdown search", r.stdout)
        self.assertNotIn("[[zotero]]", r.stdout)
        self.assertIn("brain find", r.stdout)
        q = [c for c in self.calls() if c["argv"][0] == "query"][0]["argv"]
        self.assertEqual(q[1], "how does the local search work in my wiki", "newlines become spaces")
        self.assertEqual(q[3], "8")

    def test_hook_silent_for_short_commands_and_workers(self):
        for p in ("short one", "/clear the whole thing", "!ls -la something long"):
            self.assertEqual(self.hook(p).stdout, "", p)
        r = self.hook("a long enough prompt here", extra={"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"})
        self.assertEqual(r.stdout, "")
        self.assertEqual(self.calls(), [])

    def test_hook_silent_outside_the_brain(self):
        other = self.root.parent / "other-project"
        other.mkdir()
        self.assertEqual(self.hook("a long enough prompt about something", cwd=other).stdout, "")
        self.assertEqual(self.calls(), [])

    def test_hook_reports_qmd_failure_without_failing(self):
        r = self.hook("a long enough prompt about search", extra={"FAKE_QMD_FAIL": "1"})
        self.assertEqual(r.returncode, 0)
        self.assertIn("qmd hook failed", r.stdout)

    def test_related_merges_search_hits_and_rare_names(self):
        src = self.root / "raw" / "clips" / "2026-11-20-x.md"
        src.parent.mkdir(parents=True)
        src.write_text("---\ntitle: x\n---\nI moved my papers from Zotero and tried brain-kit with Claude.\n", encoding="utf-8")
        r = run("related", "raw/clips/2026-11-20-x.md", root=self.root, env={**self.env, "FAKE_QMD_HITS": "qmd,ghost"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), [
            "- [[qmd]]: local Markdown search with BM25 and vectors.",
            # Rare names in byte order (Claude, Zotero, brain-kit); "Claude" is on 1 index line, so it counts.
            "- [[brain-kit]]: second brain plugin for Claude Code.",
            "- [[zotero]]: reference manager for papers."])
        q = [c for c in self.calls() if c["argv"][0] == "query"][0]["argv"][1]
        self.assertNotIn("title: x", q, "front matter is not searched")


if __name__ == "__main__":
    unittest.main()
