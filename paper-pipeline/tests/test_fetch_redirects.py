"""리다이렉트 단계별 robots 확인(fetch_pdf.get_following, fetch_pdf.fetch). 네트워크는 모의."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
import fetch_pdf


class Resp:
    def __init__(self, status, location=None, content=b"", text=""):
        self.status_code, self.headers, self.content, self.text = status, ({"Location": location} if location else {}), content, text


class RedirectTest(unittest.TestCase):
    def setUp(self):
        self.requested = []
        self.routes = {}
        self.blocked = set()
        patches = [mock.patch.object(fetch_pdf, "allowed", lambda u: not any(u.startswith(b) for b in self.blocked)),
                   mock.patch.object(fetch_pdf, "crawl_delay", lambda u: 0),
                   mock.patch.object(fetch_pdf.time, "sleep", lambda s: None),
                   mock.patch.object(fetch_pdf.requests, "request", self.request)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def request(self, method, url, **kw):
        self.assertFalse(kw.get("allow_redirects", True))                 # 자동 리다이렉트 금지
        self.requested.append((method, url))
        return self.routes[url]

    def test_redirect_to_disallowed_is_not_requested(self):
        self.routes = {"https://a.example/p.pdf": Resp(302, "https://b.example/x/p.pdf")}
        self.blocked = {"https://b.example/"}
        r, hops, stop = fetch_pdf.get_following("https://a.example/p.pdf")
        self.assertIsNone(r)
        self.assertIn("robots.txt 불허(리다이렉트 1단계)", stop)
        self.assertEqual(self.requested, [("GET", "https://a.example/p.pdf")])   # 불허 주소로는 요청 없음
        self.assertEqual([h["robots"] for h in hops], ["허용", "불허"])

    def test_allowed_chain_is_followed_and_relative_location(self):
        self.routes = {"https://a.example/p": Resp(301, "/q"), "https://a.example/q": Resp(200, content=b"%PDF-1.7")}
        r, hops, stop = fetch_pdf.get_following("https://a.example/p")
        self.assertEqual((r.status_code, stop, len(hops)), (200, None, 2))

    def test_fetch_records_hops_and_does_not_save_when_blocked(self):
        self.routes = {"https://a.example/p.pdf": Resp(302, "https://b.example/p.pdf")}
        self.blocked = {"https://b.example/"}
        with tempfile.TemporaryDirectory() as d:
            res = fetch_pdf.fetch({"citekey": "x1", "pdf_url": "https://a.example/p.pdf"}, papers_dir=Path(d))
            self.assertEqual((res["status"], len(res["hops"])), ("failed", 2))
            self.assertFalse((Path(d) / "x1.pdf").exists())


if __name__ == "__main__":
    unittest.main()
