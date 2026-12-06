"""Entry point that works from any cwd: `python brain.py <command> [args]` (used by bin/run and the setup shim)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from brainkit.__main__ import main  # noqa: E402

sys.exit(main(sys.argv[1:]))
