"""Full-text search over raw past Claude Code, Droid and Codex sessions (SQLite FTS5, no LLM).

Usage: brain recall --update [--db PATH]
       brain recall "query" [-n 10] [-p project] [--db PATH]
"""
import argparse
import json
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from .common import home, root
from .sessions import codex_messages, jsonl_rows, visible_files

HOME_PREFIX = re.compile(r"^(?:-Users|-home|[A-Za-z]--Users)-[^-]+-")
SKIP = re.compile(r"/subagents/|-wt-|private-tmp|private-var")
# Same noise filter as bin/sessions.
NOISE = re.compile(r"^(<(system-reminder|local-command|command-|task-notification|!--)|Base directory for this skill|Caveat:)")
# Same two masking rules as the end of bin/sessions.
SECRET1 = re.compile(r"(sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|gh[ousr]_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{30,}|xox[abp]-[A-Za-z0-9-]{10,}|eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+|cfut_[A-Za-z0-9]{20,})")
SECRET2 = re.compile(r"(?i)((?:key|token|secret|password)\s*[:=]\s*)[A-Za-z0-9_./+-]{20,}")
ARGS = re.compile(r"<command-args>([\s\S]*?)</command-args>")
SYSINS = re.compile(r"^<system_instructions>[\s\S]*</system_instructions>\s*")


def mask(s):
    return SECRET2.sub(r"\1[REDACTED]", SECRET1.sub("[REDACTED]", s))


# unicode61 does not map dotless ı to i, so fold it in stored text and in queries.
FOLD = str.maketrans("ıİ", "iI")


def connect(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.executescript("""
        create table if not exists files(path text primary key, mtime real, size integer);
        create table if not exists seen(uuid text primary key);
        create virtual table if not exists msgs using fts5(
            text, project unindexed, sid unindexed, role unindexed, day unindexed,
            tokenize='unicode61 remove_diacritics 2');
    """)
    return db


def project_name(folder, home_dir):
    encoded_home = re.sub(r"[^a-zA-Z0-9]", "-", home_dir.as_posix().rstrip("/")) + "-"
    if folder.startswith(encoded_home):
        name = folder.removeprefix(encoded_home)
    else:
        # Imported logs may retain the original machine's encoded home.
        name = HOME_PREFIX.sub("", folder)
    return re.sub(r"^Developer-", "", name).replace(" ", "-")


def texts(obj):
    """Yield (role, text) pairs kept from one transcript line."""
    if obj.get("type") not in ("user", "assistant", "message"):
        return
    if obj.get("isSidechain") is True or obj.get("isCompactSummary") is True:
        return
    msg = obj.get("message")
    if not isinstance(msg, dict):
        return
    role = "USER" if (msg.get("role") or obj.get("type")) == "user" else "AI"
    content = msg.get("content")
    if isinstance(content, str):
        parts = [content]
    elif isinstance(content, list):
        parts = [b.get("text") for b in content
                 if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)]
    else:
        return
    for t in parts:
        m = ARGS.search(t)
        if m:
            t = m[1]
        t = SYSINS.sub("", t)
        if t and not NOISE.match(t):
            yield role, mask(t).translate(FOLD)


def interactive(path):
    """Claude Code files count only when the first user line says cli or claude-desktop."""
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if isinstance(o, dict) and o.get("type") == "user" and o.get("entrypoint") is not None:
                return o["entrypoint"] in ("cli", "claude-desktop")
    return False


def index_codex(db, path):
    """Interactive Codex rollout; the file is rewritten as it grows, so replace its rows."""
    rows = list(jsonl_rows(path))
    meta = next((r.get("payload") for r in rows if r.get("type") == "session_meta"), None)
    if not isinstance(meta, dict) or not isinstance(meta.get("id"), str) or not meta["id"]:
        return 0, 0
    if meta.get("originator") == "codex_exec" or meta.get("source") == "exec":
        return 0, 0
    cwd = meta.get("cwd")
    proj = re.split(r"[/\\]", cwd.rstrip("/\\"))[-1].replace(" ", "-") if isinstance(cwd, str) else ""
    sid = meta["id"]
    db.execute("delete from msgs where sid=?", (sid,))
    added = 0
    for o in codex_messages(rows):
        ts = o.get("timestamp")
        day = ts[:10] if isinstance(ts, str) else ""
        for role, t in texts(o):
            db.execute("insert into msgs(text, project, sid, role, day) values(?,?,?,?,?)",
                       (t, proj, sid, role, day))
            added += 1
    return added, 0


