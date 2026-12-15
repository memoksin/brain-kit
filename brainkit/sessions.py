"""Condense interactive Claude, Cowork, Droid, OpenCode and Codex sessions for harvesting."""
import json
import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone

from .common import home, now, root

USAGE = "usage: sessions <out-dir> [days | @epoch] [@epoch]"
SKIP_PATH = re.compile(r"/subagents/|-wt-|private-tmp|private-var")
HOME_PREFIX = re.compile(r"^(?:-Users-|-home-|[A-Za-z]--Users-)[^-]+-")
COMMAND_ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.DOTALL)
SYSTEM_INSTRUCTIONS = re.compile(r"^<system_instructions>.*</system_instructions>\s*", re.DOTALL)
SKIP_TEXT = re.compile(r"^(<(system-reminder|local-command|command-|task-notification|!--)"
                       r"|Base directory for this skill|Caveat:)")
CODEX_SKIP_TEXT = ("<environment_context>", "<user_instructions>", "# AGENTS.md instructions")
SECRET = re.compile(r"sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|gh[ousr]_[A-Za-z0-9]{20,}"
                    r"|AIza[0-9A-Za-z_-]{30,}|xox[abp]-[A-Za-z0-9-]{10,}"
                    r"|eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+|cfut_[A-Za-z0-9]{20,}")
NAMED_SECRET = re.compile(r"""((?:key|token|secret|password)["']?\s*[:=]\s*["']?)[A-Za-z0-9_./+-]{20,}""",
                          re.IGNORECASE)


def encode_path(path):
    return re.sub(r"[^A-Za-z0-9]", "-", path)


def project_name(folder, user_home):
    prefix = encode_path(user_home.as_posix()) + "-"
    if folder.startswith(prefix):
        folder = folder[len(prefix):]
    else:
        # A transcript may have been copied from another account or OS.
        folder = HOME_PREFIX.sub("", folder)
    return folder.replace(" ", "-")


def mask(text):
    text = re.sub(r"(?i)\b(Bearer|Basic)\s+[a-z0-9._~+/-]{8,}=*", r"\1 [REDACTED]", text)
    text = re.sub(r"(?s)-----BEGIN [^-]*PRIVATE KEY-----.*?(?:-----END [^-]*PRIVATE KEY-----|\Z)",
                  "[REDACTED]", text)
    return NAMED_SECRET.sub(r"\1[REDACTED]", SECRET.sub("[REDACTED]", text))


def visible_files(folder, suffix):
    for path in sorted(folder.rglob("*" + suffix)):
        if not any(part.startswith(".") for part in path.relative_to(folder).parts) and path.is_file():
            yield path


def unreadable(out, source):
    with (out / ".unreadable").open("a", encoding="utf-8", newline="\n") as f:
        f.write(f"{source}\n")


def local_sessions(user_home, start, out):
    for folder, claude in ((user_home / ".claude/projects", True), (user_home / ".factory/sessions", False)):
        for path in visible_files(folder, ".jsonl"):
            if SKIP_PATH.search(path.as_posix()):
                continue
            entrypoint = None
            try:
                mtime = path.stat().st_mtime
                if mtime <= start:
                    continue
                records = []
                with path.open(encoding="utf-8") as f:
                    for line in f:
                        if not line.strip():
                            continue
                        row = json.loads(line)
                        if isinstance(row, dict):
                            records.append(row)
                            if entrypoint is None and row.get("type") == "user":
                                entrypoint = row.get("entrypoint")
            except (OSError, ValueError):
                if not claude or entrypoint in ("cli", "claude-desktop"):
                    unreadable(out, path)
                continue
            if not claude or entrypoint in ("cli", "claude-desktop"):
                yield project_name(path.parent.name, user_home), path.stem, mtime, records


COWORK_DIRS = ("Library/Application Support/Claude", "AppData/Roaming/Claude", ".config/Claude")


def cowork_sessions(user_home, start, out):
    """Local Cowork tasks: Claude Code transcripts kept inside the desktop app's data folder."""
    for app in COWORK_DIRS:
        base = user_home / app / "local-agent-mode-sessions"
        for meta_path in sorted(base.glob("*/*/local_*.json")):
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                sid = meta["cliSessionId"]
                if not re.fullmatch(r"[A-Za-z0-9_-]+", sid):
                    continue
                path = next((meta_path.parent / meta_path.stem / ".claude/projects").glob(f"*/{sid}.jsonl"), None)
                if path is None or (mtime := path.stat().st_mtime) <= start:
                    continue
                records = [{"type": "session_start", "title": meta.get("title")}, *jsonl_rows(path)]
            except (OSError, ValueError, KeyError, TypeError):
                unreadable(out, meta_path)
                continue
            folders = meta.get("userSelectedFolders")
            folder = folders[0] if isinstance(folders, list) and folders and isinstance(folders[0], str) else ""
            project = re.split(r"[/\\]", folder.rstrip("/\\"))[-1].replace(" ", "-") or "cowork"
            yield project, sid, mtime, records


