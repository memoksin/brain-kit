"""Apply a validated ingest patch to the wiki under a single-writer lock."""
import argparse
import json
import re
import sys
import time
from pathlib import Path

from .common import root, today

TYPES = {"source": "Sources", "concept": "Concepts", "tool": "Tools", "person": "People",
         "problem": "Problems", "project": "Projects", "synthesis": "Syntheses"}
SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
# Sanity guards, not a size target: an 18 KB nightly note gives about 20 pages.
MAX_PAGES, MAX_CLAIMS = 40, 40


class MergeError(Exception):
    pass


def one_line(s, field):
    if not isinstance(s, str) or not s.strip():
        raise MergeError(f"{field}: empty or not a string")
    s = " ".join(s.split())
    if "<!--" in s or "-->" in s:
        raise MergeError(f"{field}: HTML comment markers are not allowed")
    return s


def validate(patch):
    pages = patch.get("pages") if isinstance(patch, dict) else None
    if not isinstance(pages, list) or not 1 <= len(pages) <= MAX_PAGES:
        raise MergeError(f"pages: need 1-{MAX_PAGES}")
    seen, out = set(), []
    for n, p in enumerate(pages):
        if not isinstance(p, dict):
            raise MergeError(f"pages[{n}] must be an object")
        slug = str(p.get("slug", "")).lower()
        if not SLUG.match(slug) or slug in seen:
            raise MergeError(f"pages[{n}].slug invalid or duplicate: {slug!r}")
        seen.add(slug)
        if not isinstance(p.get("type"), str) or p["type"] not in TYPES:
            raise MergeError(f"pages[{n}].type must be one of {sorted(TYPES)}")
        claims = p.get("claims")
        if not isinstance(claims, list) or not 1 <= len(claims) <= MAX_CLAIMS:
            raise MergeError(f"pages[{n}].claims: need 1-{MAX_CLAIMS}")
        out.append({
            "slug": slug, "type": p["type"], "title": one_line(p.get("title"), f"pages[{n}].title"),
            "index_line": one_line(p.get("index_line"), f"pages[{n}].index_line"),
            "claims": [re.sub(r"\[\[([^\]|]+)", lambda m: "[[" + m[1].lower(),
                              one_line(c, f"pages[{n}].claims")) for c in claims],
        })
    return out


def add_source(text, src, date):
    m = re.search(r"^sources: \[(.*)\]$", text, re.M)
    if not m:
        return text
    items = [s.strip() for s in m[1].split(",") if s.strip()]
    if src not in items:
        items.append(src)
    text = text[:m.start()] + f"sources: [{', '.join(items)}]" + text[m.end():]
    return re.sub(r"^confirmed: .*$", f"confirmed: {date}", text, count=1, flags=re.M)


def add_index(index, page):
    if f"[[{page['slug']}]]" in index:
        return index
    head = f"## {TYPES[page['type']]}"
    line = f"- [[{page['slug']}]]: {page['index_line']}"
    if head not in index:
        return index.rstrip("\n") + f"\n\n{head}\n{line}\n"
    lines = index.split("\n")
    i = lines.index(head) + 1
    while i < len(lines) and lines[i].startswith("- "):
        i += 1
    return "\n".join(lines[:i] + [line] + lines[i:])


def under_root(base, path):
    path = base / path
    if not path.resolve().is_relative_to(base):
        raise MergeError(f"path not under brain root: {path}")
    return path


def lock(base):
    d = under_root(base, ".merge.lock")
    for _ in range(600):
        try:
            d.mkdir()
            return d
        except FileExistsError:
            time.sleep(0.1)
    raise MergeError(f"lock busy for 60 s: {d} (remove it if no merge is running)")


def merge(base, src, patch):
    source = base / src
    if not src.startswith("raw/") or not source.resolve().is_relative_to(base) or not source.is_file():
        raise MergeError(f"source not found under raw/: {src}")
    try:
        raw = under_root(base, patch).read_text(encoding="utf-8")
        raw = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", raw)
        pages = validate(json.loads(raw))
    except json.JSONDecodeError as e:
        raise MergeError(f"patch is not valid JSON: {e}") from e
    box_id = Path(src).stem
    date = today()

    held = lock(base)
    try:
        writes, created, appended, skipped = {}, [], [], []
        index_path = under_root(base, "index.md")
        index = index_path.read_text(encoding="utf-8")
        wiki = under_root(base, "wiki")
        for p in pages:
            path = under_root(base, wiki / f"{p['slug']}.md")
            box = (f"<!-- box:{box_id} -->\n" + "".join(f"- {c} ({src})\n" for c in p["claims"])
                   + "<!-- /box -->\n")
            if path.exists():
                text = path.read_text(encoding="utf-8")
                marker = f"<!-- box:{box_id} -->"
                if marker in text:
                    body, end, _ = text.partition(marker)[2].partition("<!-- /box -->")
                    if not end or not any(line.startswith("- ") and line.endswith(f"({src})") for line in body.splitlines()):
                        raise MergeError(f"missing source citation in existing box on {p['slug']}")
                    skipped.append(p["slug"])
                    continue
                writes[path] = add_source(text, src, date).rstrip("\n") + "\n\n" + box
                appended.append(p["slug"])
            else:
                writes[path] = (f"---\ntype: {p['type']}\nsources: [{src}]\nconfirmed: {date}\n---\n"
                                f"# {p['title']}\n\n{box}")
                created.append(p["slug"])
            index = add_index(index, p)
        if not writes:
            return {"source": src, "created": [], "appended": [], "skipped": skipped, "broken_links": []}
        writes[index_path] = index
        log_path = under_root(base, "log.md")
        log = log_path.read_text(encoding="utf-8").rstrip("\n")
        writes[log_path] = (log + f"\n\n## [{date}] ingest | {src}\n"
                            f"Created: {', '.join(created) or '-'}. Appended: {', '.join(appended) or '-'}.\n")
        triage = under_root(base, "triage.md")
        if triage.exists():
            text = triage.read_text(encoding="utf-8")
            writes[triage] = re.sub(rf"^- \[ \](.*`{re.escape(src)}`)", r"- [x]\1", text, flags=re.M)
        temps = {path: under_root(base, path.with_suffix(path.suffix + ".tmp")) for path in writes}
        for path, text in writes.items():
            tmp = temps[path]
            tmp.write_text(text, encoding="utf-8", newline="\n")
            tmp.replace(path)
    finally:
        held.rmdir()

    have = {f.stem for f in wiki.glob("*.md")}
    broken = sorted({l for p in pages for c in p["claims"] for l in re.findall(r"\[\[([^\]|]+)", c)} - have)
    return {"source": src, "created": created, "appended": appended, "skipped": skipped, "broken_links": broken}


def main(argv) -> int:
    ap = argparse.ArgumentParser(prog="merge")
    ap.add_argument("--source", required=True)
    ap.add_argument("patch")
    args = ap.parse_args(argv)
    try:
        result = merge(root(), args.source, args.patch)
    except MergeError as e:
        print(f"merge: {e}", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0
