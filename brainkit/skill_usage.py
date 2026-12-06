"""Report unused personal Claude skills for the digest, no LLM. Prints nothing when all is well.

Usage: brain skill-usage [--all] [--projects DIR] [--skills DIR]
"""
import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import common

ARCHIVE_DAYS = 30   # unused this long: archive candidate
WARN_DAYS = 14      # unused this long: warning
NEW_DAYS = 14       # SKILL.md changed within this: grace period
SCAN_DAYS = 60      # only read transcripts changed within this
SHOW = 5
SYNCED = "anthropic-skills:"  # a personal skill can also load under its synced claude.ai name
CMD_RE = re.compile(r"<command-name>/([^<\s]+)</command-name>")
STRINGS = {
    "tr": {
        "header": "**Skill kullanımı**",
        "old": f"{ARCHIVE_DAYS}+ gündür kullanılmayan (arşiv adayı)",
        "warn": f"{WARN_DAYS}-{ARCHIVE_DAYS} gündür kullanılmayan",
    },
    "en": {
        "header": "**Skill usage**",
        "old": f"Unused {ARCHIVE_DAYS}+ days (archive candidates)",
        "warn": f"Unused {WARN_DAYS}-{ARCHIVE_DAYS} days",
    },
}


def parse_ts(s):
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def line_uses(obj):
    msg = obj.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    if obj.get("type") == "assistant" and isinstance(content, list):
        for it in content:
            if isinstance(it, dict) and it.get("type") == "tool_use" and it.get("name") == "Skill":
                inp = it.get("input")
                if isinstance(inp, dict) and isinstance(inp.get("skill"), str):
                    yield inp["skill"]
    elif obj.get("type") == "user":
        if isinstance(content, str):
            texts = [content]
        elif isinstance(content, list):
            texts = [i.get("text") for i in content if isinstance(i, dict) and isinstance(i.get("text"), str)]
        else:
            texts = []
        for t in texts:
            yield from CMD_RE.findall(t)


def scan(projects, now):
    """Return ({skill: [count, last datetime]}, skipped line count)."""
    uses, skipped = {}, 0
    cutoff = now.timestamp() - SCAN_DAYS * 86400
    for f in projects.rglob("*.jsonl"):
        try:
            if f.stat().st_mtime < cutoff:
                continue
            fh = f.open(encoding="utf-8", errors="replace")
        except OSError as e:
            print(f"skill-usage: {f}: {e}", file=sys.stderr)
            continue
        with fh:
            for line in fh:
                if '"Skill"' not in line and "<command-name>" not in line:
                    continue
                try:
                    obj = json.loads(line)
                    if obj.get("type") not in ("assistant", "user"):
                        continue  # tools-used and api-request-blob: no timestamp, no new skill call
                    ts = parse_ts(obj["timestamp"])
                    names = list(line_uses(obj))
                except (ValueError, KeyError, TypeError, AttributeError):
                    skipped += 1
                    continue
                for n in names:
                    e = uses.setdefault(n.removeprefix(SYNCED), [0, ts])
                    e[0] += 1
                    e[1] = max(e[1], ts)
    return uses, skipped


def skills_info(skills_dir, uses):
    """Return [(name, count, last use or None, SKILL.md mtime)] for personal skills."""
    out = []
    for d in sorted(skills_dir.iterdir()):
        try:
            mtime = datetime.fromtimestamp((d / "SKILL.md").stat().st_mtime, timezone.utc)
        except OSError:
            continue  # not a skill dir
        c, last = uses.get(d.name, (0, None))
        out.append((d.name, c, last, mtime))
    return out


def report(info, now, language):
    strings = STRINGS["tr" if language == "tr" else "en"]
    old, warn = [], []
    for name, _, last, mtime in info:
        if now - mtime < timedelta(days=NEW_DAYS):
            continue
        idle = now - (last or mtime)
        if idle >= timedelta(days=ARCHIVE_DAYS):
            old.append((idle, name))
        elif idle >= timedelta(days=WARN_DAYS):
            warn.append((idle, name))
    lines = []
    for label, items in ((strings["old"], old), (strings["warn"], warn)):
        names = [n for _, n in sorted(items, reverse=True)]
        if names:
            lines.append(f"- {label}: {len(names)} ({', '.join(names[:SHOW])}{', ...' if len(names) > SHOW else ''})")
    return "\n".join([strings["header"]] + lines) if lines else ""


def list_all(info):
    epoch = datetime.min.replace(tzinfo=timezone.utc)
    rows = sorted(info, key=lambda r: (r[2] or epoch, r[0]))
    return "\n".join(f"{n}\t{c}\t{l.astimezone().date().isoformat() if l else '-'}" for n, c, l, _ in rows)


def main(argv) -> int:
    claude = common.home() / ".claude"
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="list every skill with use count and last use")
    ap.add_argument("--projects", type=Path, default=claude / "projects")
    ap.add_argument("--skills", type=Path, default=claude / "skills")
    a = ap.parse_args(argv)
    if not a.skills.is_dir():
        print(f"skill-usage: no skills dir: {a.skills}", file=sys.stderr)
        return 1
    now = common.now().astimezone(timezone.utc)
    uses, skipped = scan(a.projects, now)
    if skipped:
        print(f"skill-usage: skipped {skipped} malformed lines", file=sys.stderr)
    info = skills_info(a.skills, uses)
    text = list_all(info) if a.all else report(info, now, common.conf()["language"])
    if text:
        print(text)
    return 0
