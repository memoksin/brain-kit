"""Switch the nightly budget and waiting rules: brain limits [on|off]. Stored as `nightly_limits` in brain.json."""
import json
import sys

from .common import conf, root, write_atomic


def main(argv):
    if argv not in ([], ["on"], ["off"]):
        print("usage: brain limits [on|off]", file=sys.stderr)
        return 2
    base = root()
    if argv:
        path = base / "brain.json"
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        data["nightly_limits"] = argv == ["on"]
        write_atomic(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    print("nightly limits: " + ("on" if conf(base).get("nightly_limits", True) else "off"))
    return 0
