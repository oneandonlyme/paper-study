"""관심 논문 추가·마인드맵 연관 가지 테스트.
등록부·PDF 폴더·Vault·기록은 모두 임시 폴더이고 PDF 내려받기는 모의 함수다(진짜 등록부·papers·네트워크를 쓰지 않는다)."""
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
import mindmap as mm
import paper_run as pr
import register_paper as rp
import resolve_meta as rm
from test_mindmap import TreeBase



def row(**kw):
    base = {"title": "Spaced Repetition Methods for Sample Classes", "authors": ["Ann Lee", "Bo Kim"], "year": 2025,
            "date": "2025-03-01", "venue": "Computers & Security", "type": "article", "doi": "10.5555/fake.cose.2025",
            "arxiv": None, "url": "https://doi.org/10.5555/fake.cose.2025", "pdf_url": "https://example.org/a.pdf",
            "source": "paper-workspace", "note": "관심 논문(test)"}
    return base | kw


EXISTING = [
    {"citekey": "mock2020fictional", "title": "Fictional Methods for Imaginary Data [FAKE]", "authors": ["Tom Mock"], "year": 2020,
     "date": "2020-05-28", "venue": "NeurIPS", "type": "conference", "doi": "10.5555/fake.0000001", "arxiv": None,
     "url": None, "pdf_url": None, "source": "paper-workspace", "note": None, "status": "ingested",
     "fixes": {"venue": {"value": "NeurIPS", "source": "확인"}}},
]


class RegisterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.cache, self.papers = root / "cache", root / "Papers"
        self.cache.mkdir()
        self.reg = self.cache / "registry.json"
        prev = rm.resolve(copy.deepcopy(EXISTING))               # resolve가 만든 모양의 기존 등록부
        self.doc = {"generated_at": "2026-11-18", "input_rows": 1, "count": 1, "papers": prev}
        self.reg.write_text(json.dumps(self.doc, ensure_ascii=False, indent=2), encoding="utf-8")
        self.fetched = []

    def fetch(self, paper, papers_dir):
        self.fetched.append((paper["citekey"], paper["pdf_url"], Path(papers_dir)))
        return {"citekey": paper["citekey"], "status": "downloaded", "path": str(Path(papers_dir) / f"{paper['citekey']}.pdf")}

    def test_registers_new_row_keeps_existing_backs_up_and_fetches(self):
        before = self.reg.read_bytes()
        res = rp.register(row(), self.reg, self.papers, fetch=self.fetch)
        self.assertEqual((res["action"], res["citekey"]), ("registered", "lee2025spaced"))
        doc = json.loads(self.reg.read_text("utf-8"))
        self.assertEqual(doc["papers"][0], self.doc["papers"][0])                 # 기존 항목 그대로
        self.assertEqual((doc["count"], doc["generated_at"], doc["input_rows"]), (2, "2026-11-18", 1))
        new = doc["papers"][1]
        self.assertEqual((new["status"], new["source"], new["doi"]), ("ingested", "paper-workspace", "10.5555/fake.cose.2025"))
        self.assertEqual(Path(res["backup"]).read_bytes(), before)               # 원본 사본
        self.assertTrue((self.cache / "lee2025spaced" / "meta.json").exists())
        self.assertEqual(self.fetched, [("lee2025spaced", "https://example.org/a.pdf", self.papers)])
        self.assertEqual(res["pdf"]["status"], "downloaded")
        log = [json.loads(x) for x in (self.cache / "_logs" / "register-paper.jsonl").read_text("utf-8").splitlines()]
        self.assertEqual((log[0]["action"], log[0]["pdf_status"]), ("registered", "downloaded"))

    def test_name_windows_cannot_use_is_refused(self):
        before = self.reg.read_bytes()
        with mock.patch.object(rp.paper_os, "name_problem", return_value="60자라 너무 길다(최대 50자)"):
            res = rp.register(row(), self.reg, self.papers, fetch=self.fetch)
        self.assertEqual(res["action"], "refused")
        self.assertIn("Windows", res["reason"])
        self.assertEqual((self.reg.read_bytes(), self.fetched), (before, []))

    def test_same_paper_is_exists_and_nothing_written(self):
        before = self.reg.read_bytes()
        res = rp.register(row(title="Fictional methods for IMAGINARY data fake!", doi=None), self.reg, self.papers, fetch=self.fetch)
        self.assertEqual((res["action"], res["citekey"]), ("exists", "mock2020fictional"))
        self.assertEqual(self.reg.read_bytes(), before)
        self.assertFalse((self.cache / "_backups").exists())
        self.assertEqual(self.fetched, [])

    def test_no_pdf_url_is_unsecured_and_citekey_collision_gets_suffix(self):
        res = rp.register(row(pdf_url=None, title="Fictional Habits", authors=["Tom Mock"], year=2020, doi="10.1/x"),
                          self.reg, self.papers, fetch=self.fetch)
        self.assertEqual(res["citekey"], "mock2020fictionala")                    # 기존 키와 겹치면 a(resolve_meta 규칙)
        self.assertEqual(res["pdf"]["status"], "none")
        self.assertIn("미확보", res["pdf"]["reason"])
        self.assertEqual(self.fetched, [])

    def test_fetch_failure_still_registered_and_reported(self):
        def boom(paper, papers_dir):
            return {"citekey": paper["citekey"], "status": "failed", "reason": "robots.txt 불허(처음 주소)"}
        res = rp.register(row(), self.reg, self.papers, fetch=boom)
        self.assertEqual((res["action"], res["pdf"]["status"]), ("registered", "failed"))
        self.assertIn("robots.txt", res["pdf"]["reason"])

    def test_meta_failure_rolls_back_registry(self):
        before = self.reg.read_bytes()
        with mock.patch.object(rm, "write_meta", side_effect=OSError("disk full")):
            res = rp.register(row(), self.reg, self.papers, fetch=self.fetch)
        self.assertEqual(res["action"], "failed")
        self.assertEqual(self.reg.read_bytes(), before)                          # 되돌림
        self.assertTrue(Path(res["backup"]).exists())
        self.assertEqual(self.fetched, [])

    def test_changed_during_read_is_refused(self):
        real = rm.resolve

        def sneaky(*a, **kw):
            out = real(*a, **kw)
            self.reg.write_text(self.reg.read_text("utf-8") + " ", encoding="utf-8")   # 다른 쓰기가 끼어듦
            return out
        with mock.patch.object(rm, "resolve", sneaky):
            res = rp.register(row(), self.reg, self.papers, fetch=self.fetch)
        self.assertEqual(res["action"], "refused")
        self.assertIn("바뀌었다", res["reason"])

    def test_merge_that_changes_existing_is_refused(self):
        with mock.patch.object(rm, "resolve", lambda rows, prev: [dict(prev[0], note="changed"), dict(rows[-1],
                                                                                                          citekey="x")]):
            res = rp.register(row(), self.reg, self.papers, fetch=self.fetch)
        self.assertEqual(res["action"], "refused")

    def test_input_validation(self):
        for bad in (None, [], row(title=""), row(evil=1), row(year=1800), row(authors="x"), row(pdf_url="javascript:x"),
                    row(source="other"), row(professor=["x"]), row(url="file:///etc/passwd"), row(note="x" * 2001)):
            with self.subTest(bad=str(bad)[:40]), self.assertRaises(rp.RegisterError):
                rp.register(bad, self.reg, self.papers, fetch=self.fetch)

    def test_resolve_is_identity(self):
        """등록부에 resolve를 다시 돌려도 기존 항목이 바뀌지 않는다."""
        prev = self.doc["papers"]
        self.assertEqual(rm.resolve(copy.deepcopy(prev), copy.deepcopy(prev)), prev)
    def test_cli_register_trial_paths_only_together(self):
        buf = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(json.dumps(row(pdf_url=None)))), mock.patch("sys.stdout", buf):
            code = pr.main(["register", "--registry", str(self.reg), "--papers-dir", str(self.papers)])
        out = json.loads(buf.getvalue())
        self.assertEqual((code, out["action"], out["citekey"]), (0, "registered", "lee2025spaced"))
        with self.assertRaises(SystemExit):
            pr.main(["register", "--registry", str(self.reg)])
        buf = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO("not json")), mock.patch("sys.stdout", buf):
            code = pr.main(["register", "--registry", str(self.reg), "--papers-dir", str(self.papers)])
        self.assertEqual((code, json.loads(buf.getvalue())["action"]), (2, "refused"))


