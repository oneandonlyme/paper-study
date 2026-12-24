"""explain_check.py 단위 테스트와 paper_run.py explain 흐름 테스트. 모델 호출(call_claude)은 모의 함수로 바꾼다(네트워크·API 호출 없음)."""
import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pymupdf

import _path  # noqa: F401
import explain_check as ec
import paper_run as pr
import weekly_paper as wp                                  # 주간 학습(선택 기능)은 해설·번역 기록을 준비 대상으로 보지 않는다

PAGES = {
    1: "Toy Paper\nWe propose a toy method that reduces the error rate from 40% to 10%.\n"
       "Section 2.1 describes the method. The effect is large.",
    2: "Results: the toy method achieves 90% accuracy on ToySet with 5 runs.\n"
       "We have used it for the last 15 years.\nLimitations: we only evaluate one dataset of 1,000 samples.",
}

GOOD = """# Toy Paper

## 1. 기본정보

- 제목은 Toy Paper다 [사실-p.1].
- 한 줄 요지: 오류율을 낮추는 장난감 방법을 제안한다 [해석].

## 2. 연구 배경

저자는 오류율을 낮추는 방법을 제안한다 [사실-p.1]. 이 문제는 학습자에게 익숙한 예다 [해석].

## 3. 이론적 배경·용어

- **정확도(accuracy)**: 맞힌 표본의 비율 $a = c / n$ 이다 [배경].

$$
a = \\frac{c}{n}
$$

## 4. 방법

- 실험은 5회 반복했다 [사실-p.2].
- 방법 설명은 2.1절에 있다 [사실-p.1].

## 5. 결과

| 지표 | 값 | 태그 |
|---|---|---|
| 정확도 | 90% | [사실-p.2] |

오류율은 40%에서 10%로 줄었다 [사실-p.1]. 표본은 1,000개다 [사실-p.2].

## 6. 핵심 발견

저자는 효과가 크다고 쓴다 [사실-p.1]. 근거는 데이터셋 1개뿐이라 범위가 좁다 [해석].

## 7. 한계

### 저자가 인정한 한계

- 데이터셋 하나만 평가했다 [사실-p.2].

### AI가 본 한계

- 기준선 비교가 없고 99%라는 상한도 근거가 없다 [해석].

## 8. 내 연구와의 연결

- RQ1: 정답률을 반복 측정하는 설계에 참고할 수 있다 [해석].

## 나의 메모
"""


def errs(text, pages=PAGES):
    return ec.check_text(text, pages)["errors"]


