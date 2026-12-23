"""Offline comparison of harvest batching strategies over masked recent sessions (no LLM, no content in output)."""
import argparse
import json
import sys
import tempfile
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

from . import memory, nightly
from .common import now, root

PROMPT = Path(__file__).resolve().parent.parent / "prompts" / "harvest.md"
CAP = 60_000
SHORT = 20_000
METRICS = ("calls", "retries", "failures", "units", "input", "output", "cache_read", "successful_prompt_bytes")


def _chunks(size, cap):
    full, rest = divmod(size, cap)
    return [cap] * full + ([rest] if rest else [])


def _pack(sizes, cap):
    """Sequential packing; an oversized item is split into cap-sized pieces first."""
    calls = used = 0
    for size in sizes:
        for piece in _chunks(size, cap):
            if used and used + piece > cap:
                calls, used = calls + 1, 0
            used += piece
    return calls + (1 if used else 0)


def compare(rows, overhead, cap, short):
    """rows: ordered (project, sid, size), newest first. Returns calls and input bytes per strategy."""
    rows = list(rows)
    if cap <= 0 or any(size < 0 for _, _, size in rows):
        raise ValueError("sizes must be >= 0 and cap > 0")
    total = sum(size for _, _, size in rows)
    groups = defaultdict(list)
    singles = 0
    for project, _, size in rows:
        if size <= short:
            groups[project].append(size)
        else:
            singles += len(_chunks(size, cap))
    calls = {
        "nightly": _pack([s for _, _, s in rows], cap),
        "session": sum(len(_chunks(s, cap)) or 1 for _, _, s in rows),
        "hybrid": singles + sum(_pack(g, cap) for g in groups.values()),
    }
    return {k: {"calls": n, "input_bytes": total + n * overhead, "session_bytes": total,
                "fixed_overhead_bytes": n * overhead, "overhead_tokens": n * overhead // 3}
            for k, n in calls.items()}


def collect(days, current):
    """Replay the production readers and scheduler twice in an isolated data root."""
    start = int((current - timedelta(days=days)).timestamp())
    end = int(current.timestamp()) - 1800
    with tempfile.TemporaryDirectory() as tmp, memory.database(Path(tmp)) as db:
        out = Path(tmp) / "packets"
        out.mkdir()
        memory.scan(db, out, start, end)
        memory.packets(db, out, end, nightly.SESSION_BYTES)
        groups = list(nightly.batches(out, db))
        packets = [p for batch, _ in groups for p in batch]
        sizes = defaultdict(int)
        for path in packets:
            with path.open(encoding="utf-8") as f:
                project, _, sid = f.readline()[2:].strip().split(" | ")
            sizes[project, sid] += path.stat().st_size
        rows = [(p, sid, size) for (p, sid), size in sizes.items()]
        count, assigned = db.execute("SELECT COUNT(*),COUNT(packet) FROM messages").fetchone()
        memory.mark(db, packets, "done")
        memory.scan(db, out, start, end)
        repeat = db.execute("SELECT COUNT(*) FROM messages WHERE status='queued'").fetchone()[0]
        errors = out / ".unreadable"
        replay = {"fragments": count, "unassigned": count - assigned, "repeat": repeat,
                  "unreadable": len(set(errors.read_text(encoding="utf-8").splitlines())) if errors.exists() else 0,
                  "calls": len(groups), "cap": nightly.BATCH_BYTES}
    return rows, replay


def _count(value):
    return value if type(value) is int and value > 0 else 0


def observed(base, since):
    stages = {}
    try:
        lines = (base / ".state" / "spend.jsonl").read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        lines = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict) or not isinstance(row.get("t"), (int, float)) or row["t"] < since:
            continue
        stage = str(row.get("stage") or "other")
        s = stages.setdefault(stage, dict.fromkeys(METRICS, 0))
        s["calls"] += 1
        s["retries"] += _count(row.get("attempt")) > 1
        s["failures"] += row.get("ok") is False
        if row.get("ok") is True:
            s["successful_prompt_bytes"] += _count(row.get("prompt_bytes"))
        for key in ("units", "input", "output", "cache_read"):
            s[key] += _count(row.get(key))
    return stages


def recall(base, since_day, decisions):
    text = ""
    for path in sorted((base / "inbox" / "journal").glob("*.md")):
        if path.stem >= since_day:
            text += path.read_text(encoding="utf-8", errors="replace").lower() + "\n"
    return {label: needle.lower() in text for label, needle in decisions}


def main(argv):
    parser = argparse.ArgumentParser(prog="brain benchmark")
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--cap", type=int, default=CAP)
    parser.add_argument("--short", type=int, default=SHORT)
    parser.add_argument("--observed-only", action="store_true", help="read spend counters without scanning sessions")
    parser.add_argument("--decision", action="append", default=[], metavar="LABEL=TEXT")
    args = parser.parse_args(argv)
    decisions = [d.split("=", 1) for d in args.decision]
    if not (1 <= args.days <= 3650 and args.cap > 0 and args.short >= 0) or any(
            len(d) != 2 or not all(v.strip() for v in d) for d in decisions):
        print("benchmark: invalid window, size or --decision LABEL=TEXT", file=sys.stderr)
        return 2
    base, current = root(), now()
    stages = observed(base, int((current - timedelta(days=args.days)).timestamp()))
    summary = {"days": args.days, "observed": stages,
               "totals": {key: sum(stage[key] for stage in stages.values()) for key in METRICS}}
    if args.observed_only:
        if decisions:
            parser.error("--decision requires a full benchmark")
        print(json.dumps(summary, indent=2))
        return 0
    overhead = len(PROMPT.read_bytes())
    rows, replay = collect(args.days, current)
    out = {
        "replay": {**replay, "fixed_overhead_bytes": replay["calls"] * overhead},
        "sessions": len(rows), "session_bytes": sum(r[2] for r in rows),
        "harvest_prompt": {"bytes": overhead, "estimated_tokens": overhead // 3},
        "cap": args.cap, "short": args.short,
        "compare": compare(rows, overhead, args.cap, args.short),
        **summary,
        "recall": recall(base, (current - timedelta(days=args.days)).date().isoformat(), decisions),
    }
    print(json.dumps(out, indent=2))
    return 0
