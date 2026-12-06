"""Promote one nightly harvest report into raw notes."""
import argparse
import json
import re
from datetime import date
from pathlib import Path

from . import common

OPEN_DAYS = 14
PROPOSAL_DAYS = 30
PROPOSAL_LINE = re.compile(r"^- \[ \] \[([^\]]+)\] (\d{4}-\d{2}-\d{2}) (.*?) :: ")
OPEN_LINE = re.compile(r"^- \[([^\]]+)\] (\d{4}-\d{2}-\d{2}) (.*?) :: ")
ENCODED_HOME = re.compile(r"^(?:-?(?:users|home)|[a-z]--users)-[^-]+(?:-|$)")


def write_new(directory, name, text):
    """Create directory/name.md without overwriting; add -2, -3 if taken."""
    directory.mkdir(parents=True, exist_ok=True)
    n = 1
    while True:
        fname = f"{name}.md" if n == 1 else f"{name}-{n}.md"
        try:
            with (directory / fname).open("x", encoding="utf-8", newline="\n") as f:
                f.write(text)
            return directory / fname
        except FileExistsError:
            n += 1


def slug(name):
    """Folder name -> wiki slug; bin/brief maps the session's repo to its page with the same rule."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def project_name(raw):
    """Strip the encoded home and Developer prefixes from a project name."""
    s = raw.lower()
    encoded = re.sub(r"[^a-z0-9]", "-", common.home().as_posix().lower())
    if encoded and s == encoded:
        return "general"
    if encoded and s.startswith(encoded + "-"):
        s = s[len(encoded) + 1:]
    else:
        s = ENCODED_HOME.sub("", s)
    return slug(re.sub(r"^developer(-|$)", "", s)) or "general"


def session_project(jsonl):
    """Slug of the session's repo (git top level of its cwd, else the cwd); None if no cwd is logged."""
    with jsonl.open(encoding="utf-8") as f:
        cwd = next((json.loads(l).get("cwd") for l in f if '"cwd"' in l), None)
    if not cwd:
        return None
    top = Path(cwd)
    if top.is_dir():
        path = top.resolve()
        # Worktrees and submodules can have a .git file rather than a directory.
        top = next((p for p in (path, *path.parents) if (p / ".git").exists()), top)
    # A Windows cwd read on another OS keeps its backslashes in .name.
    name = re.split(r"[\\/]", str(top).rstrip("\\/"))[-1]
    return "general" if top == common.home() else slug(name) or "general"


def parse_source(src):
    """First source -> (project, sid). The session file wins: Haiku sometimes writes only the id."""
    first = src.split(";")[0].strip()
    sids = re.findall(r"(?<![0-9a-f])[0-9a-f]{8}(?![0-9a-f])", first)
    sid = sids[-1] if sids else ""
    if sid:
        home = common.home()
        session_roots = (home / ".claude" / "projects", home / ".factory" / "sessions")
        for f in sorted(p for r in session_roots for p in r.glob(f"*/{sid}*.jsonl")):
            return session_project(f) or project_name(f.parent.name), sid
    stem = re.sub(r"\s*\(\d{4}-\d{2}-\d{2}\)\s*$", "", first)
    stem = re.sub(r"-?([0-9a-f]{8})?\.txt$", "", stem)
    return project_name(re.sub(r"^\d{4}-\d{2}-\d{2}-?", "", stem)), sid


def parse_report(text, today):
    items = []
    cur = None
    for line in text.splitlines():
        if line.startswith("### "):
            cur = {"title": line[4:].strip(), "kind": "", "source": "", "conf": "",
                   "bullets": [], "date": today}
            items.append(cur)
            continue
        if cur is None:
            continue
        if line.startswith(("## ", "EMPTY ", "DONE ")):
            cur = None
            continue
        if line.startswith("- kind:"):
            cur["kind"] = line[7:].strip()
        elif line.startswith("- source:"):
            cur["source"] = line[9:].strip()
            m = re.search(r"\((\d{4}-\d{2}-\d{2})\)\s*$", cur["source"])
            if m:
                cur["date"] = m.group(1)
        elif line.startswith("- confidence:"):
            cur["conf"] = (line[13:].split() or [""])[0].strip(",.;")
        elif line.strip():
            cur["bullets"].append(line.rstrip())
    for it in items:
        it["project"], it["sid"] = parse_source(it["source"])
    return items


