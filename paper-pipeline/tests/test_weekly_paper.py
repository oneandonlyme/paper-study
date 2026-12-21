"""weekly_paper.py(주간 학습, 선택 기능) 테스트. 모델 호출(call_claude)·실행기(run_paper_run)·내려받기(fetch_pdf.get_following)는 모의로 바꾼다.
논문·연결 요소·Notion ID는 지어낸 것이다."""
import contextlib
import datetime
import importlib.util
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import pymupdf

import _path  # noqa: F401
import weekly_paper as wp

REAL_PROMPT = Path(__file__).resolve().parent.parent / "config" / "prompts" / "guide.md"
D = datetime.date

CURRICULUM = """
start_monday: 2026-12-07
timezone: Asia/Seoul
prepare_ahead_days: 14
max_attempts: 3
claude_model: opus
connection_elements: {RQ1: "RQ1 첫 연구 질문", RQ2: "RQ2 둘째 연구 질문", 테스트베드: 테스트베드}
stages: {S0: 읽는 법, S1: 기초}
weeks:
  - {week: 1, stage: S0, citekey: toyA, title: "Toy A", authors: ["A, B."], year: 2026, venue: "Toy Conf", url: "https://example.org/a",
     pdf_urls: ["https://example.org/a.pdf"], goal: "A를 익힌다", read_scope: "전체", load: "3쪽, 하", concepts: ["정확도"], reason: "첫 논문", backups: []}
  - {week: 2, stage: S1, citekey: toyB, title: "Toy B", authors: ["C, D."], year: 2026, venue: "Toy Conf", url: "https://example.org/b",
     pdf_urls: [], access: "유료", goal: "B를 익힌다", load: "10쪽, 중", concepts: ["기준선"], reason: "둘째", backups: [toyX]}
  - {week: 3, stage: S1, citekey: toyC, title: "Toy C", authors: ["E, F."], year: 2026, venue: "Toy Conf", url: "https://example.org/c",
     pdf_urls: ["https://example.org/c.pdf"], goal: "C를 익힌다", load: "5쪽, 중", concepts: [], reason: "셋째", backups: []}
"""

NOTE = """---
type: source
category: paper
status: draft
pipeline: {pipeline}
citekey: toyA
title: "Toy A"
authors: ["A, B."]
year: 2026
venue: "Toy Conf"
pdf: "papers/toyA.pdf"
problem: "장난감 문제"
method: "장난감 방법"
key_results:
  - "정확도 90% | ToySet, 5회 반복 | p.2"
limitations:
  - "(저자) 데이터셋 1개 | p.2"
verify:
  quotes: pass
  cross_model: pass
  spin: ok
  rounds: 0
  checked: "2026-11-20"
  reason: []
created: "2026-11-20"
---

# Toy A

## 핵심 요약

- 제안 방법은 ToySet에서 정확도 90%다 (R1) [사실-p.2].

## 주장-근거표

| ID | 주장 | 태그 | 쪽·표 | 원문 인용 |
|---|---|---|---|---|
| R1 | ToySet에서 5회 반복 평균 정확도 90% | [사실-p.2] | p.2 표 1 | achieves 90% accuracy on ToySet with five runs |
| C1 | ToySet은 실험용 데이터셋이다 | [사실-p.1] | p.1 1절 | ToySet, a toy dataset |
| C2 | 기준선 비교가 없어 보인다 | [해석] | p.2 | - |

## 한계

- (저자) 데이터셋 1개 (C1) [사실-p.2].
- (AI) 기준선 비교가 없다 (C2) [해석].

## Spin 점검

- 일반화 범위: ok — 데이터셋 1개 (C1) [해석].

## 검증 기록

| 게이트 | 결과 | 세부 | 일자 |
|---|---|---|---|
| ① 인용 대조 | pass | r0 exact 2/2 | 2026-11-20 |

### 사용자 표본 대조

| 순번 | 주장 ID | 쪽 | 결과 | 메모 |
|---|---|---|---|---|
| 1 | R1 | p.2 |  |  |
| 2 | C1 | p.1 |  |  |

## 나의 해석

## 관련 지식
"""

PAGES = "=== p.1 ===\nToy A\nAbstract: ToySet, a toy dataset\n=== p.2 ===\nResults achieves 90% accuracy on ToySet with five runs\n=== p.3 ===\n5 Conclusion\nWe conclude.\n"

GOOD = {
    "summary": [{"text": "제안 방법은 ToySet에서 정확도 90%를 얻었다.", "refs": ["R1"]},
                {"text": "실험은 다섯 번 반복했다.", "refs": ["R1"]},
                {"text": "데이터셋이 하나뿐이다.", "refs": ["L1"]}],
    "terms": [{"term": "ToySet", "kind": "논문 정의", "text": "실험용 데이터셋.", "refs": ["C1"]},
              {"term": "정확도", "kind": "배경-출처 없음", "text": "맞힌 비율.", "refs": []},
              {"term": "반복", "kind": "배경", "text": "같은 실험을 여러 번 한다.", "refs": ["R1"]}],
    "questions": [{"text": "다른 데이터셋에서도 성립하는가?", "refs": ["L1"]},
                  {"text": "기준선은 무엇인가?", "refs": ["C2"]},
                  {"text": "분산은 얼마인가?", "refs": ["R1"]}],
    "connections": [{"element": "RQ1", "text": "정확도 측정 방식을 참고한다.", "refs": ["R1"]},
                    {"element": "테스트베드", "text": "반복 설계를 참고한다.", "refs": ["R1"]}],
}


def setUpModule():
    if os.name == "nt":
        raise unittest.SkipTest("주간 학습은 macOS·Linux 전용이다(weekly_paper.main이 Windows를 거절한다)")


def make_pdf(path, n=3):
    doc = pymupdf.open()
    for i in range(n):
        page = doc.new_page()
        page.insert_text((72, 72), f"Toy page {i + 1}" + (" arXiv:2211.09527v2 [cs.CL]" if i == 0 else ""))
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    data = doc.tobytes()
    doc.close()
    return data


def ok(prose):
    return {"ok": True, "text": json.dumps(prose, ensure_ascii=False), "cost_usd": 0.01, "duration_ms": 10, "models": ["m"]}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="weekly-"))
        self.ws = self.tmp / "ws"
        self.root = self.ws / "paper-pipeline"
        (self.root / "config" / "prompts").mkdir(parents=True)
        (self.root / "config" / "curriculum.yaml").write_text(CURRICULUM, encoding="utf-8")
        shutil.copy(REAL_PROMPT, self.root / "config" / "prompts" / "guide.md")
        self.vault = self.ws / "vault"
        self.papers = self.ws / "papers"
        self.pdf_bytes = make_pdf(self.papers / "toyA.pdf")
        make_pdf(self.papers / "toyC.pdf", 2)
        self.out_runs = self.ws / "results" / "runs"
        self.old_P, self.old_elements = wp.P, (wp.ELEMENTS, dict(wp.ELEMENT_LABELS))
        wp.P = wp.Paths(self.root, self.ws, guide_dir=self.vault, curriculum=self.root / "config" / "curriculum.yaml")
        self.cur = wp.load_curriculum()
        self.calls = []

    def tearDown(self):
        wp.P = self.old_P
        wp.ELEMENTS = self.old_elements[0]
        wp.ELEMENT_LABELS.clear()
        wp.ELEMENT_LABELS.update(self.old_elements[1])
        shutil.rmtree(self.tmp, ignore_errors=True)

    def add_run(self, ck="toyA", run_id="20261120-100000-toyA", status="verified", pipeline="verified", failure=None,
                updated="2026-11-20T10:00:00", note=True, user_queue=None):
        d = self.root / "cache" / "runs" / run_id
        (d / "src" / ck).mkdir(parents=True)
        (d / "src" / ck / "pages.txt").write_text(PAGES, encoding="utf-8")
        od = self.out_runs / run_id
        od.mkdir(parents=True)
        res = {}
        if note:
            (od / f"{ck}.md").write_text(NOTE.format(pipeline=pipeline), encoding="utf-8")
            (od / "report.md").write_text("# report\n", encoding="utf-8")
            res = {"pipeline": pipeline, "note": str(od / f"{ck}.md"), "report": str(od / "report.md"),
                   "note_sha256": "abcdef0123456789", "user_sample": [["R1", 2], ["C1", 1]], "user_queue": user_queue or []}
        st = {"run_id": run_id, "citekey": ck, "command": "read", "status": status, "updated": updated, "result": res,
              "failure": {"code": failure, "detail": "x"} if failure else None}
        (d / "state.json").write_text(json.dumps(st), encoding="utf-8")
        return d

    def mock_claude(self, responses):
        """responses: 호출마다 돌려줄 dict 목록(마지막 값을 반복)."""
        def fake(prompt, model, timeout, log_path):
            self.calls.append(prompt)
            return responses[min(len(self.calls) - 1, len(responses) - 1)]
        return mock.patch.object(wp, "call_claude", fake)


class TestDates(unittest.TestCase):
    def test_week_boundaries(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "c.yaml").write_text(CURRICULUM, encoding="utf-8")
        cur = wp.load_curriculum(tmp / "c.yaml")
        self.assertEqual([w["monday"] for w in cur["weeks"]], [D(2026, 12, 7), D(2026, 12, 14), D(2026, 12, 21)])
        self.assertIsNone(wp.current_week(cur, D(2026, 12, 6)))
        self.assertEqual(wp.current_week(cur, D(2026, 12, 7))["week"], 1)
        self.assertEqual(wp.current_week(cur, D(2026, 12, 13))["week"], 1)          # 일요일은 아직 1주차
        self.assertEqual(wp.current_week(cur, D(2026, 12, 14))["week"], 2)
        self.assertIsNone(wp.current_week(cur, D(2027, 1, 4)))                      # 커리큘럼 끝
        self.assertIsInstance(wp.today_date(None, "Asia/Seoul"), datetime.date)
        self.assertEqual(wp.today_date("2026-12-07"), D(2026, 12, 7))
        shutil.rmtree(tmp)

    def test_curriculum_validation(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "bad.yaml").write_text("start_monday: 2026-12-08\nweeks: []\n", encoding="utf-8")
        with self.assertRaises(SystemExit):
            wp.load_curriculum(tmp / "bad.yaml")
        (tmp / "bad2.yaml").write_text("start_monday: 2026-12-07\nweeks:\n  - {week: 1, citekey: a, stage: S0, title: t}\n  - {week: 3, citekey: b, stage: S0, title: t}\n", encoding="utf-8")
        with self.assertRaises(SystemExit):
            wp.load_curriculum(tmp / "bad2.yaml")
        shutil.rmtree(tmp)


