"""Wiki health report in Turkish for the digest, no LLM. Prints nothing when all is well.

Usage: brain doctor
"""
import argparse
import re
from datetime import date, timedelta

from . import common

STALE_DAYS = 90
SHOW = 5


def pending_proposals(path):
    pending = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^- \[ \] \[[^\]]+\] \d{4}-\d{2}-\d{2} (.*?)( :: |$)", line)
            if m:
                pending.append(m[1])
    return pending


def check(root, today):
    owner = "-".join(common.conf(root)["name"].casefold().split())
    pages = {p.stem: p.read_text(encoding="utf-8") for p in (root / "wiki").glob("*.md")}
    index = (root / "index.md").read_text(encoding="utf-8") if (root / "index.md").exists() else ""
    linked, broken, titles, stale = set(), {}, {}, []
    for slug, text in pages.items():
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
    return [("Birleştirilemeyen sayfa", sorted(unmerged)),
            ("Onay bekleyen skill önerisi", pending_proposals(inbox / "skill-proposals.md")),
            ("Onay bekleyen tercih önerisi", pending_proposals(inbox / "preference-proposals.md")),
            ("Kırık link", sorted(broken)), ("Index'te olmayan sayfa", sorted(missing)),
            ("Aynı başlıklı sayfa", sorted(dupes)), ("Yetim sayfa", sorted(orphans)),
            (f"{STALE_DAYS} günden eski sayfa", sorted(stale))]


def report(results):
    lines = [f"- {name}: {len(items)} ({', '.join(items[:SHOW])}{', ...' if len(items) > SHOW else ''})"
             for name, items in results if items]
    return "\n".join(["**Sağlık**"] + lines) if lines else ""


def main(argv) -> int:
    argparse.ArgumentParser().parse_args(argv)
    text = report(check(common.root(), date.fromisoformat(common.today())))
    if text:
        print(text)
    return 0