class RelatedBranchTest(TreeBase):
    ITEMS = [{"list": "references", "title": "<b>Bold</b> [[Wiki]] ![img](x)", "year": 2021, "venue": "IEEE S&P",
              "tier": "Top-4 학회", "doi": "10.1/x", "cited_by": 5},
             {"list": "related", "title": "Second", "year": None, "venue": None, "tier": None, "doi": None, "cited_by": None}]

    def export(self, items):
        buf = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(json.dumps(items) if not isinstance(items, str) else items)), \
                mock.patch("sys.stdout", buf):
            code = pr.main(["mindmap-export", self.rid, "--related", "-"])
        return code, json.loads(buf.getvalue())

    def test_canvas_with_related_branch_escaped_and_default_unchanged(self):
        code, plain = self.main("mindmap-export", self.rid)
        self.assertEqual(code, 0)
        plain_nodes = json.loads(Path(plain["path"]).read_text("utf-8"))["nodes"]
        self.assertFalse(any(n["id"].startswith("rel") for n in plain_nodes))   # 기본은 넣지 않음
        code, out = self.export(self.ITEMS)
        self.assertEqual((code, out["action"]), (0, "exported"))                  # 다른 내용 → 새 버전(-v2)
        self.assertTrue(out["path"].endswith("-mindmap-v2.canvas"))
        nodes = {n["id"]: n for n in json.loads(Path(out["path"]).read_text("utf-8"))["nodes"]}
        self.assertTrue(nodes["rel"]["text"].startswith("## 연관 논문"))         # 괄호는 md_escape로 이스케이프
        leaf = nodes["rel.1.1"]
        self.assertEqual(leaf["color"], "4")
        self.assertNotIn("<b>", leaf["text"])
        self.assertNotIn("[[", leaf["text"])
        self.assertIn("Top-4 학회", leaf["text"])
        self.assertIn("rel.2.1", nodes)

    def test_bad_related_input_refused(self):
        for bad in ("not json", [{"list": "x", "title": "t"}], [{"list": "related"}], [{"list": "related", "title": "t"}] * 31):
            with self.subTest(bad=str(bad)[:30]):
                code, out = self.export(bad)
                self.assertEqual((code, out["action"]), (2, "refused"))
        self.assertEqual(list(self.vault.iterdir()), [])

    def test_node_limit_counts_related_branch(self):
        _, tree = mm.run_tree(self.runs / self.rid, self.out)
        with mock.patch.object(mm, "MAX_NODES", sum(1 for _ in _walk(tree["root"])) + 3):
            with self.assertRaises(mm.TooLarge):
                mm.add_related(tree, self.ITEMS)                                   # 1 + 2 + 2 = 5 > 3


def _walk(n):
    yield n
    for k in n.get("children") or []:
        yield from _walk(k)


if __name__ == "__main__":
    unittest.main()