class TestProseCheck(Base):
    def setUp(self):
        super().setUp()
        self.add_run()
        self.note = wp.parse_note(self.out_runs / "20261120-100000-toyA" / "toyA.md")

    def test_parse_note(self):
        self.assertEqual(set(self.note["rows"]), {"R1", "C1", "C2"})
        self.assertEqual(self.note["rows"]["R1"]["page"], 2)
        self.assertTrue(self.note["rows"]["R1"]["fact"])
        self.assertFalse(self.note["rows"]["C2"]["fact"])
        self.assertEqual([l["id"] for l in self.note["limitations"]], ["L1", "L2"])
        self.assertEqual(self.note["limitations"][0]["page"], 2)
        self.assertTrue(self.note["limitations"][0]["fact"])
        self.assertFalse(self.note["limitations"][1]["fact"])                                     # (AI) [해석] 한계
        self.assertEqual([s["id"] for s in self.note["samples"]], ["R1", "C1"])

    def test_good_prose_passes(self):
        self.assertEqual(wp.check_prose(GOOD, self.note), [])

    def _bad(self, **patch):
        p = json.loads(json.dumps(GOOD))
        for k, v in patch.items():
            p[k] = v
        return p

    def test_failures(self):
        s = GOOD["summary"]
        cases = {
            "refs 비어": self._bad(summary=[{"text": "근거 없는 문장.", "refs": []}] + s[1:]),
            "없는 ID": self._bad(summary=[{"text": "문장.", "refs": ["R9"]}] + s[1:]),
            "쪽 불일치": self._bad(summary=[{"text": "p.3에 결과가 있다.", "refs": ["R1"]}] + s[1:]),
            "숫자 없음": self._bad(summary=[{"text": "정확도 95%를 얻었다.", "refs": ["R1"]}] + s[1:]),
            "반올림": self._bad(summary=[{"text": "정확도 9할(0.9)이다.", "refs": ["R1"]}] + s[1:]),
            "해석 행 근거": self._bad(summary=[{"text": "기준선이 없다.", "refs": ["C2"]}] + s[1:]),
            "항목 수": self._bad(summary=s[:2]),
            "배경-출처 없음에 refs": self._bad(terms=[{"term": "x", "kind": "배경-출처 없음", "text": "y", "refs": ["R1"]}] + GOOD["terms"][1:]),
            "kind 오류": self._bad(terms=[{"term": "x", "kind": "기타", "text": "y", "refs": ["R1"]}] + GOOD["terms"][1:]),
            "element 오류": self._bad(connections=[{"element": "RQ3", "text": "z", "refs": ["R1"]}, GOOD["connections"][1]]),
            "표 구분자": self._bad(questions=[{"text": "a | b?", "refs": ["R1"]}] + GOOD["questions"][1:]),
            "사용자 확인 대기 행": None,
            "차원 접미사(999차원)": self._bad(questions=[{"text": "999차원 임베딩이 필요한가?", "refs": ["R1"]}] + GOOD["questions"][1:]),
            "용어 이름의 숫자": self._bad(terms=[{"term": "정확도 999%", "kind": "논문 정의", "text": "맞힌 비율.", "refs": ["C1"]}] + GOOD["terms"][1:]),
            "(AI) 한계를 요약 근거로": self._bad(summary=[{"text": "기준선 비교가 없다.", "refs": ["L2"]}] + s[1:]),
        }
        for name, prose in cases.items():
            if prose is None:
                errs = wp.check_prose(GOOD, self.note, blocked={"R1"})
            else:
                errs = wp.check_prose(prose, self.note)
            self.assertTrue(errs, name)
        self.assertEqual(wp.check_prose("x", self.note), ["산문 출력이 JSON 객체가 아니다"])

    def test_structural_numbers_ignored(self):
        p = self._bad(questions=[{"text": "2차 읽기 때 R1 행과 1절의 p.2를 S1 단계 기준으로 본다.", "refs": ["R1"]}] + GOOD["questions"][1:])
        self.assertEqual(wp.check_prose(p, self.note), [])
        self.assertEqual(wp.numbers_in("999차원 임베딩과 2단계별 점검"), ["999", "2"])
        self.assertEqual(wp.numbers_in("2차 읽기, 3단계, p.4, R5, S1, RQ2, 7주차"), [])

    def test_prompt_contains_rows_and_errors(self):
        entry = self.cur["weeks"][0]
        t = wp.render_prompt(self.cur, entry, self.note, [])
        self.assertIn("| R1 | ToySet에서 5회 반복 평균 정확도 90% |", t)
        self.assertIn("- L1: (저자) 데이터셋 1개", t)
        self.assertNotIn("{{", t)
        self.assertNotIn("이전 응답의 점검 오류", t)
        t2 = wp.render_prompt(self.cur, entry, self.note, ["summary[1]: 숫자 95이 근거 행에 글자 그대로 없다"])
        self.assertIn("이전 응답의 점검 오류", t2)
        self.assertIn("숫자 95", t2)


class TestGuide(Base):
    def test_full_guide(self):
        self.add_run()
        with self.mock_claude([ok(GOOD)]):
            res, rc = wp.cmd_guide(self.cur, D(2026, 12, 7))
        self.assertEqual(rc, 0, res)
        self.assertEqual(res["variant"], "full")
        self.assertEqual(res["guide_check"], "pass")
        path = Path(res["path"])
        self.assertEqual(path.name, "2026-12-07 W01 toyA.md")
        self.assertEqual(path.parent, self.vault)
        text = path.read_text(encoding="utf-8")
        self.assertIn("guide_variant: full", text)
        self.assertIn("1. 제안 방법은 ToySet에서 정확도 90%를 얻었다. (근거: R1 p.2)", text)
        self.assertIn("| 1 | 정확도 90% | ToySet, 5회 반복 | p.2 | R1 |", text)            # 4절 = key_results 그대로
        self.assertIn("- **L1** (저자) 데이터셋 1개 (C1) [사실-p.2].", text)                 # 5.1 = 노트 한계 그대로
        self.assertIn("- 일반화 범위: ok — 데이터셋 1개 (C1) [해석].", text)                 # 5.2 = Spin 그대로
        self.assertIn("| 2차 | 표 1 | p.2 (R1) | 값과 성립 조건 |", text)
        self.assertIn("| 1차 | 제목·초록·서론·결론 | p.1–2, p.3(결론) |", text)
        self.assertIn("| ToySet | 실험용 데이터셋. | [논문 정의] (근거: C1 p.1) |", text)
        self.assertIn("| 정확도 | 맞힌 비율. | [배경-출처 없음] 확인 권장 |", text)
        self.assertIn("| RQ2 둘째 연구 질문 | (이번 주 해당 없음) | |", text)
        self.assertIn(wp.section7(wp.parse_note(self.out_runs / "20261120-100000-toyA" / "toyA.md")["samples"]), text)
        self.assertIn("| 2 | Toy B (toyB) | 기준선 | 원문 미확보 → PDF 저장 필요 |", text)
        self.assertIn("- [ ] 2주차 PDF 확보: https://example.org/b", text)
        self.assertIn("자동 게이트", text)                                                   # 검증의 뜻과 한계를 적는다
        self.assertTrue(wp.sidecar_path(path).is_file())
        lines = wp.read_progress()
        self.assertEqual([l["cmd"] for l in lines], ["guide"])
        self.assertEqual(lines[0]["variant"], "full")
        chk, crc = wp.cmd_check(path)
        self.assertEqual(crc, 0, chk)
        self.assertEqual(chk["section7"], "template")

    def test_check_detects_edits(self):
        self.add_run()
        with self.mock_claude([ok(GOOD)]):
            res, _ = wp.cmd_guide(self.cur, D(2026, 12, 7))
        path = Path(res["path"])
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("정확도 90%를 얻었다", "정확도 95%를 얻었다"), encoding="utf-8")
        chk, crc = wp.cmd_check(path)
        self.assertEqual(crc, 1)
        self.assertTrue(any("원본과 다른 줄" in e for e in chk["errors"]), chk["errors"])
        path.write_text(text.replace("### 7.2 질문", "### 7.2 답"), encoding="utf-8")
        chk, crc = wp.cmd_check(path)
        self.assertEqual(crc, 1)
        self.assertTrue(any("7절 소제목 없음" in e for e in chk["errors"]))
        path.write_text(text.replace("- 내 연구에 가져올 것:", "- 내 연구에 가져올 것: 정확도 측정"), encoding="utf-8")
        chk, crc = wp.cmd_check(path)
        self.assertEqual(crc, 0)                                                            # 사용자 작성은 오류가 아니다
        self.assertTrue(chk["section7"].startswith("edited"))

    def test_retry_then_pass(self):
        self.add_run()
        bad = json.loads(json.dumps(GOOD))
        bad["summary"][0] = {"text": "정확도 95%를 얻었다.", "refs": ["R1"]}
        with self.mock_claude([ok(bad), ok(GOOD)]):
            res, rc = wp.cmd_guide(self.cur, D(2026, 12, 7))
        self.assertEqual(rc, 0)
        self.assertEqual(res["variant"], "full")
        self.assertEqual(len(res["calls"]), 2)
        self.assertIn("이전 응답의 점검 오류", self.calls[1])
        self.assertIn("숫자 95", self.calls[1])

    def test_two_failures_become_skeleton(self):
        self.add_run()
        bad = json.loads(json.dumps(GOOD))
        bad["summary"][0] = {"text": "정확도 95%를 얻었다.", "refs": ["R1"]}
        with self.mock_claude([ok(bad), {"ok": True, "text": "이건 JSON이 아니다"}]):
            res, rc = wp.cmd_guide(self.cur, D(2026, 12, 7))
        self.assertEqual(rc, 0)
        self.assertEqual(res["variant"], "skeleton")
        self.assertIn("2회 불통과", res["reason"])
        text = Path(res["path"]).read_text(encoding="utf-8")
        self.assertIn("guide_variant: skeleton", text)
        self.assertIn("| 1 | 정확도 90% |", text)                                            # 결정적 절은 남는다
        self.assertIn("(생략 — 자동 요약 생략", text)
        self.assertFalse((self.root / "cache" / "weekly" / "prose").exists())

    def test_call_failure_and_safety_stop_no_retry(self):
        self.add_run()
        for code in ("model_call_failed", "model_safety_stop", "model_timeout"):
            self.calls = []
            with self.mock_claude([{"ok": False, "code": code, "detail": "x"}]):
                res, rc = wp.cmd_guide(self.cur, D(2026, 12, 7), new_version=True)
            self.assertEqual(rc, 0)
            self.assertEqual(res["variant"], "skeleton")
            self.assertEqual(len(self.calls), 1, code)                                        # 다시 부르지 않는다
            self.assertIn(code, res["reason"])

    def test_force_skeleton_without_model(self):
        self.add_run()
        with self.mock_claude([ok(GOOD)]):
            res, rc = wp.cmd_guide(self.cur, D(2026, 12, 7), skeleton=True)
        self.assertEqual((rc, res["variant"]), (0, "skeleton"))
        self.assertEqual(self.calls, [])

    def test_reading_only_without_note(self):
        with self.mock_claude([ok(GOOD)]):
            res, rc = wp.cmd_guide(self.cur, D(2026, 12, 21))                                 # toyC: PDF 있음, run 없음
        self.assertEqual((rc, res["variant"]), (0, "reading-only"))
        self.assertEqual(self.calls, [])
        text = Path(res["path"]).read_text(encoding="utf-8")
        self.assertIn("읽기 안내판(reading-only)", text)
        self.assertIn("검증 run 없음(준비 전)", text)
        self.assertIn("| 2차·3차 | 본문 전체(검증 노트 없음) | p.1–2 |", text)
        self.assertIn("(총 2쪽, 쪽은 PDF 물리 쪽)", text)
        self.assertIn("검증 노트가 없어 표본이 없다", text)
        self.assertTrue((self.root / "cache" / "weekly" / "extract" / "toyC" / "pages.txt").is_file())
        res2, rc2 = wp.cmd_guide(self.cur, D(2026, 12, 14))                                   # toyB: PDF도 없음
        self.assertEqual((rc2, res2["variant"]), (0, "reading-only"))
        text2 = Path(res2["path"]).read_text(encoding="utf-8")
        self.assertIn("**미확보**", text2)

    def test_needs_fix_is_reading_only(self):
        self.add_run(status="needs-fix", pipeline="needs-fix")
        with self.mock_claude([ok(GOOD)]):
            res, rc = wp.cmd_guide(self.cur, D(2026, 12, 7))
        self.assertEqual((rc, res["variant"]), (0, "reading-only"))
        self.assertIn("needs-fix", res["reason"])
        text = Path(res["path"]).read_text(encoding="utf-8")
        self.assertIn("- [ ] 검증 노트 needs-fix 판단", text)
        self.assertIn("pipeline: \"needs-fix\"", text)

    def test_existing_guide_not_overwritten(self):
        self.add_run()
        with self.mock_claude([ok(GOOD)]):
            res1, rc1 = wp.cmd_guide(self.cur, D(2026, 12, 7))
            first = Path(res1["path"]).read_text(encoding="utf-8")
            res2, rc2 = wp.cmd_guide(self.cur, D(2026, 12, 9))
            self.assertEqual((rc2, res2["status"]), (1, "exists"))
            self.assertEqual(Path(res1["path"]).read_text(encoding="utf-8"), first)
            res3, rc3 = wp.cmd_guide(self.cur, D(2026, 12, 9), new_version=True)
            self.assertEqual(rc3, 0)
            self.assertTrue(res3["path"].endswith("2026-12-07 W01 toyA v2.md"))
            res4, _ = wp.cmd_guide(self.cur, D(2026, 12, 9), new_version=True)
            self.assertTrue(res4["path"].endswith(" v3.md"))
        self.assertEqual(Path(res1["path"]).read_text(encoding="utf-8"), first)
        self.assertEqual(sorted(p.name for p in self.vault.glob("*.md")),
                         ["2026-12-07 W01 toyA v2.md", "2026-12-07 W01 toyA v3.md", "2026-12-07 W01 toyA.md"])

    def test_no_week(self):
        res, rc = wp.cmd_guide(self.cur, D(2026, 12, 1))
        self.assertEqual((rc, res["status"]), (1, "no_week"))
        self.assertEqual(wp.read_progress(), [])

    def test_section7_never_filled(self):
        self.add_run()
        with self.mock_claude([ok(GOOD)]):
            res, _ = wp.cmd_guide(self.cur, D(2026, 12, 7))
        text = Path(res["path"]).read_text(encoding="utf-8")
        sec7 = wp.md_section(text, "7. 이번 주 학습 활동")
        self.assertEqual(sec7, wp.section7([{"id": "R1", "page": "p.2"}, {"id": "C1", "page": "p.1"}]))


