"""Clip: web page -> raw/clips, plain text -> inbox/dump.md. A local HTTP server stands in for the web."""
import http.server
import json
import io
import threading
import unittest
from unittest import mock

from helpers import FIXTURES, run, temp_root
from brainkit import clip

PAGE = b"""<html><head><title>Widget Guide</title><script>var secret = 1;</script><style>p{}</style></head>
<body><nav>Menu</nav><h1>Widgets</h1><p>Widgets run on <b>Windows</b> and macOS.</p><p>Second paragraph.</p></body></html>"""


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/missing":
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(PAGE)

    def log_message(self, *a):
        pass


class Clip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        d, self.root = temp_root()
        self.addCleanup(d.cleanup)
        self.env = {"BRAIN_NOW": "2026-11-21T10:05:00", "BRAIN_NO_SCRAPLING": "1"}

    def test_web_page(self):
        r = run("clip", f"{self.url}/guide?x=1", root=self.root, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        files = list((self.root / "raw/clips").glob("*.md"))
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].name.startswith("2026-11-21-127-0-0-1-"), files[0].name)
        self.assertIn(files[0].name, r.stdout.replace("\\", "/"))
        text = files[0].read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\nurl: " + json.dumps(f"{self.url}/guide?x=1") + "\nclipped: 2026-11-21\n"), text)
        self.assertIn('title: "Widget Guide"', text)
        self.assertIn("# Widget Guide", text)
        self.assertIn("Widgets run on Windows and macOS.", text)
        self.assertIn("Second paragraph.", text)
        self.assertNotIn("secret", text)
        self.assertNotIn("p{}", text)

    def test_failed_fetch(self):
        r = run("clip", f"{self.url}/missing", root=self.root, env=self.env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("clip: error", r.stderr)
        self.assertFalse((self.root / "raw/clips").exists() and any((self.root / "raw/clips").iterdir()))

    def test_plain_text_goes_to_dump(self):
        r = run("clip", "fikir:", "haftalık özet yaz", root=self.root, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.root / "inbox/dump.md").read_text(encoding="utf-8"), "- 2026-11-21 10:05 fikir: haftalık özet yaz\n")
        run("clip", "ikinci", root=self.root, env=self.env)
        self.assertTrue((self.root / "inbox/dump.md").read_text(encoding="utf-8").endswith("- 2026-11-21 10:05 ikinci\n"))


if __name__ == "__main__":
    unittest.main()


def clip_x_fixture(name, user="u"):
    raw = (FIXTURES / "x" / f"{name}.json").read_bytes()
    with mock.patch.object(clip, "fetch", return_value=io.BytesIO(raw)):
        return clip.clip_x(user, "1")


class ClipX(unittest.TestCase):
    def test_quote_with_video(self):
        title, body, slug, _ = clip_x_fixture("karaninthewire")
        self.assertTrue(body.startswith("Web search for agents is now FREE"))
        self.assertIn("## Quoted post\n\n@firecrawl:", body)
        self.assertIn("Introducing free search for Firecrawl Local.", body)
        self.assertIn("## Media\n\n- video: https://video.twimg.com/", body)
        self.assertIn("## Links\n\n- https://github.com/firecrawl/firecrawl", body)
        self.assertEqual(slug, "karaninthewire-1")

    def test_photo_and_links(self):
        _, body, _, _ = clip_x_fixture("mebyyegm")
        self.assertIn("- photo: https://pbs.twimg.com/media/HYjFV1kXwAAtW1R.jpg?name=orig", body)
        self.assertIn("- http://rebus.meb.gov.tr\n- http://yyegm.meb.gov.tr", body)
        self.assertNotIn("Quoted post", body)
        self.assertNotIn("x.com/mebyyegm/status/2128167810870157522/photo/1\n", body.split("## Links")[1])

    def test_quote_only_media_is_listed(self):
        _, body, _, _ = clip_x_fixture("future_shichang")
        self.assertIn("## Quoted post\n\n@shengkunye:", body)
        self.assertIn("- video: https://video.twimg.com/amplify_video/", body)

    def test_plain_post_unchanged(self):
        plain = json.dumps({"tweet": {"text": "hi", "author": {"screen_name": "a"}, "raw_text": {"facets": []}}}).encode()
        with mock.patch.object(clip, "fetch", return_value=io.BytesIO(plain)):
            self.assertEqual(clip.clip_x("a", "2")[:3], ("hi", "hi", "a-2"))