def opencode_sessions(user_home, start, out):
    db = user_home / ".local/share/opencode/opencode.db"
    if not db.is_file():
        return
    try:
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
            sessions = conn.execute("""
                select id, directory, title, time_updated / 1000 from session_v2
                where parent_id is null and time_updated >= ?
                and directory not glob '/private/*' and directory not glob '*-wt-*'
            """, (start * 1000,))
            exports = sorted(
                (encode_path(directory), sid, title, updated)
                for sid, directory, title, updated in sessions
                if isinstance(sid, str) and re.fullmatch(r"ses_[A-Za-z0-9]+", sid)
            )
            for folder, sid, title, updated in exports:
                # Export Droid-shaped records in memory; updated is the export's mtime.
                records = [{"type": "session_start", "title": title}]
                for mid, role, stamp, data in conn.execute("""
                    select id, type, strftime('%Y-%m-%dT%H:%M:%fZ', time_created / 1000.0, 'unixepoch'), data
                    from session_message
                    where session_id = ? and type in ('user', 'assistant') order by seq
                """, (sid,)):
                    data = json.loads(data) if data is not None else None
                    field = "text" if role == "user" else "content"
                    content = data.get(field) if isinstance(data, dict) else None
                    records.append({"type": "message", "id": mid, "timestamp": stamp,
                                    "message": {"role": role, "content": content}})
                yield project_name(folder, user_home), sid[4:], updated, records
    except (sqlite3.Error, ValueError):
        print("sessions: opencode export failed, skipped", file=sys.stderr)
        unreadable(out, "opencode")


def jsonl_rows(path):
    with path.open(encoding="utf-8") as f:
        for line in f:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue  # An active log may end with a partial line.
            if isinstance(row, dict):
                yield row


def codex_rollouts(user_home, start, out=None):
    for path in visible_files(user_home / ".codex/sessions", ".jsonl"):
        if not path.name.startswith("rollout-"):
            continue
        try:
            mtime = path.stat().st_mtime
            if mtime < start:
                continue
            rows = list(jsonl_rows(path))
        except (OSError, UnicodeError):
            if out is not None:
                unreadable(out, path)
            continue
        meta = next((row.get("payload") for row in rows if row.get("type") == "session_meta"), None)
        if isinstance(meta, dict) and isinstance(meta.get("id"), str) and meta["id"]:
            yield meta, mtime, rows


def codex_messages(rows):
    for row in rows:
        if row.get("type") != "response_item":
            continue
        payload = row.get("payload")
        if not isinstance(payload, dict) or payload.get("type") != "message":
            continue
        role = payload.get("role")
        content = payload.get("content")
        if role not in ("user", "assistant") or not isinstance(content, list):
            continue
        kind = "input_text" if role == "user" else "output_text"
        parts = []
        for part in content:
            if not isinstance(part, dict) or part.get("type") != kind:
                continue
            prose = part.get("text")
            if isinstance(prose, str) and not (role == "user" and prose.startswith(CODEX_SKIP_TEXT)):
                parts.append({"type": "text", "text": prose})
        yield {"type": role, "timestamp": row.get("timestamp"),
               "id": payload.get("id") or row.get("id"),
               "uuid": payload.get("uuid") or row.get("uuid"),
               "message": {"content": parts}}


def codex_interactive(meta):
    # Subagent rollouts (guardian approval reviewers, spawned workers) replay the parent's history.
    return not (meta.get("originator") == "codex_exec" or meta.get("source") == "exec"
                or isinstance(meta.get("source"), dict) or meta.get("parent_thread_id"))


