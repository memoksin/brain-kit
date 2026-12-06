"""Stand-in for the qmd CLI. Logs argv and cwd to FAKE_QMD_LOG; `query` prints FAKE_QMD_HITS (comma-separated slugs)
in qmd's --files format. FAKE_QMD_FAIL=1 makes every call fail."""
import json
import os
import sys

with open(os.environ["FAKE_QMD_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(), "pwd": os.environ.get("PWD")}) + "\n")
if os.environ.get("FAKE_QMD_FAIL") == "1":
    print("qmd: index broken", file=sys.stderr)
    sys.exit(1)
if sys.argv[1:2] == ["query"]:
    for i, s in enumerate(filter(None, os.environ.get("FAKE_QMD_HITS", "").split(","))):
        print(f"#{i:06x},{1 / (i + 1):.2f},qmd://wiki/{s}.md")
