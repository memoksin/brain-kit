"""Suggest related wiki pages on UserPromptSubmit in opted-in projects and the brain."""
import json
import os
import subprocess
import sys
from pathlib import Path

from .brief import codex
from .common import configured_root
from .context import evidence, project_for, search_excerpts
from .find import find, focused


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
        base = configured_root()
        if base is None or not isinstance(cwd, str) or not Path(cwd).is_absolute():
            return 0
        prompt = payload.get("prompt")
        if not isinstance(prompt, str):
            return 0
        prompt = prompt.replace("\n", " ").strip()
        if not prompt or prompt.startswith(("/", "!")) or "<task-notification>" in prompt:
            return 0
        project = project_for(base, payload)
        if project and (evidence(base, project, prompt, payload.get("session_id")) or project != base):
            return 0
        if len(prompt) < 15 or not Path(cwd).resolve().is_relative_to(base):
            return 0
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"brain context: {type(exc).__name__}", file=sys.stderr)
        return 0
    try:
        hits = find(prompt, "8", quiet=True)
    except (OSError, subprocess.CalledProcessError):
        print("qmd hook failed; search with brain find by hand.")
        return 0
    if project:
        search_excerpts(base, hits, payload.get("session_id"), prompt)
        return 0
    hits = focused(hits, prompt)
    if hits:
        print("qmd pages near this prompt (raw prompt, not exhaustive):")
        print("\n".join(hits))
        print("Knowledge question? Run brain find with English lex:/vec: lines, plus rg -il <term> wiki/, "
              "before saying the wiki lacks it.")
    return 0
