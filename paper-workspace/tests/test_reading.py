"""읽은 논문의 읽기 바탕 시험: 출처별 글과 상태(파일 없음·빈칸·양식 그대로·읽을 수 없음), 출처별 건수, 검증 노트 결과 정리와 해시 표시,
노트·안내 두 폴더의 링크·하드 링크·큰 파일·하위 폴더·다른 citekey 거절, NFC 파일 이름, 시험 인스턴스의 기본값(두 폴더를 읽지 않음),
주간 학습이 꺼지면(커리큘럼 없음) 안내 폴더를 읽지 않음, paper-pipeline과의 글자 계약(양식·칸 이름). paper_run은 임시 폴더의 가짜 스크립트다. 사용자의 노트·모델은 쓰지 않는다."""
import dataclasses
import json
import os
import re
import sys
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

import helpers
from app import catalog, config, reading, tutor
from app.jobs import JobError
import paper_paths

CK, CK2 = "sample2007how", "dummy2022sample"
READ_RUN = "20261122-183515-sample2007how"
TUTOR_ID = "20261130-100000-abcdef"
SHA = "ab" * 32

FAKE = r'''
import json, sys
from pathlib import Path
root = Path(__file__).resolve().parent.parent
req = json.loads(sys.stdin.read())
with open(root / "fake-reading.jsonl", "a", encoding="utf-8") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "req": req}, ensure_ascii=False) + "\n")
mf = root / "fake-notes.json"
special = json.loads(mf.read_text("utf-8")) if mf.exists() else {}
notes = []
for p in req["papers"]:
    n = {"citekey": p["citekey"], "run_id": p["run_id"], "status": "ok", "hash": "ok" if p["run_id"] else "none", "sha256": "ab" * 32, "title": "T",
         "year": "2026", "venue": "CCS", "prompt_chars": 1234, "evil": "<x>",
         "fields": {"problem": [{"text": "문제 글", "page": None, "id": None, "refs": [{"id": "C1", "page": 2}, {"id": "../x", "page": 1}]}],
                    "key_results": [{"text": "결과 | 조건 | p.2", "page": 2, "id": "R1", "refs": []}], "defense": [], "benchmark": "x"},
         "rows": [{"id": "R1", "claim": "결과다", "page": 2, "fact": True, "where": "p.2", "quote": "q"}, {"id": "C1", "claim": "주장", "page": None, "fact": False},
                  {"id": "Z9", "claim": "x"}],
         "limits": [{"id": "L1", "who": "저자", "text": "(저자) 한계", "fact": True, "page": 3, "pages": [3], "refs": []},
                    {"id": "L2", "who": "AI", "text": "(AI) 한계", "fact": False, "page": None, "pages": [], "refs": []}]}
    notes.append(n | special.get(p["citekey"], {}))
print(json.dumps({"status": "done", "notes": notes}, ensure_ascii=False))
'''

EXPLAIN = "---\ncitekey: \"{ck}\"\n---\n\n# 제목\n\n## 8. 내 연구와의 연결\n\n- 비밀 AI 글 [해석]\n\n## 나의 메모\n{memo}"
WEEKLY = """---
type: weekly-paper
citekey: "{ck}"
---

# 1주차

## 5. 한계와 비판적 질문
- Q1. AI가 쓴 질문

## 7. 이번 주 학습 활동 (직접 작성)

> AI는 이 절을 채우지 않는다.

### 7.1 나의 정리
{summary}

### 7.2 질문
| # | 질문 | 다음에 확인할 곳 |
|---|---|---|
{rows}

### 7.3 원문 대조 연습 (선택)
- 결과(일치/불일치)와 메모: 대조 메모

## 8. 다음 주 예고
"""
EMPTY_71 = "\n".join(reading.TEMPLATE_71)
EMPTY_72 = "| 1 | | |\n| 2 | | |"

