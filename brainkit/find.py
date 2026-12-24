"""Find wiki pages with qmd, or pass through a raw qmd command."""
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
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


def focused(hits, query):
    from .selection import focus_terms, matched_terms
    terms = focus_terms(query)
    matches = {line: matched_terms(terms, line) for line in hits}
    candidates = [line for line, words in matches.items() if words]
    if len(candidates) <= 8:
        return candidates
    # Prefer distinctive matches at the cutoff, retaining qmd order among survivors.
    frequency = Counter(word for words in matches.values() for word in words)

    def score(line):
        return sum(weight / frequency[word] for word, weight in matches[line].items())

    best = set(sorted(candidates, key=score, reverse=True)[:8])
    return [line for line in candidates if line in best]


def main(argv):
    broad = argv[:1] == ["--all"]
    if broad:
        argv = argv[1:]
    count = argv[1] if len(argv) == 2 else ""
    invalid_args = len(argv) > 2 or (len(argv) == 2 and not count.isdecimal())
    if not argv or not argv[0].strip() or (broad and invalid_args):
        print('usage: brain find [--all] "<query>" [n]', file=sys.stderr)
        return 1
    try:
        # A query is one argument with an optional count; qmd verbs and options are raw.
        if not broad and (argv[0] in RAW or argv[0].startswith("-") or invalid_args):
            return qmd(argv).returncode
        hits = find(argv[0], count or "40")
        if not broad and not count:
            hits = focused(hits, argv[0])
            if not hits:
                print("No focused matches. Try brain find --all with alternate terms.", file=sys.stderr)
        for line in hits:
            print(line)
    except subprocess.CalledProcessError as e:
        print("qmd search failed.", file=sys.stderr)
        return e.returncode
    except OSError as e:
        print(e, file=sys.stderr)
        return 1
    return 0