def codex_sessions(user_home, start, out):
    for meta, mtime, rows in codex_rollouts(user_home, start, out):
        if mtime <= start or not codex_interactive(meta):
            continue
        cwd, sid = meta.get("cwd"), meta["id"]
        if not isinstance(cwd, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", sid):
            continue
        project = re.split(r"[/\\]", cwd.rstrip("/\\"))[-1].replace(" ", "-")
        yield project, sid, mtime, codex_messages(rows)


def text_parts(content):
    if isinstance(content, str):
        yield content
    elif isinstance(content, (list, dict)):
        parts = content.values() if isinstance(content, dict) else content
        for part in parts:
            if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str):
                yield part["text"]


def render(records, lower, upper, seen, events=None):
    title, lines, ids = "", [], set()
    for row in records:
        kind = row.get("type")
        mid = row.get("uuid")
        if mid is None or mid is False:
            mid = row.get("id")
        if isinstance(mid, str):
            ids.add(mid)
        if kind in ("ai-title", "session_start"):
            label = row.get("title")
            if label is None or label is False:
                label = row.get("aiTitle")
            if isinstance(label, str):
                title = label.split("\n")[-1]
        if (kind not in ("user", "assistant", "message")
                or row.get("isSidechain") is True or row.get("isCompactSummary") is True):
            continue
        stamp = row.get("timestamp")
        if not isinstance(stamp, str) or not lower <= stamp < upper:
            continue
        if (mid if isinstance(mid, str) else "") in seen:
            continue
        message = row.get("message")
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        speaker = "USER" if (kind if role is None or role is False else role) == "user" else "AI"
        for prose in text_parts(message.get("content")):
            if "<command-args>" in prose:
                match = COMMAND_ARGS.search(prose)
                if match is None:
                    continue
                prose = match[1]
            prose = SYSTEM_INSTRUCTIONS.sub("", prose)
            if prose and not SKIP_TEXT.match(prose):
                prose = mask(prose)
                if events is not None:
                    events.append((stamp, mid if isinstance(mid, str) else "", f"{speaker}: {prose}"))
                    continue
                # Preserve the compact sessions CLI preview. The event queue gets the full text.
                if len(prose) > 1500:
                    prose = (prose[:1500] + " …" if prose[-500:] in prose[:1500]
                             else prose[:995] + " […] " + prose[-500:])
                lines.append(f"{speaker}: {prose}")
    # Each file sees only IDs from earlier files, even if those files emitted no text.
    seen.update(ids)
    return title, "\n".join(lines).rstrip("\n")


def main(argv):
    if not argv or not argv[0]:
        print(USAGE, file=sys.stderr)
        return 1
    current = now()
    start_arg = (argv[1] if len(argv) > 1 else "") or "30"
    end_arg = argv[2] if len(argv) > 2 else ""
    try:
        start = (int(start_arg[1:]) if start_arg.startswith("@")
                 else int((current - timedelta(days=int(start_arg))).timestamp()))
        end = int(end_arg.removeprefix("@")) if end_arg else int(current.timestamp()) - 1800
        lower, upper = (datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds")[:19]
                        for t in (start, end))
    except (ValueError, OverflowError, OSError):
        print(USAGE, file=sys.stderr)
        return 1

    out = root() / argv[0]
    out.mkdir(parents=True, exist_ok=True)
    user_home = home()
    seen = set()
    written = set()
    destinations = {}
    for sessions in (local_sessions(user_home, start, out), cowork_sessions(user_home, start, out), opencode_sessions(user_home, start, out),
                     codex_sessions(user_home, start, out)):
        for project, sid, mtime, records in sessions:
            title, body = render(records, lower, upper, seen)
            if not re.search(r"^USER:", body, re.MULTILINE):
                continue
            day = datetime.fromtimestamp(mtime).date().isoformat()
            # Resumed Codex sessions can span multiple rollouts on the same day.
            key = day, project, sid
            path = destinations.get(key)
            if path is None:
                stem = f"{day}-{project}-{sid[:8]}"
                path = out / f"{stem}.txt"
                suffix = 1
                while path in written:
                    suffix += 1
                    path = out / f"{stem}-{suffix}.txt"
                destinations[key] = path
            with path.open("a" if path in written else "w", encoding="utf-8", newline="") as stream:
                if path not in written:
                    stream.write(mask(f"# {project} | {day} | {sid}\n# {title}\n\n"))
                stream.write(mask(body) + "\n")
            written.add(path)

    files = list(visible_files(out, ".txt"))
    for path in files:
        if path not in written:
            with path.open(encoding="utf-8", newline="") as f:
                original = f.read()
            redacted = mask(original)
            if redacted != original:
                path.write_text(redacted, encoding="utf-8", newline="\n")
    print(f"{len(files):8d}")
    return 0