def tutor_session(ck, text="세 번 읽기는 훑기부터 시작한다.", answer="두 번째 읽기에서 그림을 본다."):
    concept = {"id": "c1", "name": "세 번 읽기", "term": "two-step", "term_found": True, "first": 1, "last": 2, "points": [{"text": "비밀 요점", "page": 1}]}
    ev = [{"page": 1, "quote": "q", "ok": True, "verdict": "exact"}]
    base = {"at": "2026-11-30T10:00:00", "call": None, "reused": False}
    return {"format": tutor.FORMAT, "id": TUTOR_ID, "citekey": ck, "created": "2026-11-30T10:00:00", "updated": None, "goal": "understand",
            "map": {"security": False, "concepts": [concept], "ladder": [], "targets": {}},
            "progress": {"c1": {"status": "passed", "attempts": [base | {"text": "틀린 설명", "status": "retry", "wrong": [], "missing": [], "evidence": []},
                                                                 base | {"text": text, "status": "passed", "wrong": [], "missing": [], "evidence": ev}]}},
            "questions": {"items": [{"n": 1, "stars": 2, "lens": "concept", "question": "비밀 질문?", "answer": "비밀 모범 답안", "rubric": ["비밀 기준"], "concept": "c1", "evidence": ev[0]},
                                    {"n": 2, "stars": 3, "lens": "concept", "question": "둘째?", "answer": "답", "rubric": ["r"], "concept": "c1", "evidence": ev[0]}]},
            "answers": {"1": [base | {"text": answer, "score": 8, "evidence": ev}], "2": [base | {"text": "낮은 점수 답", "score": 3, "evidence": ev}]}}


class Base(unittest.TestCase):
    def setUp(self):
        self.env = helpers.Env()
        self.addCleanup(self.env.cleanup)
        for ck in (CK, CK2):
            self.env.add_pdf(ck)
        self.env.add_run(READ_RUN, CK, command="read", status="verified")
        scripts = self.env.pipeline / "scripts"
        scripts.mkdir(parents=True, exist_ok=True)
        (scripts / "paper_run.py").write_text(FAKE, encoding="utf-8")
        self.analysis, self.weekly = self.env.ws / "notes", self.env.ws / "weekly"
        for d in (self.analysis, self.weekly):
            d.mkdir(parents=True, exist_ok=True)
        self.settings = self.env.settings(pipeline_python=Path(sys.executable), vault_dir=self.analysis, weekly_dir=self.weekly)

    def memo(self, ck=CK, memo="", suffix="", fm_ck=None):
        p = self.analysis / f"{ck}-explain{suffix}.md"
        p.write_text(EXPLAIN.format(ck=fm_ck or ck, memo=memo), encoding="utf-8")
        return p

    def guide(self, ck=CK, summary=EMPTY_71, rows=EMPTY_72, name=None, fm_ck=None):
        p = self.weekly / (name or f"2026-11-23 W01 {ck}.md")
        p.write_text(WEEKLY.format(ck=fm_ck or ck, summary=summary, rows=rows), encoding="utf-8")
        return p

    def session(self, ck=CK, s=None):
        d = self.env.data / "tutor" / "sessions" / ck / TUTOR_ID
        d.mkdir(parents=True, exist_ok=True)
        (d / "session.json").write_text(json.dumps(s or tutor_session(ck), ensure_ascii=False) if not isinstance(s, str) else s, encoding="utf-8")
        return d / "session.json"

    def status(self, ck=CK):
        got = reading.my_records(self.settings, ck)
        return {s["kind"]: (s["status"], s["reason"]) for s in got["sources"]}, got["texts"]

    def calls(self):
        p = self.env.pipeline / "fake-reading.jsonl"
        return [json.loads(x) for x in p.read_text("utf-8").splitlines()] if p.exists() else []


