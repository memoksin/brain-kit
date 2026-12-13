"""Decide whether this hook should launch the daily nightly job."""
import json
import os
import subprocess
import sys

from pathlib import Path

from .llm import api_key
from .common import conf, configured_root, home, now
from .sessions import codex_rollouts
from .usage import mapping, stamp as iso_stamp

LOCK_STALE = 6 * 3600
LIMIT_FRESH = 15 * 60
RESET_SOON = 60 * 60
OVERDUE = 36 * 3600
COOLDOWN = 6 * 3600
DEFAULT_COST = 15


def stamp_of(state, key):
    try:
        data = json.loads((state / "nightly.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    value = data.get(key)
    return float(value) if value not in (None, "") else None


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
        return {"used_percentage": latest["used_percent"], "resets_at": latest["resets_at"]}
    return None


def decide(base, state, current):
    stamp = current.timestamp()
    cutoff = current.replace(hour=2, minute=0, second=0, microsecond=0).timestamp()
    if stamp < cutoff:
        cutoff -= 86400  # The previous cutoff in the old nightly's should_run.
    last = last_success(state)
    if last is not None and last >= cutoff:
        return "skip not due"

    failed = stamp_of(state, "last_failed")
    if failed is not None and stamp - failed < COOLDOWN and (last is None or failed > last):
        return "skip cooling down"

    try:
        if stamp - (state / "nightly.lock").stat().st_mtime < LOCK_STALE:
            return "skip running"
    except FileNotFoundError:
        pass

    if last is not None and stamp - last >= OVERDUE:
        return "start light"
    settings = conf(base)
    cost = settings.get("nightly_cost_pct", DEFAULT_COST)
    seen = False
    for provider in settings.get("llm") or ["claude", "codex"]:
        if provider == "api" and api_key(settings):
            return "start full api"
        limit = latest_limit(state, stamp) if provider == "claude" else codex_limit(stamp) if provider == "codex" else None
        if not limit:
            continue
        seen = True
        if 0 < limit["resets_at"] - stamp <= RESET_SOON and limit["used_percentage"] + cost <= 100:
            return f"start full {provider}"
    return "skip waiting for quota" if seen else "start light"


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
        state = base / ".state"
        decision = decide(base, state, now())
        print(decision, flush=True)
        if not argv and decision.startswith("start "):
            launch(state, *decision.split()[1:3])
    except Exception as exc:
        print(f"gate: {exc}", file=sys.stderr)
    return 0
