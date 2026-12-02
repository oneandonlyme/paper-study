import unittest

import _path  # noqa: F401
import pass1_pages


def pages(*bodies):
    return {n: body for n, body in enumerate(bodies, 1)}


class Pass1PagesTest(unittest.TestCase):
    def test_heading_page(self):
        r = pass1_pages.select(pages("Title\nAbstract", "1 Introduction", "x", "5. Conclusion\nWe showed", "References\n[1] A"))
        self.assertEqual((r["pages"], r["conclusion_page"], r["basis"], r["heading"]), ([1, 2, 4], 4, "heading", "5. Conclusion"))

    def test_split_korean_heading_and_sentence_is_not_heading(self):
        """'V. 결' / '론'으로 나뉜 제목을 찾고, p.2의 '결론을제시한다'는 제목으로 보지 않는다."""
        r = pass1_pages.select(pages("I. 서\n론*\n본문", "마지막장에서\n결론을제시한다.", "본문", "V. 결\n론\n요약한다.", "참고문헌"))
        self.assertEqual((r["pages"], r["conclusion_page"], r["heading"]), ([1, 2, 4], 4, "V. 결 론"))

    def test_number_on_own_line_and_variants(self):
        r = pass1_pages.select(pages("t", "u", "6\nCONCLUSION AND FUTURE WORK\ntext", "REFERENCES"))
        self.assertEqual((r["conclusion_page"], r["heading"]), (3, "6 CONCLUSION AND FUTURE WORK"))
        r = pass1_pages.select(pages("t", "u", "6. 결론 및 향후 연구\n본문"))
        self.assertEqual(r["conclusion_page"], 3)

    def test_no_conclusion_heading_uses_references(self):
        """결론 제목이 없으면 참고문헌 쪽(제목이 쪽 첫머리면 앞 쪽)."""
        mid = pages("t", "u", "x", "body\nmore body\nTo conclude, we\nlast line\nReferences\n[1] A", "[2] B")
        self.assertEqual((pass1_pages.select(mid)["conclusion_page"], pass1_pages.select(mid)["basis"]),
                         (4, "before_references"))
        top = pages("t", "u", "body ends here\nfinal words", "References\n[1] A\n[2] B")
        self.assertEqual(pass1_pages.select(top)["conclusion_page"], 3)
        self.assertEqual(pass1_pages.select(pages("only one page")),
                         {"pages": [1], "conclusion_page": None, "basis": None, "heading": None})


if __name__ == "__main__":
    unittest.main()
