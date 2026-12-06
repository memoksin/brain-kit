#!/usr/bin/env python3
"""Lead-only tool (macOS): build synthetic fixtures, run the OLD brain scripts on them, store the results as golden cases.

Usage: tools/record_golden.py [case ...]     (default: all cases)
Env:   OLD_BIN (default ~/Developer/brain/bin)

Each case lands in tests/golden/<name>/:
  case.json   now, steps (old/new argv, stdin, expected stdout + exit code), mtimes, ignore globs
  before/     root/ (data repo) and home/ (fake HOME) given to the command
  after/      the same tree after the old run
Placeholders {ROOT} {HOME} stand for the temp paths; the fixtures hold no personal data.
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
GOLD = KIT / "tests" / "golden"
OLD = Path(os.environ.get("OLD_BIN", Path.home() / "Developer" / "brain" / "bin"))
NOW = datetime.now().replace(microsecond=0)
DAY = 86400
NOON = int(datetime(2026, 11, 20, 12).timestamp())  # session files: noon, same date in UTC and UTC+3


def w(base, rel, text):
    p = base / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def jl(*objs):
    return "".join((o if isinstance(o, str) else json.dumps(o, ensure_ascii=False)) + "\n" for o in objs)


def cu(uuid, text, ts, ep="cli", **kw):
    o = {"type": "user", "uuid": uuid, "timestamp": ts, "entrypoint": ep, "cwd": "/work/demo",
         "message": {"role": "user", "content": text}, **kw}
    return o


def ca(uuid, text, ts, **kw):
    return {"type": "assistant", "uuid": uuid, "timestamp": ts,
            "message": {"role": "assistant", "content": [{"type": "text", "text": text},
                                                         {"type": "tool_use", "name": "Read", "input": {}}]}, **kw}


# ---- cases: each builder fills root/home and returns (steps, mtimes, ignore)

def case_promote(root, home):
    report = (KIT / "tools" / "promote_report.md").read_text(encoding="utf-8")
    w(root, "report.md", report)
    d = NOW.date().isoformat()
    w(root, "inbox/open.md", f"- [pf-3d] {d} Old task :: x\n- [brain] {d} Keep me :: y\n- [brain] 2020-01-01 Expired :: z\n")
    w(root, "inbox/skill-proposals.md", "- [x] [a] 2020-01-01 Done one :: d\n- [ ] [a] 2020-01-01 Stale :: s\n")
    w(root, "inbox/preference-proposals.md", "- [x] [brain] 2020-01-01 Approved :: d\n- [ ] [brain] 2020-01-01 Stale :: s\n")
    w(home, ".claude/projects/-Users-memoksin-Developer-pf-3d/ffff0001-aaaa.jsonl", jl({"type": "user", "cwd": "/nonexistent/pf_3d"}))
    w(home, ".factory/sessions/-Users-memoksin-Developer-x/ffff0006-aaaa.jsonl", jl({"type": "session_start", "cwd": "/nonexistent/droid_repo"}))
    steps = [dict(old=["promote", "--root", "{ROOT}", "report.md"], new=["promote", "report.md"]),
             dict(old=["promote", "--root", "{ROOT}", "report.md"], new=["promote", "report.md"])]
    return steps, {}, []


def case_doctor(root, home):
    w(root, "wiki/a.md", "---\nconfirmed: 2020-01-01\n---\n# Same\n[[b]] [[gone]] `[[syntax]]`\n")
    w(root, "wiki/b.md", "---\nconfirmed: 2026-11-01\n---\n# same\n<!-- box:x -->\n<!-- box:y -->\n")
    w(root, "wiki/c.md", "---\nconfirmed: 2026-11-30\n---\n# Fine page\n[[a]]\n")
    w(root, "index.md", "- [[a]]: x\n- [[c]]: y\n")
    w(root, "inbox/skill-proposals.md", "- [ ] [s] 2026-11-01 Fix one :: d\n- [x] [s] 2026-11-01 Done :: d\n")
    w(root, "inbox/preference-proposals.md", "- [ ] [p] 2026-11-01 Prefer one :: d\n- [x] [p] 2026-11-01 Done :: d\n")
    return [dict(old=["doctor", "--root", "{ROOT}"], new=["doctor"])], {}, []


def case_doctor_clean(root, home):
    w(root, "wiki/a.md", "---\nconfirmed: 2026-11-30\n---\n# A\n[[b]]\n")
    w(root, "wiki/b.md", "---\nconfirmed: 2026-11-30\n---\n# B\n[[a]]\n")
    w(root, "index.md", "- [[a]]: x\n- [[b]]: y\n")
    return [dict(old=["doctor", "--root", "{ROOT}"], new=["doctor"])], {}, []


def case_dump(root, home):
    w(root, "inbox/dump.md", "- 2026-11-04 22:00 fikir: haftalık özet\n\nikinci not, çok satırlı\nsatır iki\n")
    return [dict(old=["dump", "--root", "{ROOT}"], new=["dump"]), dict(old=["dump", "--root", "{ROOT}"], new=["dump"])], {}, []


def case_merge(root, home):
    w(root, "raw/clips/2026-11-20-demo-tool.md", "# Demo tool\nA source about a demo tool.\n")
    w(root, "wiki/old-tool.md", "---\ntype: tool\nsources: [raw/clips/2026-10-01-a.md]\nconfirmed: 2026-10-01\n---\n# Old tool\n- Existing claim. (raw/clips/2026-10-01-a.md)\n")
    w(root, "index.md", "# Index\n\n## Tools\n- [[old-tool]]: an old tool\n")
    w(root, "log.md", "# Log\n")
    patch = {"takeaways": ["t1"], "pages": [
        {"slug": "src-demo-tool", "type": "source", "title": "Demo tool post", "index_line": "Post about a demo tool.",
         "claims": ["The post introduces [[Demo-Tool]].", "It compares it with [[old-tool]]."]},
        {"slug": "demo-tool", "type": "tool", "title": "Demo tool", "index_line": "A demo tool.", "claims": ["Runs on Windows and macOS."]},
        {"slug": "old-tool", "type": "tool", "title": "Old tool", "index_line": "ignored", "claims": ["Was replaced by [[demo-tool]]."]}]}
    w(root, "patch.json", "```json\n" + json.dumps(patch, ensure_ascii=False) + "\n```\n")
    w(root, "bad.json", json.dumps({"pages": [{"slug": "Bad Slug", "type": "tool", "title": "x", "index_line": "x", "claims": ["x"]}]}))
    steps = [dict(old=["merge", "--root", "{ROOT}", "--source", "raw/clips/2026-11-20-demo-tool.md", "patch.json"],
                  new=["merge", "--source", "raw/clips/2026-11-20-demo-tool.md", "patch.json"]),
             dict(old=["merge", "--root", "{ROOT}", "--source", "raw/clips/2026-11-20-demo-tool.md", "bad.json"],
                  new=["merge", "--source", "raw/clips/2026-11-20-demo-tool.md", "bad.json"])]
    return steps, {}, []


def case_skill_usage(root, home):
    now = NOW.timestamp()

    def ts(days):
        return datetime.fromtimestamp(now - days * DAY, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")

    def tool(skill, days):
        return {"type": "assistant", "timestamp": ts(days),
                "message": {"content": [{"type": "tool_use", "name": "Skill", "input": {"skill": skill}}]}}

    def cmd(skill, days, as_list):
        t = f"<command-name>/{skill}</command-name>"
        return {"type": "user", "timestamp": ts(days), "message": {"content": [{"type": "text", "text": t}] if as_list else t}}

    mt = {}
    for n, age in dict(a=100, b=100, c=100, d=100, e=100, f=100, g=100, new=2, fresh=100).items():
        w(home, f".claude/skills/{n}/SKILL.md", "x")
        mt[f"home/.claude/skills/{n}/SKILL.md"] = int(now - age * DAY)
    (home / ".claude/skills/nodir").mkdir(parents=True)
    w(home, ".claude/projects/x/s.jsonl", jl(tool("fresh", 1), tool("a", 40), tool("a", 50), cmd("b", 20, False), cmd("c", 35, True),
                                             tool("cw-crew:orchestrate", 1), tool("anthropic-skills:d", 45),
                                             '{"type": "assistant", "Skill" broken', "unrelated line"))
    w(home, ".claude/projects/x/s/subagents/a.jsonl", jl(tool("sub", 1)))
    for p in ("home/.claude/projects/x/s.jsonl", "home/.claude/projects/x/s/subagents/a.jsonl"):
        mt[p] = int(now - DAY)
    a = ["--projects", "{HOME}/.claude/projects", "--skills", "{HOME}/.claude/skills"]
    return [dict(old=["skill-usage", *a], new=["skill-usage"])], mt, []


def case_recall(root, home):
    proj = ".claude/projects/-Users-memoksin-Developer-demo"
    key = "sk-" + "A" * 20
    w(home, f"{proj}/aaaaaaaa-1.jsonl", jl(cu("u1", "Bugün çalışma planı zebra", "2026-11-20T10:00:00Z"),
                                           ca("a1", "tamam, plan hazır quokka", "2026-11-20T10:01:00Z"),
                                           cu("u2", "<system-reminder>zebra noise</system-reminder>", "2026-11-20T10:02:00Z"),
                                           cu("u3", "c++ and a-b notes", "2026-11-20T10:03:00Z"),
                                           cu("u4", f"my key {key} and token: {'x' * 25}", "2026-11-20T10:04:00Z"), "{broken"))
    w(home, f"{proj}/bbbbbbbb-2.jsonl", jl(cu("h1", "headlessword", "2026-11-20T10:00:00Z", ep="sdk-cli")))
    w(home, f"{proj}/cccccccc-3.jsonl", jl(cu("u1", "Bugün çalışma planı zebra", "2026-11-20T10:00:00Z"),
                                           cu("f1", "forkonly", "2026-11-20T11:00:00Z")))
    w(home, ".factory/sessions/-Users-memoksin-x/dddddddd.jsonl",
      jl({"type": "message", "id": "m1", "timestamp": "2026-11-21T00:00:00Z", "message": {"role": "user", "content": [{"type": "text", "text": "droidword"}]}}))
    w(home, ".claude/projects/x-wt-y/e.jsonl", jl(cu("w1", "worktreeword", "2026-11-20T10:00:00Z")))
    db = ["--db", "{ROOT}/.state/sessions.db"]
    q = lambda *a: dict(old=["recall", *a, *db], new=["recall", *a])
    return [q("--update"), q("zebra"), q("calisma"), q("c++"), q("REDACTED"), q("headlessword"), q("droidword"),
            q("worktreeword"), q("zebra", "-p", "demo"), q("zebra", "-p", "nope"), q("forkonly")], {}, [".state/sessions.db*"]


def case_sessions(root, home):
    p = ".claude/projects/-Users-memoksin-Developer-demo"
    t = lambda m: f"2026-11-20T{m}:00.000Z"
    w(home, f"{p}/11111111-aaaa-bbbb-cccc-000000000001.jsonl", jl(
        {"type": "ai-title", "aiTitle": "Demo planı"},
        cu("u1", "Planı yaz lütfen", t("09:00")),
        ca("a1", "Plan hazır.", t("09:01")),
        cu("u2", "<system-reminder>ignore me</system-reminder>", t("09:02")),
        cu("u3", "<command-name>/x</command-name><command-args>argümanlı komut</command-args>", t("09:03")),
        cu("u4", "anahtar sk-" + "B" * 24 + " ve token: " + "y" * 30, t("09:04")),
        cu("u5", "yan zincir", t("09:05"), isSidechain=True),
        cu("u6", "çok uzun " + "z" * 1600, t("09:06")),
        cu("u7", "eski mesaj", "2026-11-10T09:00:00.000Z"),
        cu("u8", "pencere dışı geç", "2026-11-20T23:59:00.000Z"),
        cu("u9", "Caveat: skip", t("09:07"))))
    w(home, f"{p}/22222222-aaaa-bbbb-cccc-000000000002.jsonl", jl(cu("h1", "headless iş", t("09:00"), ep="sdk-cli")))
    w(home, f"{p}/33333333-aaaa-bbbb-cccc-000000000003.jsonl", jl(cu("u1", "Planı yaz lütfen", t("09:00")),
                                                                  cu("v1", "fork devamı", t("10:00"))))
    w(home, f"{p}/44444444-aaaa-bbbb-cccc-000000000004.jsonl", jl(ca("only", "sadece AI", t("09:00"))))
    w(home, ".claude/projects/-Users-memoksin-Developer-demo-wt-x/55555555.jsonl", jl(cu("w", "worktree", t("09:00"))))
    w(home, ".factory/sessions/-Users-memoksin-Developer-My Proj/66666666-dddd.jsonl", jl(
        {"type": "session_start", "title": "Droid oturumu", "cwd": "/work/my"},
        {"type": "message", "id": "d1", "timestamp": t("09:00"), "message": {"role": "user", "content": [{"type": "text", "text": "droid sorusu"}]}},
        {"type": "message", "id": "d2", "timestamp": t("09:01"), "message": {"role": "assistant", "content": [{"type": "text", "text": "droid cevabı"}]}}))
    oc = home / ".local/share/opencode/opencode.db"
    oc.parent.mkdir(parents=True)
    db = sqlite3.connect(oc)
    db.executescript("""create table session_v2(id text, directory text, title text, parent_id text, time_updated integer);
        create table session_message(id text, session_id text, type text, seq integer, time_created integer, data text);""")
    ms = int(datetime(2026, 11, 20, 9, tzinfo=None).timestamp()) * 1000
    db.execute("insert into session_v2 values('ses_77777777abcd','/work/oc','OC oturumu',null,?)", (NOON * 1000,))
    db.execute("insert into session_v2 values('ses_88888888abcd','/private/tmp/x','tmp',null,?)", (NOON * 1000,))
    db.execute("insert into session_message values('m1','ses_77777777abcd','user',1,?,?)", (ms, json.dumps({"text": "opencode sorusu"})))
    db.execute("insert into session_message values('m2','ses_77777777abcd','assistant',2,?,?)",
               (ms + 1000, json.dumps({"content": [{"type": "text", "text": "opencode cevabı"}]})))
    db.commit(); db.close()
    mt = {str(Path("home") / f.relative_to(home)): NOON for f in home.rglob("*.jsonl")}
    frm, to = int(datetime(2026, 11, 15).timestamp()), int(datetime(2026, 11, 20, 20).timestamp())
    st = dict(old=["sessions", "{ROOT}/out", f"@{frm}", f"@{to}"], new=["sessions", "{ROOT}/out", f"@{frm}", f"@{to}"])
    return [st], mt, []


# Old scripts hardcode these; the kit reads them from brain.json.
CONF = {"name": "Memo", "language": "tr"}

CASES = {n[5:]: f for n, f in globals().items() if n.startswith("case_")}


def fill(s, root, home):
    return s.replace("{ROOT}", str(root)).replace("{HOME}", str(home))


def unfill(s, root, home):
    return s.replace(str(root), "{ROOT}").replace(str(home), "{HOME}")


def record(name):
    out = GOLD / name
    shutil.rmtree(out, ignore_errors=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp).resolve()
        root, home = tmp / "root", tmp / "home"
        root.mkdir(); home.mkdir()
        steps, mtimes, ignore = CASES[name](root, home)
        w(root, "brain.json", json.dumps(CONF, indent=1) + "\n")
        for rel, t in mtimes.items():
            os.utime(tmp / rel, (t, t))
        shutil.copytree(tmp, out / "before", symlinks=True)
        env = {**os.environ, "HOME": str(home)}
        for s in steps:
            argv = [fill(a, root, home) for a in s["old"]]
            r = subprocess.run([str(OLD / argv[0]), *argv[1:]], input=s.get("stdin", ""), capture_output=True,
                               text=True, cwd=root, env=env)
            s["stdout"] = unfill(r.stdout, root, home)
            s["exit"] = r.returncode
            if r.returncode and not s.get("may_fail"):
                print(f"  {name}: {argv[0]} rc={r.returncode} {r.stderr.strip()[-200:]}")
        shutil.copytree(tmp, out / "after", symlinks=True, ignore=shutil.ignore_patterns(*ignore))
        for f in (out / "after").rglob("*"):
            if f.is_file() and f.suffix in (".md", ".txt", ".json", ".jsonl"):
                f.write_text(unfill(f.read_text(encoding="utf-8"), root, home), encoding="utf-8")
    (out / "case.json").write_text(json.dumps({"now": NOW.isoformat(), "steps": steps, "mtimes": mtimes, "ignore": ignore},
                                              ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"recorded {name}: {len(steps)} steps")


if __name__ == "__main__":
    for n in sys.argv[1:] or CASES:
        record(n)
