"""Save a URL to raw/clips or append a quick note to inbox/dump.md."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from html.parser import HTMLParser
from http.client import HTTPException
from pathlib import Path

from . import common


class ClipError(Exception):
    pass


def run(cmd, **kwargs):
    try:
        return subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", **kwargs)
    except FileNotFoundError:
        raise ClipError(f"command not found: {cmd[0]}") from None


def slugify(text):
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower()[:70] or "clip"


def fetch(url, agent="Mozilla/5.0"):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": agent}), timeout=30)


def x_extras(tweet):
    """Quoted post, media and link sections of an fxtwitter tweet (empty string when it has none)."""
    quote = tweet.get("quote") or None
    posts = [tweet] + ([quote] if quote else [])
    parts = []
    if quote:
        who = (quote.get("author") or {}).get("screen_name") or "unknown"
        text = quote.get("text") or ""
        if article := quote.get("article"):
            blocks = (article.get("content") or {}).get("blocks") or []
            text += ("\n\n" if text else "") + f"### {article.get('title') or ''}\n\n" + "\n".join(b.get("text", "") for b in blocks)
        parts.append(f"## Quoted post\n\n@{who}:\n\n{text}")
    media = [f"- {m.get('type')}: {m['url']}" for p in posts for m in (p.get("media") or {}).get("all") or [] if m.get("url")]
    links = []
    for p in posts:
        for f in (p.get("raw_text") or {}).get("facets") or []:
            link = f.get("replacement") or f.get("original")
            if f.get("type") == "url" and link and f"- {link}" not in links:
                links.append(f"- {link}")
    if media:
        parts.append("## Media\n\n" + "\n".join(media))
    if links:
        parts.append("## Links\n\n" + "\n".join(links))
    return "\n\n".join(parts)


def clip_x(user, sid):
    api = f"https://api.fxtwitter.com/{user}/status/{sid}"
    try:
        with fetch(api) as response:
            tweet = json.load(response)["tweet"]
        author = (tweet.get("author") or {}).get("screen_name") or user
        body = tweet.get("text") or ""
        title = " ".join(body.split())[:80] or f"{author} {sid}"
        if article := tweet.get("article"):
            heading = article.get("title") or ""
            title = heading or title
            blocks = (article.get("content") or {}).get("blocks") or []
            text = "\n".join(block.get("text", "") for block in blocks)
            body = (body + "\n\n" if body else "") + f"## {heading}\n\n" + text
        if extras := x_extras(tweet):
            body = (body + "\n\n" if body else "") + extras
        return title, body, f"{author}-{sid}", tweet.get("created_at")
    except (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError) as e:
        raise ClipError(f"fetch failed for {api}: {e}") from e


def clip_gist(user, gid):
    try:
        with fetch(f"https://gist.githubusercontent.com/{user}/{gid}/raw", "curl/8.0.0") as response:
            body = response.read().decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    except (OSError, HTTPException, ValueError) as e:
        raise ClipError(f"gist fetch failed: {e}") from e
    title = next((line.lstrip("# ").strip() for line in body.splitlines() if line.startswith("#")), gid)
    return title, body, slugify(f"gist-{user}-{title}")


def transcript_api(url):
    uvx = shutil.which("uvx")
    if not uvx:
        raise ClipError("install yt-dlp or uvx (for youtube-transcript-api) to clip YouTube")
    m = re.search(r"(?:[?&]v=|youtu\.be/|/shorts/|/embed/)([\w-]{11})", url)
    if not m:
        raise ClipError(f"no video id in {url}")
    r = run([uvx, "--from", "youtube-transcript-api", "youtube_transcript_api", m[1],
             "--languages", "tr", "en", "--format", "text"])
    if r.returncode or not r.stdout.strip() or "Could not retrieve a transcript" in r.stdout:
        raise ClipError(f"transcript fallback failed: {(r.stderr or r.stdout).strip()[-300:]}")
    return r.stdout.strip()


def clip_youtube(url):
    yt_dlp = shutil.which("yt-dlp")
    if not yt_dlp:
        return url, transcript_api(url)
    r = run([yt_dlp, "--print", "title", "--skip-download", url])
    if r.returncode or not r.stdout.strip():
        raise ClipError(f"yt-dlp title failed: {r.stderr.strip() or 'empty title'}")
    title = r.stdout.strip().splitlines()[0]
    with tempfile.TemporaryDirectory() as d:
        try:
            run([yt_dlp, "--skip-download", "--write-auto-subs", "--sub-langs", "en.*,tr.*",
                 "--sub-format", "vtt", "-o", str(Path(d) / "sub"), url], timeout=60)
        except subprocess.TimeoutExpired:
            pass
        files = sorted(Path(d).glob("*.vtt"))
        if not files:
            return title, transcript_api(url)
        lines, prev = [], None
        for line in files[0].read_text(encoding="utf-8").splitlines():
            line = re.sub(r"<[^>]+>", "", line).strip()
            if not line or line.startswith(("WEBVTT", "Kind:", "Language:", "NOTE")) or "-->" in line:
                continue
            if line != prev:
                lines.append(line)
            prev = line
    return title, "\n".join(lines)


def clip_scrapling(url, scrapling):
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "out.md"
        for mode in ("get", "stealthy-fetch"):
            r = run([scrapling, "extract", mode, url, str(out)])
            err = r.stderr.strip() or r.stdout.strip()
            text = out.read_text(encoding="utf-8") if r.returncode == 0 and out.exists() else ""
            if len(text.strip()) >= 500:
                break
    if not text.strip():
        raise ClipError(f"scrapling returned no content for {url}: {err[-300:]}")
    m = re.search(r"^#\s+(.+)$", text, re.M)
    return m[1].strip() if m else url, text.strip()


class PageText(HTMLParser):
    hidden = {"script", "style", "nav", "header", "footer"}
    blocks = set("""address article aside blockquote dd details dialog div dl dt fieldset
                    figcaption figure form h1 h2 h3 h4 h5 h6 hr li main menu ol p pre
                    section summary table tbody td th thead tfoot tr ul""".split())

    def __init__(self):
        super().__init__()
        self.skipped = []
        self.in_head = self.in_title = self.after_body = False
        self.title, self.parts, self.paragraphs = [], [], []

    def paragraph(self):
        text = " ".join("".join(self.parts).split())
        if text:
            self.paragraphs.append(text)
        self.parts.clear()

    def handle_starttag(self, tag, attrs):
        if tag in self.hidden:
            self.skipped.append(tag)
        elif not self.skipped:
            if tag == "head":
                self.in_head = True
            elif tag == "title":
                self.in_title = True
            elif tag == "body":
                self.in_head = self.in_title = self.after_body = False
                self.parts.clear()
                self.paragraphs.clear()
            elif tag in self.blocks:
                self.paragraph()
            elif tag == "br" and not self.in_head and not self.after_body:
                self.parts.append(" ")

    def handle_endtag(self, tag):
        if self.skipped:
            if tag == self.skipped[-1]:
                self.skipped.pop()
        elif tag == "head":
            self.in_head = False
        elif tag == "title":
            self.in_title = False
        elif tag == "body":
            self.paragraph()
            self.after_body = True
        elif tag in self.blocks:
            self.paragraph()

    def handle_data(self, data):
        if not self.skipped:
            if self.in_title:
                self.title.append(data)
            elif not self.in_head and not self.after_body:
                self.parts.append(data)


def clip_web(url):
    if "BRAIN_NO_SCRAPLING" not in os.environ:
        scrapling = shutil.which("scrapling") or shutil.which(str(common.home() / ".local" / "bin" / "scrapling"))
        if scrapling:
            return clip_scrapling(url, scrapling)
    page = PageText()
    try:
        with fetch(url) as response:
            page.feed(response.read().decode(response.headers.get_content_charset() or "utf-8", errors="replace"))
        page.close()
    except (OSError, HTTPException, ValueError, LookupError) as e:
        raise ClipError(f"fetch failed for {url}: {e}") from e
    page.paragraph()
    return " ".join("".join(page.title).split()) or url, "\n\n".join(page.paragraphs)


def save_clip(url):
    created = None
    if m := re.match(r"https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/([^/]+)/status/(\d+)", url):
        title, body, slug, created = clip_x(*m.groups())
    elif re.match(r"https?://(?:www\.|m\.)?(?:youtube\.com|youtu\.be)/", url):
        title, body = clip_youtube(url)
        slug = slugify(title)
    elif m := re.match(r"https?://gist\.github\.com/([^/]+)/([0-9a-f]+)", url):
        title, body, slug = clip_gist(*m.groups())
    else:
        title, body = clip_web(url)
        slug = slugify(re.sub(r"^https?://(www\.)?", "", url).split("?")[0])
    if not body.strip():
        raise ClipError("empty content")
    today = common.today()
    fm = ["---", "url: " + json.dumps(url), "clipped: " + today,
          "title: " + json.dumps(title, ensure_ascii=False)]
    if created:
        fm.append("created_at: " + json.dumps(created))
    fm += ["---", "# " + title, "", body.strip(), ""]
    path = common.root() / "raw" / "clips" / f"{today}-{slug}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as d:
        staged = Path(d) / path.name
        staged.write_text("\n".join(fm), encoding="utf-8", newline="\n")
        staged.replace(path)
    print(path)


def main(argv) -> int:
    try:
        if not argv:
            raise ClipError("usage: clip <url|text>")
        if argv[0].startswith(("http://", "https://")):
            if len(argv) != 1:
                raise ClipError("usage: clip <url>")
            save_clip(argv[0])
        else:
            path = common.root() / "inbox" / "dump.md"
            note = f"- {common.now():%Y-%m-%d %H:%M} {' '.join(argv)}\n"
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8", newline="\n") as f:
                f.write(note)
    except (ClipError, OSError, ValueError) as e:
        print(f"clip: error: {e}", file=sys.stderr)
        return 1
    return 0
