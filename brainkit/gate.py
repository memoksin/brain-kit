"""Decide whether this hook should launch a nightly slice: at most one capped run per 5h window.

Skips while locked, cooling down after a failure, or when the last attempt (success or start) is in the
current window (or under 5h ago without limit data), or the weekly unit budget is spent. A provider with
fresh limit data starts only after the window's first hour, with room under nightly_max_used, and either
in a quiet hour or within the last hour before reset. Without data it starts a light run in a quiet hour
or when the last success is 20h old. A plan with a longer window (ChatGPT Pro: a week) starts in a quiet hour.
`nightly_limits: false` (brain limits off) drops the budget and waiting rules; the first provider with quota left runs.
"""
import json
import os
import subprocess
import sys

from pathlib import Path

from .budget import week_left
from .llm import api_key
from .common import conf, configured_root, home, now
from .sessions import codex_rollouts
from .usage import mapping, stamp as iso_stamp

LOCK_STALE = 6 * 3600
LIMIT_FRESH = 15 * 60
RESET_SOON = 60 * 60
OVERDUE = 20 * 3600
COOLDOWN = 6 * 3600
WINDOW = 5 * 3600
JUST_STARTED = 3600
QUIET_HOURS = [2, 3, 4, 5, 6]


def stamp_of(state, key):
    try:
        data = json.loads((state / "nightly.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    value = data.get(key)
    return float(value) if value not in (None, "") else None


def stamp_list(state, key):
    try:
        value = json.loads((state / "nightly.json").read_text(encoding="utf-8")).get(key)
    except FileNotFoundError:
        return None
    return value if isinstance(value, list) else None


def last_success(state):
    return stamp_of(state, "last_success")


def latest_limit(state, stamp):
    line = None
    try:
        with (state / "limits.jsonl").open(encoding="utf-8") as snapshots:
            for entry in snapshots:
                if entry.strip():
                    line = entry
    except FileNotFoundError:
        return None
    if line is not None:
        snapshot = json.loads(line)
        if 0 <= stamp - snapshot["t"] <= LIMIT_FRESH:
            return snapshot.get("five_hour")
    return None


def codex_limit(stamp):
    latest, latest_t = None, None
    for _, _, rows in codex_rollouts(home(), stamp - LIMIT_FRESH):
        for row in rows:
            payload = mapping(row.get("payload"))
            primary = mapping(mapping(payload.get("rate_limits")).get("primary"))
            t = iso_stamp(row.get("timestamp"))
            if (row.get("type") != "event_msg" or payload.get("type") != "token_count" or t is None
                    or not isinstance(primary.get("used_percent"), (int, float))
                    or not isinstance(primary.get("resets_at"), (int, float))):
                continue
            if latest_t is None or t >= latest_t:
                latest_t, latest = t, primary
    if latest_t is not None and 0 <= stamp - latest_t <= LIMIT_FRESH:
        minutes = latest.get("window_minutes")
        return {"used_percentage": latest["used_percent"], "resets_at": latest["resets_at"],
                "window": minutes * 60 if isinstance(minutes, (int, float)) and minutes > 0 else WINDOW}
    return None


def decide(base, state, current):
    stamp = current.timestamp()
    last = last_success(state)
    failed = stamp_of(state, "last_failed")
    if failed is not None and stamp - failed < COOLDOWN and (last is None or failed > last):
        return "skip cooling down"

    try:
        if stamp - (state / "nightly.lock").stat().st_mtime < LOCK_STALE:
            return "skip running"
    except FileNotFoundError:
        pass

    settings = conf(base)
    order = settings.get("llm") or ["claude", "codex"]
    limits = {}
    for provider in order:
        limit = latest_limit(state, stamp) if provider == "claude" else codex_limit(stamp) if provider == "codex" else None
        if limit:
            limits[provider] = limit

    attempts = [t for t in (last, stamp_of(state, "last_start")) if t is not None]
    attempt = max(attempts) if attempts else None
    if attempt is not None:
        first = next(iter(limits.values()), None)
        if settings.get("nightly_limits", True) and first and first.get("window", WINDOW) <= WINDOW:
            if attempt >= first["resets_at"] - WINDOW:
                return "skip not due"
        elif stamp - attempt < WINDOW:
            return "skip not due"

    if not settings.get("nightly_limits", True):
        for provider in order:
            if (limits.get(provider) or {}).get("used_percentage", 0) < 100:
                return f"start full {provider}"
        return "skip waiting for quota"

    if week_left(base, state, order[0], stamp) <= 0:
        return "skip weekly budget"

    quiet = current.hour in (stamp_list(state, "quiet_hours") or QUIET_HOURS)
    window_pct = settings.get("nightly_window_pct", 3)
    max_used = settings.get("nightly_max_used", 90)
    just_started = False
    for provider in order:
        if provider == "api" and api_key(settings):
            return "start full api"
        limit = limits.get(provider)
        if not limit:
            continue
        left = limit["resets_at"] - stamp
        if limit.get("window", WINDOW) <= WINDOW and left > WINDOW - JUST_STARTED:
            just_started = True
        elif limit["used_percentage"] + window_pct <= max_used and (left <= RESET_SOON or quiet):
            return f"start full {provider}"
    if limits:
        return "skip window just started" if just_started else "skip waiting for quota"

    if quiet or last is None or stamp - last >= OVERDUE:
        return "start light"
    return "skip waiting for quiet hour"


def launch(state, mode, provider=None):
    # Not DETACHED_PROCESS: a console-less parent makes every console child (claude, git) open a visible window.
    # CREATE_NO_WINDOW gives a hidden console that the children inherit.
    flags = ({"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
             if os.name == "nt" else {"start_new_session": True})
    state.mkdir(parents=True, exist_ok=True)
    with (state / "nightly.log").open("a", encoding="utf-8", newline="\n") as log:
        # The child must find this package and the same data repo, whatever the hook's cwd was.
        env = {**os.environ, "BRAIN_ROOT": str(state.parent), "PYTHONPATH": str(Path(__file__).resolve().parent.parent)}
        if provider:
            env["BRAIN_PROVIDER"] = provider
        subprocess.Popen([sys.executable, "-m", "brainkit", "nightly", "--mode", mode], cwd=state.parent, env=env,
                         stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, **flags)


def main(argv):
    try:
        if argv not in ([], ["--dry-run"]):
            raise ValueError("expected no arguments or --dry-run")
        base = configured_root()
        if base is None:
            print("skip no setup", flush=True)
            return 0
        if not argv and not sys.stdin.isatty() and conf(base).get("context_roots"):
            try:
                from .context import remember
                remember(base, sys.stdin.buffer)
            except Exception as exc:
                print(f"brain memory unavailable: {type(exc).__name__}", file=sys.stderr)
        state = base / ".state"
        decision = decide(base, state, now())
        print(decision, flush=True)
        if not argv and decision.startswith("start "):
            launch(state, *decision.split()[1:3])
    except Exception as exc:
        print(f"gate: {exc}", file=sys.stderr)
    return 0
