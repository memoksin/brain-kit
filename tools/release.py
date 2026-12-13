#!/usr/bin/env python3
"""Release brain-kit: users' Claude Code updates only when plugin.json's version changes.

Usage: tools/release.py patch|minor|major
Refuses unless the tree is clean, on main, and the full test suite passes. Then bumps the version in the Claude and Codex manifests,
commits "release: vX.Y.Z", tags vX.Y.Z and pushes both.
"""
import json
import subprocess
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
MANIFEST = KIT / ".claude-plugin" / "plugin.json"
CODEX_MANIFEST = KIT / ".codex-plugin" / "plugin.json"


def bump(version, part):
    major, minor, patch = map(int, version.split("."))
    if part == "major":
        return f"{major + 1}.0.0"
    if part == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def git(*args):
    return subprocess.run(["git", "-C", str(KIT), *args], capture_output=True, text=True, check=True).stdout.strip()


def main(argv):
    if argv not in (["patch"], ["minor"], ["major"]):
        sys.exit(__doc__)
    if git("status", "--porcelain"):
        sys.exit("release: commit or stash your changes first")
    if git("rev-parse", "--abbrev-ref", "HEAD") != "main":
        sys.exit("release: run it on main")
    tests = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=KIT)
    if tests.returncode:
        sys.exit("release: tests fail, nothing released")
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    new = bump(data["version"], argv[0])
    data["version"] = new
    MANIFEST.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    codex = json.loads(CODEX_MANIFEST.read_text(encoding="utf-8"))
    codex["version"] = new
    CODEX_MANIFEST.write_text(json.dumps(codex, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    git("commit", "-qm", f"release: v{new}", "--", str(MANIFEST), str(CODEX_MANIFEST))
    git("tag", f"v{new}")
    git("push", "-q", "origin", "main", f"v{new}")
    print(f"released v{new}")


if __name__ == "__main__":
    main(sys.argv[1:])