class TestLockAndPrecheck(Base):
    def test_precheck_guide(self):
        self.add_run()
        res, rc = wp.cmd_precheck(self.cur, "guide", D(2026, 12, 1))
        self.assertEqual((rc, res["run"]), (1, False))
        res, rc = wp.cmd_precheck(self.cur, "guide", D(2026, 12, 7))
        self.assertEqual((rc, res["run"], res["week"]), (0, True, 1))
        self.vault.mkdir()
        (self.vault / "2026-12-07 W01 toyA.md").write_text("x", encoding="utf-8")                 # 이름만 본다
        res, rc = wp.cmd_precheck(self.cur, "guide", D(2026, 12, 10))
        self.assertEqual((rc, res["run"]), (1, False))
        self.assertIn("이미 안내 있음", res["reason"])

    def test_precheck_prepare(self):
        res, rc = wp.cmd_precheck(self.cur, "prepare", D(2026, 11, 20))                          # 12-07은 17일 뒤
        self.assertEqual((rc, res["run"]), (1, False))
        res, rc = wp.cmd_precheck(self.cur, "prepare", D(2026, 11, 23))                          # 14일 안
        self.assertEqual((rc, res["run"]), (0, True))
        self.assertEqual(res["target"]["citekey"], "toyA")
        self.add_run()                                                                          # toyA 완료 → toyB는 PDF 없음 → toyC
        res, rc = wp.cmd_precheck(self.cur, "prepare", D(2026, 12, 8))
        self.assertEqual((rc, res["target"]["citekey"]), (0, "toyC"))
        res, rc = wp.cmd_precheck(self.cur, "prepare", D(2026, 11, 23))
        self.assertEqual((rc, res["run"]), (1, False))

    def test_progress_is_append_only(self):
        (self.root / "cache" / "weekly").mkdir(parents=True)
        wp.P.progress.write_text('{"ts": "t0", "cmd": "fetch", "citekey": "toyA"}\n', encoding="utf-8")
        self.add_run()
        with self.mock_claude([ok(GOOD)]):
            wp.cmd_guide(self.cur, D(2026, 12, 7))
        lines = wp.P.progress.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(json.loads(lines[0]), {"ts": "t0", "cmd": "fetch", "citekey": "toyA"})


class TestPrepare(Base):
    def fake_run(self, outputs):
        """outputs: 호출마다 (rc, stdout dict) 목록."""
        seq = list(outputs)
        self.run_args = []

        def fake(args, timeout):
            self.run_args.append(args)
            rc, out = seq.pop(0)
            return {"rc": rc, "stdout": json.dumps(out), "stderr": "", "seconds": 1}
        return mock.patch.object(wp, "run_paper_run", fake)

    def test_dry_run_and_read(self):
        res, rc = wp.cmd_prepare(self.cur, D(2026, 11, 23), dry_run=True)
        self.assertEqual((rc, res["status"], res["target"]["action"], res["target"]["citekey"]), (0, "dry-run", "read", "toyA"))
        self.assertEqual(wp.read_progress(), [])
        out = {"run_id": "20261123-220000-toyA", "status": "verified", "rounds": 0, "reasons": [], "note": "/n", "report": "/r", "state": "/s"}
        with self.fake_run([(0, out)]):
            res, rc = wp.cmd_prepare(self.cur, D(2026, 11, 23))
        self.assertEqual((rc, res["status"], res["run_id"], res["attempt"]), (0, "verified", "20261123-220000-toyA", 1))
        self.assertEqual(self.run_args, [["read", "toyA", "--claude-model", "opus"]])
        lines = wp.read_progress()
        self.assertEqual((lines[0]["cmd"], lines[0]["action"], lines[0]["status"], lines[0]["attempt"]), ("prepare", "read", "started", 1))
        self.assertEqual((lines[-1]["status"], lines[-1]["run_id"]), ("verified", "20261123-220000-toyA"))

    def test_needs_fix_and_failure_codes(self):
        out = {"run_id": "20261123-220000-toyA", "status": "needs-fix", "rounds": 2, "reasons": ["cross_model"], "note": "/n", "report": "/r", "state": "/s"}
        with self.fake_run([(1, out)]):
            res, rc = wp.cmd_prepare(self.cur, D(2026, 11, 23))
        self.assertEqual((rc, res["status"]), (1, "needs-fix"))
        fail = {"run_id": "20261123-230000-toyA", "status": "failed", "failure": {"stage": "codex-extract", "code": "model_call_failed", "detail": "codex rc=1"}, "status_report": "/x", "state": "/s"}
        with self.fake_run([(2, fail)]):
            res, rc = wp.cmd_prepare(self.cur, D(2026, 11, 23))
        self.assertEqual((rc, res["status"], res["failure"]["code"]), (2, "failed", "model_call_failed"))
        self.assertEqual(wp.read_progress()[-1]["failure"], "model_call_failed")

    def test_resume_selection_and_attempt_limit(self):
        self.add_run(run_id="20261120-100000-toyA", status="failed", failure="model_call_failed", note=False)
        target, _ = wp.select_prepare(self.cur, D(2026, 11, 23))
        self.assertEqual((target["action"], target["run_id"]), ("resume", "20261120-100000-toyA"))
        out = {"run_id": "20261120-100000-toyA", "status": "failed", "failure": {"stage": "codex-extract", "code": "model_timeout", "detail": "t"}, "state": "/s"}
        with self.fake_run([(2, out), (2, out)]):
            res, rc = wp.cmd_prepare(self.cur, D(2026, 11, 23))
            self.assertEqual((res["action"], res["attempt"]), ("resume", 2))
            self.assertEqual(self.run_args[-1], ["resume", "20261120-100000-toyA"])
            res, rc = wp.cmd_prepare(self.cur, D(2026, 11, 25))
            self.assertEqual(res["attempt"], 3)
        s = wp.prep_status(self.cur, self.cur["weeks"][0])
        self.assertEqual(s["state"], "blocked")                                                  # 3회 소진
        self.assertIn("소진", s["detail"])
        target, checked = wp.select_prepare(self.cur, D(2026, 11, 27))
        self.assertIsNone(target)
        self.assertEqual(checked[0]["state"], "blocked")

    def test_safety_stop_and_format_errors_are_not_retried(self):
        for code in ("model_safety_stop", "invalid_output", "integrity"):
            d = self.root / "cache" / "runs" / "20261120-100000-toyA"
            if d.exists():
                shutil.rmtree(d)
                shutil.rmtree(self.out_runs / "20261120-100000-toyA", ignore_errors=True)
            self.add_run(status="failed", failure=code, note=False)
            s = wp.prep_status(self.cur, self.cur["weeks"][0])
            self.assertEqual(s["state"], "blocked", code)
            target, _ = wp.select_prepare(self.cur, D(2026, 11, 23))
            self.assertIsNone(target, code)

    def test_s4_moved_results_keep_guide_source(self):
        """#72 3-3: 결과 폴더를 옮긴 뒤(기록에는 옛 절대 경로) 실제 기록(코드 폴더 root)은 지금 결과 폴더에서 근거 노트를 찾는다 → verified·full.
        시험용 root는 기록 그대로 읽으므로 같은 기록이 '최종 노트 없음'(blocked)이 된다 = 고치기 전의 조용한 실패."""
        rid, old = "20261120-100000-toyA", self.ws / "Outputs" / "paper-pipeline" / "claude" / "runs"
        d = self.add_run()
        st = json.loads((d / "state.json").read_text(encoding="utf-8"))
        st["out_dir"] = str(old / rid)
        st["result"].update(note=str(old / rid / "toyA.md"), report=str(old / rid / "report.md"))
        (d / "state.json").write_text(json.dumps(st), encoding="utf-8")
        entry = self.cur["weeks"][0]
        self.assertEqual(wp.prep_status(self.cur, entry)["state"], "blocked")                    # 시험용 root: 기록 그대로
        with mock.patch.object(wp, "RECORDS", self.root / "cache"), mock.patch.object(wp, "RESULTS", self.out_runs):
            wp.P = wp.Paths(wp.ROOT, self.ws, guide_dir=self.vault, curriculum=self.root / "config" / "curriculum.yaml")
            src, why = wp.note_source(entry)
            self.assertIsNone(why)
            self.assertEqual((src["run_id"], src["note"], src["report"]),
                             (rid, str(self.out_runs / rid / "toyA.md"), str(self.out_runs / rid / "report.md")))
            self.assertEqual(wp.prep_status(self.cur, entry)["state"], "verified")
            self.assertEqual(wp.decide_variant(src, why), ("full", None))
        self.assertFalse(old.exists())

    def test_fix1_linked_run_folder_and_missing_report(self):
        """#72 3-3 수정 1회차: 실제 기록(코드 폴더 root)에서 보고서가 없으면 그 경로를 내지 않는다(F5, 안내 표에는 '없음').
        지금 결과 폴더의 근거 run 폴더가 링크면 해시가 같아도 근거로 쓰지 않는다(F2)."""
        rid = "20261120-100000-toyA"
        d = self.add_run()
        st = json.loads((d / "state.json").read_text(encoding="utf-8"))
        (d / "state.json").write_text(json.dumps(st | {"out_dir": str(self.out_runs / rid)}), encoding="utf-8")
        entry = self.cur["weeks"][0]
        with mock.patch.object(wp, "RECORDS", self.root / "cache"), mock.patch.object(wp, "RESULTS", self.out_runs):
            wp.P = wp.Paths(wp.ROOT, self.ws, guide_dir=self.vault, curriculum=self.root / "config" / "curriculum.yaml")
            (self.out_runs / rid / "report.md").unlink()
            src, why = wp.note_source(entry)
            self.assertEqual((why, src["note"], src["report"]), (None, str(self.out_runs / rid / "toyA.md"), None))
            outside = self.tmp / "outside"
            (self.out_runs / rid).rename(outside)
            (self.out_runs / rid).symlink_to(outside, target_is_directory=True)
            self.assertIsNone(wp.run_summaries("toyA")[0]["note"])
            self.assertEqual(wp.prep_status(self.cur, entry)["state"], "blocked")

    def test_running_run_is_left_alone_until_stale(self):
        fresh = datetime.datetime.now().isoformat(timespec="seconds")
        self.add_run(status="running", updated=fresh, note=False)
        self.assertEqual(wp.prep_status(self.cur, self.cur["weeks"][0])["state"], "running")
        d = self.root / "cache" / "runs" / "20261120-100000-toyA"
        st = json.loads((d / "state.json").read_text(encoding="utf-8"))
        st["updated"] = (datetime.datetime.now() - datetime.timedelta(hours=2)).isoformat(timespec="seconds")
        (d / "state.json").write_text(json.dumps(st), encoding="utf-8")
        self.assertEqual(wp.prep_status(self.cur, self.cur["weeks"][0])["state"], "resumable")

    def test_no_pdf_is_skipped_not_run(self):
        self.add_run()                                                                          # toyA 완료
        target, checked = wp.select_prepare(self.cur, D(2026, 12, 8))                              # 12-07~12-22: toyA·toyB(PDF 없음)·toyC
        self.assertEqual(target["citekey"], "toyC")
        self.assertEqual([c["state"] for c in checked], ["verified", "no_pdf", "ready"])

    def test_status(self):
        self.add_run()
        res, rc = wp.cmd_status(self.cur, D(2026, 12, 7))
        self.assertEqual(rc, 0)
        self.assertEqual(res["current_week"], 1)
        self.assertEqual([w["prepare"] for w in res["weeks"]], ["verified", "no_pdf", "ready"])
        self.assertEqual(res["weeks"][0]["guides"], [])


