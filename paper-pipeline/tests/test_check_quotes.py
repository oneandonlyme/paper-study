import json
import tempfile
import unittest
from pathlib import Path

import _path  # noqa: F401
import check_quotes

PAGES = """=== p.1 ===
Spaced repetition remains an open problem for online classes.
We propose a new bench-
mark with 97 realistic tasks.
=== p.2 ===
Our defense reduces the wrong answer rate from 41.2% to 8.9%
while keeping the “benign utility” at 65.1%. We compare against state-of-
the-art baselines.
=== p.3 ===
Limitations: we only evaluate English prompts.
"""

NOTE = """---
citekey: test2025bench
---
## 핵심 요약
표 밖 문장은 대조하지 않는다. [사실-p.9]

## 주장-근거표
| 주장 | 태그 | 쪽·표 | 인용 |
|---|---|---|---|
| 정답률을 낮췄다 | [사실-p.2] | p.2 | "reduces the wrong answer rate from 41.2% to 8.9%" |
| 한계는 영어뿐 | [사실-p.2] | p.2 | "we only evaluate English prompts" |
| 97개 과제 | [사실-p.1] | p.1 | "a new benchmark with 97 realistic tasks" |
| 정상 성능 유지 | [사실-p.2] | p.2 | "keeping the "benign utility" at 65.1%" |
| 기준선 비교 | [사실-p.2] | p.2 | "against state-of-the-art baselines" |
| 지어낸 인용 | [사실-p.1] | p.1 | "achieves 99.9% accuracy on all benchmarks" |
| 해석 행은 건너뜀 | [해석] | | "nothing to check" |
"""


class CheckQuotesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        (d / "pages.txt").write_text(PAGES, encoding="utf-8")
        (d / "note.md").write_text(NOTE, encoding="utf-8")
        self.report = check_quotes.check_note(d / "note.md", d / "pages.txt")
        self.verdicts = [r["verdict"] for r in self.report["results"]]

    def tearDown(self):
        self.tmp.cleanup()

    def test_only_fact_table_rows_are_parsed(self):
        self.assertEqual(self.report["total"], 6)

    def test_exact(self):
        self.assertEqual(self.verdicts[0], "exact")

    def test_wrong_page_is_near_page(self):
        self.assertEqual(self.verdicts[1], "near_page")
        self.assertEqual(self.report["results"][1]["found_page"], 3)

    def test_line_break_and_hyphen(self):
        self.assertEqual(self.verdicts[2], "exact")      # bench-\nmark → benchmark
        self.assertEqual(self.verdicts[3], "exact")      # 줄바꿈 + 굽은 따옴표
        self.assertEqual(self.verdicts[4], "exact")      # state-of-\nthe-art (하이픈 유지)

    def test_missing(self):
        self.assertEqual(self.verdicts[5], "missing")
        self.assertEqual(self.report["summary"]["missing"], 1)

    def test_fuzzy_and_threshold(self):
        pages = check_quotes.load_pages(Path(self.tmp.name) / "pages.txt")
        claim = {"line": 1, "page": 2, "quote": "reduces the wrong answr rate from 41.2% to 8.9%"}  # 오타 1자
        self.assertEqual(check_quotes.check_claim(claim, pages)["verdict"], "fuzzy")
        self.assertEqual(check_quotes.check_claim(claim, pages, threshold=0.999)["verdict"], "missing")

    def test_empty_quote_is_missing(self):
        claims = check_quotes.parse_claims("| 주장 | 태그 | 쪽·표 | 인용 |\n|---|---|---|---|\n| x | [사실-p.1] | p.1 | |\n")
        pages = check_quotes.load_pages(Path(self.tmp.name) / "pages.txt")
        self.assertEqual(check_quotes.check_claim(claims[0], pages)["verdict"], "missing")


KO_PAGES = """=== p.1 ===
실증사업은취약점평가가아닌성숙도평가를통해
그구현여부를판단하여야한다. 결론을제시한다.
=== p.2 ===
We exploit the cluster struc-
ture of the representation, unlike state-
of-the-art methods.
"""


