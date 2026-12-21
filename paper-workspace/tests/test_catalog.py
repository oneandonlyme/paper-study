"""목록 구성(registry + Papers PDF + explain·read run)과 PDF 경로 제한."""
import json
import os
import tempfile
import unittest
from pathlib import Path

import helpers
from app import catalog


class NfdNameTest(unittest.TestCase):
    def test_pdf_names_in_nfd_are_listed_in_nfc(self):
        """Linux: macOS에서 만든 한글 이름(NFD) PDF도 NFC citekey로 목록에 오른다."""
        import types
        import unicodedata
        with tempfile.TemporaryDirectory() as d:
            ck = "홍길동2025자동차"
            (Path(d) / unicodedata.normalize("NFD", ck + ".pdf")).write_bytes(b"%PDF")
            self.assertEqual(list(catalog.list_pdfs(types.SimpleNamespace(papers_dir=Path(d)))), [ck])


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.env = helpers.Env()
        e = self.env
        e.write_registry([
            {"citekey": "alpha2025x", "title": "Alpha Paper", "authors": ["Kim", "Lee", "Park"], "year": 2025,
             "venue": "ACM CCS", "relevance": 5},
            {"citekey": "beta2024y", "title": "Beta Paper", "authors": ["Choi"], "year": 2024, "venue": "USENIX"},
            {"citekey": "legacy2025z", "title": "Legacy", "authors": [], "year": 2025, "venue": "J",
             "verify": {"quotes": "pass", "cross_model": "pass", "checked": "2026-11-18"}},
            {"citekey": "nopdf2026w", "title": "No PDF", "authors": [], "year": 2026, "venue": "X"},
        ])
        for ck in ("alpha2025x", "beta2024y", "sample2007how"):
            e.add_pdf(ck)
        # alpha: 실패한 explain 뒤에 통과한 explain, 그 뒤에 또 실패(최근 run은 실패지만 통과 노트는 남는다)
        e.add_run("20261124-100000-alpha2025x-explain", "alpha2025x", status="failed", note=False,
                  failure={"stage": "explain", "code": "check_failed", "detail": "점검 2회 불통과"})
        e.add_run("20261124-110000-alpha2025x-explain", "alpha2025x")
        e.add_run("20261124-120000-alpha2025x-explain", "alpha2025x", status="failed", note=False,
                  failure={"stage": "extract", "code": "model_call_failed", "detail": "x"})
        e.add_run("20261122-090000-alpha2025x", "alpha2025x", command="read", status="verified")
        # 등록부에 없지만 PDF와 해설이 있다
        e.add_run("20261124-235504-sample2007how-explain", "sample2007how")
        # beta: read run이 needs-fix(verified 아님)
        e.add_run("20261122-090000-beta2024y", "beta2024y", command="read", status="needs-fix")
        (e.out.parent / "legacy2025z.md").write_text("---\ntype: source\n---\n", encoding="utf-8")
        self.s = e.settings()

    def tearDown(self):
        self.env.cleanup()

    def by_ck(self):
        return {p["citekey"]: p for p in catalog.build_catalog(self.s)["papers"]}

    def test_merge_sources(self):
        p = self.by_ck()
        self.assertEqual(set(p), {"alpha2025x", "beta2024y", "legacy2025z", "nopdf2026w", "sample2007how"})
        self.assertEqual(p["sample2007how"]["title"], "Test Paper")          # 등록부에 없으면 해설 노트 제목
        self.assertFalse(p["sample2007how"]["in_registry"])
        self.assertEqual(p["alpha2025x"]["authors"], "Kim 외 2명")
        self.assertTrue(p["alpha2025x"]["pdf"])
        self.assertFalse(p["nopdf2026w"]["pdf"])

    def test_explain_status_check_time(self):
        a = self.by_ck()["alpha2025x"]["explain"]
        self.assertEqual(a["count"], 3)
        self.assertEqual(a["latest"]["run_id"], "20261124-120000-alpha2025x-explain")
        self.assertEqual(a["latest"]["status"], "failed")
        self.assertEqual(a["latest"]["check"], "model_call_failed")
        self.assertEqual(a["passed_run"], "20261124-110000-alpha2025x-explain")
        self.assertEqual(a["passed_created"], "2026-11-24T11:00:00")
        k = self.by_ck()["sample2007how"]["explain"]["latest"]
        self.assertEqual((k["status"], k["check"], k["note"]), ("passed", "passed", True))
        self.assertIsNone(self.by_ck()["beta2024y"]["explain"]["latest"])

    def test_run_ids_and_translate_are_added_without_changing_fields(self):
        e = self.env
        e.add_run("20261126-010000-alpha2025x-translate", "alpha2025x", command="translate", note=False)
        e.add_run("20261126-020000-alpha2025x-translate", "alpha2025x", command="translate", status="interrupted", note=False,
                  failure={"stage": "chunk-02", "code": "interrupted", "detail": "서버가 꺼짐"})
        p = self.by_ck()
        a = p["alpha2025x"]
        self.assertEqual(a["explain"]["run_ids"], [f"20261124-1{h}0000-alpha2025x-explain" for h in (2, 1, 0)])   # 최근 순, read·translate는 섞지 않는다
        self.assertEqual(a["explain"]["count"], len(a["explain"]["run_ids"]))
        self.assertEqual((a["translate"]["count"], a["translate"]["run_ids"]),
                         (2, ["20261126-020000-alpha2025x-translate", "20261126-010000-alpha2025x-translate"]))
        self.assertEqual((a["translate"]["latest"]["status"], a["translate"]["latest"]["failure_code"]), ("interrupted", "interrupted"))
        self.assertEqual(p["beta2024y"]["translate"], {"count": 0, "latest": None, "run_ids": []})
        self.assertEqual(p["beta2024y"]["explain"]["run_ids"], [])
        self.assertEqual(set(a), {"citekey", "title", "authors", "year", "venue", "relevance", "in_registry", "pdf", "upload", "explain", "translate", "verified", "demo"})
        self.assertEqual(a["explain"]["latest"]["run_id"], "20261124-120000-alpha2025x-explain")               # 기존 칸의 뜻은 그대로

    def test_verified(self):
        p = self.by_ck()
        self.assertEqual(p["alpha2025x"]["verified"]["source"], "run")
        self.assertEqual(p["alpha2025x"]["verified"]["run_id"], "20261122-090000-alpha2025x")
        self.assertIsNone(p["beta2024y"]["verified"])                       # needs-fix는 verified가 아니다
        self.assertEqual(p["legacy2025z"]["verified"]["source"], "legacy")
        self.assertTrue(p["legacy2025z"]["verified"]["note"])
        self.assertIsNone(p["nopdf2026w"]["verified"])

    def order(self):
        return [p["citekey"] for p in catalog.build_catalog(self.s)["papers"]]

    def test_order_and_counts(self):
        cat = catalog.build_catalog(self.s)
        # 생성 시각이 있는 것은 최신순(sample 11-24 23:55 > alpha의 최근 실패 실행 11-24 12:00), 없는 것은 PDF → verified → citekey
        self.assertEqual([p["citekey"] for p in cat["papers"]],
                         ["sample2007how", "alpha2025x", "beta2024y", "legacy2025z", "nopdf2026w"])
        self.assertEqual(cat["counts"], {"total": 5, "registry": 4, "pdf": 3, "explained": 2, "verified": 2})

    def test_order_uses_latest_run_time_even_if_failed_and_citekey_for_ties(self):
        e = self.env
        e.add_run("20261125-090000-beta2024y-explain", "beta2024y", status="failed", note=False,
                  failure={"stage": "explain", "code": "check_failed", "detail": "x"})
        e.add_run("20261125-090000-Zeta2026-explain", "Zeta2026", note=False)     # 같은 시각 → citekey순(대소문자 무시)
        e.add_run("20261125-090000-delta2026-explain", "delta2026", note=False)
        self.assertEqual(self.order()[:5], ["beta2024y", "delta2026", "Zeta2026", "sample2007how", "alpha2025x"])

    def test_order_compares_real_time_and_shows_the_same_time(self):
        """시간대 표기가 섞이면 실제 시각으로 비교하고, 목록에 보이는 값도 같은 이 컴퓨터 시각으로 바꾼다."""
        import datetime
        utc = datetime.datetime(2026, 11, 26, 3, 0, tzinfo=datetime.timezone.utc)
        local = utc.astimezone().replace(tzinfo=None)
        aware = utc.astimezone(datetime.timezone(datetime.timedelta(hours=-11))).isoformat()   # 글자로는 11-25
        iso = lambda t: t.isoformat(timespec="seconds")                            # noqa: E731
        e = self.env
        e.add_run("20261126-000001-aware2026-explain", "aware2026", note=False, created=aware)
        e.add_run("20261126-000002-zulu2026-explain", "zulu2026", note=False,
                  created=iso(utc.replace(tzinfo=None) - datetime.timedelta(minutes=1)) + "Z")
        e.add_run("20261126-000003-early2026-explain", "early2026", note=False, created=iso(local - datetime.timedelta(hours=1)))
        e.add_run("20261126-000004-late2026-explain", "late2026", note=False, created=iso(local + datetime.timedelta(hours=1)))
        self.assertEqual(self.order()[:4], ["late2026", "aware2026", "zulu2026", "early2026"])
        self.assertEqual(self.by_ck()["aware2026"]["explain"]["latest"]["created"], iso(local))

    def test_order_puts_unreadable_time_below(self):
        self.env.add_run("20261126-000001-bad2026-explain", "bad2026", note=False, created="어제")
        order = self.order()
        self.assertEqual(order[:3], ["sample2007how", "alpha2025x", "bad2026"])   # 시각 없는 것 가운데 해설 있음이 먼저
        self.assertEqual(self.by_ck()["bad2026"]["explain"]["latest"]["created"], "어제")

    def test_detail(self):
        d = catalog.paper_detail(self.s, "alpha2025x")
        self.assertEqual(d["default_run"], "20261124-110000-alpha2025x-explain")
        self.assertEqual([r["run_id"][:15] for r in d["runs"]], ["20261124-120000", "20261124-110000", "20261124-100000"])
        self.assertTrue(d["pdf_available"])
        self.assertIsNone(catalog.paper_detail(self.s, "unknown2026"))
        self.assertIsNone(catalog.paper_detail(self.s, "../etc"))
        self.assertIsNone(catalog.paper_detail(self.s, "-rf"))

    def test_find_run_validates(self):
        self.assertIsNotNone(catalog.find_run(self.s, "20261124-235504-sample2007how-explain"))
        for bad in ("../x", "20261124-235504-sample2007how-explain/../../x", "", None, "nope"):
            self.assertIsNone(catalog.find_run(self.s, bad))
        # 폴더 이름과 state.json의 run_id가 다르면 무시한다
        d = self.env.add_run("20261124-130000-gamma2026-explain", "gamma2026", note=False)
        st = json.loads((d / "state.json").read_text())
        st["run_id"] = "20261124-130000-other-explain"
        (d / "state.json").write_text(json.dumps(st))
        self.assertIsNone(catalog.find_run(self.s, "20261124-130000-gamma2026-explain"))
        d = self.env.add_run("20261124-150000-evil-explain", "evil", note=False)   # 경로 문자가 든 citekey는 무시
        st = json.loads((d / "state.json").read_text())
        st["citekey"] = "../../x"
        (d / "state.json").write_text(json.dumps(st))
        self.assertIsNone(catalog.find_run(self.s, "20261124-150000-evil-explain"))
        (self.env.runs / "20261124-140000-broken-explain").mkdir()
        (self.env.runs / "20261124-140000-broken-explain" / "state.json").write_text("{not json")
        catalog.build_catalog(self.s)                                         # 깨진 state.json이 있어도 목록은 만든다

    def test_note_pdf_path_restricted(self):
        run = catalog.find_run(self.s, "20261124-235504-sample2007how-explain")
        self.assertEqual(catalog.note_pdf_path(self.s, run), self.env.papers / "sample2007how.pdf")
        outside = self.env.add_pdf("evil2026", folder=self.env.root / "elsewhere")
        self.assertFalse(catalog.is_allowed_pdf(self.s, outside))
        self.assertIsNone(catalog.note_pdf_path(self.s, {"note": None, "pdf_input": str(outside)}))
        link = self.env.papers / "link2026.pdf"
        os.symlink(outside, link)                                             # 허용 폴더 안의 링크가 밖을 가리키면 거절
        self.assertFalse(catalog.is_allowed_pdf(self.s, link))
        txt = self.env.papers / "notpdf.txt"
        txt.write_text("x")
        self.assertFalse(catalog.is_allowed_pdf(self.s, txt))

    def test_upload_run_and_citekey_pdf(self):
        up = self.env.add_pdf("myupload2026", folder=self.s.uploads_dir)
        self.env.add_run("20261125-010000-myupload2026-explain", "myupload2026", pdf=up)
        p = self.by_ck()["myupload2026"]
        self.assertTrue(p["upload"])
        self.assertFalse(p["pdf"])
        self.assertEqual(catalog.citekey_pdf(self.s, "myupload2026"), up)
        self.assertEqual(catalog.citekey_pdf(self.s, "alpha2025x"), self.env.papers / "alpha2025x.pdf")
        self.assertIsNone(catalog.citekey_pdf(self.s, "nopdf2026w"))


if __name__ == "__main__":
    unittest.main()