def index_file(db, path, claude, home_dir):
    """Return (messages added, malformed lines)."""
    if claude == "codex":
        return index_codex(db, path)
    if claude and not interactive(path):
        return 0, 0
    proj, sid = project_name(path.parent.name, home_dir), path.stem
    added = bad = 0
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                o = json.loads(line)
            except ValueError:
                bad += 1
                continue
            if not isinstance(o, dict):
                bad += 1
                continue
            uid = o.get("uuid") or o.get("id")
            if isinstance(uid, str) and uid:
                if db.execute("select 1 from seen where uuid=?", (uid,)).fetchone():
                    continue
            ts = o.get("timestamp")
            day = ts[:10] if isinstance(ts, str) else ""
            kept = list(texts(o))
            if isinstance(uid, str) and uid and kept:
                db.execute("insert or ignore into seen values(?)", (uid,))
            for role, t in kept:
                db.execute("insert into msgs(text, project, sid, role, day) values(?,?,?,?,?)",
                           (t, proj, sid, role, day))
                added += 1
    return added, bad


def sources(home_dir):
    for base, claude in ((home_dir / ".claude" / "projects", True), (home_dir / ".factory" / "sessions", False)):
        if base.is_dir():
            for p in sorted(base.glob("*/*.jsonl")):
                if not SKIP.search(p.as_posix()):
                    yield p, claude
    base = home_dir / ".codex" / "sessions"
    if base.is_dir():
        for p in visible_files(base, ".jsonl"):
            if p.name.startswith("rollout-"):
                yield p, "codex"


def update(db, home_dir):
    files = msgs = bad = 0
    for p, claude in sources(home_dir):
        try:
            st = p.stat()
        except OSError as e:
            print(f"recall: {p}: {e}", file=sys.stderr)
            continue
        row = db.execute("select mtime, size from files where path=?", (str(p),)).fetchone()
        if row == (st.st_mtime, st.st_size):
            continue
        try:
            a, b = index_file(db, p, claude, home_dir)
        except OSError as e:
            print(f"recall: {p}: {e}", file=sys.stderr)
            continue
        db.execute("insert or replace into files values(?,?,?)", (str(p), st.st_mtime, st.st_size))
        db.commit()
        files += 1
        msgs += a
        bad += b
    print(f"indexed {files} files, {msgs} messages")
    print(f"skipped {bad} malformed lines", file=sys.stderr)


def fts_query(q):
    return " ".join('"' + w.replace('"', '""') + '"' for w in q.translate(FOLD).split())


def search(db, q, n, project):
    match = fts_query(q)
    if not match:
        return []
    sql = ("select day, project, sid, role, snippet(msgs, 0, '', '', '…', 12) from msgs "
           "where msgs match ?")
    args = [match]
    if project:
        sql += " and project = ?"
        args.append(project)
    sql += " order by bm25(msgs) limit ?"
    args.append(n)
    return db.execute(sql, args).fetchall()


def main(argv):
    ap = argparse.ArgumentParser(prog="recall", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("query", nargs="?")
    ap.add_argument("--update", action="store_true")
    ap.add_argument("-n", type=int, default=10)
    ap.add_argument("-p", "--project")
    ap.add_argument("--db", type=Path, default=root() / ".state" / "sessions.db")
    args = ap.parse_args(argv)
    if not args.update and not args.query:
        ap.error("give a query or --update")
    fresh = not args.db.exists()
    try:
        with closing(connect(args.db)) as db:
            if args.update or fresh:
                update(db, home())
            if args.query:
                rows = search(db, args.query, args.n, args.project)
                for day, proj, sid, role, snip in rows:
                    print(f"{day} {proj} {sid[:8]} {role}: {' '.join(snip.split())}")
                if not rows:
                    print("sonuç yok")
    except sqlite3.Error as e:
        print(f"recall: database error: {e}", file=sys.stderr)
        return 1
    return 0
