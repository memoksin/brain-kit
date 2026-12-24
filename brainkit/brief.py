"""Recall the brain's notes at interactive SessionStart."""
import contextlib
import io
import json
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

from . import common
from .promote import slug
from .recent import fresh_claims, unseen
from .sessions import mask

CITATION = re.compile(r" \((?:raw|wiki)/[^)]*\)")


def read_lines(path):
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []


def excerpt(lines):
    size = 0
    for line in lines:
        size += len(CITATION.sub("", line).encode("utf-8")) + 1
        if size > 1500:
            break
        yield line


def nightly(base, current, brain_session, name):
    try:
        job = json.loads((base / ".state/nightly.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    last = job.get("last_success")
    age = int((current.timestamp() - float(last or 0)) // 3600)
    if age >= 36:
        print(f"Brain nightly job last succeeded {age}h ago; see {base / '.state/nightly.log'}.")
    if brain_session and last is not None:
        when = datetime.fromtimestamp(float(last))
        sessions = job.get("sessions", "null")
        items = job.get("items", "null")
        failed = job.get("ingest_failed") or 0
        unmerged = job.get("unmerged") or 0
        merge_failed = job.get("merge_failed", unmerged)
        unreadable = len(job.get("unreadable") or [])
        alert = f" Please tell {name} about the errors in one line." if failed or merge_failed or unreadable else ""
        print(f"Brain digest, last nightly run {when:%Y-%m-%d %H:%M}: "
              f"{sessions} sessions, {items} items, {job.get('ingested') or 0} notes ingested, "
              f"{failed} failed, {merge_failed} merges failed, {unmerged - merge_failed} pages pending, "
              f"{unreadable} sources unreadable.{alert}")


def plan(base, day, name):
    lines = read_lines(base / "inbox/plan.md")
    selected = []
    for date in (day, day + timedelta(days=1)):
        heading = f"## {date}"
        active = False
        for line in lines:
            if line.startswith("## "):
                active = line == heading
            if active and line.strip():
                selected.append(line)
    if selected:
        print(f"Plan for today and tomorrow (inbox/plan.md); tell {name} in a few short lines:")
        print("\n".join(selected))


def repo_notes(base, project, name, sid):
    rules = []
    active = False
    for line in read_lines(base / "wiki" / f"{common.conf(base)['profile']}.md"):
        if line.startswith("## "):
            active = not line.startswith(("## Projects", "## Other", "## Agents", "## Subscriptions"))
        elif active and line.startswith("- "):
            rules.append(CITATION.sub("", line))
    mention = re.compile(rf"\b{re.escape(project)}\b", re.IGNORECASE)
    rules.sort(key=lambda line: not mention.search(line))
    print(f"Rules {name} gave in past sessions:")
    print("\n".join(excerpt(rules)))

    page = base / "wiki" / f"{project}.md"
    if page.is_file():
        lines = mask(page.read_text(encoding="utf-8")).splitlines()
        if lines[:1] == ["---"] and "---" in lines[1:]:
            lines = lines[lines.index("---", 1) + 1:]
        visible = excerpt(line for line in lines if not line.startswith("<!-- "))
        fresh = fresh_claims(base, sid, f"[[{project}]]", visible)
        if fresh:
            print(f"Brain notes for this repo ({page}; search more with brain find '<question>'):")
            for line in fresh:
                print(CITATION.sub("", line))


def refresh_kit():
    """Plugin updates move this package; the `brain` shim finds it through the pointer's "kit"."""
    p = common.pointer()
    if not p.is_file():
        return
    data = json.loads(p.read_text(encoding="utf-8"))
    kit = str(Path(__file__).resolve().parent.parent)
    if data.get("kit") != kit:
        common.write_atomic(p, json.dumps({**data, "kit": kit}, indent=2) + "\n")


def codex(event, main, argv):
    """Under Codex (--codex), print main()'s text as the hookSpecificOutput JSON envelope instead."""
    if "--codex" not in argv:
        return main(argv)
    buf = io.TextIOWrapper(io.BytesIO(), encoding="utf-8", newline="\n")
    with contextlib.redirect_stdout(buf):
        code = main([a for a in argv if a != "--codex"])
        buf.flush()
    text = buf.buffer.getvalue().decode("utf-8").strip()
    if text:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}))
    return code


def main(argv):
    return codex("SessionStart", run, argv)


def run(argv):
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").startswith("sdk-"):
        return 0
    try:
        base = common.configured_root()
        if base is None:
            return 0
        refresh_kit()
        raw = sys.stdin.buffer.read().decode("utf-8")
        payload = json.loads(raw)
        cwd = Path(payload.get("cwd") or Path.cwd()).resolve()
        brain_session = cwd.is_relative_to(base)
        top = next((p for p in (cwd, *cwd.parents) if (p / ".git").exists()), cwd)
        project = slug(top.name)
        name = common.conf(base)["name"]
        current = common.now()
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
        nightly(base, current, brain_session, name)
        if brain_session:
            plan(base, current.date(), name)
        prefixes = ("- [brain] ", "- [general] ") if brain_session else (f"- [{project}] ",)
        items = [line for line in read_lines(base / "inbox/open.md") if line.startswith(prefixes)]
        from .context import evidence, project_for
        scope = project_for(base, payload)
        sid = payload.get("session_id") if scope else None
        if scope:
            evidence(base, scope, sid=sid, reset=payload.get("source") != "resume")
        fresh = unseen(base, sid, items[-5:]) if items else []
        if fresh:
            print(f"Open work from past sessions (ask {name} before starting; may be stale):")
            print("\n".join(fresh))
        if not brain_session:
            repo_notes(base, project, name, sid)
        local = common.run_local(base, "brief", raw)
        if local:
            print(local)
    except Exception as exc:
        print(f"brief: {exc}", file=sys.stderr)
    return 0
