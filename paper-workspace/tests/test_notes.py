"""태그 파싱·변환, frontmatter 읽기, 절 나누기, 노트 렌더링."""
import re
import unittest

import helpers  # noqa: F401  (경로 준비)
from app import notes
from app.config import PROJECT

DEMO_NOTE = PROJECT / "tests" / "fixtures" / "demo" / "outputs" / "20261125-000000-demo2026math-explain" / \
    "demo2026math-explain.md"


class TagParseTests(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(notes.tag_kind("[사실-p.12]"), ("fact", 12))
        self.assertEqual(notes.tag_kind("[해석]"), ("interp", None))
        self.assertEqual(notes.tag_kind("[배경]"), ("bg", None))

    def test_non_canonical_forms_are_not_tags(self):
        for t in ("[사실]", "[사실-p.3-4]", "[사실 p.3]", "[p.3]", "[쪽 3]", "[추정]", "[사실-p.]", "[해석 ]", "[사실-P.3]"):
            self.assertIsNone(notes.tag_kind(t), t)

    def test_find_multiple_and_adjacent(self):
        tags = notes.find_tags("문장이다 [사실-p.3][사실-p.4]. 해석이다 [해석]. 배경 [배경]")
        self.assertEqual([(t["kind"], t["page"]) for t in tags],
                         [("fact", 3), ("fact", 4), ("interp", None), ("bg", None)])

    def test_stats_ignore_code_and_math(self):
        """코드·수식 안의 태그 모양은 칩이 아니므로 통계·범위 경고에 넣지 않는다."""
        s = notes.tag_stats("형식 `[사실-p.99]` 예시 [해석]. 식 $[사실-p.98]$ 이다 [사실-p.1].", pages=2)
        self.assertEqual((s["fact"], s["interp"]), (1, 1))
        self.assertEqual(s["out_of_range"], [])

    def test_stats_and_out_of_range(self):
        s = notes.tag_stats("a [사실-p.1] b [사실-p.3] c [사실-p.1] d [해석] e [배경]", pages=2)
        self.assertEqual((s["fact"], s["interp"], s["bg"]), (3, 1, 1))
        self.assertEqual(s["fact_pages"], [1, 3])
        self.assertEqual(s["out_of_range"], [3])
        self.assertEqual(notes.tag_stats("[사실-p.0]")["out_of_range"], [0])
        self.assertEqual(notes.tag_stats("[사실-p.99]", pages=None)["out_of_range"], [])

    def test_regex_matches_pipeline_contract(self):
        """paper-pipeline explain_check.TAG_RE와 같은 식인지(계약이 바뀌면 이 시험이 알려 준다). 파일은 읽기만."""
        src = PROJECT.parent / "paper-pipeline" / "scripts" / "explain_check.py"
        if not src.is_file():
            self.skipTest("paper-pipeline 없음")
        m = re.search(r'^TAG_RE = re\.compile\(r"(.+?)"\)', src.read_text(encoding="utf-8"), re.M)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1), notes.TAG_RE.pattern)


