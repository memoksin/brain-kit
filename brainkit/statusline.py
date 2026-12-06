"""Record local rate limits and forward the user's previous statusline."""
import json
import os
import subprocess
import sys
from pathlib import Path

from . import common


def record_limits(base, stdin):
    limits = json.loads(stdin).get("rate_limits")
    if limits is None:
        return
    path = base / ".state/limits.jsonl"
    stamp = int(common.now().timestamp())
    last = None
    try:
        with path.open(encoding="utf-8") as snapshots:
            for line in snapshots:
                if line.strip():
                    last = line
    except FileNotFoundError:
        pass
    if last is not None and stamp - json.loads(last)["t"] < 60:
        return
    snapshot = {"t": stamp, "five_hour": limits.get("five_hour"), "seven_day": limits.get("seven_day")}
    path.parent.mkdir(parents=True, exist_ok=True)
    separator = "\n" if last is not None and not last.endswith("\n") else ""
    with path.open("a", encoding="utf-8", newline="\n") as snapshots:
        snapshots.write(separator + json.dumps(snapshot) + "\n")


def main(argv):
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").startswith("sdk-"):
        return 0
    try:
        stdin = sys.stdin.buffer.read()
        base = common.configured_root()
        if base is not None:
            try:
                record_limits(base, stdin)
            except Exception as exc:
                print(f"statusline: {exc}", file=sys.stderr)
        previous = common.conf(base or Path.cwd()).get("statusline_prev")
        if previous:
            result = subprocess.run(previous, shell=True, input=stdin, stdout=subprocess.PIPE)
            sys.stdout.buffer.write(result.stdout)
            if result.returncode:
                print(f"statusline: previous command exited {result.returncode}", file=sys.stderr)
    except Exception as exc:
        print(f"statusline: {exc}", file=sys.stderr)
    return 0
