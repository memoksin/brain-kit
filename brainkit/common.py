"""Shared helpers every command uses: where the data repo is, what time it is, user settings."""
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

DEFAULTS = {"name": "the user", "language": "en", "profile": "me"}


def pointer():
    """~/.brain-kit.json, written by setup: {"root": "<data repo>"}."""
    return home() / ".brain-kit.json"


def configured_root():
    """Data repo from BRAIN_ROOT or the setup pointer; None before setup."""
    if os.environ.get("BRAIN_ROOT"):
        return Path(os.environ["BRAIN_ROOT"]).resolve()
    p = pointer()
    if p.is_file():
        data = json.loads(p.read_text(encoding="utf-8"))
        folder = data.get("root") if isinstance(data, dict) else None
        if not isinstance(folder, str) or not Path(folder).is_absolute() or not (Path(folder) / "brain.json").is_file():
            raise ValueError("invalid brain folder; rerun setup")
        return Path(folder).resolve()
    return None


def root():
    """Data repo: BRAIN_ROOT, else the setup pointer, else the current directory."""
    return configured_root() or Path(os.getcwd()).resolve()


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
    if not isinstance(data, dict):
        raise ValueError("brain.json must contain an object")
    return {**DEFAULTS, **data}


def write_atomic(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def run_local(base, hook, stdin=""):
    """Output of the user's own extension <data repo>/bin/local/<hook>.py, or "" (missing or failed: note on stderr)."""
    script = base / "bin" / "local" / f"{hook}.py"
    if not script.is_file():
        return ""
    try:
        r = subprocess.run([sys.executable, str(script)], input=stdin, capture_output=True, encoding="utf-8",
                           cwd=base, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"bin/local/{hook}.py: {e}", file=sys.stderr)
        return ""
    if r.returncode:
        print(f"bin/local/{hook}.py: exit {r.returncode}: {r.stderr.strip()[-300:]}", file=sys.stderr)
        return ""
    return r.stdout.rstrip("\n")
