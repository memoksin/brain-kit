"""Shared test helpers: run the CLI as a user would, in a temp data repo."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"
GOLDEN = Path(__file__).resolve().parent / "golden"


def run(*args, root=None, env=None, stdin=""):
    """Run `python -m brainkit <args>` and return the CompletedProcess (text, utf-8)."""
    e = {**os.environ, "PYTHONPATH": str(KIT), "PYTHONIOENCODING": "utf-8"}
    if root is not None:
        e["BRAIN_ROOT"] = str(root)
    e.update(env or {})
    return subprocess.run([sys.executable, "-m", "brainkit", *args], input=stdin, capture_output=True,
                          text=True, encoding="utf-8", env=e, cwd=root or KIT)


def temp_root():
    """A fresh empty data repo folder; caller cleans up via the returned TemporaryDirectory."""
    d = tempfile.TemporaryDirectory()
    return d, Path(d.name)
