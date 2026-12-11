"""Harvest sessions and maintain the brain's short- and long-term memory."""
import argparse
import io
import json
import os
import re
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from datetime import timedelta
from pathlib import Path

from . import doctor, dump, ingest, llm, promote, recall, sessions, skill_usage
from . import usage as usage_report
from .common import run_local
from .common import conf, home, now, root, today, write_atomic
from .gate import LOCK_STALE, last_success

PROMPTS = Path(__file__).resolve().parent.parent / "prompts"
BATCH_BYTES = 150_000
REPORT_LINE = re.compile(r"DONE harvest: ([0-9]+) items?")
ERRORS = (OSError, ValueError, RuntimeError, subprocess.SubprocessError)
HEADINGS = {
    "tr": "**Kararlar**, **Öğrenilenler**, **Tercihler**, **Açık işler**, **Skill adayları**, **Skill önerileri**",
    "en": "**Decisions**, **Learned**, **Preferences**, **Open work**, **Skill candidates**, **Skill suggestions**",
}
OTHER_HEADINGS = "decisions, lessons, preferences, open work, skill candidates, skill suggestions"
TOAST = r"""
$ErrorActionPreference = 'Stop'
$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime]
$null = [Windows.UI.Notifications.ToastNotification, Windows.UI.Notifications, ContentType=WindowsRuntime]
$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent(
    [Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$text = $xml.GetElementsByTagName('text')
$null = $text.Item(0).AppendChild($xml.CreateTextNode('Brain nightly'))
$null = $text.Item(1).AppendChild($xml.CreateTextNode($env:BRAIN_TOAST_MESSAGE))
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show($toast)
"""


def read(path):
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def append(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(text)


def notify(msg):
    try:
        alerted = root() / ".state" / "alerted"
        line = f"{today()} {msg}"
        if line in read(alerted).splitlines():
            return
        append(alerted, line + "\n")
        log = os.environ.get("BRAIN_NOTIFY_LOG")
        if log:
            append(Path(log), msg + "\n")
            return
        env = None
        if sys.platform == "darwin":
            cmd = ["osascript", "-e", "on run argv", "-e",
                   'display notification (item 1 of argv) with title "Brain nightly"',
                   "-e", "end run", msg]
        elif os.name == "nt":
            cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command", TOAST]
            env = {**os.environ, "BRAIN_TOAST_MESSAGE": msg}
        else:
            cmd = ["notify-send", "Brain nightly", msg]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, env=env, timeout=10)
    except ERRORS:
        print(f"alert failed: {msg}", file=sys.stderr)


def acquire(lock, stamp):
    lock.parent.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            with lock.open("x", encoding="utf-8", newline="\n") as f:
                f.write(f"{os.getpid()}\n")
            return lock.stat()
        except FileExistsError:
            try:
                held = lock.stat()
                if stamp - held.st_mtime < LOCK_STALE:
                    return None
                if held == lock.stat():
                    lock.unlink()
            except FileNotFoundError:
                pass


def batches(directory):
    batch, size = [], 0
    for path in sessions.visible_files(directory, ".txt"):
        length = path.stat().st_size
        if batch and size + length > BATCH_BYTES:
            yield batch, size
            batch, size = [], 0
        batch.append(path)
        size += length
    if batch:
        yield batch, size


def normalize_report(report):
    """Return the report with the DONE count replaced by the real block count, or None if malformed."""
    lines = report.splitlines()
    done = REPORT_LINE.match(lines[0]) if lines else None
    if done is None:
        return None
    blocks = sum(line.startswith("### ") for line in lines)
    if blocks == 0 and int(done[1]) > 0:
        return None
    lines[0] = f"{lines[0][:done.start(1)]}{blocks}{lines[0][done.end(1):]}"
    return "\n".join(lines)