class SourceTests(Base):
    def test_nothing(self):
        st, texts = self.status()
        self.assertEqual({k: v[0] for k, v in st.items()}, dict.fromkeys(reading.KINDS, "none"))
        self.assertEqual(texts, [])

    def test_every_source_with_text(self):
        self.memo(memo="\n내 메모다.\n<!-- 주석 -->\n둘째 줄\n")
        self.memo(memo="새 판 메모", suffix="-v2")
        self.session()
        self.guide(summary="- 이 논문이 푸는 문제(한 문장): 읽는 법이다\n- 가장 설득력 있는 근거(쪽):\n  - p.1 그림\n- 동의하지 않거나 의심스러운 점:\n- 내 연구에 가져올 것:\n자유롭게 쓴 줄",
                   rows="| 1 | 왜 세 번인가 | p.2 |\n| 2 | | |")
        st, texts = self.status()
        self.assertEqual({k: v[0] for k, v in st.items()}, {"memo": "ok", "explain": "ok", "answer": "ok", "note": "none", "summary": "ok", "question": "ok"})
        self.assertEqual([(t["id"], t["kind"], t["text"]) for t in texts], [
            ("M1", "memo", "새 판 메모"), ("M2", "memo", "내 메모다.\n\n둘째 줄"), ("M3", "explain", "세 번 읽기는 훑기부터 시작한다."),
            ("M4", "answer", "두 번째 읽기에서 그림을 본다."),
            ("M5", "summary", "- 이 논문이 푸는 문제(한 문장): 읽는 법이다\n- 가장 설득력 있는 근거(쪽):\n  - p.1 그림\n- 내 연구에 가져올 것:\n자유롭게 쓴 줄"),
            ("M6", "question", "1: 왜 세 번인가 — 확인할 곳: p.2")])
        blob = json.dumps(texts, ensure_ascii=False)
        for secret in ("비밀", "AI가 쓴", "틀린 설명", "낮은 점수 답", "대조 메모", "둘째?"):                    # 정답 칸·AI 글·통과하지 못한 글은 내 글이 아니다
            self.assertNotIn(secret, blob)

    def test_blank_template_unreadable_are_told_apart(self):
        self.memo(memo="\n<!-- 여기에 쓴다 -->\n")
        self.guide()
        self.session(s=tutor_session(CK) | {"progress": {"c1": {"status": "todo", "attempts": []}}, "answers": {}})
        st, texts = self.status()
        self.assertEqual({k: v[0] for k, v in st.items()}, {"memo": "blank", "explain": "blank", "answer": "blank", "note": "none", "summary": "template", "question": "template"})
        self.assertEqual(texts, [])
        (self.analysis / f"{CK}-explain.md").write_text(EXPLAIN.format(ck=CK, memo="").replace("## 나의 메모", "## 다른 절"), encoding="utf-8")
        self.guide(summary="", rows=EMPTY_72)
        self.session(s="{broken")
        st, _ = self.status()
        self.assertEqual((st["memo"], st["summary"][0]), (("unreadable", "'나의 메모' 절이 없음"), "blank"))
        self.assertEqual(st["explain"][0], "unreadable")
        for bad in ({"map": {"concepts": [{}]}}, {"progress": {}}, {"answers": {"1": [{"score": "x"}]}}, {"map": "x"}):
            with self.subTest(bad=bad):
                self.session(s=tutor_session(CK) | bad)
                self.assertEqual(self.status()[0]["explain"][0], "unreadable")

    def test_my_own_headings_do_not_cut_the_text(self):                      # 절 안에 쓴 제목에서 글이 조용히 잘렸다
        self.memo(memo="앞\n```\n## 코드 속 제목\n```\n뒤\n## 내가 쓴 제목\n더 쓴 글")
        self.guide(summary="- 내 연구에 가져올 것: 순서\n### 내 생각\n더 쓴 정리", rows="| 1 | 왜 | |\n\n#### 덧붙임\n질문 더\n## 내 결론\n끝")
        texts = {t["kind"]: t["text"] for t in self.status()[1]}
        self.assertEqual(texts["memo"], "앞\n```\n## 코드 속 제목\n```\n뒤\n## 내가 쓴 제목\n더 쓴 글")
        self.assertEqual(texts["summary"], "- 내 연구에 가져올 것: 순서\n### 내 생각\n더 쓴 정리")
        self.assertEqual(texts["question"], "1: 왜\n#### 덧붙임\n질문 더\n## 내 결론\n끝")

    def test_slightly_edited_templates(self):                                # 머리행이 없으면 첫 질문이 빠지고, 빈칸 하나로 빈 양식이 글이 됐다
        self.guide(summary="\n".join(t.replace(" ", "  ", 1) for t in reading.TEMPLATE_71))
        self.assertEqual(self.status()[0]["summary"][0], "template")
        p = self.guide(rows="| 1 | 첫 질문 | p.1 |")
        p.write_text(p.read_text("utf-8").replace("| # | 질문 | 다음에 확인할 곳 |\n|---|---|---|\n", ""), encoding="utf-8")
        self.assertEqual([t["text"] for t in self.status()[1]], ["1: 첫 질문 — 확인할 곳: p.1"])

    def test_one_page_note_is_a_copy_of_the_session(self):
        body = ("---\ncitekey: \"{ck}\"\n---\n\n# 튜터 한 장 노트\n\n## 내 설명(통과한 문장만)\n\n### 세 번 읽기 (two-step, p.1~2)\n\n{a}\n\n- 근거 원문\n"
                "    - “비밀 인용”\n\n## 질문과 내 답(6점 이상)\n\n### Q1 ★★ — 8/10\n\n- 질문: 비밀 질문\n- 내 답: {b}\n- 근거 원문\n    - “q”\n\n## 아직 통과하지 않은 것\n\n- 남은 것\n")
        p = self.analysis / f"{CK}-tutor.md"
        p.write_text(body.format(ck=CK, a="세 번 읽기는 훑기부터 시작한다.", b="앞선 세션의 답 A\\_B &lt;x&gt; 1\\.5"), encoding="utf-8")
        self.session()
        st, texts = self.status()
        self.assertEqual(st["note"][0], "ok")
        self.assertEqual([t["text"] for t in texts if t["kind"] == "note"], ["앞선 세션의 답 A_B <x> 1.5"])      # 같은 글은 다시 넣지 않고, 새 글은 되돌려 쓴다
        p.write_text(body.format(ck=CK, a="세 번 읽기는 훑기부터 시작한다.", b="두 번째 읽기에서 그림을 본다."), encoding="utf-8")
        st, texts = self.status()
        self.assertEqual((st["note"][0], [t for t in texts if t["kind"] == "note"]), ("same", []))

    def test_assistant_talk_is_never_read(self):
        d = self.env.data / "assistant" / "conversations" / CK / "20261130-100000-abcdef"
        d.mkdir(parents=True)
        (d / "conversation.json").write_text(json.dumps({"turns": [{"question": "조교 질문"}]}, ensure_ascii=False), encoding="utf-8")
        with mock.patch("builtins.open", side_effect=self.no_assistant(open)):
            got = reading.collect(self.settings, CK)
        self.assertNotIn("조교 질문", json.dumps(got, ensure_ascii=False))
        src = (helpers.PROJECT / "app" / "reading.py").read_text("utf-8")
        self.assertNotIn("import assistant", src)
        self.assertNotIn("Conversations", src)

    @staticmethod
    def no_assistant(real):
        def opener(path, *a, **k):
            assert "assistant" not in str(path), path
            return real(path, *a, **k)
        return opener

    def test_reading_writes_nothing(self):
        self.memo(memo="메모")
        self.guide()
        self.session()
        before = self.snapshot()
        reading.compare(self.settings, [CK, CK2])
        reading.with_records(self.settings)
        reading.source_counts(self.settings)
        self.assertEqual(self.snapshot(), before)

    def snapshot(self):
        return {str(p): (p.stat().st_size, p.stat().st_mtime_ns) for p in self.env.ws.rglob("*") if p.is_file() and p.name != "fake-reading.jsonl"}

    def test_counts_per_source(self):
        """계획 조건: 읽은 출처별 건수(뒤에 기록을 옮길 때 전후를 대조한다)."""
        self.memo(memo="메모")
        self.memo(memo="", suffix="-v2")
        self.memo(CK2, memo="", fm_ck=CK)
        self.session()
        self.guide(summary="- 내 연구에 가져올 것: 순서")
        self.guide(CK2, name=f"2026-11-30 W02 {CK2}.md")
        self.env.write_registry([{"citekey": CK2, "title": "P", "verify": {"quotes": "pass", "cross_model": "pass"}}])
        (self.env.out.parent / f"{CK2}.md").write_text("x", encoding="utf-8")
        got = reading.source_counts(self.settings)
        self.assertEqual(got, {"papers": 2, "vault": "ok", "note": {"ok(실행, hash ok)": 1, "ok(옛 노트, hash none)": 1},
                               "texts": {"answer": 1, "explain": 1, "memo": 1, "summary": 1}, "memo": {"blank": 1, "ok": 1, "unreadable": 1},
                               "explain": {"ok": 1}, "answer": {"ok": 1}, "summary": {"ok": 1, "template": 1}, "question": {"template": 2}})
        self.assertEqual(reading.with_records(self.settings), [CK])


