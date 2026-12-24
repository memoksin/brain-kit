"""Local, bounded evidence selection for a prompt (no model, no subprocess, no network)."""
import re
from collections import Counter
from math import log
from pathlib import Path

from .recent import _clip
from .sessions import mask

MAX_CHARS = 2400
MAX_PAGES = 3
MAX_LINE = 300
MAX_READ = 256_000
MIN_SCORE = 3.0

_SLUG_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_LINK = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")
_CONSTRAINT = re.compile(
    r"\b(?:never|must|only|except|unless|cannot|not|requires?|without|avoid|forbidden|"
    r"asla|yalnızca|sadece|gerekli|yasak|olmadan)\b", re.I
)
_WORD = re.compile(r"[a-z0-9]+")
_TR = str.maketrans({"ı": "i", "İ": "i", "ş": "s", "Ş": "s", "ğ": "g", "Ğ": "g",
                     "ü": "u", "Ü": "u", "ö": "o", "Ö": "o", "ç": "c", "Ç": "c"})
_STOP = set("""
the and for with that this from have not are was but you your can how what why when who
into about just like want need please make some any
bir bu su ve ile icin ama gibi daha cok var yok mi mu ben sen biz siz kendi kendine
baska olarak olan diye veya ya da de ki ne nasil neden hangi bunu sunu
""".split())
_TERMS = {
    "dogruluk": "accuracy", "bakis": "gaze", "kalibrasyon": "calibration",
    "hafiza": "memory", "bellek": "memory", "baglam": "context", "arama": "search",
    "gece": "nightly", "oturum": "session", "muzik": "music", "sinav": "exam",
    "yedekle": "backup", "saklama": "retention", "maliyet": "cost", "butce": "budget",
    "dogrula": "validation", "olcum": "measurement", "gecikme": "latency", "kota": "quota",
    "topla": "collection", "karsilastir": "comparison", "sonuc": "results", "deney": "experiment",
}


def _norm(text: str) -> str:
    return text.translate(_TR).lower()


def _tokens(text: str) -> list:
    text = _norm(text)
    tokens = [t for t in _WORD.findall(text) if len(t) >= 3 and t not in _STOP]
    if re.search(r"\b(?:speech[- ]synthesis|text[- ]to[- ]speech|seslendirme\w*)\b", text):
        tokens.append("tts")
    return tokens


def _match(a: str, b: str) -> bool:
    if a == b:
        return True
    n = min(len(a), len(b))
    return n >= 4 and (a.startswith(b) or b.startswith(a))


def _hit(tok: str, pool) -> bool:
    return any(_match(tok, p) for p in pool)


def _safe_file(root: Path, path: Path):
    """Return resolved path only if a regular, non-symlink file inside root."""
    try:
        if path.is_symlink():
            return None
        real = path.resolve(strict=True)
        if not real.is_file() or root not in real.parents:
            return None
        return real
    except (OSError, RuntimeError):
        return None


def _read(path: Path, limit=MAX_READ) -> str:
    try:
        with open(path, "rb") as f:
            return f.read(limit).decode("utf-8", "replace").replace("\r\n", "\n")
    except OSError:
        return ""


def _body_lines(text: str) -> list:
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                lines = lines[i + 1:]
                break
        else:
            lines = []
    out, fenced = [], False
    for ln in lines:
        s = ln.strip()
        if s.startswith("```"):
            fenced = not fenced
            continue
        if fenced or not s or s.startswith("<!--") or re.match(r"(?i)^(raw|transcript)\b", s.lstrip("#- ").strip()):
            continue
        if ln[0].isspace() and out and out[-1].startswith(("- ", "* ")):
            out[-1] += " " + s
        else:
            out.append(s)
    return out


def focus_terms(prompt):
    prompt = prompt[:2000] + " " + prompt[-500:] if len(prompt) > 2500 else prompt
    ptoks = list(dict.fromkeys(_tokens(prompt)))[:32]
    ptoks += [word for key, word in _TERMS.items() if any(t.startswith(key) for t in ptoks)]
    if "context" in ptoks and "collection" in ptoks:
        ptoks.extend(["memory", "hook", "harvest"])
    if any(t.startswith(("baska", "alternatif", "another", "different", "deneyelim")) for t in _WORD.findall(_norm(prompt))):
        ptoks.extend(["comparison", "candidates"])
    terms = set(ptoks)
    # Language and deployment qualifiers alone rarely identify the subject.
    return terms - {"local", "offline", "turkish", "english", "turkce", "intent", "lex", "vec"} or terms


def matched_terms(terms, text):
    words = set(_tokens(text))
    return {term: 1 if term in words else 0.5 for term in sorted(terms) if _hit(term, words)}


