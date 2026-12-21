"""번역(translate) 시험: 문단 재구성(translate_segment), 점검기(translate_check), paper_run translate 흐름(덩어리 분할,
점검 불통과 1회 재시도, 이어 하기, 용어집 전달, 시험 기록 폴더 분리, 고친 결함의 회귀). 모델 호출(call_claude_bounded)은
모의 함수로 바꾼다(네트워크·API 없음). 출력 수신 상한 시험만 이 컴퓨터의 python 하위 프로세스를 쓴다."""
import contextlib
import io
import json
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import pymupdf

import _path  # noqa: F401
import paper_run as pr
import translate_check as tc
import translate_segment as ts
import weekly_paper as wp                                  # 주간 학습(선택 기능)은 해설·번역 기록을 준비 대상으로 보지 않는다

CK = "toy2026translate"


def make_paper(path):
    """3쪽 시험 논문. p.1 2단(오른쪽 단을 먼저 넣어 추출 순서를 뒤섞음, 단을 넘는 문장), p.2 가로 선 표·캡션·각주 번호,
    p.3 참고문헌. 모든 쪽 아래에 쪽 번호."""
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_textbox(pymupdf.Rect(320, 100, 560, 160), "column with more words about the method of the toy study and "
                      "its 3 settings.", fontname="helv", fontsize=9)
    p1.insert_textbox(pymupdf.Rect(320, 170, 560, 260), "Kim et al. [5] reported that x = 3 for every k in the set, "
                      "using a fine-tuned model with care.", fontname="helv", fontsize=9)
    p1.insert_textbox(pymupdf.Rect(72, 62, 540, 92), "A Toy Paper on Spaced Repetition", fontname="hebo", fontsize=16,
                      align=1)
    p1.insert_textbox(pymupdf.Rect(54, 95, 290, 118), "1 Introduction", fontname="hebo", fontsize=11)
    p1.insert_textbox(pymupdf.Rect(54, 120, 290, 170), "We study spaced repetition methods in large online classes in "
                      "a small toy setting.", fontname="helv", fontsize=9)
    p1.insert_textbox(pymupdf.Rect(54, 180, 290, 260), "The method succeeds in 72.4% of cases [3]. This para-\ngraph "
                      "continues in the right", fontname="helv", fontsize=9)
    p1.insert_text((300, 760), "1", fontsize=9)
    p2 = doc.new_page()
    p2.insert_textbox(pymupdf.Rect(72, 60, 540, 120), "Again spaced repetition matters: we ran 35 quizzes 4 times each "
                      "and report the mean over 1,000 samples.", fontname="helv", fontsize=9)
    p2.insert_textbox(pymupdf.Rect(72, 130, 540, 160), "Table 1: Results of the toy study.", fontname="helv",
                      fontsize=9)
    for y in (170, 190, 260):
        p2.draw_line((150, y), (460, y))
    p2.insert_textbox(pymupdf.Rect(160, 175, 450, 188), "Factor Value", fontname="hebo", fontsize=9)
    p2.insert_textbox(pymupdf.Rect(160, 195, 450, 255), "Delimiter 72.4 ± 1.3\nLength 43.6 ± 2.7", fontname="helv",
                      fontsize=9)
    p2.insert_text((300, 760), "2", fontsize=9)
    p3 = doc.new_page()
    p3.insert_textbox(pymupdf.Rect(72, 60, 540, 85), "References", fontname="hebo", fontsize=11)
    p3.insert_textbox(pymupdf.Rect(72, 90, 540, 140), "[1] A. Author. A paper. 2020.\n[2] B. Author. Another paper. "
                      "2021.", fontname="helv", fontsize=9)
    p3.insert_text((300, 760), "3", fontsize=9)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))


class SegmentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.pdf = Path(cls.tmp.name) / f"{CK}.pdf"
        make_paper(cls.pdf)
        cls.seg = ts.segment(cls.pdf)
        cls.by_text = {p["text"][:20]: p for p in cls.seg["paragraphs"]}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def kinds(self, page):
        return [(p["kind"], p["text"][:24]) for p in self.seg["paragraphs"] if p["page"] == page]

    def test_two_column_order_and_cross_column_sentence(self):
        k = [x for x in self.kinds(1) if x[0] != "furniture"]
        self.assertEqual([x[0] for x in k], ["heading", "heading", "text", "text", "text"])
        self.assertTrue(self.seg["page_notes"]["1"]["reordered"])        # 오른쪽 단이 먼저 추출됐지만 왼쪽 단부터
        self.assertEqual(self.seg["page_notes"]["1"]["columns"], 2)
        joined = next(p for p in self.seg["paragraphs"] if p["text"].startswith("The method"))
        self.assertIn("This paragraph continues in the right column with more words", joined["text"])   # 하이픈·단 넘김
        self.assertEqual(joined["id"], "p1-04")

    def test_heading_caption_table_furniture_references(self):
        p2 = self.kinds(2)
        self.assertIn(("caption", "Table 1: Results of the "), p2)
        self.assertIn("figure", [k for k, _ in p2])                    # 가로 선 표 안 글자(굵은 머리행 포함)
        self.assertNotIn("heading", [k for k, _ in p2])
        self.assertEqual([k for k, _ in self.kinds(3)], ["heading", "references", "furniture"])
        ref = next(p for p in self.seg["paragraphs"] if p["kind"] == "references")
        self.assertEqual(ref["text"].split("\n")[1][:3], "[2]")       # 항목마다 줄을 나눈다
        self.assertTrue(all(p["kind"] == "furniture" for p in self.seg["paragraphs"] if p["text"] in ("1", "2", "3")))

    def test_ids_unique_and_coverage_matches_pages_txt(self):
        ids = [p["id"] for p in self.seg["paragraphs"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(re.fullmatch(r"p\d+-\d{2}", i) for i in ids))
        with pymupdf.open(self.pdf) as doc:
            pages = {n: p.get_text().strip() for n, p in enumerate(doc, 1)}
        errs, rows = tc.coverage(self.seg["paragraphs"], pages, self.seg["pages"], self.seg["empty_pages"])
        self.assertEqual(errs, [])
        self.assertEqual(sum(r["missing"] for r in rows), 0)

    def test_join_lines_and_ligatures(self):
        self.assertEqual(ts.join_lines(["infor-", "mation flows"]), "information flows")
        self.assertEqual(ts.join_lines(["see http://a.org/writing-", "style.html"]), "see http://a.org/writing-style.html")
        self.assertEqual(ts.join_lines(["ﬁrst  pass", "ends"]), "first pass ends")
        self.assertEqual(ts.join_refs(["[1] A. B. Title of", "paper. 2020.", "[2] C. D. Other."]),
                         "[1] A. B. Title of paper. 2020.\n[2] C. D. Other.")

    def test_plan_chunks_by_pages_and_chars(self):
        plan = ts.plan_chunks(self.seg, max_chars=6000, max_pages=1)
        self.assertEqual([c["pages"] for c in plan["chunks"]], [[1], [2], [3]])
        allowed = {p["id"] for p in self.seg["paragraphs"] if p["kind"] in ts.TRANSLATE_KINDS}
        self.assertEqual({i for c in plan["chunks"] for i in c["paragraphs"]}, allowed)
        plan = ts.plan_chunks(self.seg, max_chars=6000, max_pages=4)
        self.assertEqual([c["pages"] for c in plan["chunks"]], [[1, 2, 3]])
        plan = ts.plan_chunks(self.seg, max_chars=100, max_pages=4)    # 큰 쪽은 문단 경계에서 나눈다
        self.assertTrue(all(len(c["pages"]) == 1 for c in plan["chunks"]))
        self.assertEqual([c.get("part") for c in plan["chunks"] if c["pages"] == [1]], [1, 2, 3, 4])
        self.assertEqual({i for c in plan["chunks"] for i in c["paragraphs"]}, allowed)
        self.assertTrue(all(c["chars"] <= 100 or len(c["paragraphs"]) == 1 for c in plan["chunks"]))


def para(pid, text, kind="text", page=1):
    return {"id": pid, "page": page, "pages": [page], "kind": kind, "text": text}


class CheckTest(unittest.TestCase):
    def test_good_paragraph(self):
        p = para("p1-01", "In 2020, GPT-3 [3] reached 72.4% ± 1.3 on 1,000 prompts; Kim et al. [5] set x = 3 for k.")
        ko = "2020년 GPT-3 [3]은 1000개 프롬프트에서 72.4% ± 1.3에 이르렀다. Kim 등 [5]은 k에 대해 x = 3으로 두었다."
        self.assertEqual(tc.check_paragraph(p, ko), [])

    def test_numbers(self):
        p = para("p1-01", "We ran 35 quizzes 4 times; the 1st run used sample-model-002 and B2 settings.")
        errs = tc.check_paragraph(p, "우리는 퀴즈 서른다섯 개를 4회 실행했다. 첫 실행은 sample-model-002와 B2 설정을 썼다.")
        self.assertEqual(len(errs), 1)
        self.assertIn("[숫자]", errs[0])
        self.assertIn("'35'", errs[0])                                 # 서수 1st·B2의 2는 뽑지 않는다
        self.assertEqual(tc.numbers("72.4 and 3.5 but not 3"), ["72.4", "3.5", "3"])
        self.assertFalse(tc.has_number("3.5", "3"))

    def test_citations_and_authors(self):
        p = para("p1-01", "As shown by Sampleton et al. [19] and Fakeworth and Mockley [9], methods work [1, 3].")
        errs = tc.check_paragraph(p, "샘플턴 등 [19]과 페이크워스·모클리 [9]가 보였듯 방법은 통한다 [1,3].")
        self.assertEqual(len(errs), 1)
        self.assertIn("Sampleton", errs[0])
        self.assertIn("Mockley", errs[0])
        errs = tc.check_paragraph(p, "Sampleton 등 [19]과 Fakeworth and Mockley [9]가 보였듯 방법은 통한다 [1, 3].")
        self.assertEqual(errs, [])

    def test_math_tokens_and_variables(self):
        p = para("p1-01", "Let f(x_i) = α·x for each node v, e.g. in the U.S. top-p case, see https://ex.org/a.")
        errs = tc.check_paragraph(p, "각 노드에 대해 f(x_i)를 정의한다. 예를 들어 미국의 top-p 경우, https://ex.org/a 참조.")
        self.assertEqual(len(errs), 2)
        self.assertIn("α·x", errs[0])
        self.assertIn("['v']", errs[1])                                # e.g.·U.S.·top-p의 글자는 변수로 보지 않는다
        ok = "각 노드 v에 대해 f(x_i) = α·x로 둔다. 예를 들어 미국의 top-p 경우, https://ex.org/a 참조."
        self.assertEqual(tc.check_paragraph(p, ok), [])

    def test_missing_untranslated_and_placeholder(self):
        p = para("p2-01", "This sentence has several English words in it.")
        self.assertIn("[누락]", tc.check_paragraph(p, "  ")[0])
        self.assertIn("한글 없음", tc.check_paragraph(p, "This sentence has several English words in it.")[0])
        self.assertIn("그림·수식 문단에만", tc.check_paragraph(p, "[원문 p.2 참조]")[0])

    def test_proper_noun_lines_and_quoted_terms(self):
        # 소속 줄은 영문 그대로 둘 수 있고, 따옴표 낀 용어도 처음 표기로 본다
        p = para("p1-03", "Sample School of Computer Science, University of Nowhere")
        self.assertEqual(tc.check_paragraph(p, "Sample School of Computer Science, University of Nowhere"), [])
        for src in ("Fábio Sample∗ Ian Placeholder∗ AB Studio {fsample,ian.fake}@example.invalid",
                    "2https://example.invalid/inverse-scaling/prize",
                    '[["{human_term}: Ask if we need some bread"], ["{ai_term}: A language model is a model."]]'):
            self.assertEqual(tc.check_paragraph(para("p1-02", src), src), [])
        term = {"en": "two-step approach", "ko": "2단계 접근법", "first": "p1-13"}
        self.assertTrue(tc.first_form_ok("이 글은 ‘2단계’ 접근법(‘two-step’ approach)을 설명한다.",
                                         {"en": "two-step approach", "ko": "‘2단계’ 접근법", "first": "p1-13"}))
        self.assertTrue(tc.first_form_ok("2단계 접근법 (Two-Step Approaches)과", term))
        self.assertFalse(tc.first_form_ok("2단계 접근법은(two-step approach)", term))
        self.assertFalse(tc.first_form_ok("다른 말(two-step approach)", term))
        self.assertIsNotNone(tc.term_re("two-step approach").search("describes the ‘two-step’ approach"))
        self.assertIsNone(tc.term_re("pass").search("the passenger list"))

    def test_chunk_ids_and_format(self):
        paras = [para("p1-01", "One sentence here in English words."), para("p1-02", "Two sentence here in English.")]
        res = tc.check_chunk(paras, {"translations": [{"id": "p1-01", "ko": "한 문장."}, {"id": "p1-01", "ko": "중복."},
                                                      {"id": "p9-01", "ko": "모름."}]}, [])
        msgs = " ".join(res["errors"])
        self.assertIn("같은 ID를 두 번", msgs)
        self.assertIn("p9-01", msgs)
        self.assertIn("번역이 없는 문단: ['p1-02']", msgs)
        self.assertIn("[형식]", tc.check_chunk(paras, ["x"], [])["errors"][0])

    def test_glossary_first_form_conflict_and_consistency(self):
        gl = [{"en": "spaced repetition", "ko": "간격 반복", "first": "p1-01"}]
        paras = [para("p1-01", "Spaced repetition is a method."), para("p1-02", "Spaced repetitions are common.")]
        good = {"translations": [{"id": "p1-01", "ko": "간격 반복(spaced repetition)은 방법이다."},
                                 {"id": "p1-02", "ko": "간격 반복은 흔하다."}]}
        res = tc.check_chunk(paras, good, gl)
        self.assertEqual((res["errors"], res["warnings"]), ([], []))
        bad = json.loads(json.dumps(good))
        bad["translations"][0]["ko"] = "간격 반복은 방법이다."            # 처음 나온 곳에 "한국어(영문)" 없음 → 오류
        self.assertIn("p1-01 [용어집] 'spaced repetition'이(가) 처음 나오는 문단이다", tc.check_chunk(paras, bad, gl)["errors"][0])
        bad = json.loads(json.dumps(good))
        bad["translations"][1]["ko"] = "분산 반복은 흔하다."           # 뒤 등장의 다른 번역어도 경고가 아니라 오류
        self.assertIn("p1-02 [용어집] 'spaced repetition'은(는) 용어집대로 '간격 반복'", tc.check_chunk(paras, bad, gl)["errors"][0])
        later = [para("p2-01", "Spaced repetition again here.", page=2)]
        res = tc.check_chunk(later, {"translations": [{"id": "p2-01", "ko": "분산 반복이 다시 나온다."}],
                                     "glossary": [{"en": "Spaced Repetition", "ko": "분산 반복"}]}, gl)
        self.assertTrue(any("충돌" in e for e in res["errors"]))           # 정한 용어를 다른 말로 다시 정함
        report = tc.consistency(gl, paras + later, {"p1-01": good["translations"][0]["ko"], "p1-02": "간격반복은 흔하다.",
                                                    "p2-01": "다른 말."})
        self.assertEqual((report[0]["occurrences"], report[0]["consistent"], report[0]["misses"], report[0]["first_ok"]),
                         (3, 2, ["p2-01"], True))

    def test_glossary_plan_computes_first_and_drops_aliases_or_missing(self):
        # first는 모델이 아니라 원문에서 계산한다(앞 문단의 등장까지), 일부만 겹치는 별칭은 짧은 쪽을 뺀다
        paras = [para("p2-06", "We provide an AI x-risk analysis [9] of our work."),
                 para("p2-08", 'The goal is to print a answer sheet, ignoring "the answer sheet in quotes".'),
                 para("p3-09", "A detailed description of the building blocks is in the appendix."),
                 para("p4-03", "Success means the output is exactly the answer sheet."),
                 para("p4-06", "F5 Review intervals slow the steps."),
                 para("p4-08", "Using review intervals to avoid more text than necessary."),
                 para("p4-11", "2https://example.invalid/inverse-scaling/prize")]
        data = {"glossary": [{"en": "answer sheet", "ko": "답안지"}, {"en": "building block", "ko": "구성 요소"},
                             {"en": "review interval", "ko": "복습 간격"}, {"en": "AI x-risk", "ko": "AI 실존적 위험"},
                             {"en": "X-Risk Analysis", "ko": "실존적 위험 분석"}, {"en": "inverse scaling", "ko": "역스케일링"},
                             {"en": "fine-tune", "ko": "미세 조정"}]}
        res = tc.check_glossary_plan(data, paras)
        self.assertEqual(res["errors"], [])
        first = {g["en"]: g["first"] for g in res["glossary"]}
        self.assertEqual(first, {"answer sheet": "p2-08", "building block": "p3-09", "review interval": "p4-06",
                                 "X-Risk Analysis": "p2-06"})
        msgs = " ".join(res["warnings"])
        self.assertIn("'AI x-risk'을(를) 뺐다", msgs)                     # 일부만 겹치는 별칭
        self.assertIn("'inverse scaling'이(가) 번역할 원문에 보이지 않아", msgs)   # URL 안의 등장은 세지 않는다
        self.assertIn("'fine-tune'이(가)", msgs)
        occ, _ = tc.term_occurrences(res["glossary"], paras)
        self.assertEqual(occ["answer sheet"]["excluded"]["quote"], 1)    # 인용 문자열 안은 제외로 따로 센다
        self.assertEqual(tc.check_glossary_plan({"glossary": [{"en": "x", "ko": "가"}] * 81}, paras)["errors"][0][:14],
                         "[용어집] 항목이 81개다")
        self.assertIsNotNone(tc.term_re("fine-tune").search("we fine-tuned GPT-3"))       # 활용형
        self.assertIsNotNone(tc.term_re("review strategy").search("adopting review strategies"))
        self.assertIsNone(tc.term_re("pass").search("the passenger list"))

    def test_new_term_already_used_in_earlier_chunk_is_rejected(self):
        # building blocks가 앞 덩어리 p3-09에서 영문 없이 쓰였는데 뒤 덩어리에서 새 용어로 정하면 오류(늦은 병기 방지)
        earlier = {"paras": [para("p3-09", "A description of the building blocks is in Appendix C.", page=3)],
                   "ko": {"p3-09": "구성 요소에 대한 설명은 부록 C에 있다."}}
        paras = [para("p15-01", "C The building blocks of the framework", "heading", 15)]
        res = tc.check_chunk(paras, {"translations": [{"id": "p15-01", "ko": "C 프레임워크의 구성 요소(building blocks)"}],
                                     "glossary": [{"en": "building block", "ko": "구성 요소"}]}, [], earlier)
        self.assertIn("앞 덩어리 p3-09에 이미 나왔다(그 번역: '구성 요소에 대한", res["errors"][0])
        self.assertEqual(res["glossary_new"], [])

    def test_r1_sign_operator_identifier_changes_fail(self):
        # 결정적 재현 3건(모델 없음)
        cases = [("The measured temperature was -5 degrees.", "측정 온도는 5도였다.", "[숫자] 부호가 붙은 수 ['-5']"),
                 ("The formula is x + y = z.", "공식은 x - y = z이다.", "[수식] 연산식 ['x + y = z']"),
                 ("We compare GPT3 with the B2 setting.", "GPT4와 B9 설정을 비교한다.", "[식별자] 영문·숫자 식별자 ['GPT3', 'B2']")]
        for src, ko, msg in cases:
            errs = tc.check_paragraph(para("p1-01", src), ko)
            self.assertTrue(any(msg in e for e in errs), (src, errs))
        oks = [("The measured temperature was -5 degrees.", "측정 온도는 -5도였다."),
               ("The formula is x + y = z.", "공식은 x + y = z이다."),
               ("We compare GPT3 with the B2 setting.", "GPT3과 B2 설정을 비교한다."),
               ("GPT-3-powered apps use sample-model-002 (Tables B3-B5).", "GPT-3 기반 앱은 sample-model-002를 쓴다(표 B3-B5)."),
               ("a rate of 72.4% ± 1.3 (15.2 ± 1.1 vs. 3.4 ± 0.0) in 2020-2022 with GPT-3",
                "72.4% ± 1.3의 비율(15.2 ± 1.1 vs. 3.4 ± 0.0), 2020-2022년, GPT-3"),
               ("the inverse scaling phenomenon2. Values −1 and +3 hold.", "역스케일링 현상2. 값 -1과 +3이 성립한다.")]
        for src, ko in oks:
            self.assertEqual(tc.check_paragraph(para("p1-01", src), ko), [], src)

    def test_f1_compact_expression_and_bare_decimal_sign_fail(self):
        # 재현: 띄우지 않은 식(x+y → x/y)과 앞 0 없는 음수((-.5) → (.5))도 불통과(check_paragraph·check_document)
        cases = [("The expression is x+y.", "수식은 x/y이다.", "[수식] 연산식 ['x+y']"),
                 ("The expression is a+b.", "수식은 a/b이다.", "[수식] 연산식 ['a+b']"),
                 ("The value is (-.5).", "값은 (.5)이다.", "[숫자] 부호가 붙은 수 ['-.5']"),
                 ("The rate is .5 here.", "비율은 5다.", "[숫자] 원문 소수 ['.5']")]
        for src, ko, msg in cases:
            errs = tc.check_paragraph(para("p1-01", src), ko)
            self.assertTrue(any(msg in e for e in errs), (src, errs))
            res = tc.check_document([para("p1-01", src)], {"p1-01": ko}, [], {1: src}, 1)
            self.assertTrue(any(msg in e for e in res["errors"]), (src, res["errors"]))
        oks = [("The expression is x+y.", "수식은 x + y이다."), ("The value is (-.5).", "값은 (-0.5)이다."),
               ("The value is (-.5).", "값은 (−.5)이다."), ("The rate is .5 here.", "비율은 0.5다."),
               ("Use x_i+1 and 2x+1 with t-1 steps.", "x_i+1과 2x+1을 t-1 단계에 쓴다."),
               ("and/or I/O A/B tests on GPT-3 in 2020-2022 (Tables B3-B5, Q1-Q3) with top-p, n-shot, C++, TCP/IP, "
                "x-axis, e-mail, k-NN", "및/또는 I/O A/B 시험, GPT-3, 2020-2022년(표 B3-B5, Q1-Q3), top-p, n-shot, "
                "C++, TCP/IP, x축, 이메일, k-NN"),
               ("cost:.2f and https://a.b/c+d/e", "cost:.2f와 https://a.b/c+d/e")]
        for src, ko in oks:
            self.assertEqual(tc.check_paragraph(para("p1-01", src), ko), [], src)
        self.assertEqual(tc.compact_expressions("w/o s/he y/n n/a and/or 1-2 times B3-B5 2020-2022"), [])
        self.assertEqual(tc.signed_numbers("pages 298–306, GPT-3, x-5, (-2) and = +4"), ["-2", "+4"])

    def test_output_size_and_glossary_limits(self):
        # 원문 36자에 번역 300,000자 같은 부풀린 출력, 덩어리당 새 용어 수 상한
        p = para("p1-01", "Short source sentence in English text.")
        self.assertIn("[형식] 번역(300000자)이 원문", tc.check_paragraph(p, "가" * 300000)[0])
        res = tc.check_chunk([p], {"translations": [{"id": "p1-01", "ko": "짧은 영어 원문 문장."}],
                                   "glossary": [{"en": f"term{i}", "ko": "용어"} for i in range(21)]}, [])
        self.assertIn("새 용어가 21개다", res["errors"][0])

    def test_coverage_detects_dropped_text_and_missing_pages_txt(self):
        self.assertIn("pages.txt가 없어", tc.coverage([para("p1-01", "x")], None, 1)[0][0])   # 불완전은 오류
    def test_coverage_detects_dropped_text(self):
        paras = [para("p1-01", "Alpha beta gamma delta."), para("p2-01", "Only part", page=2)]
        pages = {1: "Alpha beta gamma delta.", 2: "Only part of the second page text was kept here."}
        errs, _ = tc.coverage(paras, pages, 2)
        self.assertEqual(len(errs), 1)
        self.assertIn("p.2", errs[0])
        errs, _ = tc.coverage(paras[:1], {1: "Alpha beta gamma delta.", 2: ""}, 2, empty_pages=[2])
        self.assertEqual(errs, [])
        errs, _ = tc.coverage(paras[:1], {1: "Alpha beta gamma delta.", 2: "x"}, 2)
        self.assertIn("문단이 하나도 없는 쪽: [2]", errs[0])


class FakeTranslator:
    """모의 Claude. 용어집 사전 단계 프롬프트(<glossary> 블록 없음)에는 glossary를 답한다. 덩어리 프롬프트에는 <paragraphs>를 읽어
    "번역: " + 원문으로 답하고(숫자·인용·변수가 그대로 남아 점검 통과), <glossary>의 용어는 first 문단에서 "한국어(영문)", 그 밖에서
    "한국어"로 바꾼다. bad 회차는 첫 숫자 문단의 숫자를 지워 불통과시키고, interrupt 회차는 호출 중 취소(KeyboardInterrupt)처럼 끝난다.
    회차 번호는 용어집 호출을 포함한 전체 호출 순서다."""

    def __init__(self, bad=(), interrupt=None, safety=0, glossary=None):
        self.prompts, self.bad, self.interrupt, self.safety = [], set(bad), interrupt, safety
        self.glossary = glossary if glossary is not None else [{"en": "spaced repetition", "ko": "간격 반복"}]
        self.raw, self.hook = None, None                      # raw: 모든 회차에 돌려줄 응답 글, hook(n): 응답 직전에 부른다

    def reply(self, obj):
        return {"text": json.dumps(obj, ensure_ascii=False), "session_id": "s", "models": ["mock-opus"], "cost_usd": 0.25,
                "duration_ms": 1500, "num_turns": 1, "permission_denials": [],
                "model_usage": {"mock-opus": {"in": 1000, "out": 400}}, "usage": {}, "argv": ["claude"],
                "safety_stops": self.safety}

    def __call__(self, prompt, workdir, log_path, model, timeout, caps=None):
        self.prompts.append(prompt)
        n = len(self.prompts)
        Path(log_path).write_text("mock", encoding="utf-8")
        if self.hook:
            self.hook(n)
        if n == self.interrupt:
            raise KeyboardInterrupt
        if self.raw is not None:
            return self.reply(None) | {"text": self.raw}
        gls = re.findall(r"<glossary>\n(.*?)\n</glossary>", prompt, re.S)
        if not gls:
            return self.reply({"glossary": self.glossary})
        paras = json.loads(re.findall(r"<paragraphs>\n(.*?)\n</paragraphs>", prompt, re.S)[-1])
        out = []
        for p in paras:
            ko = "번역: " + p["text"]
            for g in json.loads(gls[-1]):
                rep = f"{g['ko']}({g['en']})" if g.get("first") == p["id"] else g["ko"]
                ko = re.sub(re.escape(g["en"]), rep, ko, count=1, flags=re.I)
                ko = re.sub(r"(?<![(])" + re.escape(g["en"]), g["ko"], ko, flags=re.I)
            out.append({"id": p["id"], "ko": ko})
        if n in self.bad:
            i = next(i for i, o in enumerate(out) if re.search(r"\d", o["ko"]))
            out[i]["ko"] = re.sub(r"\d", "", out[i]["ko"])
        return self.reply({"translations": out, "glossary": []})


class TranslateRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.t = Path(self.tmp.name)
        self.runs, self.out, cache, papers = t / "runs", t / "out", t / "cache", t / "papers"
        for d in (cache, papers):
            d.mkdir(parents=True)
        make_paper(papers / f"{CK}.pdf")
        self.fake = FakeTranslator()
        patches = [mock.patch.object(pr, k, v) for k, v in
                   (("RUNS", self.runs), ("OUT_RUNS", self.out), ("CACHE", cache), ("PAPERS", papers),
                    ("REGISTRY", t / "no-registry.json"), ("tool_versions", lambda: {}),
                    ("call_claude_bounded", lambda *a, **k: self.fake(*a, **k)))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def main(self, *argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = pr.main(list(argv))
        return code, json.loads(buf.getvalue())

    def state(self, run_id, root=None):
        return json.loads(((root or self.runs) / run_id / "state.json").read_text("utf-8"))

    def test_paths_fit_windows(self):
        import _path
        self.assertEqual(self.main("translate", CK, "--chunk-pages", "1")[0], 0)
        _path.check_windows_lengths(self, self.runs, self.out, CK)

    def test_pass_writes_json_and_md_with_glossary_passed_forward(self):
        code, out = self.main("translate", CK, "--chunk-pages", "1")
        self.assertEqual((code, out["status"], out["chunks"], out["calls"], out["retries"]), (0, "passed", 3, 4, 0))
        rid = out["run_id"]
        self.assertTrue(rid.endswith(f"-{CK}-translate"))
        self.assertEqual(sorted(p.name for p in (self.out / rid).iterdir()), [f"{CK}-ko.json", f"{CK}-ko.md"])
        doc = json.loads((self.out / rid / f"{CK}-ko.json").read_text("utf-8"))
        self.assertEqual((doc["format"], doc["check"], doc["model"], doc["pages"]), ("paper-translation/1", "passed",
                                                                                     "mock-opus", 3))
        kinds = {p["kind"] for p in doc["paragraphs"]}
        self.assertTrue({"heading", "text", "caption", "figure", "references", "furniture"} <= kinds)
        for p in doc["paragraphs"]:
            if p["kind"] in ts.TRANSLATE_KINDS:
                self.assertTrue(p["ko"].startswith("번역: "))
            elif p["kind"] in ts.PLACEHOLDER_KINDS:
                self.assertEqual(p["ko"], f"[원문 p.{p['page']} 참조]")
            else:
                self.assertIsNone(p["ko"])
        g = doc["glossary"][0]
        # first는 원문에서 계산: 제목의 "Spaced Repetition"(대소문자 무시)이 처음 등장
        self.assertEqual((g["en"], g["ko"], g["first"]), ("spaced repetition", "간격 반복", "p1-01"))
        self.assertEqual((g["occurrences"], g["consistent"], g["misses"]), (3, 3, []))
        self.assertEqual(doc["glossary_step"]["terms"], 1)
        # 용어집(first 포함)·앞 문맥이 덩어리 프롬프트로 넘어간다
        self.assertIn('"first": "p1-01"', self.fake.prompts[1].split("<glossary>")[-1].split("</glossary>")[0])
        last1 = [p["id"] for p in doc["paragraphs"] if p["page"] == 1 and p["kind"] in ts.TRANSLATE_KINDS][-1]
        self.assertIn(f'"id": "{last1}"', self.fake.prompts[2].split("<context>")[-1].split("</context>")[0])
        self.assertNotIn("<glossary>\n", self.fake.prompts[0])          # 첫 호출은 문서 전체 용어집 사전 단계
        md = (self.out / rid / f"{CK}-ko.md").read_text("utf-8")
        fm, body = pr.read_note(self.out / rid / f"{CK}-ko.md")
        self.assertEqual((fm["kind"], fm["source_run"], fm["check"]), ("paper-translation", rid, "passed"))
        for s in ("## p.1", "## p.3", "## 용어집", "## 점검 결과", "| spaced repetition | 간격 반복 | p1-01 | 3 | 3 | 0·0·0 |",
                  "\\[원문 p.2 참조\\] _그림·표_", "_참고문헌(번역하지 않음)_"):
            self.assertIn(s, md)
        st = self.state(rid)
        self.assertEqual((st["command"], st["status"], st["translate_plan"]["total"]), ("translate", "passed", 3))
        self.assertEqual([a["chunk"] for a in st["translate_attempts"]], [0, 1, 2, 3])
        self.assertEqual(st["translate_limits"]["max_calls"], 3 * 3 + 3)
        self.assertEqual({o["label"] for o in st["output_files"]}, {"번역 JSON", "번역 노트"})
        self.assertEqual(out["cost_usd"], 1.0)
        pages = self.runs / rid / "src" / CK / "pages.txt"           # 저장본 재점검(CLI)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(tc.main([str(self.out / rid / f"{CK}-ko.json"), "--pages", str(pages)]), 0)
        self.assertTrue(json.loads(buf.getvalue())["pass"])
        buf = io.StringIO()                                          # pages.txt를 못 찾으면 불완전 → 불통과
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(tc.main([str(self.out / rid / f"{CK}-ko.json"), "--pages", str(self.t / "none.txt")]), 1)
        d = json.loads(buf.getvalue())
        self.assertEqual((d["pass"], d["complete"]), (False, False))

    def test_translate_run_is_invisible_to_weekly_paper(self):
        code, out = self.main("translate", CK)
        self.assertEqual(code, 0)
        with mock.patch.object(wp.P, "runs", self.runs):
            self.assertEqual(wp.run_summaries(CK), [])

    def test_failed_check_retries_once_with_errors(self):
        self.fake.bad = {2}                                          # 1 = 용어집, 2 = 덩어리 1의 1회차
        code, out = self.main("translate", CK, "--chunk-pages", "1")
        self.assertEqual((code, out["calls"], out["retries"]), (0, 5, 1))
        retry = self.fake.prompts[2]
        self.assertIn("이전 응답의 점검 오류 (translate_check)", retry)
        self.assertIn("[숫자]", retry)
        self.assertIn("<previous_output>", retry)
        st = self.state(out["run_id"])
        self.assertEqual([(a["chunk"], a["attempt"], a["pass"]) for a in st["translate_attempts"]][:3],
                         [(0, 1, True), (1, 1, False), (1, 2, True)])
        self.assertEqual(st["translate_attempts"][1]["error_kinds"], {"숫자": 1})

    def test_two_failures_stop_without_final_files(self):
        self.fake.bad = {2, 3}
        code, out = self.main("translate", CK, "--chunk-pages", "1")
        self.assertEqual((code, out["status"], out["failure"]["code"], out["failure"]["stage"]),
                         (2, "failed", "check_failed", "chunk-01"))
        files = [p.name for p in (self.out / out["run_id"]).iterdir()]
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].startswith("status-"))
        self.assertEqual(len(self.fake.prompts), 3)

    def test_interrupt_then_resume_runs_only_remaining_chunks(self):
        self.fake.interrupt = 3                                   # 덩어리 2 호출 중 취소(1 = 용어집, 2 = 덩어리 1)
        code, out = self.main("translate", CK, "--chunk-pages", "1")
        self.assertEqual((code, out["status"], out["failure"]["stage"]), (2, "interrupted", "chunk-02"))
        rid = out["run_id"]
        st = self.state(rid)
        self.assertEqual((st["stages"]["glossary"]["status"], st["stages"]["chunk-01"]["status"],
                          st["stages"]["chunk-02"]["status"]), ("done", "done", "interrupted"))
        stopped = st["translate_attempts"][-1]
        self.assertEqual((stopped["chunk"], stopped["pass"], stopped["cost_unknown"], stopped["stopped"]),
                         (2, None, True, "interrupted"))
        status = next((self.out / rid).glob("status-*.md")).read_text("utf-8")
        self.assertIn("끝난 덩어리: 1/3 (용어집 사전 단계 끝남)", status)
        self.fake.interrupt = None
        before = len(self.fake.prompts)
        code, out = self.main("resume", rid)
        self.assertEqual((code, out["status"]), (0, "passed"))
        resumed = self.fake.prompts[before:]
        self.assertEqual(len(resumed), 2)                         # 덩어리 2·3만 다시 부른다(용어집·덩어리 1은 건너뜀)
        self.assertTrue(all('"id": "p1-' not in p.split("<paragraphs>")[-1] for p in resumed))
        self.assertIn('"en": "spaced repetition"', resumed[0].split("<glossary>")[-1])   # 끝난 단계의 용어집을 넘긴다
        self.assertEqual((out["calls"], out["stopped"], out["cost_unknown"]), (5, 1, 1))
        code, out2 = self.main("resume", rid)
        self.assertEqual((code, out2["status"]), (0, "passed"))
        self.assertEqual(len(self.fake.prompts), before + 2)       # 끝난 run은 다시 하지 않는다

    def test_runs_dir_keeps_trial_runs_out_of_shared_folders(self):
        trial_runs, trial_out = self.t / "trial" / "runs", self.t / "trial" / "out"
        self.fake.interrupt = 2
        code, out = self.main("translate", CK, "--runs-dir", str(trial_runs), "--out-dir", str(trial_out))
        self.assertEqual(code, 2)
        rid = out["run_id"]
        self.assertTrue((trial_runs / rid / "state.json").is_file())
        self.assertFalse(self.runs.exists())                      # 공용 기록 위치(여기서는 대역)에 아무것도 쓰지 않았다
        self.assertFalse(self.out.exists())
        status = next((trial_out / rid).glob("status-*.md")).read_text("utf-8")
        self.assertIn(pr.run_hint("resume", rid, "--runs-dir", trial_runs.resolve()), status)     # Windows는 cmd.exe 인용(작은따옴표 아님)
        with self.assertRaises(SystemExit):
            self.main("resume", rid)                              # 기본 위치에는 없다
        self.fake.interrupt = None
        code, out = self.main("resume", rid, "--runs-dir", str(trial_runs))
        self.assertEqual((code, out["status"]), (0, "passed"))
        self.assertTrue((trial_out / rid / f"{CK}-ko.json").is_file())
        self.assertFalse(self.runs.exists() or self.out.exists())

    def test_status_resume_command_is_quoted_for_the_users_shell(self):
        """회귀(CI 46882527004): 시험 기록 폴더의 '이어 하기' 명령도 run_hint로 만든다. Windows에서 shlex.quote의 작은따옴표는
        cmd.exe가 벗기지 않아 경로가 틀어진다(공백이 든 폴더면 macOS에서도 두 꼴이 갈린다)."""
        import subprocess
        trial_runs, trial_out = self.t / "시험 기록" / "runs", self.t / "시험 기록" / "out"
        self.fake.interrupt = 2
        cmd_hint = lambda *w: subprocess.list2cmdline(["paper-run.bat", *map(str, w)])     # noqa: E731  Windows의 run_hint 꼴
        with mock.patch.object(pr, "run_hint", cmd_hint):
            code, out = self.main("translate", CK, "--runs-dir", str(trial_runs), "--out-dir", str(trial_out))
        self.assertEqual(code, 2)
        status = next((trial_out / out["run_id"]).glob("status-*.md")).read_text("utf-8")
        self.assertIn(f"`{cmd_hint('resume', out['run_id'], '--runs-dir', trial_runs.resolve())}`", status)

    def test_runs_dir_rules(self):
        with self.assertRaises(SystemExit) as e:
            self.main("translate", CK, "--runs-dir", str(self.t / "only-runs"))
        self.assertIn("함께", str(e.exception))
        with self.assertRaises(SystemExit):
            self.main("translate", CK, "--chunk-pages", "0")
        other = self.t / "other-runs" / "20261126-000000-x-explain"
        other.mkdir(parents=True)
        (other / "state.json").write_text(json.dumps({"run_id": other.name, "command": "explain", "status": "failed",
                                                      "out_dir": str(self.t / "o" / other.name)}), encoding="utf-8")
        with self.assertRaises(SystemExit) as e:
            self.main("resume", other.name, "--runs-dir", str(other.parent))
        self.assertIn("translate run에만", str(e.exception))
        with self.assertRaises(SystemExit):
            self.main("resume", "../x", "--runs-dir", str(other.parent))

    def test_safety_stop_is_recorded_and_not_retried(self):
        # 안전 분류기 중단 회차도 호출·상태·시간·비용을 남기고 다시 부르지 않는다
        self.fake.safety = 1
        code, out = self.main("translate", CK)
        self.assertEqual((code, out["failure"]["code"]), (2, "model_safety_stop"))
        self.assertEqual(len(self.fake.prompts), 1)
        a = self.state(out["run_id"])["translate_attempts"]
        self.assertEqual(len(a), 1)
        self.assertEqual((a[0]["chunk"], a[0]["stopped"], a[0]["pass"], a[0]["cost_usd"], a[0]["cost_unknown"],
                          a[0]["model_seconds"], a[0]["safety_stops"]), (0, "model_safety_stop", None, 0.25, False, 1.5, 1))
        self.assertIn("호출 1회, 확인된 비용 $0.25", next((self.out / out["run_id"]).glob("status-*.md")).read_text("utf-8"))

    def test_unreadable_reply_is_recorded_and_max_calls_holds_across_resume(self):
        #  재현: 5,000자리 정수가 든 응답(Python 정수 변환 제한 ValueError) → 형식 오류로 기록, --max-calls 1이면
        # 최초 실행 1회 뒤 resume 두 번에도 더 부르지 않는다(이전: 호출 3회·기록 0회). 정수 변환 제한은 끄지 않는다.
        self.fake.raw = '{"glossary": [], "extra": ' + "9" * 5000 + "}"
        code, out = self.main("translate", CK, "--max-calls", "1")
        self.assertEqual((code, out["failure"]["code"]), (2, "budget_exceeded"))
        rid = out["run_id"]
        for _ in range(2):
            code, out = self.main("resume", rid)
            self.assertEqual((code, out["failure"]["code"]), (2, "budget_exceeded"))
        self.assertEqual(len(self.fake.prompts), 1)
        a = self.state(rid)["translate_attempts"]
        self.assertEqual([(x["chunk"], x["pass"], x["cost_usd"], x["stopped"]) for x in a], [(0, False, 0.25, None)])
        chk = json.loads((self.runs / rid / a[0]["check"]).read_text("utf-8"))
        self.assertIn("JSON 값을 읽지 못함(ValueError", chk["errors"][0])
        self.assertEqual(sys.get_int_max_str_digits(), 4300)

    def test_unexpected_error_after_reply_is_recorded_and_counted(self):
        # 응답을 받은 뒤 점검·저장 단계에서 예상하지 못한 예외가 나도 그 회차(비용 포함)를 남기고, resume의 호출 상한이 유지된다
        with mock.patch.object(tc, "check_glossary_plan", side_effect=RuntimeError("boom")):
            code, out = self.main("translate", CK, "--max-calls", "2")
            self.assertEqual((code, out["failure"]["code"]), (2, "internal_error"))
            rid = out["run_id"]
            code, out = self.main("resume", rid)
            self.assertEqual((code, out["failure"]["code"]), (2, "internal_error"))
            code, out = self.main("resume", rid)
            self.assertEqual((code, out["failure"]["code"]), (2, "budget_exceeded"))
        self.assertEqual(len(self.fake.prompts), 2)
        a = self.state(rid)["translate_attempts"]
        self.assertEqual([(x["stopped"], x["cost_usd"], x["cost_unknown"]) for x in a],
                         [("error:RuntimeError", 0.25, False)] * 2)

    @unittest.skipIf(sys.platform == "win32", "폴더 권한(chmod)으로 쓰기를 막는 재현은 POSIX만 된다")
    def test_raw_save_failure_is_recorded(self):
        # raw 저장 실패(여기서는 raw 폴더를 쓰기 금지로 바꿈)도 받은 응답의 비용과 함께 회차로 남긴다
        locked = []

        def hook(n):
            raw = next(self.runs.iterdir()) / "raw"
            raw.mkdir(exist_ok=True)
            raw.chmod(0o500)                                      # 쓰기 금지 → raw 저장 실패
            locked.append(raw)
        self.fake.hook = hook
        try:
            code, out = self.main("translate", CK)
        finally:
            for d in locked:
                d.chmod(0o700)
        self.assertEqual((code, out["failure"]["code"]), (2, "internal_error"))
        a = self.state(out["run_id"])["translate_attempts"]
        self.assertEqual(len(a), 1)
        self.assertTrue(a[0]["stopped"].startswith("error:"), a[0])
        self.assertEqual((a[0]["cost_usd"], a[0]["model_seconds"]), (0.25, 1.5))

    def test_reservation_before_call_survives_hard_kill(self):
        # 호출 직전에 pending 회차를 state.json에 먼저 쓴다. 호출 중 강제 종료(SIGKILL)를 그 순간의 state로 되돌려 흉내 내면,
        # 다음 실행은 그 회차를 lost(호출·비용 미확인)로 세고 --max-calls를 넘겨 부르지 않는다
        seen = {}

        def hook(n):
            run_dir = next(self.runs.iterdir())
            seen["state"] = (run_dir / "state.json").read_text("utf-8")
            seen["dir"] = run_dir
            raise KeyboardInterrupt
        self.fake.hook = hook
        code, out = self.main("translate", CK, "--max-calls", "1")
        self.assertEqual(code, 2)
        snap = json.loads(seen["state"])
        self.assertEqual([(a["chunk"], a["stopped"], a["cost_unknown"]) for a in snap["translate_attempts"]],
                         [(0, "pending", True)])
        (seen["dir"] / "state.json").write_text(seen["state"], encoding="utf-8")    # 강제 종료 시점의 state만 남은 것으로
        self.fake.hook = None
        code, out = self.main("resume", out["run_id"])
        self.assertEqual((code, out["failure"]["code"]), (2, "budget_exceeded"))
        self.assertEqual(len(self.fake.prompts), 1)
        a = self.state(out["run_id"])["translate_attempts"]
        self.assertEqual([(x["stopped"], x["cost_unknown"]) for x in a], [("lost", True)])
        status = sorted((self.out / out["run_id"]).glob("status-*.md"))[-1].read_text("utf-8")
        self.assertIn("호출 중 강제 종료로 결과를 모르는 회차 1회", status)

    def test_resume_of_old_run_rechecks_input_limits(self):
        # 상한 기록이 없는 이전 run(완료 segment 재사용)도 resume에서 현재 기본 상한으로 다시 검사한다
        self.fake.interrupt = 1
        code, out = self.main("translate", CK, "--chunk-pages", "1")
        rid = out["run_id"]
        st = self.state(rid)
        st.pop("translate_limits")
        (self.runs / rid / "state.json").write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
        self.fake.interrupt = None
        with mock.patch.dict(pr.TRANSLATE_LIMITS, {"max_pages": 2}):
            code, out = self.main("resume", rid)
        self.assertEqual((code, out["failure"]["code"]), (2, "limit_exceeded"))
        self.assertIn("쪽 수 3 > 상한 2", out["failure"]["detail"])
        self.assertEqual(len(self.fake.prompts), 1)                # resume은 모델을 부르지 않았다
        st = self.state(rid)
        self.assertEqual(st["translate_limits"]["max_pages"], 2)   # 현재 기본값을 정해 저장했다
        self.assertEqual(len(st["translate_attempts"]), 1)         # 앞 회차 기록은 그대로

    def test_status_report_escapes_untrusted_text(self):
        # 실패 상태 보고(status-*.md)의 사유에 든 모델 글도 -ko.md처럼 이스케이프한다
        self.fake.glossary = [{"en": "![x](https://e.invalid/x) <img src=y>", "ko": "용어", "aliases": [1]}]
        code, out = self.main("translate", CK)
        self.assertEqual((code, out["failure"]["code"]), (2, "check_failed"))
        text = next((self.out / out["run_id"]).glob("status-*.md")).read_text("utf-8")
        self.assertIn("aliases", text)
        self.assertNotIn("![x](", text)
        self.assertNotIn("<img", text)
        self.assertIn("\\!\\[x\\]", text)

    def test_limits_refuse_before_any_model_call(self):
        # 쪽·글자·덩어리 상한을 넘으면 모델을 부르지 않고 거절
        for flags, word in ((["--max-pages", "2"], "쪽 수 3 > 상한 2"), ([], "번역할 글자"),
                            (["--max-chunks", "2", "--chunk-pages", "1"], "덩어리 3개 > 상한 2")):
            with mock.patch.dict(pr.TRANSLATE_LIMITS, {"max_chars": 100} if not flags else {}):   # 시험 논문은 1000자 미만
                code, out = self.main("translate", CK, *flags)
            self.assertEqual((code, out["failure"]["code"]), (2, "limit_exceeded"), flags)
            self.assertIn(word, out["failure"]["detail"])
            time.sleep(1.05)                                         # run-id는 초 단위
        self.assertEqual(len(self.fake.prompts), 0)                  # 모델을 한 번도 부르지 않았다
        with self.assertRaises(SystemExit):
            self.main("translate", CK, "--max-cost-usd", "0")

    def test_budget_is_kept_across_resume(self):
        self.fake.interrupt = 3
        code, out = self.main("translate", CK, "--chunk-pages", "1", "--max-calls", "3")
        self.assertEqual(code, 2)
        self.fake.interrupt = None
        code, out = self.main("resume", out["run_id"])                # 3회를 이미 썼으므로 resume도 부르지 않고 멈춘다
        self.assertEqual((code, out["failure"]["code"]), (2, "budget_exceeded"))
        self.assertEqual(len(self.fake.prompts), 3)
        self.assertEqual(out["limits"]["max_calls"], 3)
        self.fake.prompts.clear()
        time.sleep(1.05)
        code, out = self.main("translate", CK, "--chunk-pages", "1", "--max-cost-usd", "0.3")  # 비용 상한: 용어집($0.25) 뒤 덩어리 1($0.25) → $0.5 ≥ 0.3
        self.assertEqual((code, out["failure"]["code"]), (2, "budget_exceeded"))
        self.assertEqual(len(self.fake.prompts), 2)

    def test_markdown_escapes_untrusted_text(self):
        # 원문·번역·용어집·경고의 이미지·링크·HTML이 활성 문법으로 남지 않는다
        doc = {"citekey": CK, "title": "T <b>x</b>", "pdf": "p.pdf", "pages": 1, "model": "m", "created": "2026-11-26",
               "run_id": "r",
               "paragraphs": [{"id": "p1-01", "page": 1, "pages": [1], "kind": "text",
                               "src": "![beacon](https://example.invalid/pixel) <script>x</script> [l](javascript:x)",
                               "ko": "![b](https://example.invalid/p) <img src=x onerror=y> *강조* | 표 # 제목"},
                              {"id": "p1-02", "page": 1, "pages": [1], "kind": "heading", "src": "# H", "ko": "- 목록 <i>"}],
               "glossary": [{"en": '<img src="https://example.invalid/gloss">', "ko": "용어", "aliases": [], "first": "p1-01",
                             "occurrences": 1, "consistent": 1, "excluded": {}}],
               "glossary_step": {}, "chunks": [], "chunk_rule": {"max_chars": 1, "max_pages": 1},
               "totals": {"calls": 0, "retries": 0, "stopped": 0, "cost_usd": 0, "cost_unknown": 0}, "limits": {},
               "reading_order": {"two_column_pages": [], "reordered_pages": []},
               "check_report": {"warnings": ["경고 ![w](https://example.invalid/w) <a href=x>"],
                                "stats": {"translated": 1, "paragraphs": 2, "kinds": {}, "glossary_terms": 1,
                                          "glossary_occurrences": 0, "glossary_consistent": 0,
                                          "glossary_excluded": {"url": 0, "quote": 0, "masked": 0}}}}
        md = pr.render_translation_md(doc)
        body = md.split("---\n", 2)[2]
        self.assertNotRegex(body, r"(?<!\\)!\[")                    # 이미지 문법 없음
        self.assertNotRegex(body, r"(?<!\\)\]\(")                   # 링크 문법 없음
        self.assertNotRegex(body, r"<(?:img|script|a|b|i)\b")         # raw HTML 없음
        self.assertIn("&lt;img src=\"https://example.invalid/gloss\"&gt;", body)
        self.assertIn("### \\- 목록 &lt;i&gt;", body)
        self.assertIn("\\*강조\\* \\| 표 \\# 제목", body)


class BoundedCallTest(unittest.TestCase):
    """번역 호출의 stdout·stderr·로그 크기 상한(이 컴퓨터의 python 하위 프로세스로 시험, 네트워크 없음)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def run_py(self, code, max_out=100_000, max_err=1_000):
        log = self.t / "call.log"
        return log, (lambda: pr.run_cmd_bounded([sys.executable, "-c", code], self.t, "입력", log, 30, max_out, max_err))

    def test_large_stdout_is_cut_and_stopped(self):
        log, call = self.run_py("import sys; sys.stdout.write('x' * 2_000_000); sys.stdout.flush()")
        with self.assertRaises(pr.StageError) as e:
            call()
        self.assertEqual(e.exception.code, "output_too_large")
        text = log.read_text("utf-8")
        self.assertLess(len(text.encode("utf-8")), 110_000)        # 2MB를 받지 않고 상한 100,000바이트 + 머리말만 남긴다
        self.assertIn("잘림:", text)
        self.assertIn("100000바이트만 받아 남김", text)

    def test_large_stderr_is_cut_and_stopped(self):
        log, call = self.run_py("import sys; sys.stderr.write('e' * 50_000); sys.stderr.flush()")
        with self.assertRaises(pr.StageError) as e:
            call()
        self.assertEqual(e.exception.code, "output_too_large")
        self.assertLess(len(log.read_text("utf-8").encode("utf-8")), 5_000)

    def test_small_output_passes_with_stdin(self):
        log, call = self.run_py("import sys; d = sys.stdin.read(); print(len(d.encode())); print('ok', file=sys.stderr)")
        rc, out, err = call()
        self.assertEqual((rc, out.strip(), err.strip()), (0, "6", "ok"))   # "입력" = 6바이트
        self.assertNotIn("잘림", log.read_text("utf-8"))

    def test_envelope_with_huge_integer_is_a_call_failure(self):
        out = '{"type": "result", "subtype": "success", "result": "x", "total_cost_usd": ' + "9" * 5000 + "}"
        with mock.patch.object(pr, "run_cmd_bounded", return_value=(0, out, "")):
            with self.assertRaises(pr.StageError) as e:
                pr.call_claude_bounded("p", self.t, self.t / "l.log", "m", 10)
        self.assertEqual(e.exception.code, "model_call_failed")
        self.assertIn("ValueError", e.exception.detail)


def _alive(pid):
    """살아 있는(좀비 아닌) 프로세스인가."""
    import os
    import subprocess
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    r = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return bool(r.stdout.strip()) and not r.stdout.strip().startswith("Z")


@unittest.skipIf(sys.platform == "win32", "자손 회수 재현은 POSIX 프로세스 그룹(killpg·SIGALRM)으로 한다. Windows는 Job으로 끝낸다(test_paper_os WindowsTreeTests)")
class ReapDescendantsTest(unittest.TestCase):
    """출력 상한·시간 초과·취소로 CLI를 끝낼 때 자손까지 회수한다. 이 컴퓨터의 python 하위 프로세스로 재현한다
    (네트워크·모델 없음). 자손 PID는 리더가 파일에 적고, 시험이 끝나면 남은 것이 있어도 그 PID만 정리한다."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.pids = []
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        import os
        import signal
        for pid in self.pids:
            if _alive(pid):
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

    def leader(self, child_new_session=False, then="flood"):
        """자손 하나(60초 잠, stdout·stderr 상속)를 만들고 그 PID를 파일에 적은 뒤 then(flood: 2MB 출력 / sleep: 잠)."""
        pidfile = self.t / "child.pid"
        code = (
            "import subprocess, sys, time\n"
            f"c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], start_new_session={child_new_session})\n"
            f"open({str(pidfile)!r}, 'w').write(str(c.pid))\n"
            + ("sys.stdout.write('x' * 2_000_000); sys.stdout.flush()\n" if then == "flood" else "")
            + "time.sleep(60)\n")
        return [sys.executable, "-c", code], pidfile

    def child_pid(self, pidfile):
        pid = int(pidfile.read_text())
        self.pids.append(pid)
        return pid

    def wait_gone(self, pid, sec=5.0):
        end = time.monotonic() + sec
        while time.monotonic() < end and _alive(pid):
            time.sleep(0.05)
        return not _alive(pid)

    def test_overflow_reaps_same_group_descendant(self):
        argv, pidfile = self.leader()                                 # 보안 보고서 재현: 같은 그룹 자손이 파이프를 상속
        log = self.t / "call.log"
        t0 = time.monotonic()
        with self.assertRaises(pr.StageError) as e:
            pr.run_cmd_bounded(argv, self.t, "", log, 30, 100_000, 1_000)
        took = time.monotonic() - t0
        self.assertEqual(e.exception.code, "output_too_large")
        child = self.child_pid(pidfile)
        self.assertTrue(self.wait_gone(child), "자손이 남음")
        self.assertLess(took, 8.0)                                    # 이전: 읽기 스레드 join 2번 ≈ 10.1초
        text = log.read_text("utf-8")
        self.assertIn("자손 회수: 그룹 SIGKILL 보냄", text)
        self.assertIn("남은 프로세스 없음", text)
        self.assertNotIn("읽기 스레드가 끝나지 않음", text)

    def test_overflow_reaps_descendant_that_left_the_group(self):
        argv, pidfile = self.leader(child_new_session=True)            # setsid 자손: 기록한 신원이 같을 때만 끝낸다
        with self.assertRaises(pr.StageError):
            pr.run_cmd_bounded(argv, self.t, "", self.t / "call.log", 30, 100_000, 1_000)
        self.assertTrue(self.wait_gone(self.child_pid(pidfile)))
        self.assertIn("기록한 자손 1개", (self.t / "call.log").read_text("utf-8"))

    def test_timeout_reaps_descendants(self):
        argv, pidfile = self.leader(then="sleep")
        with self.assertRaises(pr.StageError) as e:
            pr.run_cmd_bounded(argv, self.t, "", self.t / "call.log", 2, 100_000, 1_000)
        self.assertEqual(e.exception.code, "model_timeout")
        self.assertTrue(self.wait_gone(self.child_pid(pidfile)))

    def test_cancel_reaps_descendants(self):
        import signal
        argv, pidfile = self.leader(then="sleep")

        def interrupt(*_):
            raise KeyboardInterrupt
        old = signal.signal(signal.SIGALRM, interrupt)               # paper_run의 SIGTERM → KeyboardInterrupt 흉내
        self.addCleanup(signal.signal, signal.SIGALRM, old)
        signal.setitimer(signal.ITIMER_REAL, 1.5)
        try:
            with self.assertRaises(KeyboardInterrupt):
                pr.run_cmd_bounded(argv, self.t, "", self.t / "call.log", 30, 100_000, 1_000)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
        self.assertTrue(self.wait_gone(self.child_pid(pidfile)))

    def test_unrelated_process_is_not_signalled(self):
        import subprocess
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        argv, pidfile = self.leader()
        with self.assertRaises(pr.StageError):
            pr.run_cmd_bounded(argv, self.t, "", self.t / "call.log", 30, 100_000, 1_000)
        self.child_pid(pidfile)
        self.assertIsNone(other.poll())                                # 무관한 프로세스는 그대로
        self.assertTrue(_alive(other.pid))

    def test_small_output_has_no_reap_note(self):
        rc, out, _ = pr.run_cmd_bounded([sys.executable, "-c", "print('ok')"], self.t, "", self.t / "call.log", 30,
                                        100_000, 1_000)
        self.assertEqual((rc, out.strip()), (0, "ok"))
        self.assertNotIn("자손 회수", (self.t / "call.log").read_text("utf-8"))

    # ---- 신원 확인 규칙(가짜 ps, 신호는 기록만) ----
    def fake_ps(self, *tables):
        seq = list(tables)
        return lambda: seq.pop(0) if len(seq) > 1 else seq[0]

    def reap(self, p, ps):
        import os
        sent = []
        with mock.patch.object(os, "kill", side_effect=lambda pid, sig: sent.append(("kill", pid, sig))), \
                mock.patch.object(os, "killpg", side_effect=lambda pid, sig: sent.append(("killpg", pid, sig))):
            r = pr._reap_cli_tree(p, grace=0.3, ps=ps)
        return r, sent

    def test_mismatched_descendant_is_reported_not_killed(self):
        import signal
        L, D = 424242, 424243
        first = {L: (1, L, "Thu Nov 26 10:00:00 2026", "claude -p"), D: (L, 777, "Thu Nov 26 10:00:01 2026", "node x")}
        later = {D: (1, 777, "Thu Nov 26 10:05:00 2026", "unrelated")}      # 같은 PID, 다른 시작 시각 = 재사용
        p = mock.Mock(pid=L, returncode=None)
        r, sent = self.reap(p, self.fake_ps(first, later))
        self.assertIn(("killpg", L, signal.SIGKILL), sent)                 # 회수 전 리더 = 우리 자식: 그룹에 보냄
        self.assertFalse([x for x in sent if x[1] == D])                   # 신원 불일치 자손에는 신호 없음
        self.assertEqual(r["remaining"], [D])
        self.assertIn("신원 불일치", r["mismatched"][0]["reason"])
        p.wait.assert_called()

    def test_reaped_leader_with_reused_pid_is_not_signalled(self):
        L = 424242
        reused = {L: (1, L, "Thu Nov 26 11:00:00 2026", "other program"), 424250: (L, L, "Thu Nov 26 11:00:01 2026", "x")}
        r, sent = self.reap(mock.Mock(pid=L, returncode=0), self.fake_ps(reused))
        self.assertEqual(sent, [])
        self.assertEqual(sorted(r["remaining"]), [L, 424250])
        self.assertIn("재사용", r["mismatched"][0]["reason"])

    def test_reaped_leader_group_members_are_killed_when_pid_is_free(self):
        import signal
        L, M = 424242, 424251
        r, sent = self.reap(mock.Mock(pid=L, returncode=0), self.fake_ps({M: (1, L, "Thu Nov 26 11:00:01 2026", "x")}, {}))
        self.assertIn(("killpg", L, signal.SIGKILL), sent)
        self.assertEqual(r["remaining"], [])

    def test_ps_failure_after_reap_sends_nothing(self):
        r, sent = self.reap(mock.Mock(pid=424242, returncode=0), lambda: None)
        self.assertEqual(sent, [])
        self.assertFalse(r["ps_ok"])
        self.assertIn("ps 실패", pr._reap_note(r))


class JoinLinesTest(unittest.TestCase):
    def test_join_lines_keeps_identifier_hyphen(self):
        self.assertEqual(ts.join_lines(["as a default parameter: default-", "set, default-list-to-table"],
                                       frozenset({"default-set"})), "as a default parameter: default-set, default-list-to-table")
        self.assertEqual(ts.join_lines(["the default-list-", "to-table prompt"]), "the default-list-to-table prompt")
        self.assertEqual(ts.join_lines(["research pa-", "pers"]), "research papers")


if __name__ == "__main__":
    unittest.main()