class NoteTests(Base):
    def test_verified_note_is_asked_by_run_id_with_source_folders(self):
        got = reading.collect(self.settings, CK)
        call = self.calls()[0]
        s = self.settings.main_source
        self.assertEqual(call["argv"], ["reading", "--runs-dir", str(s.runs_root), "--out-dir", str(s.out_root), "--notes-dir", str(self.settings.legacy_notes_dir)])
        self.assertEqual(call["req"], {"op": "notes", "papers": [{"citekey": CK, "run_id": READ_RUN}]})
        n = got["note"]
        self.assertEqual((n["status"], n["hash"], n["sha256"], n["run_id"]), ("ok", "ok", SHA, READ_RUN))
        self.assertNotIn("evil", n)
        self.assertEqual(n["fields"]["defense"], [])
        self.assertEqual(n["fields"]["benchmark"], [])                                       # 형식이 다른 값은 없는 값으로
        self.assertEqual(n["fields"]["problem"][0]["refs"], [{"id": "C1", "page": 2}])
        self.assertEqual([r["id"] for r in n["rows"]], ["R1", "C1"])
        self.assertEqual([(x["who"], x["fact"]) for x in n["limits"]], [("저자", True), ("AI", False)])

    def test_states(self):
        got = reading.compare(self.settings, [CK2, CK])
        self.assertEqual([(p["label"], p["note"]["status"]) for p in got["papers"]], [("P1", "none"), ("P2", "ok")])
        self.assertEqual(got["papers"][0]["note"]["reason"], "검증 노트 없음")
        (self.env.pipeline / "fake-notes.json").write_text(json.dumps({CK: {"status": "unusable", "reason": "검증 노트가 기록된 해시와 다름", "code": "hash_mismatch"}}), encoding="utf-8")
        n = reading.collect(self.settings, CK)["note"]
        self.assertEqual((n["status"], n["code"]), ("unusable", "hash_mismatch"))
        self.assertNotIn("rows", n)                                                          # 해시가 다르면 내용을 쓰지 않는다
        for bad in ({"sha256": "zz"}, {"citekey": "other"}, {"rows": [{"id": ["R1"]}], "limits": "x", "fields": []}):
            with self.subTest(bad=bad):
                (self.env.pipeline / "fake-notes.json").write_text(json.dumps({CK: bad}), encoding="utf-8")
                n = reading.collect(self.settings, CK)["note"]
                self.assertEqual(n["status"], "ok" if "rows" in bad else "unusable")

    def test_paper_run_failures_are_reported(self):
        for script, want in (("import sys; sys.exit(1)", "JSON"), ("print('{\"status\": \"failed\", \"failure\": {\"detail\": \"노트 문제\"}}')", "노트 문제"), ("print('[]')", "JSON")):
            with self.subTest(want=want):
                (self.env.pipeline / "scripts" / "paper_run.py").write_text(script, encoding="utf-8")
                with self.assertRaises(JobError) as cm:
                    reading.collect(self.settings, CK)
                self.assertIn(want, str(cm.exception))
        with self.assertRaises(JobError):
            reading.collect(dataclasses.replace(self.settings, pipeline_python=self.env.root / "none"), CK)

    def test_request_validation(self):
        for cks, code in (([], 400), ("x", 400), ([CK, CK], 400), (["../x"], 400), ([None], 400), (["missing2026x"], 404), ([f"a{k}" for k in range(21)], 413)):
            with self.subTest(cks=str(cks)[:40]), self.assertRaises(JobError) as cm:
                reading.compare(self.settings, cks)
            self.assertEqual(cm.exception.status, code)
        self.assertEqual(self.calls(), [])


