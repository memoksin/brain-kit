"""Ingest one raw source, apply its validated patch, then consolidate the wiki."""
import io
import json
import subprocess
import sys
from contextlib import redirect_stdout
from pathlib import Path

from . import consolidate, llm, merge, related
from .common import conf, root

PROMPT = Path(__file__).resolve().parent.parent / "prompts" / "ingest.md"


def compact_related(text):
    """Keep every candidate slug and full topic descriptions, even for late rare-name matches."""
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if i >= 5 and line.startswith("- [[src-") and "]]:" in line:
            lines[i] = line.partition("]]:")[0] + "]]\n"
    return "".join(lines)


def main(argv, *, defer=False) -> int:
    if not argv or not argv[0]:
        print("usage: brain ingest raw/<path>.md", file=sys.stderr)
        return 1
    base = root()
    source = base / argv[0]
    try:
        rel = source.relative_to(base)
        if (not rel.parts or rel.parts[0] != "raw" or ".." in rel.parts
                or not source.resolve().is_relative_to(base) or not source.is_file()):
            raise ValueError
    except ValueError:
        print(f"ingest-one: not found: {argv[0]}", file=sys.stderr)
        return 1

    src = rel.as_posix()
    try:
        patches = merge.under_root(base, ".patches")
        patches.mkdir(exist_ok=True)
        related_path = merge.under_root(base, patches / f"{rel.stem}.related.md")
        patch = merge.under_root(base, patches / f"{rel.stem}.json")
        err = merge.under_root(base, patches / f"{rel.stem}.err")
        ledger = merge.under_root(base, patches / "merge.jsonl")
        buf = io.StringIO()
        with redirect_stdout(buf):
            status = related.main([src])
        related_path.write_text(compact_related(buf.getvalue()), encoding="utf-8", newline="\n")
        # related exits 1 when no entries match, including on an empty wiki.
        if status not in (0, 1):
            return status

        prompt = PROMPT.read_text(encoding="utf-8").replace("{name}", str(conf()["name"])).replace("`me` page", f"`{conf()['profile']}` page")
        task = f"{prompt}\nMake the wiki patch for `{src}`. Answer with the JSON object only."
        try:
            reply = llm.ask(task, [related_path.relative_to(base).as_posix(), src], model=conf(base).get("ingest_model", "haiku"), stage="ingest")
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as e:
            patch.write_text("", encoding="utf-8", newline="\n")
            err.write_text(f"{e}\n", encoding="utf-8", newline="\n")
            raise
        err.write_text("", encoding="utf-8", newline="\n")
        patch.write_text(consolidate.FENCES.sub("", reply), encoding="utf-8", newline="\n")
    except llm.BudgetExceeded:
        raise
    except (merge.MergeError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as e:
        print(f"ingest-one: {e}", file=sys.stderr)
        return 1

    try:
        result = json.dumps(merge.merge(base, src, patch))
        with ledger.open("a", encoding="utf-8", newline="\n") as f:
            f.write(result + "\n")
    except (merge.MergeError, OSError, ValueError, AttributeError, TypeError) as e:
        print(f"merge: {e}", file=sys.stderr)
        return 1
    print(result)
    return 0 if defer else consolidate.main(["rewrite", "-n", "4"])
