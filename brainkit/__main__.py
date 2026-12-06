"""brain CLI: `python -m brainkit <command> [args]`. Each command is brainkit/<command>.py with main(argv) -> int."""
import importlib
import re
import sys

USAGE = "usage: brain <command> [args]"


def main(argv):
    if not argv:
        print(USAGE, file=sys.stderr)
        return 2
    name = argv[0].replace("-", "_")
    try:
        if not re.fullmatch(r"[a-z][a-z0-9_]*", name) or name.startswith("_"):
            raise ModuleNotFoundError
        mod = importlib.import_module(f"brainkit.{name}")
    except ModuleNotFoundError as e:
        if e.name not in (None, f"brainkit.{name}"):
            raise
        print(f"unknown command: {argv[0]}\n{USAGE}", file=sys.stderr)
        return 2
    return mod.main(argv[1:]) or 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
