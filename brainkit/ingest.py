"""Ingest one raw source, apply its validated patch, then consolidate the wiki."""
import hashlib
import io
import json
import subprocess
import sys
from contextlib import redirect_stdout
from pathlib import Path

from . import consolidate, llm, merge, novelty, related
from .common import conf, root

PROMPT = Path(__file__).resolve().parent.parent / "prompts" / "ingest.md"


def compact_related(text):
    """Keep every candidate slug and full topic descriptions, even for late rare-name matches."""
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if i >= 5 and line.startswith("- [[src-") and "]]:" in line:
            lines[i] = line.partition("]]:")[0] + "]]\n"
    return "".join(lines)


def request(base, src, related_path, reduced):
    buf = io.StringIO()
    with redirect_stdout(buf):
        status = related.main([src])
    related_path.write_text(compact_related(buf.getvalue()), encoding="utf-8", newline="\n")
    if status not in (0, 1):
        raise RuntimeError(f"related exited with status {status}")
    cfg = conf(base)
    prompt = PROMPT.read_text(encoding="utf-8").replace("{name}", str(cfg["name"])).replace("`me` page", f"`{cfg['profile']}` page")
    task = f"{prompt}\nMake the wiki patch for `{src}`. Answer with the JSON object only."
    files = [related_path.relative_to(base).as_posix()]
    if reduced is None:
        files.append(src)
    else:
        task += f'\n\n<file path="{src}">\n{reduced}\n</file>'
    return llm.ask(task, files, model=cfg.get("ingest_model", "haiku"), stage="ingest")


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
        fingerprint = hashlib.sha256(source.read_bytes()).hexdigest()
        filtered = novelty.filter_note(base, rel)
        repeated = filtered[1] if filtered else []
        if novelty.recorded(base, ledger, src, fingerprint, repeated):
            print(json.dumps({"source": src, "unchanged": True}))
            return 0 if defer else consolidate.main(["rewrite", "-n", "4"])
        try:
            if filtered and not filtered[2]:
                reply = novelty.with_provenance(None, rel, *filtered[:2])
            else:
                reply = request(base, src, related_path, filtered[2] if filtered else None)
                if filtered:
                    reply = novelty.with_provenance(reply, rel, *filtered[:2])
        except (merge.MergeError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as e:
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
        result = json.dumps({**merge.merge(base, src, patch), "sha256": fingerprint, "reused": repeated})
        with ledger.open("a", encoding="utf-8", newline="\n") as f:
            f.write(result + "\n")
    except (merge.MergeError, OSError, ValueError, AttributeError, TypeError) as e:
        print(f"merge: {e}", file=sys.stderr)
        return 1
    print(result)
    return 0 if defer else consolidate.main(["rewrite", "-n", "4"])
