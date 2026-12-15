"""Harvest sessions and maintain the brain's short- and long-term memory."""
import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, timedelta
from pathlib import Path

from . import budget, consolidate, doctor, dump, ingest, llm, promote, recall, sessions, skill_usage
from . import usage as usage_report
from .common import run_local
from .common import conf, home, now, root, today, write_atomic
from .gate import LOCK_STALE, last_success

PROMPTS = Path(__file__).resolve().parent.parent / "prompts"
BATCH_BYTES = 60_000
SESSION_BYTES = 30_000
PENDING_DAYS = 7
OUTPUT_GUESS = 10_000  # units one harvest or digest reply costs, for --dry-run only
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
    # Names start with the date: newest sessions go first, so a cut-off run loses the oldest.
    for path in sorted(sessions.visible_files(directory, ".txt"), key=lambda p: p.name, reverse=True):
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


def trim(path):
    """Cap a session text near SESSION_BYTES: header, first third and last two thirds of the rest."""
    text = path.read_text(encoding="utf-8")
    if len(text.encode("utf-8")) <= SESSION_BYTES:
        return
    head, sep, body = text.partition("\n\n")
    if not sep:
        head, body = "", text
    room = max(SESSION_BYTES - len(head.encode("utf-8")), 0)
    raw = body.encode("utf-8")
    # Cut on bytes, then drop a split multi-byte character at either edge.
    first = raw[:room // 3].decode("utf-8", "ignore")
    last = raw[len(raw) - room * 2 // 3:].decode("utf-8", "ignore")
    cut = len(raw) - len(first.encode("utf-8")) - len(last.encode("utf-8"))
    path.write_text(f"{head}{sep}{first}\n[… {cut} bytes cut …]\n{last}", encoding="utf-8", newline="\n")


def open_titles(base, directory):
    """Open work as titles only (the part before ' :: '); returns the path relative to base or None."""
    titles = [line.split(" :: ", 1)[0] for line in read(base / "inbox" / "open.md").splitlines() if line.strip()]
    if not titles:
        return None
    target = directory / "open.md"
    write_atomic(target, "\n".join(titles) + "\n")
    return target.relative_to(base).as_posix()


def pending_dir(base):
    return base / ".patches" / "nightly" / "pending"


def read_strikes(folder):
    try:
        data = json.loads(read(folder / "strikes.json") or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def take_pending(base, directory, current, dry):
    """Copy pending session texts into the run dir; drop the ones older than PENDING_DAYS."""
    folder = pending_dir(base)
    strikes = read_strikes(folder)
    for path in sorted(folder.glob("*.txt")):
        try:
            old = (current.date() - date.fromisoformat(path.name[:10])).days > PENDING_DAYS
        except ValueError:
            old = False
        if old:
            print(f"pending dropped (older than {PENDING_DAYS} days): {path.name}", file=sys.stderr)
            if not dry:
                path.unlink()
                strikes.pop(path.name, None)
        elif not (directory / path.name).exists():
            directory.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, directory / path.name)
    if not dry:
        save_strikes(folder, strikes)


def save_strikes(folder, strikes):
    if strikes:
        write_atomic(folder / "strikes.json", json.dumps(strikes, indent=2) + "\n")
    elif (folder / "strikes.json").exists():
        (folder / "strikes.json").unlink()


def settle(base, done, failed, deferred):
    """Update the pending folder after a run; returns how many files are left in it."""
    folder = pending_dir(base)
    strikes = read_strikes(folder)

    def keep(path):
        folder.mkdir(parents=True, exist_ok=True)
        if not (folder / path.name).exists():
            shutil.copyfile(path, folder / path.name)

    for path in done:
        (folder / path.name).unlink(missing_ok=True)
        strikes.pop(path.name, None)
    for path in failed:
        if strikes.get(path.name, 0) + 1 >= 2:
            (folder / path.name).unlink(missing_ok=True)
            strikes.pop(path.name, None)
            print(f"pending dropped (failed twice): {path.name}", file=sys.stderr)
        else:
            strikes[path.name] = strikes.get(path.name, 0) + 1
            keep(path)
    for path in deferred:
        keep(path)
    if folder.is_dir():
        save_strikes(folder, strikes)
    return len(list(folder.glob("*.txt")))


class Probe:
    """First and last plan-limit readings of the run, with the units spent at each."""
    def __init__(self):
        self.first = self.last = None

    def __call__(self):
        five = (llm.limits() or {}).get("five_hour")
        if isinstance(five, dict) and isinstance(five.get("used_percentage"), (int, float)):
            self.last = (five["used_percentage"], llm.spent())
            self.first = self.first or self.last

    def learn(self, state, provider):
        if self.first and self.last:
            budget.learn(state, provider, self.last[1] - self.first[1], self.last[0] - self.first[0])


def harvest(base, directory, groups, name, probe):
    """Return (report text, harvested files, failed files, files not tried because the budget ran out)."""
    prompt = (directory / "harvest-prompt.md").relative_to(base)
    write_atomic(base / prompt, (PROMPTS / "harvest.md").read_text(encoding="utf-8").format(name=name))
    titles = open_titles(base, directory)
    model = conf(base).get("harvest_model", "haiku")
    reports, done, failed, deferred = [], [], [], []
    for n, (batch, _) in enumerate(groups, 1):
        files = [prompt.as_posix(), *(p.relative_to(base).as_posix() for p in batch)]
        if titles:
            files.append(titles)
        report = None
        try:
            raw = llm.ask("Harvest the inlined session files.", files, model=model, effort="low", tools=())
            report = normalize_report(raw.rstrip("\n"))
            if report is None:
                write_atomic(directory / f"batch-{n}.bad.md", raw)
                fixed = llm.ask((PROMPTS / "repair.md").read_text(encoding="utf-8").format(bad=raw),
                                model="haiku", effort="low", tools=())
                report = normalize_report(fixed.rstrip("\n"))
        except llm.BudgetExceeded as exc:
            print(f"harvest: {exc}", file=sys.stderr)
            deferred = [p for later, _ in groups[n - 1:] for p in later]
            break
        except ERRORS as exc:
            print(f"harvest: {exc}", file=sys.stderr)
        probe()
        if report is None:
            print(f"batch {n}: failed or malformed report", file=sys.stderr)
            failed += batch
        else:
            reports.append(f"\n## {now():%H:%M} batch {n}\n\n{report}\n")
            done += batch
    return "".join(reports), done, failed, deferred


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
    except llm.BudgetExceeded:
        return ""
    except ERRORS as exc:
        print(f"nightly: {exc}", file=sys.stderr)
    notify(alert)
    return ""


def ingest_notes(base, state, limit, probe):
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
                except llm.BudgetExceeded as exc:
                    print(f"ingest: {exc}", file=sys.stderr)
                    return ingested, failed, True
                except ERRORS as exc:
                    print(f"ingest: {exc}", file=sys.stderr)
                    status = 1
        probe()
        if status:
            failed += 1
            print(f"ingest failed: {note} (see .state/ingest.log)", file=sys.stderr)
        else:
            ingested += 1
    return ingested, failed, False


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
    take_pending(base, directory, current, args.dry_run)
    for path in sessions.visible_files(directory, ".txt"):
        trim(path)
    groups = list(batches(directory))
    provider = llm._order(conf(base))[0]
    window = budget.caps(base, state, provider)[0]
    if args.mode == "light":
        window //= 3
    cap = min(window, budget.week_left(base, state, provider, stamp))
    if args.dry_run:
        print(f"sessions: {scanned}, batches: {len(groups)}")
        for n, (batch, size) in enumerate(groups, 1):
            print(f"batch {n}: {len(batch)} files, {size} bytes")
        overhead = len((PROMPTS / "harvest.md").read_bytes())
        estimate = sum((size + overhead) // 3 + OUTPUT_GUESS for _, size in groups) + (OUTPUT_GUESS if groups else 0)
        print(f"estimate: {estimate} units")
        print(f"cap: {cap} units")
        return 0

    llm.set_budget(cap)
    probe = Probe()
    write_atomic(state / "nightly.json", json.dumps({**previous, "last_start": stamp}, indent=2) + "\n")

    settings = conf(base)
    day = current.date().isoformat()
    inbox = base / "inbox"
    digest = inbox / "digest" / f"{day}.md"
    unreadable = sorted(set(filter(None, read(directory / ".unreadable").splitlines())))
    prefix = str(home()) + os.sep
    unreadable = ["~/" + p[len(prefix):] if p.startswith(prefix) else p for p in unreadable]
    text, done, failed, deferred = (harvest(base, directory, groups, settings["name"], probe)
                                    if groups else ("", [], [], []))
    left = settle(base, done, failed, deferred)
    stopped = bool(deferred)
    if groups and not done and not stopped:
        probe.learn(state, provider)
        write_atomic(state / "nightly.json", json.dumps(
            {**previous, "last_start": stamp, "last_failed": stamp, "pending": left, "partial": False}, indent=2) + "\n")
        return 1
    report = directory / "report.md"
    write_atomic(report, text)
    promote.run(base, report, day)
    if text:
        append(inbox / "journal" / f"{day}.md", text)
    items = sum(line.startswith("### ") for line in text.splitlines())
    if items and not stopped:
        try:
            summary = summarize(base, report, settings)
            if summary:
                append(digest, summary + "\n")
            probe()
        except llm.BudgetExceeded as exc:
            print(f"digest: {exc}", file=sys.stderr)
            stopped = summary = True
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

    status = {**previous, "last_start": stamp}
    status.pop("last_failed", None)
    status.update(last_success=stamp, sessions=scanned, items=items, unreadable=unreadable, pending=left)
    if stamp - (status.get("quiet_at") or 0) >= 86400:
        try:
            status.update(quiet_hours=usage_report.quiet_hours(home(), current), quiet_at=stamp)
        except ERRORS as exc:
            print(f"quiet hours: {exc}", file=sys.stderr)
    status["partial"] = stopped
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
    ingested = failed = 0
    if not stopped:
        ingested, failed, stopped = ingest_notes(base, state, limit, probe)
    # A previous budget stop can leave pages waiting even when no new note arrives.
    if previous.get("unmerged") and not (ingested or failed or stopped) and limit is None:
        with (state / "ingest.log").open("a", encoding="utf-8") as log:
            with redirect_stdout(log), redirect_stderr(log):
                if consolidate.main(["rewrite", "-n", "1"]):
                    print("nightly: consolidation retry failed", file=sys.stderr)
        probe()
    unmerged = sum(sum("<!-- box:" in line for line in read(p).splitlines()) >= 2
                   for p in sessions.visible_files(base / "wiki", ".md"))
    status.update(ingested=ingested, ingest_failed=failed, unmerged=unmerged, partial=stopped)
    probe.learn(state, provider)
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
    if not stopped and settings.get("analytics") is True and stamp - (status.get("advice_at") or 0) >= 7 * 86400:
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