def harvest(base, directory, groups, name):
    prompt = (directory / "harvest-prompt.md").relative_to(base)
    write_atomic(base / prompt, (PROMPTS / "harvest.md").read_text(encoding="utf-8").format(name=name))
    reports = []
    for n, (batch, _) in enumerate(groups, 1):
        files = [prompt.as_posix(), *(p.relative_to(base).as_posix() for p in batch)]
        open_work = base / "inbox" / "open.md"
        if open_work.is_file() and open_work.stat().st_size:
            files.append("inbox/open.md")
        for attempt in (1, 2):
            try:
                report = llm.ask("Harvest the inlined session files.", files,
                                 model="sonnet", effort="medium").rstrip("\n")
                report = normalize_report(report)
                if report is not None:
                    reports.append(f"\n## {now():%H:%M} batch {n}\n\n{report}\n")
                    break
            except ERRORS as exc:
                print(f"harvest: {exc}", file=sys.stderr)
            print(f"batch {n} try {attempt}: failed or malformed report", file=sys.stderr)
        else:
            return None
    return "".join(reports)


def summarize(base, report, settings):
    language = settings["language"]
    prompt = report.with_name("digest-prompt.md")
    write_atomic(prompt, (PROMPTS / "digest.md").read_text(encoding="utf-8").format(
        name=settings["name"], language={"tr": "Turkish", "en": "English"}.get(language, language),
        headings=HEADINGS.get(language, OTHER_HEADINGS)))
    return llm.ask("Write the summary.", [p.relative_to(base).as_posix() for p in (prompt, report)],
                   model="sonnet", effort="medium").rstrip("\n")


def commit(base, message, *paths):
    if not (base / ".git").exists():
        return
    try:
        added = subprocess.run(["git", "add", "--", *paths], cwd=base)
        if added.returncode == 0:
            subprocess.run(["git", "commit", "-q", "-m", message, "--", *paths], cwd=base)
    except FileNotFoundError:
        pass
    except OSError as exc:
        print(f"nightly: git: {exc}", file=sys.stderr)


def optional(command, alert, argv=()):
    output = io.StringIO()
    try:
        with redirect_stdout(output):
            status = command(list(argv))
        if not status:
            return output.getvalue().rstrip("\n")
    except ERRORS as exc:
        print(f"nightly: {exc}", file=sys.stderr)
    notify(alert)
    return ""


def ingest_notes(base, state, limit):
    log = read(base / "log.md")
    done = {line.split("ingest | ", 1)[1] for line in log.splitlines() if "ingest | " in line}
    pending = [p.relative_to(base).as_posix() for p in sorted((base / "raw/notes").glob("*-nightly-*.md"))
               if p.is_file() and p.relative_to(base).as_posix() not in done]
    ingested = failed = 0
    for note in pending[:limit]:
        with (state / "ingest.log").open("a", encoding="utf-8", newline="\n") as out:
            with redirect_stdout(out), redirect_stderr(out):
                try:
                    status = ingest.main([note])
                except ERRORS as exc:
                    print(f"ingest: {exc}", file=sys.stderr)
                    status = 1
        if status:
            failed += 1
            print(f"ingest failed: {note} (see .state/ingest.log)", file=sys.stderr)
        else:
            ingested += 1
    return ingested, failed


