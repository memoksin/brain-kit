"""Offline, non-interactive checks of the evidence actually returned by the local selector."""
import argparse
import json
import re
import sys
from pathlib import Path

from .common import root
from .feedback import feedback
from .selection import _LINK, _SLUG_OK, select


def evaluate(base, path):
    index, wiki = base / "index.md", base / "wiki"
    if index.is_symlink() or not index.is_file() or wiki.is_symlink() or not wiki.is_dir():
        raise ValueError("unavailable index or wiki")
    with index.open(encoding="utf-8") as stream:
        if not _LINK.search(stream.read(8_000_000)):
            raise ValueError("empty index")
    if not any(p.is_file() and not p.is_symlink() for p in wiki.glob("*.md")):
        raise ValueError("empty wiki")
    if path.is_symlink() or not path.is_file():
        raise ValueError("invalid suite")
    with path.open("rb") as stream:
        data = stream.read(512_001)
    if len(data) > 512_000:
        raise ValueError("oversized suite")
    cases = data.decode().splitlines()
    if not 1 <= len(cases) <= 100:
        raise ValueError("expected 1-100 cases")
    failed, missing_page, missing_answer = [], [], []
    top1 = positives = learned_top1 = comparable = baseline_top1 = 0
    for n, line in enumerate(cases, 1):
        case = json.loads(line)
        if not isinstance(case, dict) or not {"prompt", "page"} <= case.keys():
            raise ValueError("missing field")
        if case.keys() - {"prompt", "page", "project", "contains"}:
            raise ValueError("unknown field")
        prompt, page = case["prompt"], case["page"]
        project, answer = case.get("project", ""), case.get("contains", "")
        if not all(isinstance(s, str) for s in (prompt, project, answer)) or not prompt.strip():
            raise ValueError("invalid prompt")
        if project and not _SLUG_OK.fullmatch(project):
            raise ValueError("invalid project")
        if page is not None and (not isinstance(page, str) or not _SLUG_OK.fullmatch(page) or not answer.strip()):
            raise ValueError("invalid expected answer")
        if page is None and answer:
            raise ValueError("unexpected answer")
        notes = select(base, project, prompt, scoped=bool(project))
        if page is None:
            ok = not notes
        else:
            positives += 1
            blocks = re.split(r"\n\n(?=\[\[)", notes) if notes else []
            hits = [b.partition("]]\n") for b in blocks]
            ranks = [i for i, (title, _, text) in enumerate(hits)
                     if title == "[[" + page and answer.casefold() in text.casefold()]
            ok = bool(ranks)
            top1 += 0 in ranks
            # A project slug alone does not identify a private feedback file.
            if not project:
                comparable += 1
                baseline_top1 += 0 in ranks
                order = feedback(base, base, None, prompt=prompt, blocks=blocks, preview=True)
                learned_top1 += bool(ranks and blocks[ranks[0]] == order[0])
            if not ok:
                found = any(title == "[[" + page for title, _, _ in hits)
                (missing_answer if found else missing_page).append(n)
        if not ok:
            failed.append(n)
    return dict(total=len(cases), passed=len(cases)-len(failed), failed=failed, top1=top1, positives=positives,
                missing_page=missing_page, missing_answer=missing_answer, comparable=comparable,
                baseline_top1=baseline_top1, learned_top1=learned_top1)


def main(argv):
    parser = argparse.ArgumentParser(prog="brain exam")
    parser.add_argument("suite", nargs="?", type=Path, default=root() / ".state/exam.jsonl")
    try:
        summary = evaluate(root(), parser.parse_args(argv).suite)
    except (OSError, ValueError, RecursionError):
        print("exam: missing, unreadable or invalid suite", file=sys.stderr)
        return 2
    print(json.dumps(summary))
    return int(bool(summary["failed"]))