class TestModelSettings(unittest.TestCase):
    """설정 화면(web/settings/models.json)과 주간 자동화: weekly_paper.py(보호 파일)는 고치지 않는다.
    준비(prepare)는 read <citekey> --claude-model <커리큘럼 모델>만 넘기므로(TestPrepare가 고정) Claude 모델은 커리큘럼 값이고
    Claude 강도·Codex 모델·강도는 paper_run이 화면의 독해 줄에서 정한다(test_model_prefs.Resolve가 같은 인자로 확인).
    안내 산문(guide)은 자기 인자(CLAUDE_ARGS + --model)만 쓰고 화면 파일을 읽지 않는다."""

    def test_weekly_never_reads_the_settings_page(self):
        src = Path(wp.__file__).read_text("utf-8")
        self.assertNotIn("--effort", wp.CLAUDE_ARGS)
        for word in ("paper_models", "MODEL_PREFS", "models.json", "--claude-effort", "--codex-model", "--codex-effort"):
            self.assertNotIn(word, src)


class TestFetch(Base):
    def _resp(self, status, content):
        return types.SimpleNamespace(status_code=status, content=content)

    def test_fetch_paths(self):
        import fetch_pdf
        week3 = self.cur["weeks"][2]
        (self.papers / "toyC.pdf").unlink()
        with mock.patch.object(fetch_pdf, "get_following", lambda url, **k: (self._resp(200, self.pdf_bytes), [{"url": url}], None)):
            res, rc = wp.cmd_fetch(self.cur, 3)
        self.assertEqual((rc, res["status"]), (0, "downloaded"), res)
        self.assertTrue((self.papers / "toyC.pdf").is_file())
        self.assertEqual(res["pages"], 3)
        self.assertEqual(res["arxiv_stamp"], "2211.09527v2")
        self.assertEqual(wp.read_progress()[-1]["status"], "downloaded")
        res, rc = wp.cmd_fetch(self.cur, 3)                                                      # 있으면 건드리지 않는다
        self.assertEqual((rc, res["status"]), (0, "exists"))
        res, rc = wp.cmd_fetch(self.cur, 2)                                                      # 주소 없음(유료)
        self.assertEqual((rc, res["status"]), (2, "manual"))
        (self.papers / "toyC.pdf").unlink()
        with mock.patch.object(fetch_pdf, "get_following", lambda url, **k: (self._resp(200, b"<html>login</html>"), [], None)):
            res, rc = wp.cmd_fetch(self.cur, 3)
        self.assertEqual((rc, res["status"]), (2, "failed"))
        self.assertIn("PDF 아님", res["tried"][0]["reason"])
        self.assertFalse((self.papers / "toyC.pdf").exists())
        with mock.patch.object(fetch_pdf, "get_following", lambda url, **k: (None, [{"url": url, "robots": "불허"}], "robots.txt 불허(처음 주소)")):
            res, rc = wp.cmd_fetch(self.cur, 3)
        self.assertEqual((rc, res["status"]), (2, "failed"))
        self.assertIn("robots.txt 불허", res["tried"][0]["reason"])
        self.assertEqual(week3["citekey"], "toyC")


class TestReviewFixes(Base):
    """2026-11-21 Codex 독립 검토(review-snapshot-1) 반영 사례."""

    def test_lock_held_by_other_descriptor_blocks(self):
        import fcntl
        (self.root / "cache" / "weekly").mkdir(parents=True)
        wp.P.lock.write_text(json.dumps({"pid": 1, "cmd": "prepare", "ts": "t"}), encoding="utf-8")
        self.assertIsNone(wp.lock_holder())                                                     # 파일만 있고 flock이 없으면 안 잡힌 것
        fd = os.open(wp.P.lock, os.O_RDWR)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            self.assertEqual(wp.lock_holder()["cmd"], "prepare")
            res, rc = wp.cmd_precheck(self.cur, "guide", D(2026, 12, 7))
            self.assertEqual((rc, res["run"]), (1, False))
            self.add_run()
            res, rc = wp.cmd_guide(self.cur, D(2026, 12, 7))
            self.assertEqual((rc, res["status"]), (2, "locked"))
            with self.assertRaises(wp.Locked):
                with wp.Lock("guide"):
                    pass
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        self.assertIsNone(wp.lock_holder())                                                     # 풀리면(프로세스 종료 포함) 바로 비어 있다
        with wp.Lock("guide"):
            self.assertEqual(wp.lock_holder()["cmd"], "guide")
        self.assertIsNone(wp.lock_holder())
        self.assertTrue(wp.P.lock.exists())                                                      # 파일은 지우지 않는다

    def test_stale_lock_is_not_possible_with_flock(self):
        (self.root / "cache" / "weekly").mkdir(parents=True)
        wp.P.lock.write_text("", encoding="utf-8")                                              # 죽은 실행이 남긴 파일
        self.assertIsNone(wp.lock_holder())
        self.add_run()
        with self.mock_claude([ok(GOOD)]):
            res, rc = wp.cmd_guide(self.cur, D(2026, 12, 7))
        self.assertEqual(rc, 0)

    def test_run_paper_run_timeout_kills_process_group(self):
        fake = self.root / "scripts" / "paper_run.py"
        fake.parent.mkdir(parents=True, exist_ok=True)
        fake.write_text("import subprocess, sys, time\n"
                        "c = subprocess.Popen([sys.executable, '-c', 'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)'],"
                        " stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
                        "print('CHILD', c.pid, flush=True)\n"
                        "time.sleep(60)\n", encoding="utf-8")
        old_grace = wp.KILL_GRACE_SECONDS
        wp.KILL_GRACE_SECONDS = 1
        try:
            r = wp.run_paper_run(["read", "x"], timeout=2)
        finally:
            wp.KILL_GRACE_SECONDS = old_grace
        self.assertTrue(r["timeout"])
        self.assertEqual(r["rc"], 2)
        gpid = int(r["stdout"].split()[1])
        __import__("time").sleep(0.5)
        with self.assertRaises(ProcessLookupError):
            os.kill(gpid, 0)                                                                     # SIGTERM을 무시한 손자도 SIGKILL로 종료

    def test_numbers_hidden_in_reference_ids_are_not_credited(self):
        note_path = self.out_runs / "custom.md"
        note_path.parent.mkdir(parents=True, exist_ok=True)
        note_path.write_text(NOTE.format(pipeline="verified").replace("- (저자) 데이터셋 1개 (C1) [사실-p.2].", "- (저자) 데이터셋 1개 (C777) [사실-p.2]."), encoding="utf-8")
        note = wp.parse_note(note_path)
        bad = json.loads(json.dumps(GOOD))
        bad["summary"][0] = {"text": "실험을 777회 수행했다.", "refs": ["L1"]}
        errs = wp.check_prose(bad, note)
        self.assertTrue(any("숫자 777" in e for e in errs), errs)

    def test_term_name_page_and_number_checked(self):
        self.add_run()
        note = wp.parse_note(self.out_runs / "20261120-100000-toyA" / "toyA.md")
        bad = json.loads(json.dumps(GOOD))
        bad["terms"][0]["term"] = "ToySet (p.9)"
        self.assertTrue(any("p.9" in e for e in wp.check_prose(bad, note)))

    def test_blocked_row_propagates_through_limitation(self):
        self.add_run()
        note = wp.parse_note(self.out_runs / "20261120-100000-toyA" / "toyA.md")
        prose = json.loads(json.dumps(GOOD))
        prose["summary"] = [{"text": "데이터셋이 하나뿐이다.", "refs": ["L1"]}] + GOOD["summary"][1:]           # L1은 (C1)을 근거로 한다
        self.assertEqual(wp.check_prose(prose, note), [])
        errs = wp.check_prose(prose, note, blocked={"C1"})
        self.assertTrue(any("확인 대기" in e for e in errs), errs)

    def test_questions_and_connections_require_refs(self):
        self.add_run()
        note = wp.parse_note(self.out_runs / "20261120-100000-toyA" / "toyA.md")
        for key in ("questions", "connections"):
            bad = json.loads(json.dumps(GOOD))
            bad[key][0]["refs"] = []
            self.assertTrue(any("refs가 비어" in e for e in wp.check_prose(bad, note)), key)

    def test_user_queue_rows_marked_in_guide(self):
        self.add_run(user_queue=["R1"])
        prose = json.loads(json.dumps(GOOD))
        prose["summary"] = [{"text": "ToySet은 실험용 데이터셋이다.", "refs": ["C1"]}, {"text": "데이터셋이 하나뿐이다.", "refs": ["L1"]},
                            {"text": "이 연구는 장난감 문제를 다룬다.", "refs": ["C1"]}]
        prose["terms"] = [GOOD["terms"][0], GOOD["terms"][1], {"term": "장난감", "kind": "배경", "text": "예시용 문제.", "refs": ["C1"]}]
        prose["questions"] = [{"text": "다른 데이터셋에서도 성립하는가?", "refs": ["C2"]}, {"text": "기준선은 무엇인가?", "refs": ["C2"]},
                              {"text": "문제 정의는 충분한가?", "refs": ["C1"]}]
        prose["connections"] = [{"element": "RQ1", "text": "데이터셋 정의를 참고한다.", "refs": ["C1"]},
                                {"element": "테스트베드", "text": "문제 설정을 참고한다.", "refs": ["C1"]}]
        with self.mock_claude([ok(prose)]):
            res, rc = wp.cmd_guide(self.cur, D(2026, 12, 7))
        self.assertEqual((rc, res["variant"]), (0, "full"), res)
        text = Path(res["path"]).read_text(encoding="utf-8")
        self.assertIn("open_user_items: 1", text)
        self.assertIn("| 1 | **[확인 대기]** 정확도 90% |", text)
        self.assertIn("R1 (사용자 확인 대기) |", text)
        self.assertIn("- [ ] 사용자 확인 대기 1건 판단(R1)", text)
        bad = json.loads(json.dumps(GOOD))                                                        # R1을 근거로 쓰면 2회 불통과 → skeleton
        with self.mock_claude([ok(bad)]):
            res2, _ = wp.cmd_guide(self.cur, D(2026, 12, 7), new_version=True)
        self.assertEqual(res2["variant"], "skeleton")
        self.assertIn("확인 대기", res2["reason"])

    def test_check_ignores_note_parentheses_in_verbatim_sections(self):
        self.add_run()
        od = self.out_runs / "20261120-100000-toyA"
        text = (od / "toyA.md").read_text(encoding="utf-8").replace(
            "- (저자) 데이터셋 1개 (C1) [사실-p.2].", "- (저자) 데이터셋 1개 (C1) [사실-p.2]. 저자는 (근거: 의견을 받아 개정하겠다는 뜻만) 밝힌다.")
        (od / "toyA.md").write_text(text, encoding="utf-8")                                     # 노트 한계 문장 안의 괄호
        with self.mock_claude([ok(GOOD)]):
            res, rc = wp.cmd_guide(self.cur, D(2026, 12, 7))
        self.assertEqual((rc, res["variant"]), (0, "full"))
        chk, crc = wp.cmd_check(Path(res["path"]))
        self.assertEqual(crc, 0, chk["errors"])

    def test_check_detects_tampered_citation(self):
        self.add_run()
        with self.mock_claude([ok(GOOD)]):
            res, _ = wp.cmd_guide(self.cur, D(2026, 12, 7))
        path = Path(res["path"])
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("(근거: R1 p.2)", "(근거: R1 p.9)", 1), encoding="utf-8")
        chk, crc = wp.cmd_check(path)
        self.assertEqual(crc, 1)
        self.assertTrue(any("본문 근거 R1 p.9" in e for e in chk["errors"]), chk["errors"])
        path.write_text(text.replace("(근거: C1 p.1)", "(근거: C9 p.1)", 1), encoding="utf-8")
        chk, crc = wp.cmd_check(path)
        self.assertEqual(crc, 1)
        self.assertTrue(any("노트에 없는 ID" in e for e in chk["errors"]))
        path.write_text(text.replace("## 2. 배경 지식·용어", "5. 지어낸 문장이다. (근거: R1 p.2)\n\n## 2. 배경 지식·용어", 1), encoding="utf-8")
        chk, crc = wp.cmd_check(path)
        self.assertEqual(crc, 1)
        self.assertTrue(any("1절 줄 수" in e for e in chk["errors"]), chk["errors"])

    def test_publish_leaves_no_temp_and_sidecar_first(self):
        self.add_run()
        with self.mock_claude([ok(GOOD)]):
            res, _ = wp.cmd_guide(self.cur, D(2026, 12, 7))
        self.assertEqual([p.name for p in self.vault.iterdir() if p.name.startswith(".")], [])
        self.assertTrue(wp.sidecar_path(Path(res["path"])).is_file())
        with self.assertRaises(FileExistsError):
            wp.publish_new_file(Path(res["path"]), "x")                                           # 같은 이름이면 덮어쓰지 않는다
        self.assertNotEqual(Path(res["path"]).read_text(encoding="utf-8"), "x")

    def test_last_json_and_call_claude_shape(self):
        self.assertIsNone(wp.last_json("[1]"))
        self.assertIsNone(wp.last_json("junk"))
        self.assertEqual(wp.last_json('x\n{"a": 1}'), {"a": 1})
        fake = types.SimpleNamespace(returncode=0, stdout="[1]", stderr="")
        with mock.patch.object(wp.subprocess, "run", lambda *a, **k: fake):
            r = wp.call_claude("p", "m", 5, self.root / "cache" / "weekly" / "logs" / "x.log")
        self.assertEqual((r["ok"], r["code"]), (False, "model_call_failed"))
        with self.assertRaises(ValueError):
            wp.parse_prose("[1, 2]")


