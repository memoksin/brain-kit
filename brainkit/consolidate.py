"""Post-ingest consolidation.

  brain consolidate dups                 -> .patches/dups.json (proposed duplicate slug groups, for human review)
  brain consolidate merge-slugs FILE     -> move boxes of duplicate pages into the kept page, relink, drop from index
  brain consolidate rewrite [-n 8]       -> rewrite every page with 2+ boxes into one topic-ordered body

Workers only print text; this script validates and writes. Rewrite keeps the exact set of citations and links.
"""
import argparse
import concurrent.futures as cf
import json
import re
import subprocess
import sys
from pathlib import Path

from . import llm
from .common import root, write_atomic
from .merge import SLUG
from .decisions import conflicts, historical

FENCES = re.compile(r"^\s*```(?:json|markdown)?\s*|\s*```\s*$")
CITE = re.compile(r"raw/[^\s);]+\.md")
LINK = re.compile(r"\[\[([^\]|]+)")
BOX = re.compile(r"<!-- box:")


def split_fm(text):
    m = re.match(r"^(---\n.*?\n---\n)(.*)$", text, re.S)
    if not m:
        raise ValueError("no frontmatter")
    return m[1], m[2]


def dups(_):
    base = root()
    prompt = """List groups of wiki pages in index.md that cover the SAME topic under different slugs
(e.g. `react-doctor` and `react-doctor-skill`). Not merely related topics. `src-*` source pages are never duplicates.
Answer with JSON only: [{"keep": "<best slug>", "merge": ["<slug>", ...], "why": "<short>"}]. [] if none."""
    out = FENCES.sub("", llm.ask(prompt, ["index.md"], model="sonnet"))
    groups = json.loads(out)
    have = {f.stem for f in (base / "wiki").glob("*.md")}
    groups = [g for g in groups if g["keep"] in have and all(s in have for s in g["merge"])]
    write_atomic(base / ".patches" / "dups.json", json.dumps(groups, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps(groups, indent=1, ensure_ascii=False))


def merge_slugs(a):
    base = root()
    wiki = base / "wiki"
    groups = json.loads(Path(a.file).read_text(encoding="utf-8"))
    for g in groups:
        slugs = [g["keep"], *g["merge"]]
        if len(set(slugs)) != len(slugs) or not all(SLUG.fullmatch(s) for s in slugs):
            raise ValueError(f"invalid or repeated slug: {slugs}")
    index = (base / "index.md").read_text(encoding="utf-8")
    for g in groups:
        keep = wiki / f"{g['keep']}.md"
        fm, body = split_fm(keep.read_text(encoding="utf-8"))
        sources = set(re.search(r"^sources: \[(.*)\]$", fm, re.M)[1].split(", "))
        for s in g["merge"]:
            other = (wiki / f"{s}.md").read_text(encoding="utf-8")
            ofm, obody = split_fm(other)
            sources |= set(re.search(r"^sources: \[(.*)\]$", ofm, re.M)[1].split(", "))
            body = body.rstrip("\n") + "\n\n" + re.sub(r"^# .*\n+", "", obody, count=1)
            index = re.sub(rf"^- \[\[{re.escape(s)}\]\]:.*\n", "", index, flags=re.M)
        fm = re.sub(r"^sources: \[.*\]$", f"sources: [{', '.join(sorted(sources))}]", fm, flags=re.M)
        write_atomic(keep, fm + body)
        for s in g["merge"]:
            (wiki / f"{s}.md").unlink()
        for f in wiki.glob("*.md"):
            t = f.read_text(encoding="utf-8")
            n = re.sub(rf"\[\[({'|'.join(map(re.escape, g['merge']))})(?=[\]|])", f"[[{g['keep']}", t)
            if n != t:
                write_atomic(f, n)
        index = re.sub(rf"\[\[({'|'.join(map(re.escape, g['merge']))})(?=[\]|])", f"[[{g['keep']}", index)
        print(f"merged {g['merge']} -> {g['keep']}")
    write_atomic(base / "index.md", index)


# The model only arranges numbered items and proposes merges; the script assembles the page and rejects
# any merge that loses a citation or link or shortens the text, so a fact cannot silently disappear.
REWRITE = """Arrange the items of wiki page "{title}" into ONE topic-ordered body.
Answer with JSON only: {{"sections": [{{"heading": "<short ## heading, or empty>", "items": [<entry>, ...]}}]}}
An entry is one of:
- <id>: the item as is.
- {{"id": <id>, "text": "<item, starting 'Earlier (YYYY-MM-DD): '>"}}: two items contradict → the newer one wins and
  comes first; prepend the date label to the older item without changing any of its text. Raw paths start with their date.
- {{"ids": [<id>, <id>, ...], "text": "<one item>"}}: items that state the same fact or decision, even in other
  words (two sources often repeat one decision). The text keeps every detail of every item (numbers, names,
  commits, dates) and joins their citations: `(raw/a.md; raw/b.md)`. Merge all such duplicates, at most 3 ids each.
  A merge holds ONE fact; never merge items that only share a topic.
Rules: use every id exactly once and drop none. Few short headings for a long page; one section with an empty
heading for a short page.

Items:
{items}"""


def page_items(body):
    """Title and the page's items (bullets, plus any stray text line); headings and box markers are dropped."""
    title, items = "", []
    for line in body.splitlines():
        if line.startswith("# ") and not title:
            title = line[2:].strip()
        elif not line.strip() or line.startswith("#") or line.lstrip().startswith("<!--"):
            continue
        elif line[0].isspace() and items:
            items[-1] += "\n" + line
        else:
            items.append(line if line.startswith("- ") else "- " + line)
    return title, items


def keeps(merged, orig):
    """Merged text keeps orig's details: every number and `code` span exactly, and most of its words.
    ponytail: word overlap, not meaning; a paraphrase with new words fails safe (items stay separate)."""
    strip = lambda t: CITE.sub("", t)
    m, o = strip(merged), strip(orig)
    words = lambda t: set(re.findall(r"\w+", t.lower()))
    negation = re.compile(r"(?:\b(?:no|never|not|without|cannot|neither|nor)|n['’]t)\b\W*(\w*)")
    if set(negation.findall(o.lower())) != set(negation.findall(m.lower())):
        return False
    ow, mw = words(o), words(m)
    if any(w not in mw for w in ow if any(c.isdigit() for c in w)):
        return False
    if not set(re.findall(r"`[^`]+`", o)) <= set(re.findall(r"`[^`]+`", m)):
        return False
    return not ow or len(ow & mw) / len(ow) >= 0.6


def refs(text):
    values = set(re.findall(r"[-+]?\d+(?:[.,]\d+)*%?", CITE.sub("", text)))
    return [set(CITE.findall(text)), set(LINK.findall(text)), values]


def assemble(title, items, plan):
    """Returns the page text and the accepted merges (tuples of item ids)."""
    def bullet(text):
        text = text.strip() if isinstance(text, str) else ""
        return text if not text or text.startswith("- ") else "- " + text

    def ok_id(i):
        return isinstance(i, int) and 1 <= i <= len(items) and i not in used

    used, merges, out = set(), [], [f"# {title}", ""]
    sections = plan.get("sections", []) if isinstance(plan, dict) else []
    for sec in sections + [{"heading": "Other", "items": list(range(1, len(items) + 1))}]:
        lines = []
        for it in sec.get("items", []) if isinstance(sec, dict) else []:
            if isinstance(it, dict) and isinstance(it.get("ids"), list):
                ids = list(dict.fromkeys(i for i in it["ids"] if ok_id(i)))
                origs = [items[i - 1] for i in ids]
                text = bullet(it.get("text"))
                union = [set().union(*parts) for parts in zip(*map(refs, origs))] if origs else []
                if (2 <= len(ids) <= 3 and text and refs(text) == union
                        and not any(map(historical, origs + [text])) and not any(conflicts(origs + [text]))
                        and all(keeps(text, o) for o in origs)):
                    lines.append(text); merges.append(tuple(ids))
                else:
                    lines += origs
                used.update(ids)
                continue
            i, text = (it.get("id"), bullet(it.get("text"))) if isinstance(it, dict) else (it, "")
            if not ok_id(i):
                continue
            used.add(i)
            orig = items[i - 1]
            # A contradiction may add a date label, never rewrite the earlier decision.
            prefix = re.match(r"- Earlier \(\d{4}-\d{2}-\d{2}\): ", text)
            lines.append(text if prefix and text[prefix.end():] == orig[2:] else orig)
        if lines:
            if isinstance(sec, dict) and isinstance(sec.get("heading"), str) and sec["heading"].strip("# "):
                out += [f"## {sec['heading'].lstrip('# ').strip()}"]
            out += lines + [""]
    return "\n".join(out).rstrip("\n") + "\n", merges


def rewrite_one(f):
    fm, body = split_fm(f.read_text(encoding="utf-8"))
    title, items = page_items(body)
    if not title:
        raise ValueError("page has no '# ' title")
    numbered = "\n".join(f"[{i}] {t[2:]}" for i, t in enumerate(items, 1))
    prompt = REWRITE.format(title=title, items=numbered)
    plan = json.loads(FENCES.sub("", llm.ask(prompt, [], model="sonnet", stage="consolidate")))
    out, merges = assemble(title, items, plan)
    # Per-source citation counts may drop only through merges, which assemble() already checked.
    for kind, rx in (("citations", CITE), ("links", LINK)):
        old, new = set(rx.findall(body)), set(rx.findall(out))
        if old != new:
            raise ValueError(f"{kind} changed: lost {sorted(old - new)}, added {sorted(new - old)}")
    if BOX.search(out):
        raise ValueError("box markers left")
    return f, (fm + "\n" + out if not fm.endswith("\n\n") else fm + out), merges


def rewrite(workers):
    wiki = root() / "wiki"
    pages = [f for f in sorted(wiki.glob("*.md")) if len(BOX.findall(f.read_text(encoding="utf-8"))) >= 2]
    print(f"{len(pages)} pages with 2+ boxes")
    failed = []
    deferred = 0
    with cf.ThreadPoolExecutor(workers) as ex:
        for fut, f in [(ex.submit(rewrite_one, f), f) for f in pages]:
            try:
                path, text, merges = fut.result()
                write_atomic(path, text)
                print(f"ok   {f.stem}" + (f" (merged {', '.join('+'.join(map(str, m)) for m in merges)})" if merges else ""))
            except llm.BudgetExceeded as e:
                deferred += 1
                print(f"DEFER {f.stem}: {e}")
            except Exception as e:
                failed.append(f.stem)
                print(f"FAIL {f.stem}: {e}")
    print(f"\n{len(failed)} failed: {failed}")
    return len(failed), deferred


def self_test(_):
    body = ("# T\n\n- a (raw/x.md)\n<!-- box:s -->\n- b [[p]] (raw/y.md)\n  more\n<!-- /box -->\n## Related\n- c (raw/x.md)\n")
    title, items = page_items(body)
    assert title == "T" and items == ["- a (raw/x.md)", "- b [[p]] (raw/y.md)\n  more", "- c (raw/x.md)"], items
    plan = {"sections": [{"heading": "## H", "items": [3, {"id": 1, "text": "Earlier (2026-01-01): a (raw/x.md)"}, 3, 99]},
                         {"heading": "", "items": [{"id": 2, "text": "b lost its link (raw/y.md)"}]}]}
    out, m = assemble(title, items, plan)
    assert out == "# T\n\n## H\n- c (raw/x.md)\n- Earlier (2026-01-01): a (raw/x.md)\n\n- b [[p]] (raw/y.md)\n  more\n" and m == [], out
    assert "## Other\n- a" in assemble(title, items, {"sections": [{"heading": "", "items": [2, 3]}]})[0]
    assert assemble(title, items, "junk")[0].count("(raw/") == 3
    # Good merge: all citations and every item's words kept.
    out, m = assemble(title, items, {"sections": [{"heading": "", "items": [{"ids": [1, 3], "text": "a, also c (raw/x.md)"}, 2]}]})
    assert m == [(1, 3)] and out.startswith("# T\n\n- a, also c (raw/x.md)\n- b"), out
    # Bad merges fall back to the original items: lost citation, lost link, lost fact (same source), single id.
    for bad in ({"ids": [1, 2], "text": "a and b more [[p]] (raw/x.md)"}, {"ids": [1, 2], "text": "a and b more (raw/x.md; raw/y.md)"},
                {"ids": [1, 3], "text": "a (raw/x.md)"}, {"ids": [1], "text": "a longer text (raw/x.md)"}):
        out, m = assemble(title, items, {"sections": [{"heading": "", "items": [bad]}]})
        assert m == [] and out.count("(raw/") == 3, (bad, out)
    assert not keeps("- Tests: 438 Rust, window centered (raw/x.md)", "- Window opens at 1320x860 centered (raw/x.md)")
    assert not keeps("- Sync later via Dropbox (raw/x.md)", "- Liquid Glass relies on an undocumented Apple API (raw/x.md)")
    assert keeps("- First version ships without sync; Dropbox and iCloud folder sync later, an own server much later. (raw/a.md; raw/b.md)",
                 "- First version has no sync; Dropbox and iCloud later, an own server much later. (raw/a.md)")
    print("self-test ok")


def main(argv) -> int:
    ap = argparse.ArgumentParser(prog="brain consolidate")
    sub = ap.add_subparsers(required=True)
    sub.add_parser("self-test").set_defaults(fn=self_test)
    sub.add_parser("dups").set_defaults(fn=dups)
    p = sub.add_parser("merge-slugs")
    p.add_argument("file")
    p.set_defaults(fn=merge_slugs)
    p = sub.add_parser("rewrite")
    p.add_argument("-n", type=int, default=8)
    p.set_defaults(fn=lambda args: int(any(rewrite(args.n))))
    a = ap.parse_args(argv)
    try:
        (root() / ".patches").mkdir(exist_ok=True)
        return a.fn(a) or 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as e:
        print(f"consolidate: {e}", file=sys.stderr)
        return 1