class ReviewRegressionTest(RegisterTest):
    """지난 결함의 재현."""

    def test_non_oserror_in_meta_rolls_back(self):
        before = self.reg.read_bytes()
        with mock.patch.object(rm, "write_meta", side_effect=KeyError("citekey")):
            res = rp.register(row(), self.reg, self.papers, fetch=self.fetch)
        self.assertEqual(res["action"], "failed")
        self.assertEqual(self.reg.read_bytes(), before)

    def test_two_registrations_in_same_second_both_back_up(self):
        import datetime as dt
        now = dt.datetime(2026, 11, 27, 18, 0, 0)
        a = rp.register(row(), self.reg, self.papers, fetch=self.fetch, now=now)
        b = rp.register(row(title="Second Paper About Quizzes", doi="10.1/second", pdf_url=None), self.reg, self.papers,
                        fetch=self.fetch, now=now)
        self.assertEqual((a["action"], b["action"]), ("registered", "registered"))
        self.assertNotEqual(a["backup"], b["backup"])

    def test_private_or_loopback_pdf_host_is_not_requested(self):
        import fetch_pdf
        sent = []
        with mock.patch.object(fetch_pdf.requests, "request", lambda *a, **k: sent.append(a)), \
                mock.patch.object(fetch_pdf.requests, "get", lambda *a, **k: sent.append(a)):
            for url in ("http://127.0.0.1:8765/x.pdf", "http://192.168.0.10/a.pdf", "http://[::1]/a.pdf",
                        "http://169.254.169.254/latest"):
                with self.subTest(url=url):
                    res = rp.guarded_fetch({"citekey": "x", "pdf_url": url}, self.papers)
                    self.assertEqual(res["status"], "failed")
                    self.assertIn("공개 주소가 아님", res["reason"])
        self.assertEqual(sent, [])

    def test_pdf_size_cap_and_no_partial_file(self):
        import fetch_pdf

        class Big:
            status_code, headers = 200, {}

            def iter_content(self, n):
                yield b"%PDF-1.7"
                while True:
                    yield b"x" * n

            def close(self):
                pass
        with mock.patch.object(rp, "_public", lambda url: True), mock.patch.object(fetch_pdf, "allowed", lambda u: True), \
                mock.patch.object(fetch_pdf, "crawl_delay", lambda u: 0), mock.patch.object(fetch_pdf.time, "sleep", lambda s: 0), \
                mock.patch.object(fetch_pdf.requests, "request", lambda *a, **k: Big()), mock.patch.object(rp, "PDF_MAX_BYTES", 10_000):
            res = rp.guarded_fetch({"citekey": "big2025x", "pdf_url": "https://example.org/a.pdf"}, self.papers)
        self.assertEqual(res["status"], "failed")
        self.assertIn("상한", res["reason"])
        self.assertEqual(list(self.papers.rglob("*.pdf")), [])

    def test_guarded_fetch_success_links_new_name_and_cleans_temp(self):
        import fetch_pdf

        class Ok:
            status_code, headers, _content = 200, {}, False

            def iter_content(self, n):
                yield b"%PDF-1.7 "
                yield b"body"

            @property
            def content(self):
                return self._content
        with mock.patch.object(rp, "_public", lambda url: True), mock.patch.object(fetch_pdf, "allowed", lambda u: True), \
                mock.patch.object(fetch_pdf, "crawl_delay", lambda u: 0), mock.patch.object(fetch_pdf.time, "sleep", lambda s: 0), \
                mock.patch.object(fetch_pdf.requests, "request", lambda *a, **k: Ok()):
            res = rp.guarded_fetch({"citekey": "ok2025x", "pdf_url": "https://example.org/a.pdf"}, self.papers)
            again = rp.guarded_fetch({"citekey": "ok2025x", "pdf_url": "https://example.org/a.pdf"}, self.papers)
        self.assertEqual(res["status"], "downloaded")
        self.assertEqual((self.papers / "ok2025x.pdf").read_bytes(), b"%PDF-1.7 body")
        self.assertEqual(sorted(p.name for p in self.papers.iterdir()), ["ok2025x.pdf"])   # 임시 폴더 없음
        self.assertEqual(again["status"], "skipped")                                       # 덮어쓰지 않음
