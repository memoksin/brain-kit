"""Golden cases: the new CLI must leave the same files and print the same output as the old brain scripts did.

Cases come from tools/record_golden.py (old system = source of truth). Never edit tests/golden by hand.
"""
import fnmatch
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import GOLDEN, run


def norm(text, root, home):
    for p, ph in ((root, "{ROOT}"), (home, "{HOME}")):
        text = text.replace(str(p), ph).replace(str(p).replace("\\", "/"), ph)
    text = text.replace("\r\n", "\n").replace("\\", "/")
    return "\n".join(line.strip() for line in text.strip().split("\n"))


def tree(base, ignore):
    out = {}
    for f in sorted(base.rglob("*")):
        rel = f.relative_to(base).as_posix()
        if f.is_file() and not any(fnmatch.fnmatch(rel, "*/" + g) or fnmatch.fnmatch(rel, g) for g in ignore):
            out[rel] = f.read_bytes()
    return out


class Golden(unittest.TestCase):
    maxDiff = None


def make(case):
    def test(self):
        spec = json.loads((case / "case.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp).resolve()
            shutil.copytree(case / "before", tmp, dirs_exist_ok=True)
            root, home = tmp / "root", tmp / "home"
            for rel, t in spec["mtimes"].items():
                os.utime(tmp / rel, (t, t))
            env = {"HOME": str(home), "USERPROFILE": str(home), "BRAIN_NOW": spec["now"]}
            for n, s in enumerate(spec["steps"]):
                argv = [a.replace("{ROOT}", str(root)).replace("{HOME}", str(home)) for a in s["new"]]
                r = run(*argv, root=root, env=env, stdin=s.get("stdin", ""))
                where = f"step {n}: brain {' '.join(s['new'])}\nstderr: {r.stderr[-800:]}"
                self.assertEqual(r.returncode, s["exit"], where)
                self.assertEqual(norm(r.stdout, root, home), norm(s["stdout"], "\0", "\0"), where)
            ignore = spec["ignore"] + ["__pycache__/*"]
            want = tree(case / "after", ignore)
            got = tree(tmp, ignore)
            self.assertEqual(sorted(got), sorted(want), "file set differs")
            for rel, data in want.items():
                if rel.endswith((".md", ".txt", ".json", ".jsonl")):
                    self.assertEqual(norm(got[rel].decode("utf-8"), root, home), norm(data.decode("utf-8"), "\0", "\0"), rel)
                else:
                    self.assertEqual(got[rel], data, rel)
    return test


for case in sorted(p for p in GOLDEN.iterdir() if (p / "case.json").is_file()):
    setattr(Golden, f"test_{case.name}", make(case))

if __name__ == "__main__":
    unittest.main()