class RenderTests(unittest.TestCase):
    def r(self, text, pages=2):
        return notes.render_markdown(text, pages)

    def test_fact_chip(self):
        h = self.r("문장이다 [사실-p.2].")
        self.assertIn('<button type="button" class="ptag ptag-fact" data-page="2"', h)
        self.assertIn("p.2</button>", h)
        self.assertNotIn("[사실-p.2]", h)

    def test_out_of_range_chip_marked(self):
        h = self.r("문장이다 [사실-p.5].", pages=2)
        self.assertIn('class="ptag ptag-fact ptag-bad" data-page="5"', h)

    def test_interp_and_background_look_different(self):
        h = self.r("풀이다 [해석]. 지식이다 [배경].")
        self.assertIn('<span class="ptag ptag-interp"', h)
        self.assertIn('<span class="ptag ptag-bg"', h)
        self.assertNotIn("<button", h)

    def test_sentence_spans(self):
        h = self.r("- 사실 문장 [사실-p.1]. 해석 문장 [해석].")       # 목록 항목은 나누지 않는다
        self.assertIn('<span class="sent sent-fact">사실 문장 </span>', h)
        self.assertIn('. <span class="sent sent-interp">해석 문장 </span>', h)   # 앞 문장의 마침표는 감싸지 않음
        h = self.r("사실 문장 [사실-p.1]. 해석 문장 [해석].")         # 문단은 종류가 바뀌는 곳에서 화면 문단을 나눈다(마침표만 남은 조각은 뺀다)
        self.assertRegex(h, r'^<p><span class="sent sent-fact">사실 문장 </span><button [^>]+>p\.1</button></p>\n'
                            r'<p><span class="sent sent-interp">해석 문장 </span><span class="ptag ptag-interp"[^>]*>AI 해석</span></p>\n$')

    def test_unbalanced_segment_not_wrapped(self):
        h = self.r("**굵게 [사실-p.1] 안** 뒤 [해석]")
        self.assertNotIn("sent-fact", h)
        self.assertIn("<strong>", h)

    def test_adjacent_tags_two_chips(self):
        h = self.r("두 쪽에 걸친 사실 [사실-p.1][사실-p.2].")
        self.assertEqual(h.count("ptag-fact"), 2)

    def test_table_row_kind(self):
        h = self.r("| a | 태그 |\n|---|---|\n| x | [사실-p.1] |\n| y | [해석] |\n| z | [배경] |")
        self.assertIn('<tr class="row-fact">', h)
        self.assertIn('<tr class="row-interp">', h)
        self.assertIn('<tr class="row-bg">', h)
        self.assertIn("<table>", h)

    def test_code_span_left_alone(self):
        h = self.r("형식 예시 `[사실-p.1]` [해석]")
        self.assertIn("<code>[사실-p.1]</code>", h)

    def test_raw_html_escaped_and_no_images_or_js_links(self):
        h = self.r('<script>alert(1)</script> ![x](https://example.org/x.png) [a](javascript:alert(1)) [b](https://example.org)')
        self.assertIn("&lt;script&gt;", h)
        self.assertNotIn("<script", h)
        self.assertNotIn("<img", h)
        self.assertNotIn('href="javascript:', h)
        self.assertIn('href="https://example.org" target="_blank" rel="noopener noreferrer"', h)

    def test_math_inline_and_block(self):
        h = self.r("손실 $L = \\sum_i x_i^2$ 이다 [사실-p.1].\n\n$$\nE = mc^2\n$$\n\n$$ a_b $$")
        self.assertIn('<span class="math inline">L = \\sum_i x_i^2</span>', h)
        self.assertIn('<div class="math block">\nE = mc^2\n</div>', h)
        self.assertIn('<div class="math block">\na_b\n</div>', h)

    def test_math_content_escaped(self):
        h = self.r("$a < b$ 이다 [해석].")
        self.assertIn('<span class="math inline">a &lt; b</span>', h)

    def test_prices_are_not_math(self):
        h = self.r("비용은 between $5 and $10 이다 [해석].")
        self.assertNotIn("math", h)
        self.assertIn("$5 and $10", h)

    def test_callout(self):
        h = self.r("> [!info] 자동 해설이다. [배경]은 출처 없음.")
        self.assertIn('<blockquote class="callout callout-info">', h)
        self.assertNotIn("[!info]", h)
        self.assertNotIn("sent-bg", h)                     # 안내문 안은 문장 구분을 하지 않는다
        self.assertIn("ptag-bg", h)


