"""Private event queue. Nightly owns packet assignment and publication."""
import hashlib
import json
import os
import re
import sqlite3
from collections import defaultdict
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import sessions
from .common import home, write_atomic


def digest(*values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


@contextmanager
def database(base, dry=False):
    path = base / ".state/memory.sqlite3"
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("unsafe memory path")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(":memory:" if dry else path, timeout=2)) as db:
        if dry and path.exists():
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source:
                source.backup(db)
        elif not dry:
            os.chmod(path, 0o600)
        db.executescript("""
            CREATE TABLE IF NOT EXISTS messages(
                id TEXT PRIMARY KEY, sid TEXT, project TEXT, stamp TEXT, day TEXT,
                title TEXT, body TEXT, status TEXT DEFAULT 'queued', packet TEXT);
            CREATE INDEX IF NOT EXISTS ready ON messages(status, stamp);
            CREATE INDEX IF NOT EXISTS packets ON messages(packet);
            CREATE TABLE IF NOT EXISTS facts(
                id TEXT PRIMARY KEY, kind TEXT, project TEXT, day TEXT, sources TEXT, item TEXT);
            CREATE TABLE IF NOT EXISTS reports(
                id TEXT PRIMARY KEY, day TEXT, report TEXT, packets TEXT);
        """)
        yield db