class ExplainCheckTest(unittest.TestCase):
    def test_good_note_passes_with_stats(self):
        res = ec.check_text(GOOD, PAGES)
        self.assertEqual(res["errors"], [])
        st = res["stats"]
        self.assertEqual((st["fact"], st["해석"], st["배경"]), (9, 5, 1))
        self.assertEqual(st["fact_pages"], [1, 2])
        self.assertEqual(st["sections"]["나의 메모"], 0)

    def test_structural_numbers_ignored(self):
        self.assertEqual(ec.numbers_in("999차원 임베딩과 2단계별 점검"), ["999", "2"])
        self.assertEqual(ec.numbers_in("2차 읽기, 3단계, p.4, R5, S1, RQ2, 7주차"), [])

    def test_missing_extra_duplicate_or_reordered_sections(self):
        self.assertTrue(any("없는 절" in e and "5. 결과" in e for e in errs(GOOD.replace("## 5. 결과", "## 5. 결과 요약"))))
        self.assertTrue(any("허용되지 않는 ## 절" in e for e in errs(GOOD.replace("## 나의 메모", "## 참고\n\n- 추가 [해석].\n\n## 나의 메모"))))
        swapped = GOOD.replace("## 2. 연구 배경", "## TMP").replace("## 4. 방법", "## 2. 연구 배경").replace("## TMP", "## 4. 방법")
        self.assertTrue(any("순서가 다르다" in e for e in errs(swapped)))
        self.assertTrue(any("'# <제목>'" in e for e in errs("앞말\n" + GOOD)))

    def test_every_sentence_and_item_needs_tag(self):
        self.assertTrue(any("태그 없는 문장" in e for e in errs(GOOD.replace("- 데이터셋 하나만 평가했다 [사실-p.2].",
                                                                    "- 데이터셋 하나만 평가했다."))))
        two = GOOD.replace("이 문제는 학습자에게 익숙한 예다 [해석].", "이 문제는 익숙하다. 그래서 고른 예다 [해석].")
        self.assertTrue(any("태그 없는 문장" in e and "익숙하다." in e for e in errs(two)))
        tail = GOOD.replace("[사실-p.1]. 이 문제는", "[사실-p.1] 덧붙인 말. 이 문제는")
        self.assertTrue(errs(tail))
        self.assertTrue(any("태그 앞에 문장이 없다" in e for e in errs(GOOD.replace("- 실험은 5회 반복했다 [사실-p.2].", "- [사실-p.2]"))))

    def test_tag_after_period_is_accepted(self):
        ok = GOOD.replace("저자는 효과가 크다고 쓴다 [사실-p.1]. 근거는 데이터셋 1개뿐이라 범위가 좁다 [해석].",
                          "저자는 효과가 크다고 쓴다. [사실-p.1] 근거는 데이터셋 1개뿐이라 범위가 좁다. [해석]")
        self.assertEqual(errs(ok), [])

    def test_malformed_or_mixed_tags_rejected(self):
        for bad in ("[사실]", "[사실-p.1-2]", "[사실 p.1]", "[추정]", "[사실-p.1][해석]", "[해석][배경]"):
            text = GOOD.replace("- 제목은 Toy Paper다 [사실-p.1].", f"- 제목은 Toy Paper다 {bad}.")
            self.assertTrue(errs(text), bad)
        self.assertEqual(errs(GOOD.replace("저자는 오류율을 낮추는 방법을 제안한다 [사실-p.1].",
                                           "저자는 오류율 40%를 낮추고 정확도 90%를 얻는다 [사실-p.1][사실-p.2].")), [])

    def test_fact_page_out_of_range(self):
        for p in (0, 3):
            text = GOOD.replace("- 제목은 Toy Paper다 [사실-p.1].", f"- 제목은 Toy Paper다 [사실-p.{p}].")
            self.assertTrue(any("범위(1~2) 밖" in e for e in errs(text)), p)

    def test_fact_numbers_must_be_on_tagged_page(self):
        self.assertTrue(any("['91']" in e for e in errs(GOOD.replace("| 정확도 | 90% |", "| 정확도 | 91% |"))))
        self.assertTrue(any("['90']" in e and "p.1" in e for e in errs(GOOD.replace("| 90% | [사실-p.2] |", "| 90% | [사실-p.1] |"))))
        self.assertTrue(any("['15']" in e for e in errs(GOOD.replace("- 실험은 5회 반복했다 [사실-p.2].",
                                                                    "- 15년간 썼다 [사실-p.1]."))))
        self.assertEqual(errs(GOOD.replace("- 실험은 5회 반복했다 [사실-p.2].", "- 저자는 15년간 썼다 [사실-p.2].")), [])

    def test_interpretation_and_background_numbers_not_checked(self):
        self.assertEqual(errs(GOOD.replace("- RQ1: 정답률을", "- RQ1: 정답률 37%를")), [])

    def test_structural_numbers_excluded(self):
        for s in ("- 1. 방법 설명은 3.4절에 있다 [사실-p.1].", "- 표 7과 Figure 3이 방법을 보인다 [사실-p.1].",
                  "- 방법은 2단계 절차다 [사실-p.1]."):
            self.assertEqual(errs(GOOD.replace("- 방법 설명은 2.1절에 있다 [사실-p.1].", s)), [], s)
        # guide_check 규칙 그대로: 뒤에 한글이 이어지면("2단계로") 구조 숫자가 아니라 점검 대상이다
        self.assertTrue(errs(GOOD.replace("- 방법 설명은 2.1절에 있다 [사실-p.1].", "- 방법은 2단계로 이뤄진다 [사실-p.1].")))

    def test_has_number_boundaries(self):
        self.assertTrue(ec.has_number("used for the last 15.", "15"))
        self.assertTrue(ec.has_number("from 40% to 10%", "10"))
        self.assertFalse(ec.has_number("version 3.5 here", "3"))
        self.assertFalse(ec.has_number("version 3.5 here", "5"))
        self.assertFalse(ec.has_number("150 runs", "15"))
        self.assertTrue(ec.has_number("value 3.5 here", "3.5"))
        self.assertEqual(ec.fact_numbers("표본은 1,000개다 [사실-p.2]"), ["1000"])

    def test_memo_must_be_last_and_empty(self):
        self.assertTrue(any("나의 메모" in e for e in errs(GOOD + "\n- AI가 채운 메모 [해석].\n")))
        self.assertEqual(errs(GOOD + "<!-- 사용자 작성란 -->\n"), [])
        moved = GOOD.replace("## 나의 메모\n", "").replace("## 8. 내 연구와의 연결", "## 나의 메모\n\n## 8. 내 연구와의 연결")
        self.assertTrue(any("순서가 다르다" in e for e in errs(moved)))

    def test_limit_subsections_required(self):
        self.assertTrue(any("AI가 본 한계" in e for e in errs(GOOD.replace("### AI가 본 한계\n", ""))))
        empty = GOOD.replace("- 데이터셋 하나만 평가했다 [사실-p.2].\n", "")
        self.assertTrue(any("'### 저자가 인정한 한계'에 태그 붙은 문장이 없다" in e for e in errs(empty)))

    def test_empty_section_rejected(self):
        text = GOOD.replace("- RQ1: 정답률을 반복 측정하는 설계에 참고할 수 있다 [해석].\n", "")
        self.assertTrue(any("'8. 내 연구와의 연결' 절에 태그 붙은 문장이 없다" in e for e in errs(text)))

    def test_table_rows_need_tags_header_exempt(self):
        self.assertTrue(any("표 행에 태그가 없다" in e for e in errs(GOOD.replace("| 정확도 | 90% | [사실-p.2] |",
                                                                           "| 정확도 | 90% | 원문 |"))))
        self.assertTrue(any("서로 다른 태그" in e for e in errs(GOOD.replace("| 정확도 | 90% | [사실-p.2] |",
                                                                        "| 정확도 [해석] | 90% | [사실-p.2] |"))))

    def test_only_first_table_line_is_header(self):
        sneaky = GOOD.replace("| 정확도 | 90% | [사실-p.2] |", "| 정확도 | 90% | [사실-p.2] |\n| 태그 없는 행 | 1 | 없음 |\n|---|---|---|")
        self.assertTrue(any("표 행에 태그가 없다" in e for e in errs(sneaky)))

    def test_unclosed_math_block_and_horizontal_rule(self):
        self.assertTrue(any("닫히지 않은 $$" in e for e in errs(GOOD.replace("a = \\frac{c}{n}\n$$", "a = \\frac{c}{n}"))))
        self.assertEqual(errs(GOOD.replace("## 2. 연구 배경", "---\n\n## 2. 연구 배경")), [])

    # ── Codex 독립 검토(review-snapshot-1, P2 8건) 회귀 ──

    def test_r1_headings_only_valid_and_without_tags(self):
        self.assertTrue(any("태그 없는 문장" in e for e in errs(GOOD.replace("## 6. 핵심 발견\n", "## 6. 핵심 발견\n\n#태그 없는 문장과 999%\n"))))
        self.assertTrue(any("제목에는 문장 태그" in e for e in errs(GOOD.replace("## 6. 핵심 발견\n", "## 6. 핵심 발견\n\n### 정확도 999% [사실-p.999]\n"))))
        self.assertEqual(errs(GOOD.replace("## 6. 핵심 발견\n", "## 6. 핵심 발견\n\n### 6.1 저자 주장\n")), [])

    def test_r2_sentence_boundaries_with_quotes_or_no_space(self):
        base = "이 문제는 학습자에게 익숙한 예다 [해석]."
        for bad in ("“태그가 없다.” 이 문제는 익숙하다 [해석].", "태그가 없다.이 문제는 익숙하다 [해석].",
                    "This sentence has no tag. 이 문제는 익숙하다 [해석]."):
            self.assertTrue(any("태그 없는 문장" in e for e in errs(GOOD.replace(base, bad))), bad)
        for ok in ("저자는 \"읽기는 중요하다.\"라고 쓴다 [해석].", "Sample et al. 의 방법이다 [해석].",
                   "예를 들어 e.g. 처럼 쓴다 [해석].", "값은 3.5배다 [해석]."):
            self.assertEqual(errs(GOOD.replace(base, ok)), [], ok)

    def test_r3_text_between_comments_is_checked(self):
        self.assertTrue(any("태그 없는 문장" in e for e in errs(GOOD.replace("## 6. 핵심 발견\n", "## 6. 핵심 발견\n\n<!-- 주석 --> 태그 없는 문장 <!-- 주석 -->\n"))))
        self.assertEqual(errs(GOOD.replace("## 6. 핵심 발견\n", "## 6. 핵심 발견\n\n<!-- 주석만 --> <!-- 둘 -->\n")), [])

    def test_r4_memo_rejects_headings_and_math(self):
        for extra in ("### AI가 쓴 메모\n", "$$\nAI가 채운 메모 999\n$$\n", "---\n"):
            self.assertTrue(any("나의 메모" in e for e in errs(GOOD + extra)), extra)

    def test_r5_unclosed_math_before_next_section(self):
        text = GOOD.replace("## 나의 메모", "$$\n태그 없는 문장\n\n## 나의 메모")
        self.assertTrue(any("닫히지 않은 $$" in e and "8. 내 연구와의 연결" in e for e in errs(text)))

    def test_r6_mid_table_separator_does_not_exempt_data_row(self):
        text = GOOD.replace("| 정확도 | 90% | [사실-p.2] |", "| 정확도 | 999% | [사실-p.999] |\n|---|---|---|\n| 정확도 | 90% | [사실-p.2] |")
        self.assertTrue(any("범위(1~2) 밖" in e for e in errs(text)))
        self.assertTrue(any("머리행에는 태그" in e for e in errs(GOOD.replace("| 지표 | 값 | 태그 |", "| 지표 [사실-p.9] | 값 | 태그 |"))))

    def test_r7_figure_numbers_vs_quantities(self):
        base = "- 방법 설명은 2.1절에 있다 [사실-p.1]."
        self.assertTrue(any("['999']" in e for e in errs(GOOD.replace(base, "- 저자는 그림 999개를 분석했다 [사실-p.1]."))))
        pages = {**PAGES, 1: PAGES[1] + "\nFigure 9.8 shows it."}
        self.assertEqual(errs(GOOD.replace(base, "- Figure 9.8이 방법을 보인다 [사실-p.1]."), pages), [])
        self.assertEqual(ec.fact_numbers("표 2a와 Fig. 3.1에서 정확도 90% [사실-p.2]"), ["90"])

    def test_r8_bare_page_tag_rejected_even_before_valid_tag(self):
        for bad in ("[p.999] [해석]", "[p.1]", "[쪽 2]"):
            text = GOOD.replace("이 문제는 학습자에게 익숙한 예다 [해석].", f"이 문제는 익숙하다 {bad}.")
            self.assertTrue(any("허용 형식이 아닌 태그" in e for e in errs(text)), bad)

    def test_final_note_with_frontmatter_and_banner_passes(self):
        lines = GOOD.splitlines()
        text = "---\ntype: source\nkind: paper-explain\n---\n" + "\n".join(lines[:1] + ["", ec.BANNER] + lines[1:]) + "\n"
        self.assertEqual(errs(text), [])
        self.assertTrue(errs(text.replace(ec.BANNER, ec.BANNER + " 덧붙임")))

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            note, pages = Path(d) / "n.md", Path(d) / "pages.txt"
            pages.write_text("".join(f"=== p.{n} ===\n{t}\n" for n, t in PAGES.items()), encoding="utf-8")
            note.write_text(GOOD, encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(ec.main([str(note), "--pages", str(pages)]), 0)
            self.assertTrue(json.loads(out.getvalue())["pass"])
            note.write_text(GOOD.replace(" [해석].\n\n## 2.", ".\n\n## 2."), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ec.main([str(note), "--pages", str(pages)]), 1)


# ── paper_run.py explain 흐름 ──

CK = "toy2026explain"


def make_pdf(path):
    doc = pymupdf.open()
    for n in (1, 2):
        page = doc.new_page()
        for i, line in enumerate(PAGES[n].splitlines()):
            page.insert_text((50, 72 + 20 * i), line, fontsize=10)
    doc.save(path)


class FakeClaude:
    """모의 Claude. outputs를 차례로 돌려준다."""

    def __init__(self, *outputs, safety=0):
        self.outputs, self.prompts, self.safety = list(outputs), [], safety

    def __call__(self, prompt, workdir, log_path, model, timeout):
        self.prompts.append(prompt)
        Path(log_path).write_text("mock", encoding="utf-8")
        return {"text": self.outputs.pop(0), "session_id": "s", "models": ["mock-haiku", "mock-opus"], "cost_usd": 0.5,
                "duration_ms": 2000, "num_turns": 1, "permission_denials": [],
                "model_usage": {"mock-haiku": {"in": 10, "out": 5}, "mock-opus": {"in": 1000, "out": 800}},
                "usage": {}, "argv": ["claude"], "safety_stops": self.safety}


class ExplainRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.runs, self.out, cache, papers = t / "runs", t / "out", t / "cache", t / "papers"
        self.vault, self.export_log = t / "vault", t / "exports" / "vault-export.jsonl"   # 진짜 Vault에 쓰지 않는다
        for d in (cache, papers, self.vault):
            d.mkdir(parents=True)
        make_pdf(papers / f"{CK}.pdf")
        self.fake = FakeClaude()
        patches = [mock.patch.object(pr, k, v) for k, v in
                   (("RUNS", self.runs), ("OUT_RUNS", self.out), ("CACHE", cache), ("PAPERS", papers),
                    ("REGISTRY", t / "no-registry.json"), ("tool_versions", lambda: {}), ("call_claude", self.fake),
                    ("EXPORT_DIR", self.vault), ("EXPORT_LOG", self.export_log), ("KEYPOINTS_DIR", cache / "keypoints"),
                    ("auto_keypoints", lambda run: {"action": "skipped", "run_id": run.state["run_id"]}))]   # 해설 뒤 핵심 표시는 test_keypoints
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

    def state(self, run_id):
        return json.loads((self.runs / run_id / "state.json").read_text("utf-8"))

    def test_pass_first_try_writes_note_with_frontmatter(self):
        self.fake.outputs = ["```markdown\n" + GOOD + "```"]
        code, out = self.main("explain", CK)
        self.assertEqual((code, out["status"], out["attempts"]), (0, "passed", 1))
        run_id = out["run_id"]
        self.assertTrue(run_id.endswith(f"-{CK}-explain"))
        note = Path(out["note"])
        self.assertEqual(note, self.out / run_id / f"{CK}-explain.md")
        fm, body = pr.read_note(note)
        self.assertEqual({k: fm[k] for k in ("type", "kind", "agent", "model", "source_run", "check", "status", "pages")},
                         {"type": "source", "kind": "paper-explain", "agent": "claude", "model": "mock-opus",
                          "source_run": run_id, "check": "passed", "status": "draft", "pages": 2})
        self.assertEqual((fm["citekey"], fm["title"], str(fm["created"])), (CK, "Toy Paper", pr.today()))
        self.assertIn(ec.BANNER, body)
        st = self.state(run_id)
        self.assertEqual((st["command"], st["status"], list(st["models"])), ("explain", "passed", ["write"]))
        self.assertEqual(st["models"]["write"]["engine"], "claude")
        self.assertEqual(st["output_files"][0]["sha256"], pr.sha(note))
        self.assertEqual(out["usage"]["claude_calls"], 1)
        prompt = self.fake.prompts[0]
        self.assertIn("=== p.2 ===", prompt)
        self.assertIn("아직 정하지 않았다", prompt)               # research.md 연구주제 요약을 그대로 넣었다
        self.assertNotIn("이전 응답의 점검 오류", prompt)
        self.assertEqual(sorted(p.name for p in (self.out / run_id).iterdir()), [f"{CK}-explain.md"])


    def test_paths_fit_windows(self):
        """긴 PDF 이름에 짧은 citekey를 주면 실행 폴더 어디에도 긴 이름이 들어가지 않고, 최종 경로가 260자를 넘지 않는다."""
        import _path
        long = "hong2026EarlyPredictionOfLearningProgressUsingOnlineCourseActivityAndAssessmentData"
        pdf = Path(self.tmp.name) / f"{long}.pdf"
        make_pdf(pdf)
        self.fake.outputs = [GOOD.replace("| 정확도 | 90% |", "| 정확도 | 91% |"), GOOD]
        code, out = self.main("explain", str(pdf), "--citekey", CK)
        self.assertEqual(code, 0)
        self.assertEqual([str(p) for r in (self.runs, self.out) for p in r.rglob("*") if long in p.name], [])
        self.assertTrue((self.runs / out["run_id"] / "src" / CK / "pages.txt").is_file())
        _path.check_windows_lengths(self, self.runs, self.out, CK)

    def test_explain_run_is_invisible_to_weekly_paper(self):
        self.fake.outputs = [GOOD]
        code, out = self.main("explain", CK)
        self.assertEqual(code, 0)
        with mock.patch.object(wp.P, "runs", self.runs):
            self.assertEqual(wp.run_summaries(CK), [])
        self.assertEqual(list(self.runs.glob(f"*-{CK}")), [])

    def test_retry_with_errors_then_pass(self):
        bad = GOOD.replace("| 정확도 | 90% |", "| 정확도 | 91% |")
        self.fake.outputs = [bad, GOOD]
        code, out = self.main("explain", CK)
        self.assertEqual((code, out["attempts"]), (0, 2))
        second = self.fake.prompts[1]
        self.assertIn("이전 응답의 점검 오류", second)
        self.assertIn("['91']", second)
        self.assertIn("<previous_output>\n" + bad.rstrip(), second)
        st = self.state(out["run_id"])
        self.assertEqual(len(list((self.runs / out["run_id"] / "verify").glob("explain-check.*.json"))), 2)
        self.assertEqual(st["stages"]["explain"]["attempts"], 1)

    def test_two_failures_leave_only_status_file(self):
        bad = GOOD.replace(" [해석].\n\n## 2.", ".\n\n## 2.")
        self.fake.outputs = [bad, bad]
        code, out = self.main("explain", CK)
        self.assertEqual((code, out["status"], out["failure"]["code"]), (2, "failed", "check_failed"))
        self.assertEqual(len(self.fake.prompts), 2)
        files = [p.name for p in (self.out / out["run_id"]).iterdir()]
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].startswith("status-"))
        self.assertFalse((self.runs / out["run_id"] / "notes" / "explain.md").exists())
        self.assertEqual(len(list((self.runs / out["run_id"] / "raw").glob("explain.*.txt"))), 2)

    def test_frontmatter_in_model_output_is_rejected(self):
        self.fake.outputs = ["---\ntitle: x\n---\n" + GOOD, GOOD]
        code, out = self.main("explain", CK)
        self.assertEqual((code, out["attempts"]), (0, 2))
        self.assertIn("frontmatter를 쓰지 않는다", self.fake.prompts[1])

    def test_safety_stop_is_not_retried(self):
        self.fake.outputs = [GOOD]
        self.fake.safety = 1
        code, out = self.main("explain", CK)
        self.assertEqual((code, out["failure"]["code"]), (2, "model_safety_stop"))
        self.assertEqual(len(self.fake.prompts), 1)

    def test_model_failure_then_resume_reuses_extract(self):
        def boom(*a, **k):
            raise pr.StageError("model_call_failed", "mock")
        with mock.patch.object(pr, "call_claude", boom):
            code, out = self.main("explain", CK)
        self.assertEqual((code, out["failure"]["code"]), (2, "model_call_failed"))
        run_id = out["run_id"]
        self.fake.outputs = [GOOD]
        code, out = self.main("resume", run_id)
        self.assertEqual((code, out["status"]), (0, "passed"))
        st = self.state(run_id)
        self.assertEqual((st["stages"]["extract"]["attempts"], st["stages"]["explain"]["attempts"]), (1, 2))
        code, out = self.main("resume", run_id)
        self.assertEqual((code, out["status"]), (0, "passed"))
        self.assertIn("이미 끝난", out["note"])

    def test_tampered_extract_stops_resume(self):
        def boom(*a, **k):
            raise pr.StageError("model_call_failed", "mock")
        with mock.patch.object(pr, "call_claude", boom):
            _, out = self.main("explain", CK)
        pages = self.runs / out["run_id"] / "src" / CK / "pages.txt"
        pages.write_text(pages.read_text("utf-8") + "x", encoding="utf-8")
        self.fake.outputs = [GOOD]
        code, out = self.main("resume", out["run_id"])
        self.assertEqual((code, out["failure"]["code"]), (2, "integrity"))
        self.assertEqual(self.fake.prompts, [])

    def test_read_still_uses_plain_run_id(self):
        args = mock.Mock(citekey=None, claude_model="opus", codex_model="m", codex_effort="high", timeout=10)
        run = pr.start_read(CK, args)
        self.assertTrue(re.fullmatch(rf"\d{{8}}-\d{{6}}-{CK}", run.state["run_id"]))
        self.assertEqual((run.state["models"]["write"]["engine"], run.state["models"]["check"]["engine"]), ("claude", "codex"))


if __name__ == "__main__":
    unittest.main()