class VaultTests(Base):
    def test_off_by_default_and_in_trial_instances(self):
        self.memo(memo="메모")
        off = dataclasses.replace(self.settings, vault_dir=None, weekly_dir=None)
        self.assertEqual({s["status"] for s in reading.my_records(off, CK)["sources"] if s["kind"] in ("memo", "note", "summary", "question")}, {"off"})
        real = config.default_settings()
        self.assertEqual(real.vault_notes, paper_paths.EXPORTS)
        self.assertIsNone(dataclasses.replace(real, data_dir=self.env.data).vault_notes)          # data_dir을 바꾼 시험 인스턴스
        self.assertIsNotNone(dataclasses.replace(real, data_dir=self.env.data, vault_dir=self.analysis).vault_notes)
        self.assertEqual((real.weekly_dir, real.weekly_notes), (None, None))                   # 시험 자료 폴더에는 커리큘럼이 없다 = 주간 꺼짐
        self.assertIsNotNone(dataclasses.replace(real, data_dir=self.env.data, weekly_dir=self.weekly).weekly_notes)

    def test_weekly_place_follows_the_curriculum(self):
        """안내 폴더는 커리큘럼으로 정한다(weekly_paper와 같은 규칙). 커리큘럼이 없으면 꺼짐, 상대 경로면 이유를 보인다."""
        cur = paper_paths.config_file("curriculum.yaml")
        self.assertFalse(cur.exists())
        self.assertEqual(config.weekly_place(), (None, None))
        self.addCleanup(cur.unlink, missing_ok=True)
        for text, want in (("guide_dir: \"\"\n", (paper_paths.EXPORTS / "weekly", None)), (f"guide_dir: \"{self.weekly.as_posix()}\"\n", (self.weekly, None)),
                           ("guide_dir: 주간 논문\n", (None, "커리큘럼 guide_dir가 절대 경로가 아님: 주간 논문")), ("- x\n", (None, "커리큘럼이 '이름: 값' 형식이 아님")),
                           (f"guide_dir: \"{(self.weekly / '없음').as_posix()}\"\n", (None, f"커리큘럼 guide_dir가 없는 폴더이거나 링크임: {(self.weekly / '없음').as_posix()}")),
                           ("a: [\n", (None, "커리큘럼을 읽지 못함(ParserError)"))):
            cur.write_text(text, encoding="utf-8")
            self.assertEqual(config.weekly_place(), want, text)
        self.memo(memo="메모")
        broken = dataclasses.replace(self.settings, weekly_dir=None, weekly_problem="커리큘럼 guide_dir가 절대 경로가 아님: x")
        st = {s["kind"]: (s["status"], s["reason"]) for s in reading.my_records(broken, CK)["sources"]}
        self.assertEqual((st["memo"][0], st["summary"]), ("ok", ("unreadable", "커리큘럼 guide_dir가 절대 경로가 아님: x")))
        self.assertEqual(reading.Vault(broken).view["state"], "unreadable")

    def test_only_top_level_md(self):
        (self.analysis / "설계").mkdir()
        (self.analysis / "설계" / f"{CK}-explain.md").write_text(EXPLAIN.format(ck=CK, memo="비밀 하위 글"), encoding="utf-8")
        (self.weekly / f"{CK}-explain.md").write_text(EXPLAIN.format(ck=CK, memo="비밀 하위 글"), encoding="utf-8")
        (self.analysis / f"{CK}-explain.md").mkdir()
        st, texts = self.status()
        self.assertEqual(st["memo"][0], "unreadable")                                         # 폴더
        self.assertEqual(texts, [])
        opened = []
        real = os.open
        with mock.patch.object(reading.os, "open", side_effect=lambda p, *a, **k: (opened.append(str(p)), real(p, *a, **k))[1]):
            reading.my_records(self.settings, CK)
        self.assertTrue(opened)
        for p in opened:                                                                      # 두 폴더와 그 바로 아래 파일만 연다
            self.assertIn(p, {str(self.analysis), str(self.weekly), f"{CK}-explain.md",          # Windows는 dir_fd가 없어 바로 아래 파일을 전체 경로로 연다
                              str(self.analysis / f"{CK}-explain.md"), str(self.weekly / f"{CK}-explain.md")})

    def test_links_special_big_bad_encoding(self):
        outside = self.env.root / "outside.md"
        outside.write_text(EXPLAIN.format(ck=CK, memo="밖의 글"), encoding="utf-8")
        f = self.analysis / f"{CK}-explain.md"
        f.symlink_to(outside)
        self.assertEqual(self.status()[0]["memo"][0], "unreadable")
        f.unlink()
        os.link(outside, f)
        self.assertEqual(self.status()[0]["memo"][0], "unreadable")                            # 하드 링크
        f.unlink()
        if hasattr(os, "mkfifo"):
            os.mkfifo(f)
            self.assertEqual(self.status()[0]["memo"][0], "unreadable")
            f.unlink()
        f.write_text(EXPLAIN.format(ck=CK, memo="가" * 100_000), encoding="utf-8")
        st, texts = self.status()
        self.assertIn("256 KiB", st["memo"][1])
        f.write_bytes(b"\xff\xfe" + EXPLAIN.format(ck=CK, memo="x").encode())
        self.assertIn("UTF-8", self.status()[0]["memo"][1])
        if os.name != "nt":                                                                   # Windows에는 읽기를 막는 권한 비트가 없다
            f.chmod(0)
            self.addCleanup(f.chmod, 0o600)
            self.assertEqual(self.status()[0]["memo"][0], "unreadable")
            self.assertEqual(self.status()[1], [])
        self.assertNotIn(str(self.env.root), json.dumps(self.status()[0], ensure_ascii=False))   # 이유에 경로를 넣지 않는다

    def test_linked_folders_are_refused(self):
        moved = self.env.root / "moved"
        self.memo(memo="밖의 글")
        self.analysis.rename(moved)
        self.analysis.symlink_to(moved, target_is_directory=True)
        st, texts = self.status()
        self.assertEqual((st["memo"][0], texts), ("unreadable", []))
        self.analysis.unlink()
        moved.rename(self.analysis)
        self.assertEqual(self.status()[0]["memo"][0], "ok")
        self.env.ws.rename(self.env.root / "n")
        self.env.ws.symlink_to(self.env.root / "n", target_is_directory=True)                  # 중간 폴더
        self.assertEqual(reading.Vault(self.settings).view["state"], "unreadable")
        self.env.ws.unlink()
        (self.env.root / "n").rename(self.env.ws)
        self.analysis.rename(moved)
        self.assertEqual(self.status()[0]["memo"][0], "none")                                   # 폴더가 없다

    @unittest.skipIf(os.name == "nt", "Windows에는 POSIX 권한 비트가 없어 폴더·파일을 읽기·쓰기 못 하게 만들 수 없다")
    def test_each_folder_has_its_own_state(self):                             # 한 폴더가 없으면 다른 폴더의 "읽을 수 없음"이 "없음"으로 보였다
        self.weekly.rmdir()
        self.analysis.chmod(0)
        self.addCleanup(self.analysis.chmod, 0o700)
        st, _ = self.status()
        self.assertEqual((st["memo"][0], st["note"][0], st["summary"][0]), ("unreadable", "unreadable", "none"))
        self.assertEqual(reading.Vault(self.settings).view["state"], "unreadable")

    def test_other_citekey_is_refused(self):
        self.memo(memo="남의 메모", fm_ck=CK2)
        self.guide(summary="- 내 연구에 가져올 것: x", fm_ck=CK2)
        st, texts = self.status()
        self.assertEqual((st["memo"], st["summary"][0], texts), (("unreadable", "frontmatter의 citekey가 다름"), "unreadable", []))
        self.assertEqual(reading.my_records(self.settings, CK2)["texts"], [])                   # 이름이 다른 파일은 그쪽 글로도 쓰지 않는다
        for text in ("## 나의 메모\n글", "---\na: &a [*a]\ncitekey: x\n---\n## 나의 메모\n글", "---\ncitekey: [\n---\n## 나의 메모\n글"):   # frontmatter 없음·자기를 가리킴·깨짐
            (self.analysis / f"{CK}-explain.md").write_text(text, encoding="utf-8")
            self.assertEqual(self.status()[0]["memo"][0], "unreadable")

    def test_renamed_guide_is_found_by_frontmatter(self):
        self.guide(summary="- 내 연구에 가져올 것: 순서", name="내 정리.md")
        (self.weekly / "00 안내.md").write_text("# 안내\n", encoding="utf-8")
        self.assertEqual([t["text"] for t in self.status()[1]], ["- 내 연구에 가져올 것: 순서"])

    def test_names_are_compared_in_nfc(self):
        ck = "홍길동2024국내"
        self.env.write_registry([{"citekey": ck, "title": "국내"}])
        nfd = unicodedata.normalize("NFD", f"{ck}-explain.md")
        self.assertNotEqual(nfd, f"{ck}-explain.md")
        (self.analysis / nfd).write_text(EXPLAIN.format(ck=ck, memo="한글 이름 메모"), encoding="utf-8")
        self.assertEqual([t["text"] for t in reading.my_records(self.settings, ck)["texts"]], ["한글 이름 메모"])
        self.assertIn(ck, reading.with_records(self.settings))

    def test_server_never_writes_to_the_vault(self):
        src = (helpers.PROJECT / "app" / "reading.py").read_text("utf-8")
        for bad in ("O_WRONLY", "O_RDWR", "O_CREAT", ".write(", "write_text", "mkdir", "unlink", "rename", "os.replace"):
            self.assertNotIn(bad, src)


class ContractTests(unittest.TestCase):
    """paper-pipeline과 글자로 맞춘 것(그 코드를 import하지 않는다)."""

    def test_fields(self):
        pp = helpers.PROJECT.parent / "paper-pipeline" / "scripts"
        notes = (pp / "reading_notes.py").read_text("utf-8")
        names = re.search(r"^FIELDS = \((.*?)\)$", notes, re.M | re.S).group(1)
        self.assertEqual(re.findall(r'"(\w+)"', names), [n for n, _ in reading.NOTE_FIELDS])
        self.assertIn("## 나의 메모", (helpers.PROJECT.parent / "paper-pipeline" / "config" / "prompts" / "explain.md").read_text("utf-8"))
        run = (pp / "paper_run.py").read_text("utf-8")
        self.assertIn('"max_papers": 20, "max_texts"', run)
        export = (pp / "tutor_export.py").read_text("utf-8")
        for mark in ("## 내 설명(통과한 문장만)", "## 질문과 내 답(6점 이상)", "- 내 답:", "- 근거 원문"):
            self.assertIn(mark, export)


if __name__ == "__main__":
    unittest.main()
