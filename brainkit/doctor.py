"""Wiki health report for the digest, no LLM. Prints nothing when all is well.

Usage: brain doctor
"""
import argparse
import re
from datetime import date, timedelta

from . import common
from .decisions import conflicts

STALE_DAYS = 90
SHOW = 5
STRINGS = {
    "tr": {
        "header": "**Sağlık**",
        "conflicts": "Olası karar çelişkileri",
        "unmerged": "Birleştirilemeyen sayfa",
        "skill": "Onay bekleyen skill önerisi",
        "preference": "Onay bekleyen tercih önerisi",
        "broken": "Kırık link",
        "missing": "Index'te olmayan sayfa",
        "dupes": "Aynı başlıklı sayfa",
        "orphans": "Yetim sayfa",
        "stale": f"{STALE_DAYS} günden eski sayfa",
    },
    "en": {
        "header": "**Health**",
        "conflicts": "Possible conflicting decisions",
        "unmerged": "Unmerged page",
        "skill": "Pending skill proposal",
        "preference": "Pending preference proposal",
        "broken": "Broken link",
        "missing": "Page missing from index",
        "dupes": "Page with duplicate title",
        "orphans": "Orphan page",
        "stale": f"Page older than {STALE_DAYS} days",
    },
}


def pending_proposals(path):
    pending = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^- \[ \] \[[^\]]+\] \d{4}-\d{2}-\d{2} (.*?)( :: |$)", line)
            if m:
                pending.append(m[1])
    return pending


def check(root, today, name):
    owner = "-".join(name.casefold().split())
    wiki = root / "wiki"
    if wiki.is_symlink():
        raise ValueError("unsafe wiki")
    pages = {p.stem: p.read_text(encoding="utf-8") for p in wiki.glob("*.md") if not p.is_symlink() and p.is_file()}
    review = []
    index = (root / "index.md").read_text(encoding="utf-8") if (root / "index.md").exists() else ""
    linked, broken, titles, stale = set(), {}, {}, []
    for slug, text in sorted(pages.items()):
        review.extend(f"{slug}:{i}/{j}" for i, j in conflicts(text.splitlines()))
        for target in re.findall(r"\[\[([^\]|#]+)", re.sub(r"`[^`\n]*`", "", text)):
            target = target.strip()
            if target in pages:
                if target != slug:
                    linked.add(target)
            else:
                broken.setdefault(target, slug)
        m = re.search(r"^# (.+)$", text, re.M)
        if m:
            titles.setdefault(m[1].strip().casefold(), []).append(slug)
        m = re.search(r"^confirmed: (\d{4}-\d{2}-\d{2})$", text, re.M)
        if m and date.fromisoformat(m[1]) < today - timedelta(days=STALE_DAYS):
            stale.append(slug)
    orphans = [s for s in pages if s not in linked and not s.startswith("src-") and s != owner]
    missing = [s for s in pages if f"[[{s}]]" not in index]
    dupes = [" = ".join(sorted(v)) for v in titles.values() if len(v) > 1]
    unmerged = [s for s, t in pages.items() if t.count("<!-- box:") >= 2]
    inbox = root / "inbox"
    return [("unmerged", sorted(unmerged)), ("conflicts", review),
            ("skill", pending_proposals(inbox / "skill-proposals.md")),
            ("preference", pending_proposals(inbox / "preference-proposals.md")),
            ("broken", sorted(broken)), ("missing", sorted(missing)),
            ("dupes", sorted(dupes)), ("orphans", sorted(orphans)),
            ("stale", sorted(stale))]


def report(results, strings):
    lines = [f"- {strings[key]}: {len(items)} ({', '.join(items[:SHOW])}{', ...' if len(items) > SHOW else ''})"
             for key, items in results if items]
    return "\n".join([strings["header"]] + lines) if lines else ""


def main(argv) -> int:
    parser = argparse.ArgumentParser(prog="brain doctor")
    parser.add_argument("--conflicts", action="store_true")
    args = parser.parse_args(argv)
    root = common.root()
    conf = common.conf(root)
    strings = STRINGS["tr" if conf["language"] == "tr" else "en"]
    results = check(root, date.fromisoformat(common.today()), conf["name"])
    text = "\n".join(dict(results)["conflicts"]) if args.conflicts else report(results, strings)
    if text:
        print(text)
    return 0