class TestReviewFixes2(Base):
    """2차 Codex 검토(review-snapshot-2) 반영 사례."""

    def test_author_limitation_only_counts_as_fact(self):
        note_path = self.out_runs / "custom2.md"
        note_path.parent.mkdir(parents=True, exist_ok=True)
        note_path.write_text(NOTE.format(pipeline="verified").replace("- (AI) 기준선 비교가 없다 (C2) [해석].",
                                                                       "- (AI) 기준선 비교가 없다 (C2) [사실-p.2]."), encoding="utf-8")
        note = wp.parse_note(note_path)
        self.assertFalse(note["limitations"][1]["fact"])                                        # (AI)는 태그가 있어도 사실 근거가 아니다
        bad = json.loads(json.dumps(GOOD))
        bad["summary"][0] = {"text": "기준선 비교가 없다.", "refs": ["L2"]}
        self.assertTrue(any("사실 행이 아닌" in e for e in wp.check_prose(bad, note)))

    def test_attempts_count_legacy_completion_records(self):
        (self.root / "cache" / "weekly").mkdir(parents=True)
        lines = [{"ts": "t", "cmd": "prepare", "action": "resume", "run_id": "r1", "status": "failed", "attempt": 2},      # 옛 형식(시작 기록 없음)
                 {"ts": "t", "cmd": "prepare", "action": "resume", "run_id": "r1", "status": "started", "attempt": 3},
                 {"ts": "t", "cmd": "prepare", "action": "resume", "run_id": "r1", "status": "failed", "attempt": 3},     # 같은 시도의 완료 기록
                 {"ts": "t", "cmd": "prepare", "action": "resume", "run_id": "r2", "status": "started", "attempt": 2}]
        wp.P.progress.write_text("".join(json.dumps(l) + "\n" for l in lines), encoding="utf-8")
        self.assertEqual(wp.attempts_of("r1"), 3)
        self.assertEqual(wp.attempts_of("r2"), 2)
        self.assertEqual(wp.attempts_of("r9"), 1)

    def test_sidecar_never_overwritten(self):
        self.add_run()
        with self.mock_claude([ok(GOOD)]):
            res, _ = wp.cmd_guide(self.cur, D(2026, 12, 7))
        side = wp.sidecar_path(Path(res["path"]))
        before = side.read_text(encoding="utf-8")
        Path(res["path"]).unlink()                                                               # 안내만 사라진 비정상 상태를 흉내 낸다
        bad = json.loads(json.dumps(GOOD)); bad["summary"][0]["text"] = "다른 문장이다."
        with self.mock_claude([ok(bad)]):
            res2, rc2 = wp.cmd_guide(self.cur, D(2026, 12, 7))
        self.assertEqual((rc2, res2["status"]), (1, "exists"))                                   # 기존 원본을 덮지 않는다
        self.assertEqual(side.read_text(encoding="utf-8"), before)

    def test_check_detects_removed_or_swapped_citation_and_appended_text(self):
        self.add_run()
        with self.mock_claude([ok(GOOD)]):
            res, _ = wp.cmd_guide(self.cur, D(2026, 12, 7))
        path = Path(res["path"])
        text = path.read_text(encoding="utf-8")
        cases = {
            "인용 삭제": text.replace(" (근거: R1 p.2)", "", 1),
            "유효한 다른 인용으로 교체": text.replace("(근거: R1 p.2)", "(근거: C1 p.1)", 1),
            "문장 덧붙임": text.replace("정확도 90%를 얻었다.", "정확도 90%를 얻었다. 추가 실험은 999회 수행했다.", 1),
            "용어 이름 변경": text.replace("| ToySet | 실험용 데이터셋. |", "| ToySet 999 | 실험용 데이터셋. |", 1),
            "질문 교체": text.replace("- Q2. 기준선은 무엇인가?", "- Q2. 지어낸 질문인가?", 1),
            "연결 행 삭제": text.replace("| 테스트베드 | 반복 설계를 참고한다. | R1 p.2 |", "| 테스트베드 | (이번 주 해당 없음) | |", 1),
        }
        for name, tampered in cases.items():
            self.assertNotEqual(tampered, text, name)
            path.write_text(tampered, encoding="utf-8")
            chk, crc = wp.cmd_check(path)
            self.assertEqual(crc, 1, name)
        path.write_text(text, encoding="utf-8")
        self.assertEqual(wp.cmd_check(path)[1], 0)

    def test_call_claude_inner_field_types(self):
        base = {"subtype": "success", "is_error": False, "result": "x", "usage": {}, "modelUsage": {}}
        cases = [dict(base, safety_stops="1"), dict(base, result=5), dict(base, usage=[1])]
        for data in cases:
            fake = types.SimpleNamespace(returncode=0, stdout=json.dumps(data), stderr="")
            with mock.patch.object(wp.subprocess, "run", lambda *a, **k: fake):
                r = wp.call_claude("p", "m", 5, self.root / "cache" / "weekly" / "logs" / "x.log")
            if data.get("usage") == [1]:
                self.assertTrue(r["ok"])                                                         # usage 형식만 이상하면 무시한다
            else:
                self.assertEqual((r["ok"], r["code"]), (False, "model_call_failed"), data)
        fake = types.SimpleNamespace(returncode=0, stdout=json.dumps(dict(base, safety_stops=2)), stderr="")
        with mock.patch.object(wp.subprocess, "run", lambda *a, **k: fake):
            r = wp.call_claude("p", "m", 5, self.root / "cache" / "weekly" / "logs" / "x.log")
        self.assertEqual(r["code"], "model_safety_stop")

    def test_bash_gate(self):
        import importlib
        gate = importlib.import_module("bash_gate")
        py = str(gate.PY); root = str(gate.ROOT)
        allow = [f"{py} scripts/weekly_paper.py guide", f"{py} {root}/scripts/weekly_paper.py prepare",
                 f"cd {root} && {py} scripts/weekly_paper.py precheck guide", "ls -la", "date"]
        block = [f"{py} scripts/weekly_paper.py guide --new-version", f"{py} -c 'print(1)'", "cat cache/weekly/progress.jsonl",
                 f"{py} scripts/paper_run.py read x", f"{py} scripts/weekly_paper.py guide; cat AGENTS.md", "ls; cat x", "ls $(cat x)"]
        for c in allow:
            self.assertEqual(gate.decide({"tool_input": {"command": c}, "permission_mode": "bypassPermissions"})[0], "allow", c)
        for c in block:
            self.assertEqual(gate.decide({"tool_input": {"command": c}, "permission_mode": "bypassPermissions"})[0], "block", c)
        self.assertEqual(gate.decide({"tool_input": {"command": "cat x"}, "permission_mode": "default"})[0], "allow")
        self.assertEqual(gate.decide({"tool_input": {"command": "cat x"}})[0], "allow")           # 모드를 모르면 대화 세션으로 본다


