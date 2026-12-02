import datetime
import json
import tempfile
import unittest
from pathlib import Path

import _path  # noqa: F401
import fetch_pdf

KOREASCIENCE = ["User-agent: *", "Disallow: /*.pdf$", "Disallow: /*.PDF$", "", "User-agent: Googlebot", "Disallow:"]


class RobotsTest(unittest.TestCase):
    """robots.txt는 네트워크 대신 미리 넣은 규칙으로 판정한다."""

    def setUp(self):
        fetch_pdf._robots.clear()
        fetch_pdf._robots["https://ieee.example"] = fetch_pdf.Robots(
            ["User-agent: *", "Disallow: /ielx*", "", "User-agent: Claude-User", "Disallow: /"])
        fetch_pdf._robots["https://arxiv.example"] = fetch_pdf.Robots(["User-agent: *", "Crawl-delay: 15", "Allow: /pdf"])
        fetch_pdf._robots["https://open.example"] = fetch_pdf.Robots([])
        fetch_pdf._robots["https://koreascience.kr"] = fetch_pdf.Robots(KOREASCIENCE)

    def tearDown(self):
        fetch_pdf._robots.clear()

    def test_claude_user_block_applies(self):
        self.assertFalse(fetch_pdf.allowed("https://ieee.example/stamp/stamp.jsp?arnumber=1"))
        self.assertTrue(fetch_pdf.allowed("https://arxiv.example/pdf/2512.99999"))
        self.assertTrue(fetch_pdf.allowed("https://open.example/paper.pdf"))

    def test_crawl_delay(self):
        self.assertEqual(fetch_pdf.crawl_delay("https://arxiv.example/pdf/2512.99999"), 15)
        self.assertEqual(fetch_pdf.crawl_delay("https://open.example/paper.pdf"), 1)

    def test_koreascience_pdf_blocked(self):
        """`Disallow: /*.pdf$`는 .pdf로 끝나는 주소를 막고 논문 페이지(.do)는 막지 않는다."""
        self.assertFalse(fetch_pdf.allowed("https://koreascience.kr/article/JAKO202404357603173.pdf"))
        self.assertFalse(fetch_pdf.allowed("https://koreascience.kr/article/X.PDF"))
        self.assertTrue(fetch_pdf.allowed("https://koreascience.kr/article/JAKO202404357603173.do"))
        self.assertTrue(fetch_pdf.allowed("https://koreascience.kr/article/X.pdf?download=1"))   # $는 끝 고정

    def test_wildcard_and_longest_match(self):
        rp = fetch_pdf.Robots(["User-agent: *", "Disallow: /ielx*", "Disallow: /a", "Allow: /a/b",
                               "Allow: /p", "Disallow: /p"])
        self.assertFalse(rp.can_fetch("*", "https://h/ielx7/1.pdf"))
        self.assertTrue(rp.can_fetch("*", "https://h/stamp"))
        self.assertTrue(rp.can_fetch("*", "https://h/a/b/c"))       # 더 긴 Allow가 이긴다
        self.assertFalse(rp.can_fetch("*", "https://h/a/c"))
        self.assertTrue(rp.can_fetch("*", "https://h/p/x"))         # 길이가 같으면 Allow
        longer = fetch_pdf.Robots(["User-agent: *", "Allow: /a", "Disallow: /a/*.pdf"])
        self.assertFalse(longer.can_fetch("*", "https://h/a/x.pdf"))

    def test_star_group_also_checked(self):
        """Claude-User 그룹이 허용해도 `*` 그룹이 막으면 받지 않는다. 이름은 대소문자를 가리지 않는다."""
        fetch_pdf._robots["https://mixed.example"] = fetch_pdf.Robots(
            ["user-agent: claude-user", "Allow: /", "", "User-agent: *", "Disallow: /private"])
        self.assertFalse(fetch_pdf.allowed("https://mixed.example/private/x.pdf"))
        self.assertTrue(fetch_pdf.allowed("https://mixed.example/public/x.pdf"))
        rp = fetch_pdf._robots["https://mixed.example"]
        self.assertTrue(rp.can_fetch("Claude-User", "https://mixed.example/private/x.pdf"))
        self.assertTrue(rp.can_fetch("paper-pipeline/0.1", "https://mixed.example/x"))

    def test_groups_merged_and_comments(self):
        rp = fetch_pdf.Robots(["User-agent: paper-pipeline # 이 스크립트", "Disallow: /x", "",
                               "User-agent: Paper-Pipeline", "Disallow: /y"])
        self.assertFalse(rp.can_fetch(fetch_pdf.USER_AGENT, "https://h/x/1"))
        self.assertFalse(rp.can_fetch(fetch_pdf.USER_AGENT, "https://h/y/1"))
        self.assertTrue(rp.can_fetch(fetch_pdf.USER_AGENT, "https://h/z"))


class FetchLogTest(unittest.TestCase):
    def test_write_log(self):
        report = {"summary": {"downloaded": 0, "skipped": 0, "failed": 1},
                  "results": [{"citekey": "a", "status": "failed", "url": "u", "reason": "robots.txt 불허"}]}
        with tempfile.TemporaryDirectory() as d:
            path = fetch_pdf.write_log(report, Path(d) / "_logs", datetime.datetime(2026, 11, 18, 9, 5, 7))
            self.assertEqual(path.name, "fetch-20261118-090507.json")
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), report)


if __name__ == "__main__":
    unittest.main()
