import json
import tempfile
import unittest
from pathlib import Path

import pymupdf

import _path  # noqa: F401
import check_quotes
import extract_pdf


class ExtractPdfTest(unittest.TestCase):
    def test_two_page_pdf(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            doc = pymupdf.open()
            for text in ("First page about spaced repetition.", "Second page reports 42 percent."):
                doc.new_page().insert_text((72, 72), text)
            doc.save(d / "test2025pdf.pdf")
            doc.close()

            meta = extract_pdf.extract(d / "test2025pdf.pdf", cache_dir=d / "cache")
            out = d / "cache" / "test2025pdf"
            text = (out / "pages.txt").read_text(encoding="utf-8")
            self.assertEqual([l for l in text.splitlines() if l.startswith("===")], ["=== p.1 ===", "=== p.2 ==="])
            pages = check_quotes.load_pages(out / "pages.txt")
            self.assertIn("spaced repetition", pages[1])
            self.assertIn("42 percent", pages[2])
            self.assertNotIn("42 percent", pages[1])
            self.assertEqual(meta["pages"], 2)
            self.assertEqual(meta["chars"], len("First page about spaced repetition.") + len("Second page reports 42 percent."))
            self.assertTrue(meta["scanned_suspect"])     # 쪽당 100자 미만
            self.assertEqual(json.loads((out / "meta.json").read_text(encoding="utf-8")), meta)

    def test_existing_meta_is_kept(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            doc = pymupdf.open()
            doc.new_page().insert_text((72, 72), "Only page.")
            doc.save(d / "kim2025x.pdf")
            doc.close()
            (d / "cache" / "kim2025x").mkdir(parents=True)
            (d / "cache" / "kim2025x" / "meta.json").write_text(
                json.dumps({"abstract": "A.", "abstract_source": "openalex", "pages": 99}), encoding="utf-8")
            meta = extract_pdf.extract(d / "kim2025x.pdf", cache_dir=d / "cache")
        self.assertEqual((meta["abstract"], meta["abstract_source"], meta["pages"]), ("A.", "openalex", 1))

    def test_page_labels_and_printed_pages(self):
        """S4: PDF에 정의된 쪽 라벨과 본문에 인쇄된 쪽 번호를 meta.json에 적는다."""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            doc = pymupdf.open()
            for i in range(3):
                page = doc.new_page()
                page.insert_text((72, 72), f"Body text of page {i + 1}.")
                page.insert_text((300, 800), str(567 + i))
            doc.set_page_labels([{"startpage": 0, "prefix": "", "style": "D", "firstpagenum": 567}])
            doc.save(d / "lab2025x.pdf")
            doc.close()
            meta = extract_pdf.extract(d / "lab2025x.pdf", cache_dir=d / "cache")
        self.assertEqual((meta["page_labels"], meta["printed_pages"], meta["printed_pages_matched"]),
                         (["567", "568", "569"], [567, 568, 569], 3))

    def test_printed_pages_rules(self):
        texts = ["Title\nabstract\nfooter PMLR 244:1616-1625", "x\ny\n1617", "a\nb\n1618", "0\n20\n40\nz\n1619"]
        self.assertEqual(extract_pdf.printed_pages(texts), ([1616, 1617, 1618, 1619], 3))   # 첫 쪽은 오프셋으로 채움
        self.assertEqual(extract_pdf.printed_pages(["a\n5", "b", "c", "d"]), (None, 0))     # 한 쪽뿐이면 정하지 않음
        self.assertEqual(extract_pdf.printed_pages(["no numbers"]), (None, 0))

    def test_printed_pages_footer_with_text(self):
        """USENIX형 꼬리말: 학회 이름과 쪽 번호가 한 줄에 있다(짝수 쪽은 숫자가 뒤, 홀수 쪽은 앞)."""
        texts = ["This paper is included in the Proceedings of the\n34th USENIX Security Symposium.\nAugust 13–15, 2025"] + [
            f"Body text.\nUSENIX Association\n34th USENIX Security Symposium    {4399 + n}" if n % 2 == 0
            else f"Body text.\n{4399 + n}    34th USENIX Security Symposium\nUSENIX Association" for n in range(2, 6)]
        self.assertEqual(extract_pdf.printed_pages(texts), ([4400, 4401, 4402, 4403, 4404], 4))
        # 오프셋이 같아도 숫자 옆 글이 쪽마다 다르면(본문 숫자) 채택하지 않는다
        self.assertEqual(extract_pdf.printed_pages(["a\nTable 2", "b\nFigure 3", "c\nSection 4", "d\nStep 5"]), (None, 0))

    def test_text_warnings(self):
        """S5: 한국어 띄어쓰기 누락과 p.1 읽기 순서 이상을 경고로 표시한다."""
        page1 = "I. 서\n론*\n가짜학습기록은여러주에걸쳐모은자료의\n온라인학습기록활용을위한제언:\n" + "가나다라마바사" * 40
        w = extract_pdf.text_warnings([page1], "온라인 학습 기록 활용을 위한 제언")
        self.assertEqual([x["code"] for x in w], ["korean_spacing", "reading_order"])
        self.assertIn("줄 1", w[1]["detail"])
        spaced = "온라인 학습 기록 활용을 위한 제언\n요약\n" + "가나다 라마 바사아 " * 40 + "\nI. 서론\n본문"
        self.assertEqual(extract_pdf.text_warnings([spaced], "온라인 학습 기록 활용을 위한 제언"), [])
        self.assertEqual(extract_pdf.text_warnings(["1 Introduction\nText"], None), [])   # 제목을 모르면 순서는 보지 않음


if __name__ == "__main__":
    unittest.main()
