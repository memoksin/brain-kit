"""Suggest related wiki pages on UserPromptSubmit inside the brain."""
import json
import os
import subprocess
import sys
from pathlib import Path

from .brief import codex
from .common import root
from .find import find


def main(argv):
    return codex("UserPromptSubmit", run, argv)


def run(argv):
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").startswith("sdk-"):
        return 0
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            return 0
        cwd = payload.get("cwd")
        if not isinstance(cwd, str) or not Path(cwd).is_absolute() or not Path(cwd).resolve().is_relative_to(root()):
            return 0
    except (ValueError, OSError, RuntimeError):
        return 0
    prompt = payload.get("prompt")
    if not isinstance(prompt, str):
        return 0
    prompt = prompt.replace("\n", " ")
    if len(prompt) < 15 or prompt.startswith(("/", "!")) or "<task-notification>" in prompt:
        return 0
    try:
        hits = find(prompt, "8", quiet=True)
    except (OSError, subprocess.CalledProcessError):
        print("qmd hook failed; search with brain find by hand.")
        return 0
    if hits:
        print("qmd pages near this prompt (raw prompt, not exhaustive):")
        print("\n".join(hits))
        print("Knowledge question? Run brain find with English lex:/vec: lines, plus rg -il <term> wiki/, "
              "before saying the wiki lacks it.")
    return 0
