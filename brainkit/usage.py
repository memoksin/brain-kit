"""Report local, opt-in usage facts and request advice on demand."""
import argparse
import json
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from . import llm
from .common import conf, home, now, root
from .sessions import codex_rollouts, jsonl_rows, visible_files

WINDOW_DAYS = 7


def mapping(value):
    return value if isinstance(value, dict) else {}


def stamp(value):
    if isinstance(value, str):
        if value.endswith("Z"):
            value = value[:-1] + "+00:00"
        try:
            return datetime.fromisoformat(value).timestamp()
        except (ValueError, OverflowError, OSError):
            return None
    return value if isinstance(value, (int, float)) else None


def in_window(value, start, end):
    t = stamp(value)
    return t is not None and start <= t <= end


def log_rows(path):
    try:
        yield from jsonl_rows(path)
    except (OSError, UnicodeError):
        return


def add_tokens(total, inp, out, cached):
    for key, n in zip(("input", "output", "cache_read"), (inp, out, cached)):
        total[key] = total.get(key, 0) + (n or 0)


def claude_tokens(user_home, start, end):
    tokens = {}
    for path in visible_files(user_home / ".claude/projects", ".jsonl"):
        try:
            if path.stat().st_mtime < start:
                continue
        except OSError:
            continue
        for row in log_rows(path):
            if row.get("type") != "assistant" or not in_window(row.get("timestamp"), start, end):
                continue
            message = mapping(row.get("message"))
            model, usage = message.get("model"), mapping(message.get("usage"))
            if isinstance(model, str) and usage:
                add_tokens(tokens.setdefault(model, {}),
                           (usage.get("input_tokens") or 0) + (usage.get("cache_creation_input_tokens") or 0),
                           usage.get("output_tokens"), usage.get("cache_read_input_tokens"))
    return tokens


def codex_facts(user_home, start, end):
    sessions, latest_limit, limits = {}, start, None
    for meta, _, rows in codex_rollouts(user_home, start):
        sid = meta["id"]
        last = None
        for row in rows:
            payload = mapping(row.get("payload"))
            if row.get("type") != "event_msg" or payload.get("type") != "token_count":
                continue
            t = stamp(row.get("timestamp"))
            if t is None or not start <= t <= end:
                continue
            usage = mapping(mapping(payload.get("info")).get("total_token_usage"))
            if usage:
                last = t, usage
            rate_limits = mapping(payload.get("rate_limits"))
            if rate_limits and t >= latest_limit:
                latest_limit = t
                limits = {"five_hour_pct": mapping(rate_limits.get("primary")).get("used_percent"),
                          "week_pct": mapping(rate_limits.get("secondary")).get("used_percent"),
                          "plan": rate_limits.get("plan_type")}
        if last is not None and (sid not in sessions or last[0] >= sessions[sid][0]):
            sessions[sid] = last
    total = {"input": 0, "output": 0, "cache_read": 0}
    for _, usage in sessions.values():
        add_tokens(total, usage.get("input_tokens"), usage.get("output_tokens"), usage.get("cached_input_tokens"))
    return {"tokens": {"total": total}, "limits": limits}


def quiet_hours(user_home, current, days=14, count=5):
    """The `count` local hours with the least session activity (Claude assistant usage, Codex token_count) in the last `days`."""
    end = current.timestamp()
    start = end - days * 86400
    load = [0] * 24

    def add(t, tokens):
        if t is not None and start <= t <= end:
            load[datetime.fromtimestamp(t).hour] += tokens

    for path in visible_files(user_home / ".claude/projects", ".jsonl"):
        try:
            if path.stat().st_mtime < start:
                continue
        except OSError:
            continue
        for row in log_rows(path):
            if row.get("type") == "assistant":
                usage = mapping(mapping(row.get("message")).get("usage"))
                add(stamp(row.get("timestamp")), (usage.get("input_tokens") or 0) + (usage.get("output_tokens") or 0))
    for _, _, rows in codex_rollouts(user_home, start):
        before = 0
        for row in rows:
            payload = mapping(row.get("payload"))
            if row.get("type") != "event_msg" or payload.get("type") != "token_count":
                continue
            total = mapping(mapping(payload.get("info")).get("total_token_usage")).get("total_tokens")
            if isinstance(total, (int, float)):
                add(stamp(row.get("timestamp")), max(0, total - before))
                before = max(before, total)
    # Ties go to the hours after 02:00.
    return sorted(range(24), key=lambda h: (load[h], (h - 2) % 24))[:count]


def claude_limits(state, start, end):
    latest, latest_t, max_five = None, start, None
    for row in log_rows(state / "limits.jsonl"):
        t = stamp(row.get("t"))
        if t is None or not start <= t <= end:
            continue
        five = mapping(row.get("five_hour")).get("used_percentage")
        week = mapping(row.get("seven_day")).get("used_percentage")
        if five is not None and (max_five is None or five > max_five):
            max_five = five
        if t >= latest_t:
            latest_t, latest = t, {"five_hour_pct_latest": five, "week_pct_latest": week}
    if latest is not None:
        latest["five_hour_pct_max"] = max_five
    return latest


def brain_jobs(state, start, end):
    jobs = {"calls": 0, "input": 0, "output": 0}
    for row in log_rows(state / "usage.jsonl"):
        if row.get("source") == "brain" and in_window(row.get("t"), start, end):
            jobs["calls"] += 1
            jobs["input"] += row.get("input") or 0
            jobs["output"] += row.get("output") or 0
    return jobs


def main(argv):
    parser = argparse.ArgumentParser(prog="brain usage")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--report", action="store_true")
    mode.add_argument("--advise", action="store_true")
    args = parser.parse_args(argv)
    base = root()
    settings = conf(base)
    if settings.get("analytics") is not True:
        print("analytics off")
        return 0

    current = now()
    start, end = (current - timedelta(days=WINDOW_DAYS)).timestamp(), current.timestamp()
    user_home, state = home(), base / ".state"
    facts = {
        "window_days": WINDOW_DAYS,
        "plans": settings.get("plans", {}),
        "agents": {"claude-code": {"tokens": claude_tokens(user_home, start, end)},
                   "codex": codex_facts(user_home, start, end)},
        "claude_limits": claude_limits(state, start, end),
        "brain_jobs": brain_jobs(state, start, end),
    }
    if args.report:
        print(json.dumps(facts, ensure_ascii=False))
        return 0

    language = settings["language"]
    if language == "en":
        language = "English"
    elif language == "tr":
        language = "Turkish"
    try:
        nightly = mapping(json.loads((state / "nightly.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        nightly = {}
    if in_window(nightly.get("last_success"), start, end) and isinstance(nightly.get("ingest_failed"), int):
        facts["latest_nightly_ingest_failures"] = nightly["ingest_failed"]
    try:
        prompt = Path(__file__).resolve().parent.parent / "prompts" / "usage.md"
        task = prompt.read_text(encoding="utf-8").replace("{language}", language)
        print(llm.ask(f"{task}\n\nFacts (JSON):\n{json.dumps(facts, ensure_ascii=False)}", stage="advice"))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as e:
        print(f"usage: {e}", file=sys.stderr)
        return 1
    return 0
