"""Short-lived private cache of recent Stop answers (no transcript)."""
import contextlib
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from .common import now
from .sessions import mask

TTL = timedelta(days=7)
KEEP = 5
CAP = 1800
SEP = "\n[...]\n"

try:
    import fcntl
except ImportError:  # Windows: atomic replace still keeps files consistent
    fcntl = None


DECISION = re.compile(
    r"(?i)^(?:[-*#> ]|[0-9]+[.)] )*(?:karar|sonuç|sıradaki|sonraki|denendi|başarısız|kalan|"
    r"decision|result|next|tried|failed|pending|blocked)\b"
)


def _clip(text, cap):
    if len(text) <= cap:
        return text
    middle = [line[:180] for line in text.splitlines() if DECISION.match(line)]
    key_lines = "\n".join(middle[-4:])[:cap // 3]
    gap = SEP + key_lines + SEP if key_lines else SEP
    head = (cap - len(gap)) // 2
    return text[:head] + gap + text[head + len(gap) - cap:]


def _dir(base):
    folder = Path(base) / ".state" / "recent"
    if folder.parent.is_symlink() or folder.is_symlink():
        raise ValueError("unsafe memory directory")
    return folder


def _file(base, project):
    key = hashlib.sha256(str(Path(project).resolve()).encode("utf-8", "replace")).hexdigest()
    return _dir(base) / (key + ".json")


def _load(path, at):
    """Valid unexpired entries, newest first."""
    if path.is_symlink():
        return []
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
        out = []
        for it in items:
            ts = datetime.fromisoformat(it["ts"])
            if isinstance(it["text"], str) and it["text"] and timedelta() <= at - ts < TTL:
                out.append({"ts": it["ts"], "text": it["text"], "sid": it.get("sid")})
        return out
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return []


def _store(path, items):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(items, f, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


@contextlib.contextmanager
def _lock(folder):
    if (folder / ".lock").is_symlink():
        raise ValueError("unsafe memory lock")
    with open(folder / ".lock", "a") as f:
        if fcntl:
            fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if fcntl:
                fcntl.flock(f, fcntl.LOCK_UN)


def capture(base: Path, project: Path, payload: dict) -> None:
    text = payload.get("last_assistant_message") if isinstance(payload, dict) else None
    if not isinstance(text, str) or not text.strip():
        return
    text = _clip(mask(text.strip()), CAP)
    at = now()
    folder = _dir(base)
    folder.mkdir(parents=True, exist_ok=True)
    os.chmod(folder, 0o700)
    path = _file(base, project)
    with _lock(folder):
        ignore = folder / ".gitignore"
        if not ignore.exists():
            with ignore.open("x", encoding="utf-8") as f:
                f.write("*\n")
        items = [i for i in _load(path, at) if i["text"] != text]
        items.insert(0, {"ts": at.isoformat(timespec="seconds"), "text": text, "sid": payload.get("session_id")})
        _store(path, items[:KEEP])
        os.chmod(path, 0o600)
        for other in folder.glob("*.json"):
            if other == path or other.is_symlink() or not re.fullmatch(r"[a-f0-9]{64}", other.stem):
                continue
            if not _load(other, at):
                other.unlink(missing_ok=True)


def recent(base: Path, project: Path, skip=None) -> str:
    """Newest replies in the project; `skip` leaves out the session that already has them in context."""
    items = [i for i in _load(_file(base, project), now()) if skip is None or i["sid"] != skip]
    out = ""
    for item in items[:KEEP]:
        remaining = CAP - len(out)
        if remaining < 120:
            break
        prefix = ("\n\n" if out else "") + f"[{item['ts']}] "
        out += prefix + _clip(item["text"], remaining - len(prefix))
    return out