class TestBashGateVenv(unittest.TestCase):
    """bash_gate가 허용하는 Python은 설치 폴더 맨 위 .venv/bin/python 하나(글자 그대로, 셸이 한 낱말로 읽는 shlex.quote 꼴).
    옛 가상환경(~/.venvs/paper-pipeline)·다른 Python·저장소 밖·`..`·링크로 돌아 친 경로는 같은 파일을 가리켜도 막는다."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def load(self, repo):
        """bash_gate.py를 repo/paper-pipeline/scripts/에 복사해 불러온다(ROOT·PY가 그 자리에서 계산된다)."""
        dst = repo / "paper-pipeline" / "scripts" / "bash_gate.py"
        dst.parent.mkdir(parents=True)
        shutil.copyfile(Path(wp.__file__).resolve().parent / "bash_gate.py", dst)
        spec = importlib.util.spec_from_file_location("bash_gate_copy", dst)
        gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gate)
        return gate

    @staticmethod
    def verdict(gate, cmd):
        return gate.decide({"tool_input": {"command": cmd}, "permission_mode": "bypassPermissions"})[0]

    def test_allows_the_repo_venv_python_only(self):
        gate = self.load(self.tmp / "repo")
        root, py = gate.ROOT, gate.PY
        self.assertEqual(py, root.parent / ".venv" / "bin" / "python")                          # 설치 폴더 = paper-pipeline의 위
        self.assertEqual(root, (self.tmp / "repo" / "paper-pipeline").resolve())
        allow = [f"{py} scripts/weekly_paper.py guide", f"{py} scripts/weekly_paper.py prepare",     # 주간 자동화 프롬프트의 명령
                 f"{py} {root}/scripts/weekly_paper.py status", f"cd {root} && {py} scripts/weekly_paper.py precheck prepare",
                 f"cd {root}/ && {py} scripts/weekly_paper.py precheck guide", f"{py} scripts/weekly_paper.py guide --today 2026-12-14"]
        old = Path.home() / ".venvs" / "paper-pipeline" / "bin" / "python"
        link = self.tmp / "링크"
        link.symlink_to(root.parent, target_is_directory=True)
        venv = root.parent / ".venv"
        block = [f"{old} scripts/weekly_paper.py guide", "~/.venvs/paper-pipeline/bin/python scripts/weekly_paper.py guide",   # 옛 가상환경(전환 B 뒤 거절)
                 "$HOME/.venvs/paper-pipeline/bin/python scripts/weekly_paper.py guide",
                 f"{self.tmp / 'other' / '.venv' / 'bin' / 'python'} scripts/weekly_paper.py guide",                      # 저장소 밖 .venv
                 f"{root / '.venv' / 'bin' / 'python'} scripts/weekly_paper.py guide",                                      # paper-pipeline 안 .venv
                 f"{root.parent.parent / '.venv' / 'bin' / 'python'} scripts/weekly_paper.py guide",                        # 설치 폴더의 위
                 f"{root}/../.venv/bin/python scripts/weekly_paper.py guide", f"{venv}/../.venv/bin/python scripts/weekly_paper.py guide",  # `..`
                 "../.venv/bin/python scripts/weekly_paper.py guide", ".venv/bin/python scripts/weekly_paper.py guide",    # 상대 경로
                 f"{link}/.venv/bin/python scripts/weekly_paper.py guide", f"cd {link}/paper-pipeline && {py} scripts/weekly_paper.py guide",  # 링크로 돌아 친 경로
                 f"{root.parent}/.VENV/bin/python scripts/weekly_paper.py guide",                                           # 대소문자만 다름
                 "python3 scripts/weekly_paper.py guide", "/usr/bin/python3 scripts/weekly_paper.py guide", "python scripts/weekly_paper.py guide",
                 f"{venv}/bin/python3 scripts/weekly_paper.py guide", f"{venv}/bin/python3.14 scripts/weekly_paper.py guide",  # 같은 venv의 다른 이름
                 f"'{py}' scripts/weekly_paper.py guide", f'"{py}" scripts/weekly_paper.py guide',                          # 안전한 경로는 따옴표 없는 꼴만
                 f"{py} -c 'import os' scripts/weekly_paper.py guide", f"{py} -I scripts/weekly_paper.py guide",
                 f"{py} scripts/weekly_paper.py guide && {old} -c 1", f"{py} scripts/paper_run.py read x"]
        for c in allow:
            self.assertEqual(self.verdict(gate, c), "allow", c)
        for c in block:
            self.assertEqual(self.verdict(gate, c), "block", c)

    def test_repo_path_with_space_and_quote(self):
        """설치 폴더 경로에 공백·따옴표·한글이 있으면 shlex.quote 꼴만 받는다. 따옴표 없이 치면 셸이 경로를 나눠 다른 파일을 실행하므로 막는다."""
        gate = self.load(self.tmp / "내 저장소's dir")
        root, py = gate.ROOT, gate.PY
        qr, qp = shlex.quote(str(root)), shlex.quote(str(py))
        self.assertNotEqual(qp, str(py))
        for c in (f"{qp} scripts/weekly_paper.py guide", f"{qp} scripts/weekly_paper.py prepare", f"{qp} {qr}/scripts/weekly_paper.py status",
                  f"cd {qr} && {qp} scripts/weekly_paper.py precheck guide"):
            self.assertEqual(self.verdict(gate, c), "allow", c)
        for c in (f"{py} scripts/weekly_paper.py guide", f'"{py}" scripts/weekly_paper.py guide', f"cd {root} && {qp} scripts/weekly_paper.py guide",
                  f"{qp} {root}/scripts/weekly_paper.py guide", f"{qp} scripts/weekly_paper.py guide; ls"):
            self.assertEqual(self.verdict(gate, c), "block", c)
        self.assertEqual(shlex.split(f"{qp} scripts/weekly_paper.py guide")[0], str(py))           # 받는 꼴은 셸이 한 낱말(그 Python)로 읽는다

    def test_newline_cannot_chain_a_command(self):
        """셸은 줄바꿈을 명령 구분으로 읽는다. 허용 규칙 어디에도 줄바꿈(\\n·\\r)으로 다른 명령을 붙일 수 없다(ls·date 규칙에 있던 구멍)."""
        gate = self.load(self.tmp / "repo")
        root, py = gate.ROOT, gate.PY
        for c in ("ls x\nrm -rf zz", "ls -la\nid", "ls x\r\nid", "ls x\rid", "date -u\ntouch zz", "date +%F\n\nid",
                  f"{py} scripts/weekly_paper.py guide\nid", f"cd {root} && {py} scripts/weekly_paper.py prepare\nls x",
                  f"{py} scripts/weekly_paper.py status\r\nid", f"{py} scripts/weekly_paper.py guide --today 2026-12-14\nid"):
            self.assertEqual(self.verdict(gate, c), "block", repr(c))
        for c in ("ls -la", "ls", "date", "date +%Y-%m-%d", f"{py} scripts/weekly_paper.py guide\n"):       # 끝의 줄바꿈은 strip으로 없어진다
            self.assertEqual(self.verdict(gate, c), "allow", repr(c))

    def test_ls_date_take_no_shell_expansion(self):
        """ls·date는 셸 확장이 없는 글자만 받는다. zsh 글롭 한정자 `*(e:…:)`·`(+cmd)`는 ls가 돌기 전에 셸이 명령을 실행한다(금지 문자 없이).
        받는 꼴: date, date +%Y-%m-%d, ls [옵션·경로(영문·숫자·. _ / -)]. 무인 세션 기록에 ls·date를 쓴 적이 없어 한글 경로는 받지 않는다."""
        gate = self.load(self.tmp / "repo")
        for c in ("ls", "ls -la", "ls -1 scripts", "ls scripts/weekly_paper.py", "ls ../paper-workspace", "ls /tmp", "ls --help",
                  "date", "date +%Y-%m-%d"):
            self.assertEqual(self.verdict(gate, c), "allow", c)
        for c in ("ls *(e:'touch marker':)", 'ls *(e:"touch marker":)', "ls x(e:id:)", "ls **(+cmd)", "ls *(+cmd)", "ls =ls", "ls ~", "ls ~/x",
                  "ls ^x", "ls x~y", "ls {a,b}", "ls [ab]", "ls ?", "ls *", "ls x*", "ls !x", "ls 'x'", 'ls "x"', "ls x#", "ls %1", "ls @(x)",
                  "ls x=y", "ls x,y", "ls x:y", "ls x+y", "ls \\x", "ls $HOME", "ls x\ty", "ls  x", "ls 논문", "ls(x)",
                  "date +%F", "date -u", "date -s 0101", "date -r /tmp", "date -f x", "date '+%Y-%m-%d'", "date +%Y-%m-%d x", "date =ls", "date *(e:id:)"):
            self.assertEqual(self.verdict(gate, c), "block", c)


class TestOptionalFeature(Base):
    """선택 기능(기본 꺼짐)의 켜고 끄는 조건과 개인 값이 설정에서만 오는지."""

    def test_off_without_curriculum_and_windows_refused(self):
        missing = self.tmp / "없는 커리큘럼.yaml"
        wp.P.curriculum = missing                                                               # 기본 자리에 커리큘럼이 없다 = 꺼짐
        for cmd in (["status"], ["precheck", "guide"], ["precheck", "prepare"], ["prepare"], ["guide"]):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(wp.main(cmd), 1, cmd)
            self.assertEqual(json.loads(out.getvalue())["status"], "off", cmd)
        for argv in (["--curriculum", str(missing), "status"], ["--curriculum", str(self.tmp), "precheck", "guide"]):   # 적은 경로가 없음·폴더 = 설정 오류
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(wp.main(argv), 2, argv)
            self.assertEqual(json.loads(out.getvalue())["status"], "failed", argv)
        self.assertFalse((self.root / "cache").exists())                                         # 아무것도 쓰지 않는다
        with mock.patch.object(wp.paper_os, "IS_WINDOWS", True), self.assertRaises(SystemExit) as cm:
            wp.main(["status"])
        self.assertIn("macOS·Linux", str(cm.exception))
        self.assertFalse(wp.config_file("curriculum.yaml").exists())                              # 시험 자료 폴더 = 받는 분 기본값 = 꺼짐

    def test_guide_dir_rules(self):
        p = wp.Paths(self.root, self.ws, curriculum=self.root / "config" / "curriculum.yaml")
        self.assertEqual(p.guide_dir({}), self.ws / "notes" / "weekly")                          # 비면 <노트 폴더>/weekly(첫 저장 때 만든다)
        self.vault.mkdir()
        self.assertEqual(p.guide_dir({"guide_dir": str(self.vault)}), self.vault.resolve())
        link = self.tmp / "링크 안내"
        link.symlink_to(self.vault, target_is_directory=True)
        for bad in ("주간 논문", str(self.tmp / "오타 폴더"), str(link)):                         # 상대 경로·없는 폴더(오타)·링크는 만들지 않고 멈춘다
            with self.assertRaises(SystemExit, msg=bad):
                p.guide_dir({"guide_dir": bad})
        self.assertFalse((self.tmp / "오타 폴더").exists())

    def test_curriculum_typos_stop(self):
        out = io.StringIO()
        for extra, word in (("gates: true\n", "모르는 칸: gates"), ('connection_elements: "RQ1"\n', "connection_elements")):
            text = CURRICULUM.replace('connection_elements: {RQ1: "RQ1 첫 연구 질문", RQ2: "RQ2 둘째 연구 질문", 테스트베드: 테스트베드}\n', "") + extra
            (self.root / "config" / "curriculum.yaml").write_text(text, encoding="utf-8")
            with contextlib.redirect_stdout(out):
                self.assertEqual(wp.main(["precheck", "guide"]), 2, extra)
            self.assertIn(word, out.getvalue())
        (self.root / "config" / "curriculum.yaml").write_text(CURRICULUM + "backups:\n  - {citekey: toyX, title: Toy X}\n", encoding="utf-8")
        self.assertEqual(wp.load_curriculum()["backups"][0]["citekey"], "toyX")                 # 예비 논문 목록 칸은 받는다
        for bad in ("true", 1, 0, 1.0, 0.0, "false", [], {}):                                    # 정확히 true·false만(1·1.0은 == True라 훅 확인을 건너뛰었다)
            self.cur["gate"] = bad
            res, rc = wp.cmd_precheck(self.cur, "guide", D(2026, 12, 7))
            self.assertEqual((rc, res["run"]), (2, False), repr(bad))
            self.assertIn("true·false", res["reason"])

    def test_elements_from_curriculum(self):
        (self.root / "config" / "curriculum.yaml").write_text(CURRICULUM.replace(
            'connection_elements: {RQ1: "RQ1 첫 연구 질문", RQ2: "RQ2 둘째 연구 질문", 테스트베드: 테스트베드}', "connection_elements: [질문, 데이터]"), encoding="utf-8")
        wp.load_curriculum()
        self.assertEqual((wp.ELEMENTS, wp.ELEMENT_LABELS), (["질문", "데이터"], {"질문": "질문", "데이터": "데이터"}))
        (self.root / "config" / "curriculum.yaml").write_text(CURRICULUM.replace(
            'connection_elements: {RQ1: "RQ1 첫 연구 질문", RQ2: "RQ2 둘째 연구 질문", 테스트베드: 테스트베드}\n', ""), encoding="utf-8")
        wp.load_curriculum()
        self.assertEqual(wp.ELEMENTS, ["연구 질문"])

    def test_prompt_takes_elements_and_research_from_settings(self):
        self.add_run()
        note = wp.parse_note(self.out_runs / "20261120-100000-toyA" / "toyA.md")
        prompt = wp.render_prompt(self.cur, wp.week_entry(self.cur, 1), note, [])
        self.assertIn('"element": "RQ1 | RQ2 | 테스트베드"', prompt)
        self.assertIn("`element`는 RQ1·RQ2·테스트베드 중 하나.", prompt)
        self.assertIn(wp.research_text(), prompt)                                                # research.md 연구주제 요약 그대로
        self.assertNotIn("{{", prompt)
        own = wp.config_file("research.md")
        away = own.rename(own.with_suffix(".away"))
        self.addCleanup(away.rename, own)
        with self.mock_claude([ok(GOOD)]):
            res, rc = wp.cmd_guide(self.cur, D(2026, 12, 7))
        self.assertEqual((rc, res["status"]), (2, "failed"))                                     # 연구 맥락 없이 산문을 만들지 않는다
        self.assertIn("research.md", res["error"])

    def test_sections_9_and_10_follow_the_curriculum(self):
        self.add_run()
        with self.mock_claude([ok(GOOD)]):
            res, _ = wp.cmd_guide(self.cur, D(2026, 12, 7), skeleton=True)
        text = Path(res["path"]).read_text(encoding="utf-8")
        self.assertIn("## 9. 이번 주 할 일", text)
        self.assertNotIn("Notion", text.split("## 9.")[1].split("## 10.")[0])
        self.assertIn("다음 weekly prepare 실행에서 준비", text)
        self.assertIn("| 2 | 실행 보고서·기록 | `results/runs/20261120-100000-toyA/report.md` · state `paper-pipeline/cache/runs/20261120-100000-toyA/state.json` |", text)
        self.assertIn("| 3 | 커리큘럼 | `paper-pipeline/config/curriculum.yaml` 1주차 |", text)
        self.cur.update(notion={"weekly_db": "fake-weekly-db"}, prepare_slot="목·토 22:00", curriculum_label="내 학습 계획")
        with self.mock_claude([ok(GOOD)]):
            res, _ = wp.cmd_guide(self.cur, D(2026, 12, 7), skeleton=True, new_version=True)
        text = Path(res["path"]).read_text(encoding="utf-8")
        self.assertIn("## 9. Notion에 반영할 행동", text)
        self.assertIn("- [ ] 논문 관리 DB: 이 논문 행이 없으면 추가", text)
        self.assertIn("다음 준비 슬롯(목·토 22:00)에서 자동 준비", text)
        self.assertIn("| 3 | 커리큘럼 | `paper-pipeline/config/curriculum.yaml` 1주차 · 내 학습 계획 |", text)

    def test_notion_module_problem_does_not_stop_the_guide(self):
        self.add_run()
        self.cur["notion"] = {"weekly_db": "fake-weekly-db"}
        with self.mock_claude([ok(GOOD)]), mock.patch.dict(sys.modules, {"notion_sync": None}):
            res, rc = wp.cmd_guide(self.cur, D(2026, 12, 7))
        self.assertEqual((rc, res["notion"]["status"]), (0, "failed"))                             # 켠 기능의 고장은 failed(안내 저장은 유효)
        self.assertIn("notion_sync를 불러오지 못함", res["notion"]["error"])

    def test_gate_is_checked_before_unattended_runs(self):
        """gate: true면 precheck가 paper-pipeline/.claude/settings.json의 bash_gate 훅과 그 Python을 확인한다(없으면 2)."""
        self.cur["gate"] = True
        res, rc = wp.cmd_precheck(self.cur, "guide", D(2026, 12, 7))
        self.assertEqual((rc, res["run"]), (2, False))
        self.assertIn("게이트 확인 실패", res["reason"])
        conf = self.root / ".claude" / "settings.json"
        conf.parent.mkdir()
        gate = self.root / "scripts" / "bash_gate.py"
        gate.parent.mkdir(exist_ok=True)
        gate.write_text("", encoding="utf-8")

        def register(py, script=gate, matcher="Bash"):
            conf.write_text(json.dumps({"hooks": {"PreToolUse": [{"matcher": matcher, "hooks": [
                {"type": "command", "onFailure": "block", "command": f"{shlex.quote(str(py))} {shlex.quote(str(script))}"}]}]}}), encoding="utf-8")

        other = self.tmp / "다른 곳" / "bash_gate.py"
        other.parent.mkdir()
        other.write_text("", encoding="utf-8")
        for py, script, matcher, word in ((self.tmp / "없는 python", gate, "Bash", "Python이 없거나"), (sys.executable, self.tmp / "bash_gate.py", "Bash", "이 저장소의"),
                                          (sys.executable, other, "Bash", "이 저장소의"), (sys.executable, gate, "Read", "bash_gate.py 훅(PreToolUse, matcher Bash)이 없다")):
            register(py, script, matcher)
            res, rc = wp.cmd_precheck(self.cur, "guide", D(2026, 12, 7))
            self.assertEqual(rc, 2, word)
            self.assertIn(word, res["reason"])
        conf.write_text("{", encoding="utf-8")
        self.assertIn("읽지 못했다", wp.cmd_precheck(self.cur, "guide", D(2026, 12, 7))[0]["reason"])
        register(sys.executable)
        res, rc = wp.cmd_precheck(self.cur, "guide", D(2026, 12, 7))
        self.assertEqual((rc, res["run"]), (0, True))
        self.cur["gate"] = False
        conf.unlink()
        self.assertEqual(wp.cmd_precheck(self.cur, "guide", D(2026, 12, 7))[1], 0)               # gate가 꺼져 있으면 보지 않는다

    def test_gate_refuses_disabled_or_non_blocking_hooks(self):
        """훅이 있어도 꺼졌거나(disableAllHooks·allowManagedHooksOnly) 막지 못하는 꼴(command 아님·async·asyncRewake·if·짧은 timeout)이면 2.
        onFailure는 "block"일 때만 통과하고 없음·"continue"·다른 값(null·대소문자 다름·true)은 거절한다."""
        self.cur["gate"] = True
        conf = self.root / ".claude" / "settings.json"
        conf.parent.mkdir()
        gate = self.root / "scripts" / "bash_gate.py"
        gate.parent.mkdir(exist_ok=True)
        gate.write_text("", encoding="utf-8")
        good = {"type": "command", "timeout": 10, "onFailure": "block", "command": f"{shlex.quote(sys.executable)} {shlex.quote(str(gate))}"}
        no_on_failure = {k: v for k, v in good.items() if k != "onFailure"}

        def check(handler, **top):
            conf.write_text(json.dumps({**top, "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [handler]}]}}), encoding="utf-8")
            return wp.cmd_precheck(self.cur, "guide", D(2026, 12, 7))

        for handler, top, word in ((good, {"disableAllHooks": True}, "disableAllHooks"), (good, {"disableAllHooks": "yes"}, "disableAllHooks"),
                                   (good, {"allowManagedHooksOnly": True}, "allowManagedHooksOnly"), (good | {"type": "prompt"}, {}, "type이 command"),
                                   (good | {"async": True}, {}, "async"), (good | {"asyncRewake": True}, {}, "asyncRewake"),
                                   (good | {"if": "Bash(git *)"}, {}, "if"), (no_on_failure, {}, '"onFailure": "block"이 없다(없음)'),
                                   (good | {"onFailure": "continue"}, {}, "이 없다('continue')"), (good | {"onFailure": None}, {}, "이 없다(None)"),
                                   (good | {"onFailure": "ignore"}, {}, "이 없다('ignore')"), (good | {"onFailure": "Block"}, {}, "이 없다('Block')"),
                                   (good | {"onFailure": True}, {}, "이 없다(True)"),
                                   (good | {"timeout": 1}, {}, "timeout"), (good | {"timeout": "10"}, {}, "timeout"),
                                   (good | {"command": f"{sys.executable} {gate} --off"}, {}, "꼴이 아니다"), ("문자열 항목", {}, "객체가 아니다")):
            res, rc = check(handler, **top)
            self.assertEqual((rc, res["run"]), (2, False), word)
            self.assertIn(word, res["reason"])
        for handler in (good, {"type": "command", "onFailure": "block", "command": sys.executable, "args": [str(gate)]},   # exec form도 받는다
                        good | {"disableAllHooks": False}):
            self.assertEqual(check(handler, disableAllHooks=False)[1], 0, handler)

    def test_claude_command_comes_from_settings(self):
        self.assertEqual(wp.CLAUDE_ARGS[0], wp.SETTINGS["claude_command"])
        seen = []
        with mock.patch.object(wp.subprocess, "run", side_effect=lambda argv, **k: seen.append(argv) or (_ for _ in ()).throw(FileNotFoundError())):
            r = wp.call_claude("p", "opus", 5, self.tmp / "log")
        self.assertEqual((r["code"], seen[0][0], seen[0][-2:]), ("model_call_failed", wp.SETTINGS["claude_command"], ["--model", "opus"]))


if __name__ == "__main__":
    unittest.main()


class TestNotionSync(Base):
    """notion_sync: 안내 → Notion 읽기 전용 사본 변환과 반영(네트워크 없음, 가짜 클라이언트)."""

    def _guide(self):
        self.add_run()
        with self.mock_claude([ok(GOOD)]):
            res, _ = wp.cmd_guide(self.cur, D(2026, 12, 7))
        return Path(res["path"])

    def test_split_drops_user_section_and_keeps_results(self):
        import notion_sync as ns
        fm, body = ns.split_guide(self._guide().read_text(encoding="utf-8"))
        self.assertEqual(fm["week"], 1)
        self.assertNotIn("### 7.1 나의 정리", body)
        self.assertIn("## 7. 이번 주 학습 활동", body)
        self.assertIn("Notion에 복사하지 않는다", body)
        for h in ("## 0. 서지", "## 1. 쉬운 요약", "## 6. 내 연구주제와의 연결", "## 8. 다음 주 예고", "## 10. 출처"):
            self.assertIn(h, body)

    def test_blocks_and_markdown_conversion(self):
        import notion_sync as ns
        md = ("> [!info] 제목\n> - 하나\n> - 둘\n\n## 절\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n- [ ] 할 일\n- 글머리\n1. 번호\n\n문단 **굵게** `코드`\n\n---\n")
        blocks = ns.to_blocks(md)
        kinds = [b["type"] for b in blocks]
        self.assertEqual(kinds, ["callout", "heading_2", "table", "to_do", "bulleted_list_item", "numbered_list_item", "paragraph", "divider"])
        self.assertEqual(blocks[0]["callout"]["icon"]["emoji"], "ℹ️")
        self.assertEqual(len(blocks[2]["table"]["children"]), 2)                                 # 구분선 행은 뺀다
        rt = blocks[6]["paragraph"]["rich_text"]
        self.assertEqual([x.get("annotations") for x in rt], [None, {"bold": True}, None, {"code": True}])
        long = ns.rich_text("가" * 4500)
        self.assertEqual([len(x["text"]["content"]) for x in long], [2000, 2000, 500])
        nmd = ns.to_notion_markdown(md)
        self.assertIn('<callout icon="ℹ️" color="blue_bg">', nmd)
        self.assertIn("</callout>", nmd)
        self.assertNotIn("[!info]", nmd)

    def test_push_guide_with_fake_client_and_dry_run(self):
        import notion_sync as ns
        path = self._guide()
        nb = {"weekly_db": "fake-weekly-db", "papers_db": "fake-papers-db", "path_root": str(self.ws)}
        dry = ns.push_guide(path, token=None, notion=nb, dry_run=True)
        self.assertEqual((dry["status"], dry["week"], dry["citekey"]), ("dry-run", 1, "toyA"))
        self.assertGreater(dry["blocks"], 10)

        class Fake:
            def __init__(self): self.calls = []
            def find_week_page(self, week): self.calls.append(("find", week)); return "page-w"
            def find_paper_page(self, ck): self.calls.append(("paper", ck)); return "page-p"
            def clear_children(self, pid): self.calls.append(("clear", pid)); return 3
            def append_children(self, pid, blocks): self.calls.append(("append", pid, len(blocks)))
            def update_properties(self, pid, props): self.calls.append(("props", pid, sorted(props)))
        fake = Fake()
        res = ns.push_guide(path, token="t", notion=nb, client=fake)
        self.assertEqual((res["status"], res["page_id"], res["removed_blocks"], res["paper_page"]), ("updated", "page-w", 3, "page-p"))
        self.assertEqual(fake.calls[0], ("find", 1))
        self.assertIn(("clear", "page-w"), fake.calls)
        self.assertTrue(any(c[0] == "append" and c[1] == "page-w" for c in fake.calls))
        self.assertIn(("props", "page-w", ["검증 상태", "안내", "읽기 안내 경로"]), fake.calls)
        self.assertIn(("props", "page-p", ["검증 상태", "읽기 안내"]), fake.calls)

    def test_load_token_and_guide_integration(self):
        import notion_sync as ns
        env = self.root / ".env"
        self.assertIsNone(ns.load_token(env))
        env.write_text("OTHER=1\nNOTION_TOKEN='secret_x'\n", encoding="utf-8")
        self.assertEqual(ns.load_token(env), "secret_x")
        self.add_run()
        with self.mock_claude([ok(GOOD)]):                                                      # 토큰 없음 → skipped
            res, rc = wp.cmd_guide(self.cur, D(2026, 12, 7))
        self.assertEqual((rc, res["notion"]["status"], res["notion"]["reason"]), (0, "skipped", "커리큘럼에 notion 블록 없음(꺼짐)"))
        self.cur["notion"] = {"weekly_db": "fake-weekly-db"}
        with self.mock_claude([ok(GOOD)]):                                                      # 블록은 있으나 토큰 없음 → skipped
            res, rc = wp.cmd_guide(self.cur, D(2026, 12, 7), new_version=True)
        self.assertEqual((rc, res["notion"]["status"]), (0, "skipped"))
        self.assertIn("NOTION_TOKEN 없음", res["notion"]["reason"])
        pushed = []
        with self.mock_claude([ok(GOOD)]), mock.patch.object(ns, "load_token", lambda *a, **k: "t"), \
                mock.patch.object(ns, "push_guide", lambda path, token, **k: pushed.append(path) or {"status": "updated", "page_id": "x"}):
            res, rc = wp.cmd_guide(self.cur, D(2026, 12, 7), new_version=True)
        self.assertEqual((rc, res["notion"]["status"], len(pushed)), (0, "updated", 1))
        with self.mock_claude([ok(GOOD)]), mock.patch.object(ns, "load_token", lambda *a, **k: "t"), \
                mock.patch.object(ns, "push_guide", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Notion API 500"))):
            res, rc = wp.cmd_guide(self.cur, D(2026, 12, 7), new_version=True)
        self.assertEqual((rc, res["notion"]["status"]), (0, "failed"))                             # 안내 저장은 유효
        self.assertIn("Notion API 500", res["notion"]["error"])
        with self.mock_claude([ok(GOOD)]), mock.patch.object(ns, "load_token", lambda *a, **k: "t"):
            res, rc = wp.cmd_guide(self.cur, D(2026, 12, 7), out=str(self.tmp / "trial"))
        self.assertEqual(res["notion"]["reason"], "--out 시험 저장")
        self.assertEqual(wp.read_progress()[-1]["notion"], "skipped")


class TestTutorPlan(Base):
    """7일 튜터 계획(weekly_tutor, <자료 폴더>/config/weekly-tutor.yaml이 있을 때만)과 guide·status·check. 모듈 자체는 test_weekly_tutor.py.
    시험 Paths는 workspace(임시)의 weekly-tutor.yaml·web/을 쓴다."""
    OLD_ROW = ["week", "monday", "stage", "citekey", "pdf", "prepare", "run_id", "detail", "guides"]

    def guide(self, out, **kw):
        with self.mock_claude([ok(GOOD)]):
            res, rc = wp.cmd_guide(self.cur, D(2026, 12, 7), out=str(self.tmp / out), **kw)
        self.assertEqual(rc, 0, res)
        return Path(res["path"]).read_text(encoding="utf-8"), res

    def turn_on(self, text='links:\n  이 컴퓨터: "http://127.0.0.1:8765"\n'):
        (self.ws / "weekly-tutor.yaml").write_text(text, encoding="utf-8")

    def test_off_is_unchanged_and_on_adds_only_the_section(self):
        self.add_run()
        off, _ = self.guide("off")
        st_off, rc = wp.cmd_status(self.cur, D(2026, 12, 8))
        self.assertEqual(rc, 0)
        self.assertEqual([list(r) for r in st_off["weeks"]], [self.OLD_ROW] * 3)                  # 설정 파일이 없으면 status 칸이 그대로
        self.assertNotIn("7일 계획", off)
        self.turn_on()
        on, res = self.guide("on")
        start, end = on.index("## 이번 주 7일 계획 (튜터)"), on.index("## 1. 쉬운 요약")
        self.assertLess(on.index("## 0. 서지"), start)
        self.assertEqual(on[:start] + on[end:], off)                                              # 다른 곳은 한 글자도 바뀌지 않는다
        self.assertIn("[이 컴퓨터](http://127.0.0.1:8765/paper/toyA?tab=tutor)", on[start:end])
        self.assertIn("| 1일 12-07(월) | 지도:", on[start:end])
        chk, crc = wp.cmd_check(Path(res["path"]))
        self.assertEqual((crc, chk["section7"]), (0, "template"), chk)
        st_on, rc = wp.cmd_status(self.cur, D(2026, 12, 8))
        self.assertEqual(rc, 0)
        self.assertEqual([{k: v for k, v in r.items() if k != "tutor"} for r in st_on["weeks"]], st_off["weeks"])
        self.assertEqual([(r["tutor"]["state"], r["tutor"]["day_today"], r["tutor"]["behind"]) for r in st_on["weeks"]],
                         [("none", 2, 1), ("none", None, None), ("none", None, None)])

    def test_reading_only_skeleton_and_bad_settings_still_save_and_pass_check(self):
        self.turn_on()
        self.add_run(pipeline="needs-fix", status="needs-fix")
        text, res = self.guide("ro")
        self.assertEqual(res["variant"], "reading-only")
        self.assertIn("## 이번 주 7일 계획 (튜터)", text)
        self.assertEqual(wp.cmd_check(Path(res["path"]))[1], 0)
        self.add_run(run_id="20261121-100000-toyA")
        text, res = self.guide("sk", skeleton=True)
        self.assertEqual(res["variant"], "skeleton")
        self.assertEqual(wp.cmd_check(Path(res["path"]))[1], 0)
        self.turn_on('links:\n  이 컴퓨터: "https://127.0.0.1:8765"\n')                           # 서버가 받지 않는 꼴: 멈추지 않고 드러낸다
        text, res = self.guide("bad")
        self.assertIn("튜터 링크 설정 오류", text)
        self.assertNotIn("](http", text.split("## 1. 쉬운 요약")[0].split("## 이번 주 7일 계획")[1])
        st, rc = wp.cmd_status(self.cur, D(2026, 12, 8))
        self.assertEqual((rc, st["weeks"][0]["tutor"]["state"]), (0, "config_error"))

    def cli_library(self, name="lib"):
        """새 프로세스 CLI 시험용 자료 폴더(공용 시험 자료 폴더를 건드리지 않게 따로 만든다)."""
        import test_library
        lib = self.tmp / name
        for name in ("papers", "records/runs", "results/runs", "notes", "web", "config"):
            (lib / name).mkdir(parents=True)
        for name in ("settings.yaml", "research.md", "codebook.md", "venues.yaml", "assistants.yaml"):
            shutil.copy(Path(test_library.__file__).resolve().parent / "examples" / name, lib / "config")
        (lib / "config" / "curriculum.yaml").write_text(CURRICULUM, encoding="utf-8")
        return lib

    def cli(self, lib, *args):
        return subprocess.run([sys.executable, "-B", str(Path(wp.__file__).resolve()), "--today", "2026-12-08", *args], capture_output=True, text=True,
                              encoding="utf-8", timeout=120, env=os.environ | {"PAPER_STUDY_LIBRARY": str(lib)})

    def test_cli_bad_settings_keep_status_precheck_and_guide_running(self):
        """설정 파일이 틀려도 새 프로세스의 status·precheck guide·guide --skeleton이 멈추지 않고 오류를 드러낸다(원문은 반사하지 않음)."""
        for k, raw in enumerate(("links: [", 'links:\n  "비밀-이름": "http://secret-host-9:8765/Users/someone"\n')):
            with self.subTest(raw=raw[:12]):
                lib = self.cli_library(f"lib{k}")                                # 경우마다 새 자료 폴더(앞 경우의 안내가 precheck를 1로 만들지 않게)
                (lib / "config" / "weekly-tutor.yaml").write_text(raw, encoding="utf-8")
                r = self.cli(lib, "status")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(json.loads(r.stdout)["weeks"][0]["tutor"]["state"], "config_error")
                r2 = self.cli(lib, "precheck", "guide")
                self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
                r3 = self.cli(lib, "guide", "--skeleton")
                self.assertEqual(r3.returncode, 0, r3.stdout + r3.stderr)
                text = Path(json.loads(r3.stdout)["path"]).read_text(encoding="utf-8")
                self.assertIn("튜터 링크 설정 오류", text)
                for leak in ("secret-host-9", "someone", "비밀-이름"):
                    self.assertNotIn(leak, r.stdout + text)

    @unittest.skipIf(not hasattr(os, "symlink"), "링크를 만들 수 없음")
    def test_cli_link_in_config_folder_still_stops_like_any_config_link(self):
        """Codex M1 판정: 설정 폴더 바로 아래 링크는 이번 변경 전부터 paper_paths가 import에서 거절한다(curriculum.yaml 링크도 같다).
        공통 링크 보호를 풀지 않았음을 고정한다. 이때 precheck가 0이 아닌 코드로 끝나는 것도 기존 동작이다(보고서에 위험으로 적음)."""
        lib = self.cli_library()
        real = self.tmp / "real-weekly-tutor.yaml"
        real.write_text('links:\n  이 컴퓨터: "http://127.0.0.1:8765"\n', encoding="utf-8")
        os.symlink(real, lib / "config" / "weekly-tutor.yaml")
        for args in (("status",), ("precheck", "guide"), ("guide", "--skeleton")):
            with self.subTest(args=args):
                r = self.cli(lib, *args)
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual(r.stdout.strip(), "")
                self.assertIn("paper_paths: 링크", r.stderr)
        self.assertEqual(list((lib / "notes").rglob("*.md")), [])                 # 아무것도 쓰지 않았다

    def test_status_survives_broken_tutor_records_and_guide_never_reads_them(self):
        self.turn_on()
        self.add_run()
        d = self.ws / "web" / "tutor" / "sessions" / "toyA" / "20261207-080000-abcdef"
        d.mkdir(parents=True)
        (d / "session.json").write_text("{깨진 기록", encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = wp.main(["--today", "2026-12-08", "--curriculum", str(self.root / "config" / "curriculum.yaml"), "status"])
        st = json.loads(out.getvalue())
        self.assertEqual((rc, st["lock"], st["weeks"][0]["tutor"]["state"]), (0, None, "unreadable"))
        import weekly_tutor
        with mock.patch.object(weekly_tutor, "days_done", side_effect=RuntimeError("x")):
            (d / "session.json").write_text(json.dumps({"format": "paper-tutor/1", "id": d.name, "citekey": "toyA", "archived": None,
                                                        "map": None, "progress": {}, "answers": {}}), encoding="utf-8")
            st, rc = wp.cmd_status(self.cur, D(2026, 12, 8))
        self.assertEqual((rc, st["weeks"][0]["tutor"]), (0, {"state": "error", "detail": "RuntimeError", "day_today": None, "done_through": None, "behind": None, "archived": None}))
        never = mock.Mock(side_effect=AssertionError("guide는 튜터 기록을 읽지 않는다"))
        with mock.patch.object(weekly_tutor, "_session", never), mock.patch.object(weekly_tutor, "_exported_at", never):
            text, res = self.guide("g")
        self.assertIn("## 이번 주 7일 계획 (튜터)", text)
        never.assert_not_called()
