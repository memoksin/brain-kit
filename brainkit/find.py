"""Find wiki pages with qmd, or pass through a raw qmd command."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .common import root

RAW = set("bench cleanup collection context deep-search doctor embed get help init list ls mcp multi-get "
          "path pull query refresh search skill skills status trust update vector-search vsearch".split())
HIT = re.compile(r"qmd://wiki/(.*)\.md")


def qmd(args, **kwargs):
    executable = os.environ.get("BRAIN_QMD") or shutil.which("qmd")
    if not executable:
        raise FileNotFoundError("qmd not found")
    command = [executable]
    if Path(executable).suffix.lower() == ".py":
        command.insert(0, sys.executable)
    base = root()
    # qmd resolves relative paths against $PWD, which a subprocess cwd alone does not change.
    env = {**os.environ, "PWD": str(base), **kwargs.pop("env", {})}
    return subprocess.run([*command, *args], cwd=base, env=env, **kwargs)


def index_lines():
    try:
        return (root() / "index.md").read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []


def find(query, count="40", quiet=False):
    qmd(["update"], stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL if quiet else None, check=True)
    qmd(["embed"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    result = qmd(["query", query, "-n", count, "--files", "--no-rerank"],
                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8", check=True)
    lines = index_lines()
    hits = []
    for row in result.stdout.splitlines():
        match = HIT.search(row)
        if match:
            prefix = f"- [[{match[1]}]]:"
            hits.append(next((line for line in lines if prefix in line), f"{prefix} (not in index.md)"))
    return hits


def main(argv):
    count = argv[1] if len(argv) == 2 else ""
    try:
        # A query is one argument with an optional count; qmd verbs and options are raw.
        if (not argv or argv[0] in RAW or argv[0].startswith("-") or len(argv) > 2
                or count and not count.isdecimal()):
            return qmd(argv).returncode
        if not argv[0]:
            print('usage: brain find "<query>" [n]', file=sys.stderr)
            return 1
        for line in find(argv[0], count or "40"):
            print(line)
    except subprocess.CalledProcessError as e:
        return e.returncode
    except OSError as e:
        print(e, file=sys.stderr)
        return 1
    return 0