def select(base: Path, project: str, prompt: str, *, scoped=False, hints="") -> str:
    try:
        root = base.resolve(strict=True)
    except (OSError, RuntimeError):
        return ""
    index = _safe_file(root, base / "index.md")
    wiki = base / "wiki"
    if index is None or wiki.is_symlink() or not wiki.is_dir():
        return ""
    wiki_root = wiki.resolve()
    if root not in wiki_root.parents:
        return ""

    entries = {}  # slug -> description
    for ln in _read(index, 8_000_000).splitlines():
        m = _LINK.search(ln)
        if not m:
            continue
        slug = m.group(1).strip()
        if _SLUG_OK.match(slug) and ".." not in slug:
            entries.setdefault(slug, ln[m.end():])
    if not entries:
        return ""

    ptoks = focus_terms(prompt)
    nprompt = " " + re.sub(r"[^a-z0-9-]", " ", _norm(prompt)) + " "
    proj = _tokens(project)
    anchors = set(_tokens(hints)) - set(ptoks)
    docs = {key: set(_tokens(key + " " + desc)) for key, desc in entries.items()}
    freq = Counter(t for terms in docs.values() for t in terms)
    weights = {t: 1 + log((len(docs) + 1) / (freq[t] + 1)) for t in set(ptoks)}
    linked = set()
    if scoped and _SLUG_OK.fullmatch(project):
        page = _safe_file(wiki_root, wiki_root / f"{project}.md")
        if page:
            linked = set(_LINK.findall(_read(page)))
    scored = []
    for key, terms in docs.items():
        name = set(_tokens(key))
        exact = len(key) >= 3 and (f" {key} " in nprompt or " " + key.replace("-", " ") + " " in nprompt)
        match = bool(proj and set(proj) <= terms)
        score = 25 * exact + 7 * (key == project) + 4 * match
        score += min(5, 2 * len(terms & anchors))
        matched = terms & weights.keys()
        if len(matched) >= 2:
            score += 3
        for word in matched:
            score += weights[word] * (1.6 if word in name else 1.0)
        if key.startswith("src-"):
            score *= 0.6
        if score >= MIN_SCORE:
            scored.append((score, key))
    scored.sort(key=lambda x: (-x[0], x[1]))

    keys = [key for _, key in scored]
    if scoped:
        keys = project_pages(wiki_root, keys, project, linked)
        follow_up = re.fullmatch(
            r"(?:devam(?: et| edelim)?|kaldigimiz yerden(?: devam(?: edelim)?| gidelim)?|nerede kalmistik|"
            r"continue|resume|go on|keep going|where were we)", _norm(prompt).strip(" .!?"))
        if follow_up:
            return excerpts(wiki_root, [k for k in keys if k == project or docs[k] & anchors], proj)
    return excerpts(wiki_root, keys[:12], ptoks, descriptions=entries if scoped else None)


def project_pages(wiki_root, keys, project, linked):
    if not project:
        return []
    source = re.compile(r"raw/notes/\d{4}-\d{2}-\d{2}-nightly-" + re.escape(project) + r"(?:-\d+)?\.md(?=[,\]\s])")
    selected = []
    remaining = 24
    for key in keys:
        if key == project or key.startswith(project + "-") or key in linked:
            selected.append(key)
        elif remaining:
            remaining -= 1
            path = _safe_file(wiki_root, wiki_root / f"{key}.md")
            if path:
                head = _read(path, 4096).split("\n---\n", 1)[0]
                if head.startswith("---\n") and any(source.search(line) for line in head.splitlines() if line.startswith("sources:")):
                    selected.append(key)
        if len(selected) == 12:
            break
    return selected


def excerpts(wiki_root, keys, tokens, *, descriptions=None):
    blocks = []
    terms = set(tokens)
    if wiki_root.is_symlink():
        return ""
    for slug in keys:
        if not _SLUG_OK.fullmatch(slug) or ".." in slug:
            continue
        if len(blocks) >= MAX_PAGES:
            break
        real = _safe_file(wiki_root, wiki_root / (slug + ".md"))
        if real is None:
            continue
        lines = _body_lines(mask(_read(real)))
        if not lines:
            continue
        rank = []
        for i, ln in enumerate(lines):
            # A matching source filename is not evidence in the claim itself.
            lt = set(_tokens(re.sub(r"raw/[^\s);]+\.md", "", ln)))
            ov = sum(1 for t in terms if _hit(t, lt))
            stale = ln.lstrip("- ").lower().startswith(("earlier", "previously", "superseded"))
            rank.append((stale, -ov, ln.startswith("#"), i))
        rank.sort()
        strength = max((-score for stale, score, heading, _ in rank if not stale and not heading), default=0)
        if descriptions is not None and not strength and not matched_terms(terms, slug + " " + descriptions[slug]):
            continue
        if strength >= 2:
            # Put direct evidence ahead of filler before applying the character cap.
            picked = [i for stale, score, heading, i in rank
                      if not stale and not heading and (score < 0 or _CONSTRAINT.search(lines[i]))][:4]
        else:
            picked = sorted(i for _, _, _, i in rank[:4])
        body = "\n".join(_clip(lines[i], MAX_LINE) for i in picked)
        blocks.append(f"[[{slug}]]\n{body[:745]}")
    return "\n\n".join(blocks)[:MAX_CHARS]