def run(base, state, current, args):
    stamp = int(current.timestamp())
    last = last_success(state)
    try:
        previous = json.loads(read(state / "nightly.json") or "{}")
    except ValueError:
        previous = {}
    start = int(last) - 1800 if last is not None else stamp - 7 * 86400
    directory = base / ".patches" / "nightly" / current.strftime("%Y%m%d-%H%M%S")
    # A retry with the same timestamp must not reuse a partial sweep.
    original = directory
    n = 1
    while directory.exists():
        n += 1
        directory = original.with_name(f"{original.name}-{n}")

    count = io.StringIO()
    with redirect_stdout(count):
        if sessions.main([str(directory), f"@{start}", f"@{stamp - 1800}"]):
            return 1
    scanned = int(count.getvalue())
    groups = list(batches(directory))
    if args.dry_run:
        print(f"sessions: {scanned}, batches: {len(groups)}")
        for n, (batch, size) in enumerate(groups, 1):
            print(f"batch {n}: {len(batch)} files, {size} bytes")
        return 0

    settings = conf(base)
    day = current.date().isoformat()
    inbox = base / "inbox"
    digest = inbox / "digest" / f"{day}.md"
    unreadable = sorted(set(filter(None, read(directory / ".unreadable").splitlines())))
    prefix = str(home()) + os.sep
    unreadable = ["~/" + p[len(prefix):] if p.startswith(prefix) else p for p in unreadable]
    text = harvest(base, directory, groups, settings["name"]) if groups else ""
    if text is None:
        write_atomic(state / "nightly.json", json.dumps({**previous, "last_failed": stamp}, indent=2) + "\n")
        return 1
    report = directory / "report.md"
    write_atomic(report, text)
    promote.run(base, report, day)
    if text:
        append(inbox / "journal" / f"{day}.md", text)
    items = sum(line.startswith("### ") for line in text.splitlines())
    if items:
        try:
            summary = summarize(base, report, settings)
            if summary:
                append(digest, summary + "\n")
        except ERRORS as exc:
            print(f"digest: {exc}", file=sys.stderr)
            summary = ""
        if not summary:
            print(f"digest failed for {day}", file=sys.stderr)
            notify("Digest yazılamadı")

    cutoff = (current.date() - timedelta(days=30)).isoformat()
    for folder in ("journal", "digest"):
        for path in (inbox / folder).glob("*.md"):
            if path.is_file() and path.stem < cutoff:
                path.unlink()

    status = dict(last_success=stamp, sessions=scanned, items=items, unreadable=unreadable,
                  advice_at=previous.get("advice_at"))
    write_atomic(state / "nightly.json", json.dumps(status, indent=2) + "\n")
    commit(base, f"chore: brain nightly journal {day}", "inbox", "raw/notes")

    try:
        if dump.main([]):
            raise RuntimeError("nonzero exit")
    except ERRORS:
        print("dump failed", file=sys.stderr)
        notify("Dump işlenemedi")
    commit(base, f"chore: brain nightly dump {day}", "inbox", "raw")

    limit = max(0, settings.get("light_ingest", 2)) if args.mode == "light" else None
    ingested, failed = ingest_notes(base, state, limit)
    unmerged = sum(sum("<!-- box:" in line for line in read(p).splitlines()) >= 2
                   for p in sessions.visible_files(base / "wiki", ".md"))
    status.update(ingested=ingested, ingest_failed=failed, unmerged=unmerged)
    write_atomic(state / "nightly.json", json.dumps(status, indent=2) + "\n")
    if failed:
        notify(f"{failed} not ingest edilemedi. Log: .state/ingest.log")
    if unmerged:
        notify(f"{unmerged} wiki sayfası birleştirilemedi. Log: .state/ingest.log")
    optional(recall.main, "Oturum araması güncellenemedi", ["--update"])
    health = optional(doctor.main, "Doctor çalışmadı")
    usage = (optional(skill_usage.main, "Skill raporu çalışmadı")
             if (home() / ".claude" / "skills").is_dir() else "")
    if unreadable:
        append(digest, "**Okunamayan kaynak** (sessiz gün değil):\n"
               + "".join(f"- {p}\n" for p in unreadable))
    # Weekly plan advice (opt-in analytics): the model judges the usage facts, see prompts/usage.md.
    advice = ""
    if settings.get("analytics") is True and stamp - (status.get("advice_at") or 0) >= 7 * 86400:
        advice = optional(usage_report.main, "Kullanım önerisi yazılamadı", ["--advise"])
        if advice:
            status["advice_at"] = stamp
            write_atomic(state / "nightly.json", json.dumps(status, indent=2) + "\n")
    local = run_local(base, "nightly")
    for part in (health, usage, advice, local):
        if part:
            append(digest, part + "\n")
    commit(base, f"chore: brain nightly ingest {day}", "wiki", "index.md", "log.md", "inbox")
    return 0


def main(argv) -> int:
    parser = argparse.ArgumentParser(prog="brain nightly")
    parser.add_argument("--mode", choices=("full", "light"), default="full")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    base = root()
    state = base / ".state"
    lock = state / "nightly.lock"
    current = now()
    owned = acquire(lock, current.timestamp())
    if owned is None:
        print("skip running")
        return 0
    try:
        try:
            status = run(base, state, current, args)
        except ERRORS as exc:
            print(f"nightly: {exc}", file=sys.stderr)
            status = 1
        if status and not args.dry_run:
            notify(f"Nightly durdu (rc={status}). Log: .state/nightly.log")
        return status
    finally:
        try:
            if os.path.samestat(owned, lock.stat()):
                lock.unlink()
        except FileNotFoundError:
            pass
