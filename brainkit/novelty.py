"""Conservative replay and exact project-claim reuse for generated nightly notes."""
import json
import re

from . import consolidate, merge
from .decisions import conflicts, historical


def current_claims(base, project):
    page = base / "wiki" / (project + ".md")
    if page.parent.is_symlink() or page.is_symlink() or not page.is_file():
        return set()
    lines = page.read_text(encoding="utf-8").splitlines()
    if any(conflicts(lines)):
        return set()
    accepted = set()
    section = None
    fence = None
    for line in lines:
        marker = line.lstrip()[:3]
        if marker in ("```", "~~~"):
            if not fence or fence == marker:
                fence = None if fence else marker
            continue
        if not fence and line.startswith("#"):
            section = line[3:] if line.startswith("## ") and not historical(line[3:]) else None
        match = re.fullmatch(r"(- .{24,}) \((raw/[^ ();]+\.md)\)", line)
        if not fence and section and match and not historical(line):
            cited = base / match[2]
            if (not (base / "raw").is_symlink() and cited.resolve().is_relative_to(base / "raw")
                    and not cited.is_symlink() and cited.is_file()):
                accepted.add((section, match[1]))
    return accepted


def filter_note(base, rel):
    """Keep each decision intact unless its heading and all cited bullets match."""
    if rel.parent.as_posix() != "raw/notes" or "-nightly-" not in rel.name:
        return None
    body = (base / rel).read_text(encoding="utf-8")
    head, *items = body.split("\n## ")
    found = re.search(r"^# Nightly session harvest: ([a-z0-9-]+) \((\d{4}-\d{2}-\d{2})\)$", head, re.M)
    if not found or not merge.SLUG.fullmatch(found[1]) or not items:
        return None
    project, day = found.groups()
    if not re.fullmatch(re.escape(day + "-nightly-" + project) + r"(?:-\d+)?", rel.stem):
        return None
    known = current_claims(base, project)
    repeated, novel = [], []
    for n, item in enumerate(items):
        lines = item.rstrip("\n").split("\n")
        if (len(lines) >= 3 and all((lines[0], bullet) in known for bullet in lines[2:])
                and re.fullmatch(r"- decision · confidence high · \d{4}-\d{2}-\d{2} · session `[\w-]+`", lines[1])):
            repeated.append(n)
        else:
            novel.append(item)
    if not repeated:
        return None
    return project, repeated, "\n## ".join([head] + novel) if novel else ""


def with_provenance(reply, rel, project, repeated):
    noun = "decision" if len(repeated) == 1 else "decisions"
    reference = f"{len(repeated)} repeated {noun} already recorded in [[{project}]]."
    if reply is None:
        page = dict(slug="src-" + rel.stem, type="source", title=f"Nightly decisions for {project} ({rel.stem})",
                    index_line=reference, claims=[reference])
        return json.dumps({"pages": [page]})
    patch = json.loads(consolidate.FENCES.sub("", reply))
    merge.validate(patch)
    sources = [p for p in patch["pages"] if p["type"] == "source"]
    if len(sources) != 1:
        raise ValueError("expected one source page")
    sources[0]["claims"][-1] += " " + reference
    return json.dumps(patch, ensure_ascii=False)


def recorded(base, ledger, src, fingerprint, repeated):
    """Only reuse a successful merge while every output still cites this exact source."""
    if not ledger.is_file():
        return False
    receipt = None
    with ledger.open(encoding="utf-8") as entries:
        for line in entries:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict) and entry.get("source") == src:
                receipt = entry
    if not receipt or not receipt.get("sha256"):
        return False
    if receipt["sha256"] != fingerprint:
        raise ValueError("previously ingested file changed, save the revision as a new source")
    if receipt.get("reused") and receipt["reused"] != repeated:
        return False
    for field in ("appended", "created", "skipped"):
        if not isinstance(receipt.get(field), list):
            return False
    slugs = receipt["appended"] + receipt["created"] + receipt["skipped"]
    for slug in slugs:
        if not isinstance(slug, str) or not merge.SLUG.fullmatch(slug):
            return False
        page = merge.under_root(base, f"wiki/{slug}.md")
        if not page.is_file() or page.is_symlink():
            return False
        text = page.read_text(encoding="utf-8")
        if not any(line.startswith("- ") and src in consolidate.CITE.findall(line) for line in text.splitlines()):
            return False
    return bool(slugs)