def utc(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds")[:19]


def fragments(text, limit=24000):
    raw = text.encode()
    while len(raw) > limit:
        cut = raw.rfind(b"\n", limit // 2, limit)
        if cut < 0:
            cut = limit
            while raw[cut] & 192 == 128:
                cut -= 1
        yield raw[:cut].decode()
        raw = raw[cut:]
    yield raw.decode()


def enqueue(db, project, sid, mtime, records, lower, upper, seen):
    events = []
    title, _ = sessions.render(records, lower, upper, seen, events)
    day = datetime.fromtimestamp(mtime).date().isoformat()
    if not isinstance(sid, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,160}", sid):
        sid = digest(sid)
    title = sessions.mask(title)[:300]
    project = re.sub(r"[^\w.-]", "-", sessions.mask(project)).encode()[:120].decode(errors="ignore") or "general"
    rows = []
    for stamp, mid, line in events:
        for i, part in enumerate(fragments(line)):
            key = digest(sid, mid or stamp, i, part)
            body = harvest_text(part) if part == line else part
            rows.append((key, sid, project, stamp, day, title, body))
    with db:
        db.executemany("""INSERT OR IGNORE INTO messages(id,sid,project,stamp,day,title,body)
                          VALUES (?,?,?,?,?,?,?)""", rows)


def capture(base, payload):
    """Read only the interactive transcript named by an allowed Stop hook."""
    raw, sid = payload.get("transcript_path"), payload.get("session_id")
    if not isinstance(raw, str) or not isinstance(sid, str) or not re.fullmatch(r"[\w-]+", sid):
        return
    path = Path(raw).resolve()
    if path.suffix != ".jsonl" or "subagents" in path.parts or not path.is_file():
        return
    if path.is_relative_to((home() / ".codex/sessions").resolve()) and path.name.startswith("rollout-"):
        rows = sessions.jsonl_rows(path)
        meta = next((r.get("payload") for r in rows if r.get("type") == "session_meta"), None)
        if not isinstance(meta, dict) or meta.get("id") != sid or not sessions.codex_interactive(meta):
            return
        if meta.get("cwd") != payload.get("cwd"):
            return
        project = Path(meta["cwd"]).name
        records = sessions.codex_messages(rows)
    elif path.is_relative_to((home() / ".claude/projects").resolve()) and path.stem == sid:
        project = sessions.project_name(path.parent.name, home())
        records = list(sessions.jsonl_rows(path))
        first = next((r for r in records if r.get("type") == "user"), {})
        if first.get("entrypoint") not in ("cli", "claude-desktop") or first.get("cwd") != payload.get("cwd"):
            return
    else:
        return
    with database(base) as db:
        from .gate import last_success
        last = last_success(base / ".state")
        lower = utc(last - 1800) if last else ""
        enqueue(db, project, sid, path.stat().st_mtime, records, lower, "9999", set())


def scan(db, directory, start, end):
    db.execute("CREATE TABLE IF NOT EXISTS baseline (stamp INTEGER)")
    with db:
        db.execute("INSERT INTO baseline SELECT ? WHERE NOT EXISTS (SELECT 1 FROM baseline)", (start,))
    first = db.execute("SELECT stamp FROM baseline").fetchone()[0]
    start = min(start, max(first, end - 7 * 86400))
    for reader in (sessions.local_sessions, sessions.cowork_sessions,
                   sessions.opencode_sessions, sessions.codex_sessions):
        seen = set()
        for project, sid, mtime, records in reader(home(), start, directory):
            enqueue(db, project, sid, mtime, records, utc(start), utc(end), seen)


def harvest_text(body):
    """Strip only a complete trailing assistant citation envelope, after queue fingerprinting."""
    if body.startswith("AI: ") and body.rstrip().endswith("</oai-mem-citation>"):
        prose, marker, tail = body.rpartition("\n<oai-mem-citation>")
        if marker and re.fullmatch(
            r"\s*<citation_entries>\r?\n(?:[\w./-]+\.md:\d+-\d+\|note=\[[^\r\n<>]*\]\r?\n)+"
            r"</citation_entries>\s*<rollout_ids>\r?\n(?:[a-f0-9-]{36}\r?\n)*"
            r"</rollout_ids>\s*</oai-mem-citation>\s*", tail
        ):
            return prose
    return body


def packets(db, directory, end, cap):
    groups = defaultdict(list)
    for row in db.execute("""SELECT id,sid,project,day,title,body,packet FROM messages
                             WHERE status='queued' AND stamp<? ORDER BY stamp,rowid""", (utc(end),)):
        groups[row[1], row[2], row[3], row[6]].append(row)
    for (sid, project, day, existing), rows in groups.items():
        header = f"# {project} | {day} | {sid}\n# {rows[0][4]}\n\n"
        prefix = re.sub(r"[^\w-]", "_", sid[:8])
        stem = f"{day}-{project}-{prefix}"
        for parts in chunks(rows, cap - len(header.encode())):
            if existing and (Path(existing).name != existing or not existing.endswith(".txt")):
                raise ValueError("invalid packet path")
            name = existing or stem + ".txt"
            if not existing and ((directory / name).exists() or
                                 db.execute("SELECT 1 FROM messages WHERE packet=?", (name,)).fetchone()):
                name = f"{stem}-{parts[0][0][:12]}.txt"
            text = header + "".join(row[5] + "\n" for row in parts)
            write_atomic(directory / name, text)
            with db:
                db.executemany("UPDATE messages SET packet=? WHERE id=?", [(name, r[0]) for r in parts])
    return len({key[0] for key in groups})


def chunks(rows, limit):
    block, size = [], 0
    for row in rows:
        n = len(row[5].encode()) + 1
        if block and size + n > limit:
            yield block
            block, size = [], 0
        block.append(row)
        size += n
    if block:
        yield block


def mark(db, paths, status):
    with db:
        db.executemany("""UPDATE messages SET status=?,body=CASE WHEN ?='done' THEN NULL ELSE body END
                          WHERE packet=?""", [(status, status, p.name) for p in paths])


def cites(line, file):
    """The line cites this exact file, not a longer name that contains it."""
    return re.search(rf"(?<![\w.-]){re.escape(file)}(?![\w-]|\.\w)", line)


def store_facts(db, items, files):
    by_file = {p.name: [r[0] for r in db.execute("SELECT id FROM messages WHERE packet=?", (p.name,))]
               for p in files}
    for item in items:
        sources = {f: ids for f, ids in by_file.items() if cites(item["source"], f)}
        if not sources:
            sources = {item["source"]: []}
        db.execute("INSERT OR IGNORE INTO facts VALUES (?,?,?,?,?,?)",
                   (digest(item, sources), item["kind"], item["project"], item["date"],
                    json.dumps(sources), json.dumps(item, ensure_ascii=False)))
