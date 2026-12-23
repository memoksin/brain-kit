"""Private, project-local citation votes. No prompt, response, path or slug is stored."""
import json
import re
import sys
from collections import defaultdict

from .common import conf, now
from .memory import digest
from .recent import _dir, _lock, _store

CITATION = re.compile(r"\[\[([\w.-]+)(?:[|#][^\]]*)?\]\]|\bwiki/([\w.-]+)\.md\b")
TTL = 30 * 86400


def topic(prompt):
    # Word order and negation are meaningful. Do not reuse the retrieval stopword filter.
    key = " ".join(prompt.casefold().split())
    return digest(key) if key else None


def load(path, stamp):
    if path.is_symlink():
        raise ValueError("unsafe feedback path")
    if not path.exists():
        return []
    if not path.is_file() or path.stat().st_size > 512_000:
        raise ValueError("invalid feedback file")
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or len(rows) > 1000:
        raise ValueError("invalid feedback list")
    fresh = []
    for row in rows:
        if not isinstance(row, list) or len(row) != 5:
            raise ValueError("invalid vote")
        t, session, query, pages, used = row
        if (type(t) is not int or type(used) is not bool or not isinstance(pages, list) or not 1 <= len(pages) <= 3
                or not all(isinstance(v, str) and re.fullmatch("[a-f0-9]{64}", v) for v in [session, query, *pages])):
            raise ValueError("invalid vote fields")
        if 0 <= stamp - t < TTL:
            fresh.append(row)
    return fresh


def rank(blocks, rows, key):
    voters = defaultdict(set)
    for _, session, query, pages, used in rows:
        if used and query == key:
            for page in pages:
                voters[page].add(session)

    def score(block):
        count = len(voters[digest(block[2:].partition("]]")[0])])
        return count if count >= 2 else 0
    return sorted(blocks, key=score, reverse=True)


def feedback(base, project, sid, *, prompt=None, blocks=(), reply=None, preview=False):
    """Remember one pending prompt per session. A Stop consumes it at most once."""
    try:
        mode = conf(base).get("recall_learning")
        if mode not in ("shadow", "on") or not (preview or isinstance(sid, str) and sid):
            return blocks
        stamp = int(now().timestamp())
        path = _dir(base) / (digest(str(project.resolve())) + ".feedback")
        if preview:
            return rank(blocks, load(path, stamp), topic(prompt))
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        session = digest(sid)
        with _lock(path.parent):
            rows = load(path, stamp)
            pending = [row for row in rows if row[1] == session and not row[4]]
            rows = [row for row in rows if row[1] != session or row[4]]
            if prompt is not None:
                key = topic(prompt)
                if key and blocks:
                    pages = [digest(b[2:].partition("]]")[0]) for b in blocks]
                    rows.append((stamp, session, key, pages, False))
                    if mode == "on":
                        blocks = rank(blocks, rows, key)
            elif pending and isinstance(reply, str) and stamp - pending[-1][0] <= 3600:
                _, _, key, pages, _ = pending[-1]
                cited = {digest(a or b) for a, b in CITATION.findall(reply)}
                used = sorted(cited.intersection(pages))
                if used:
                    rows.append((stamp, session, key, used, True))
            if rows or path.exists():
                _store(path, rows[-1000:])
    except (OSError, ValueError, TypeError, RecursionError, RuntimeError) as exc:
        print(f"brain feedback: {type(exc).__name__}", file=sys.stderr)
    return blocks
