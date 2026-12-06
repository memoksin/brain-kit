"""Shared helpers every command uses: where the data repo is, what time it is, user settings."""
import json
import os
from datetime import datetime
from pathlib import Path

DEFAULTS = {"name": "the user", "language": "en"}


def root():
    """Data repo: BRAIN_ROOT, else the current directory."""
    return Path(os.environ.get("BRAIN_ROOT") or os.getcwd()).resolve()


def now():
    """Local naive time; BRAIN_NOW (ISO, e.g. 2026-12-06T21:30:00) pins it for tests."""
    pinned = os.environ.get("BRAIN_NOW")
    return datetime.fromisoformat(pinned) if pinned else datetime.now()


def today():
    return now().date().isoformat()


def home():
    """User home (HOME on macOS/Linux, USERPROFILE on Windows)."""
    return Path.home()


def conf(base=None):
    """Settings from <root>/brain.json over DEFAULTS."""
    p = (base or root()) / "brain.json"
    data = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    return {**DEFAULTS, **data}


def write_atomic(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)