class HangulAndHyphenTest(unittest.TestCase):
    """S1 한글 공백 무시, S2 줄 끝 하이픈 자리별 허용, A1 fuzzy의 matched_text."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        (Path(self.tmp.name) / "pages.txt").write_text(KO_PAGES, encoding="utf-8")
        self.pages = check_quotes.load_pages(Path(self.tmp.name) / "pages.txt")

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, quote, page=1):
        return check_quotes.check_claim({"line": 1, "page": page, "quote": quote}, self.pages)

    def test_korean_as_extracted_is_exact_without_flag(self):
        r = self.check("실증사업은취약점평가가아닌성숙도평가를통해 그구현여부를판단하여야한다")
        self.assertEqual((r["verdict"], r.get("space_ignored")), ("exact", None))

    def test_korean_spacing_ignored(self):
        for q in ("실증사업은 취약점 평가가 아닌 성숙도 평가를 통해 그 구현 여부를 판단하여야 한다",
                  "성숙도평가를통해그구현여부를판단"):                # 띄어 씀 / 줄바꿈 자리 공백까지 지움
            r = self.check(q)
            self.assertEqual((r["verdict"], r["found_page"], r["space_ignored"]), ("exact", 1, True), q)
        self.assertEqual(self.check("성숙도 평가를 통해 그 구현 여부를 판단", page=2)["verdict"], "near_page")

    def test_english_spacing_not_ignored(self):
        self.assertNotEqual(self.check("theclusterstructure", page=2)["verdict"], "exact")

    def test_mixed_line_end_hyphens(self):
        for q in ("the cluster structure of the representation, unlike state-of-the-art methods",
                  "cluster struc-\nture of the representation, unlike state-\nof-the-art",   # 원문 그대로
                  "cluster struc-ture of the representation"):
            self.assertEqual(self.check(q, page=2)["verdict"], "exact", q)
        self.assertEqual(self.check("cluster struc ture", page=2)["verdict"], "fuzzy")   # 하이픈 자리의 공백은 일치 아님

    def test_hyphen_space_matches_line_end_hyphen(self):
        """검증자가 줄 끝 하이픈을 "- "로 옮긴 인용("struc- ture")은 exact. 원문에 실제로 있는 "- "는 그대로 exact."""
        for q in ("cluster struc- ture of the representation", "unlike state- of-the-art methods"):
            self.assertEqual(self.check(q, page=2)["verdict"], "exact", q)
        pages = {1: "Both pre- and post-processing use two back-ends and state-of-the-art tools."}
        check = lambda q: check_quotes.check_claim({"line": 1, "page": 1, "quote": q}, pages)["verdict"]
        self.assertEqual(check("both pre- and post-processing"), "exact")       # 원문의 "- " 그대로
        self.assertEqual(check("use two back-ends and state-of-the-art tools"), "exact")
        self.assertEqual(check("use two back- ends and"), "fuzzy")              # 한 줄 안 "back-ends"와는 일치 아님
        self.assertEqual(check("both preand post-processing"), "fuzzy")         # 원문의 "- "를 지운 인용은 일치 아님

    def test_fuzzy_has_matched_text(self):
        r = self.check("we exploit the clustre structure of the representation", page=2)
        self.assertEqual(r["verdict"], "fuzzy")
        self.assertEqual(r["matched_text"], "we exploit the cluster structure of the representation")


class VerifierModeTest(unittest.TestCase):
    """S3·X1 검증자 JSON의 인용을 줄바꿈을 지닌 채 대조한다."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        (self.d / "pages.txt").write_text(PAGES, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_json(self, data):
        path = self.d / "v.json"
        path.write_text(json.dumps({"citekey": "test2025bench", **data}, ensure_ascii=False), encoding="utf-8")
        return check_quotes.check_verifier(path, self.d / "pages.txt")

    def test_extract_and_compare(self):
        r = self.run_json({"results": [{"id": "V1", "page": 1, "evidence_quote": "a new bench-\nmark with 97"}],
                           "conclusions": [{"id": "K1", "page": 3, "evidence_quote": "we only evaluate\nEnglish"}],
                           "notes": ""})
        self.assertEqual((r["kind"], r["summary"]["exact"], [x["id"] for x in r["results"]]), ("extract", 2, ["V1", "K1"]))
        r = self.run_json({"compared_refs": [], "mismatches": [
            {"type": "omitted_in_note", "page": 2, "evidence_quote": "against state-of-\nthe-art baselines"},
            {"type": "tag_misuse", "page": None, "evidence_quote": None}]})
        self.assertEqual((r["kind"], r["total"], r["results"][0]["id"], r["results"][0]["verdict"]),
                         ("compare", 1, "M1", "exact"))

    def test_spin_and_recheck(self):
        r = self.run_json({"paper": [{"aspect": "baseline", "claim_page": 1, "claim_quote": "remains an open problem",
                                      "result_page": None, "result_quote": None}],
                           "note_flags": [{"note_ref": "R1", "result_page": 2, "result_quote": "41.2% to 2.3%"}]})
        self.assertEqual((r["kind"], [x["id"] for x in r["results"]]), ("spin", ["baseline-claim", "NF1-R1"]))
        r = self.run_json({"round": 1, "checked_refs": ["R1"],
                           "prior_flags": [{"note_ref": "R1", "status": "resolved", "result_page": 2,
                                            "result_quote": "keeping the \u201cbenign utility\u201d"}],
                           "new_flags": [{"note_ref": "C2", "result_page": 3, "result_quote": "English prompts"},
                                         {"note_ref": "C3", "result_page": 1, "result_quote": "made up words"}]})
        self.assertEqual(r["kind"], "spin-recheck")
        self.assertEqual([(x["id"], x["verdict"]) for x in r["results"]],
                         [("PF1-R1", "exact"), ("NF1-C2", "exact"), ("NF2-C3", "missing")])


if __name__ == "__main__":
    unittest.main()