class FrontmatterTests(unittest.TestCase):
    def test_valid(self):
        fm, body, err = notes.read_frontmatter(helpers.note_text("k2026a", "20261125-000000-k2026a-explain",
                                                                 "papers/k2026a.pdf"))
        self.assertIsNone(err)
        self.assertEqual(fm["citekey"], "k2026a")
        self.assertEqual(fm["pages"], 2)
        self.assertEqual(fm["created"], "2026-11-25")
        self.assertTrue(body.startswith("# Test Paper"))
        self.assertEqual(notes.frontmatter_warnings(fm), [])

    def test_missing_and_unclosed(self):
        self.assertEqual(notes.read_frontmatter("# 제목\n")[2], "frontmatter 없음")
        self.assertEqual(notes.read_frontmatter("---\ntype: source\n# 제목\n")[2], "frontmatter가 닫히지 않음")

    def test_bad_yaml_and_non_mapping(self):
        fm, _, err = notes.read_frontmatter("---\ntitle: [unclosed\n---\n# x\n")
        self.assertIsNone(fm)
        self.assertIn("YAML", err)
        fm, _, err = notes.read_frontmatter("---\n- a\n- b\n---\n# x\n")
        self.assertIsNone(fm)
        self.assertIn("키-값", err)

    def test_yaml_aliases_cycles_and_depth_are_refused(self):               # 작은 별칭이 큰 값으로 펼쳐져 요청을 붙잡던 것
        big = "\n".join(["a0: &a0 [x,x,x,x,x,x,x,x,x,x]"] + [f"a{k}: &a{k} [" + ",".join([f"*a{k - 1}"] * 10) + "]" for k in range(1, 5)])
        for name, yml in (("펼침", big + "\nproblem: *a4"), ("순환", "problem: &p [*p]"), ("합치기", "b: &b {x: 1}\nproblem:\n  <<: *b"), ("깊이", "problem: " + "[" * 3000 + "]" * 3000)):
            with self.subTest(name):
                fm, body, err = notes.read_frontmatter(f"---\ncitekey: x\n{yml}\n---\n# 본문\n")
                self.assertEqual((fm, body), (None, "# 본문\n"))
                self.assertIn("frontmatter", err)
        self.assertEqual(notes.read_frontmatter('---\na: "*별 & 표"\nb: [1, {c: 2026-11-25}]\n---\n')[0], {"a": "*별 & 표", "b": [1, {"c": "2026-11-25"}]})   # 별칭이 아닌 글은 그대로

    def test_unquoted_date_bom_crlf(self):
        fm, body, err = notes.read_frontmatter("﻿---\r\ncreated: 2026-11-25\r\npages: 3\r\n---\r\n# t\r\n")
        self.assertIsNone(err)
        self.assertEqual(fm["created"], "2026-11-25")
        self.assertEqual(body, "# t\n")

    def test_bad_date_value_is_error_not_exception(self):
        fm, body, err = notes.read_frontmatter("---\ncreated: 2026-99-99\n---\n# t\n")
        self.assertIsNone(fm)
        self.assertIn("frontmatter 값 오류", err)
        self.assertEqual(body, "# t\n")
        r = notes.render_note("---\ncreated: 2026-99-99\n---\n# t\n\n## 1. 기본정보\n\n가 [해석]\n")
        self.assertTrue(any("값 오류" in w for w in r["warnings"]))

    def test_warnings(self):
        w = notes.frontmatter_warnings({"kind": "paper-explain", "check": "failed", "pages": "2"})
        self.assertTrue(any("citekey 없음" in x for x in w))
        self.assertTrue(any("check가 passed가 아님" in x for x in w))
        self.assertTrue(any("pages가 양의 정수가 아님" in x for x in w))
        self.assertTrue(any("kind가" in x for x in notes.frontmatter_warnings({"kind": "paper"})))


class NoteTests(unittest.TestCase):
    def test_split_body(self):
        title, pre, secs = notes.split_body("# 제목\n\n> [!info] 안내\n\n## 1. 기본정보\n\n가 [해석]\n\n"
                                            "$$\n## 수식 속 글\n$$\n\n## 나의 메모\n")
        self.assertEqual(title, "제목")
        self.assertEqual(pre, "\n> [!info] 안내" .strip("\n"))
        self.assertEqual([h for h, _ in secs], ["1. 기본정보", "나의 메모"])
        self.assertIn("## 수식 속 글", secs[0][1])

    def test_render_note_contract(self):
        r = notes.render_note(helpers.note_text("k2026a", "20261125-000000-k2026a-explain",
                                                "papers/k2026a.pdf"))
        self.assertEqual(r["warnings"], [])
        self.assertEqual(r["title"], "Test Paper")
        self.assertEqual([s["heading"] for s in r["sections"]], notes.SECTIONS + [notes.MEMO])
        memo = r["sections"][-1]
        self.assertTrue(memo["memo"] and memo["empty"])
        self.assertEqual(memo["id"], "memo")
        self.assertIn("callout", r["preface_html"])
        self.assertEqual(r["stats"]["fact_pages"], [1, 2])
        self.assertEqual(r["pages"], 2)

    def test_render_note_warns_on_shape(self):
        text = helpers.note_text("k", "20261125-000000-k-explain", "x.pdf").replace("## 6. 핵심 발견", "## 6. 다른 제목")
        text += "사용자가 쓴 메모\n"
        r = notes.render_note(text)
        self.assertTrue(any("절 구성" in w and "6. 핵심 발견" in w for w in r["warnings"]))
        self.assertTrue(any("나의 메모" in w for w in r["warnings"]))

    def test_render_note_out_of_range_warning(self):
        text = helpers.note_text("k", "r", "x.pdf", pages=1)
        r = notes.render_note(text)
        self.assertTrue(any("쪽 범위 밖" in w for w in r["warnings"]))

    def test_demo_fixture_note(self):
        r = notes.render_note(DEMO_NOTE.read_text(encoding="utf-8"))
        self.assertEqual(r["warnings"], [])
        html = "".join(s["html"] for s in r["sections"])
        self.assertGreaterEqual(html.count('class="math inline"'), 5)
        self.assertGreaterEqual(html.count('class="math block"'), 2)
        self.assertNotIn('class="math inline">5 and', html)


if __name__ == "__main__":
    unittest.main()