def meta_line(it):
    return f"- {it['kind']} · confidence {it['conf']} · {it['date']} · session `{it['sid']}`"


def step_report(root, report, today):
    items = parse_report(report.read_text(encoding="utf-8"), today)
    by_project = {}
    for it in items:
        if it["kind"] in ("open", "closed", "skill-fix", "preference"):
            continue
        by_project.setdefault(it["project"], []).append(it)
    created = []
    for project in sorted(by_project):
        out = [
            "---", "type: note", f"date: {today}",
            f"sources: [Claude Code, Droid and OpenCode sessions, harvested by bin/nightly {today}]",
            "---",
            f"# Nightly session harvest: {project} ({today})", "",
            "Haiku read condensed coding-agent sessions; nobody reviewed the items. "
            "Medium-confidence claims are AI conclusions, so file them as \"AI concluded: ...\". "
            f"The project page for this repo uses the slug `{project}`.", "",
        ]
        for it in by_project[project]:
            out += [f"## {it['title']}", meta_line(it)] + it["bullets"] + [""]
        created.append(write_new(root / "raw" / "notes", f"{today}-nightly-{project}",
                                 "\n".join(out)))
    return created


def update_open(root, report, today):
    """inbox/open.md: one line per open item. `closed` removes an item, a repeated title replaces it,
    and items older than OPEN_DAYS leave, because nobody may ever close them."""
    path = root / "inbox" / "open.md"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    entries = {}
    for line in lines:
        m = OPEN_LINE.match(line)
        if m and (date.fromisoformat(today) - date.fromisoformat(m[2])).days <= OPEN_DAYS:
            entries[m[3].casefold()] = line
    for it in parse_report(report.read_text(encoding="utf-8"), today):
        key = it["title"].casefold()
        if it["kind"] == "closed":
            entries.pop(key, None)
        elif it["kind"] == "open":
            detail = " ".join(b.lstrip("- ").strip() for b in it["bullets"])
            entries[key] = f"- [{it['project']}] {it['date']} {it['title']} :: {detail}"
    common.write_atomic(path, "".join(l + "\n" for l in sorted(entries.values())))


def update_proposals(path, report, today, kind):
    """A repeated label+title replaces the unticked line; ticked lines stay, old unticked lines leave."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    keep, entries = [], {}
    for line in lines:
        m = PROPOSAL_LINE.match(line)
        if m is None:
            if line.strip():
                keep.append(line)  # ticked or foreign lines stay untouched
        elif (date.fromisoformat(today) - date.fromisoformat(m[2])).days <= PROPOSAL_DAYS:
            entries[(m[1].casefold(), m[3].casefold())] = line
    for it in parse_report(report.read_text(encoding="utf-8"), today):
        if it["kind"] != kind or it["conf"] != "high":
            continue
        bullets = [b.lstrip("- ").strip() for b in it["bullets"]]
        label = it["project"]
        if kind == "skill-fix":
            label = "unknown"
            for b in bullets:
                if b.lower().startswith("skill:"):
                    label = b[6:].strip().strip("`") or "unknown"
                    bullets.remove(b)
                    break
        entries[(label.casefold(), it["title"].casefold())] = (
            f"- [ ] [{label}] {it['date']} {it['title']} :: {' '.join(bullets)}")
    if not keep and not entries and not path.exists():
        return
    common.write_atomic(path, "".join(l + "\n" for l in keep + sorted(entries.values())))


def update_skill_proposals(root, report, today):
    update_proposals(root / "inbox" / "skill-proposals.md", report, today, "skill-fix")


def update_preference_proposals(root, report, today):
    update_proposals(root / "inbox" / "preference-proposals.md", report, today, "preference")


def run(root, report, today):
    update_open(root, report, today)
    update_skill_proposals(root, report, today)
    update_preference_proposals(root, report, today)
    return [p.relative_to(root) for p in step_report(root, report, today)]


def main(argv) -> int:
    ap = argparse.ArgumentParser(prog="promote")
    ap.add_argument("report", nargs="?", type=Path)
    a = ap.parse_args(argv)
    if not a.report:
        ap.error("report is required")
    for p in run(common.root(), a.report, common.today()):
        print(p.as_posix())
    return 0
