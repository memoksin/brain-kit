"""Find index entries related to a raw source by search hits and rare names."""
import re
import subprocess
import sys

from .common import root
from .find import find, index_lines

TERM = re.compile(r"\b[A-Z][A-Za-z0-9]{2,}\b|\b[a-z]+[A-Z0-9][A-Za-z0-9]*\b|\b[A-Za-z0-9]+(-[A-Za-z0-9]+)+\b")


def body(text):
    lines = text.split("\n")
    if lines[0].startswith("---"):
        lines = next((lines[i + 1:] for i, line in enumerate(lines[1:], 1) if line.startswith("---")), [])
    return "\n".join(lines).rstrip("\n")


def rare_names(text, lines):
    # The regex only matches ASCII terms, so sorted() gives byte order.
    for term in sorted({m[0] for m in TERM.finditer(text)}):
        word = re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)", re.IGNORECASE)
        matches = [line for line in lines if word.search(line)]
        if 1 <= len(matches) <= 8:
            yield from matches


def main(argv):
    if not argv or not argv[0]:
        print("usage: brain related raw/<path>.md [n]", file=sys.stderr)
        return 1
    try:
        text = body((root() / argv[0]).read_text(encoding="utf-8"))
        query = re.sub(r"[\n\t ]+", " ", text + "\n")[:1200]
        hits = find(query)
        hits.extend(rare_names(text, index_lines()))
    except subprocess.CalledProcessError as e:
        return e.returncode
    except OSError as e:
        print(e, file=sys.stderr)
        return 1
    lines = dict.fromkeys(line for line in hits if line.startswith("- [[") and "(not in index.md)" not in line)
    for line in lines:
        print(line)
    return 0 if lines else 1
