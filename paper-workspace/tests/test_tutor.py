"""튜터 탭 시험: 지도 → 설명 → 질문 → 한 장 노트 진행·저장·재개·다시 시작, 정답 비노출(요점·모범 답안·채점 기준·다음 질문),
점검에 걸린 응답 숨김, 6점 미만 되돌림과 끝에 다시 묻기, 같은 입력 재사용, 하루·논문 비용 임계값·호출 수, 호출 직전 예약·1건씩·취소(자손 회수)·
시간 상한·lost·장부·기록을 지워도 초기화되지 않음, Codex 표본 검증 하루 1회, 내보내기, 요청 경계·LAN 로그인, XSS(node로 화면 함수).
paper_run은 임시 폴더의 가짜 스크립트(이 컴퓨터의 python)로 바꾼다. 진짜 paper-pipeline·모델·공용 data·Vault는 쓰지 않는다."""
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import helpers
from app import lan as lanmod
from app import tutor as tm
from app.jobs import JobError, RunnerBusy
from app.server import create_app
from test_ideas import alive, wait_for

CK = "sample2007how"
STATIC = helpers.PROJECT / "app" / "static"
BASE = "http://127.0.0.1:8765"
E1, E2 = "첫째 문장이다. 둘째 문장이다.", "고친 첫째 문장이다. 고친 둘째 문장이다."
SECRETS = ("SECRET-POINT", "SECRET-ANSWER", "SECRET-RUBRIC", "SECRET-QUOTE")       # 답하기 전에 화면으로 가면 안 되는 글(가짜 paper_run이 넣는다)

FAKE = r'''
import json, os, signal, subprocess, sys, time
from pathlib import Path
root = Path(__file__).resolve().parent.parent
argv = sys.argv[1:]
req = json.loads(sys.stdin.read())
with open(root / "fake-calls.jsonl", "a", encoding="utf-8") as f:
    f.write(json.dumps({"argv": argv, "req": req, "pid": os.getpid()}, ensure_ascii=False) + "\n")
mf = root / "fake-mode.txt"
mode = mf.read_text().strip() if mf.exists() else "OK"

def done(obj, code=0):
    print(json.dumps(obj, ensure_ascii=False), flush=True)
    sys.exit(code)

if argv[0] == "tutor-export":
    if mode == "EXPORT-FAIL":
        done({"action": "refused", "error": "형식이 아니다"}, 2)
    done({"action": "exported", "path": "/vault/sample2007how-tutor.md", "reason": "새 파일", "sha256": "ab"})
log_dir = Path(argv[argv.index("--log-dir") + 1])
(log_dir / "prompt.txt").write_text("fake prompt SECRET-ANSWER", encoding="utf-8")
op = req["op"]
base = {"op": op, "models": ["fake-model"], "context": {"pages": 2, "pages_included": 2, "prompt_chars": 10, "prompt_sha256": "ab", "warnings": ["경고"], "evil": "<x>"}}
if mode.startswith("SLEEP"):
    def term(*_):
        done(base | {"status": "failed", "failure": {"code": "interrupted", "detail": "SIGTERM"}, "model_called": True, "cost_usd": None}, 2)
    signal.signal(signal.SIGTERM, term)
    kids = [subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"]),
            subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], start_new_session=True)]
    (root / "fake-kids.txt").write_text(" ".join(str(k.pid) for k in kids))
    time.sleep(120)
fail = {"LIMIT": ("usage_limit", "claude rc=1, usage limit reached", True, None), "REFUSE": ("limit_exceeded", "프롬프트가 길다", False, None),
        "LEAK": ("check_failed", "응답에 논문 원문이 40자 이상 연속으로 들어 있다(정답 흘림)", True, 0.07),
        "BUDGET": ("budget_exceeded", "1회 비용 상한 $0.5를 넘어 멈췄다(답은 버림)", True, 0.6)}.get(mode)
if fail:
    done(base | {"status": "failed", "failure": {"code": fail[0], "detail": fail[1]}, "model_called": fail[2], "cost_usd": fail[3]}, 2)
if mode == "CRASH":
    print("Traceback: boom", file=sys.stderr)
    sys.exit(1)
ev = [{"page": 1, "quote": "SECRET-QUOTE " + op, "ok": True, "verdict": "exact", "stated_page": 1}, {"page": 2, "quote": "SECRET-QUOTE none", "ok": False, "verdict": "missing"}]
score = int(mode[5:]) if mode.startswith("SCORE") else 8
results = {
    "map": {"security": True, "concepts": [{"id": f"c{k}", "name": f"개념{k} <b>", "term": "term", "term_found": k == 1, "first": 1, "last": 2, "evil": "SECRET-X",
                                            "points": [{"text": "SECRET-POINT 하나", "page": 1}, {"text": "SECRET-POINT 둘", "page": 2}]} for k in (1, 2)],
            "ladder": [{"step": k, "title": "단계", "focus": None, "can_do": f"{k} 할 일"} for k in range(1, 6)],
            "targets": {g: {"step": 4, "why": "이유"} for g in ("understand", "present", "apply")}},
    "explain": {"pass": True, "wrong": [], "missing": [], "evidence": ev} if mode != "RETRY" else
               {"pass": False, "wrong": [{"page": 1, "yours": "첫째", "place": {"kind": "section", "label": "2"}, "comment": "SECRET-ANSWER"}],
                "missing": [{"page": 2, "place": {"kind": "정답", "label": "SECRET-ANSWER"}}], "evidence": []},
    "questions": {"questions": [{"n": k, "stars": (k + 1) // 2, "concept": "c1" if k % 2 else "c2", "lens": "assumption", "question": f"질문 {k}번?",
                                 "answer": f"SECRET-ANSWER {k}", "rubric": [f"SECRET-RUBRIC {k}"], "evidence": ev[0]} for k in range(1, 11)]},
    "grade": {"score": score, "evidence": ev},
    "verify": {"items": [{"n": x["n"], "score": 5, "evidence": ev} for x in req.get("items", [])]}}
res = results[op]
if mode == "WEIRD":
    res = {"pass": "yes", "concepts": "x", "questions": [1], "score": True, "items": [{"n": 99}]}
done(base | {"status": "done", "result": res, "check": {"errors": [], "warnings": ["w" * 400, 1]}, "model_called": True, "cost_usd": None if op == "verify" else 0.1,
             "model_seconds": 1.0, "wall_seconds": 1.2, "tokens": {"tokens_used": "1,234"}})
'''


class Base(unittest.TestCase):
    def setUp(self):
        self.env = helpers.Env()
        self.addCleanup(self.env.cleanup)
        self.env.add_pdf(CK)
        scripts = self.env.pipeline / "scripts"
        scripts.mkdir(parents=True)
        (scripts / "paper_run.py").write_text(FAKE, encoding="utf-8")
        guide = self.env.pipeline / "config" / "prompts" / "tutor.md"
        guide.parent.mkdir(parents=True)
        guide.write_text("지시문 1판", encoding="utf-8")
        self.settings = self.env.settings(pipeline_python=Path(sys.executable))
        self.runner = self.make_runner()

    def make_runner(self, **kw):
        r = tm.TutorRunner(replace(self.settings, **kw) if kw else self.settings)
        r.poll_interval = 0.02
        r.terminate_grace = 5
        self.addCleanup(r.shutdown)
        return r

    def swap(self, **kw):
        self.runner.shutdown()
        self.runner = self.make_runner(**kw)
        return self.runner

    def mode(self, m):
        (self.env.pipeline / "fake-mode.txt").write_text(m)

    def calls(self, op=None):
        p = self.env.pipeline / "fake-calls.jsonl"
        rows = [json.loads(x) for x in p.read_text("utf-8").splitlines()] if p.exists() else []
        return [r for r in rows if op is None or r["req"].get("op") == op]

    def do(self, fn, *a, mode=None):
        """호출을 시작하고 끝날 때까지 기다린다 → 화면 상태의 세션."""
        if mode:
            self.mode(mode)
        fn(CK, *a)
        self.assertTrue(wait_for(lambda: self.runner.current is None), "호출이 끝나지 않았다")
        return self.state()

    def state(self):
        return self.runner.state(CK)["session"]

    def session(self):
        return self.runner.store.current(CK)[0]

    def to_explain(self):
        return self.do(self.runner.start, "present", mode="OK")

    def to_questions(self):
        self.to_explain()
        for c in ("c1", "c2"):
            self.do(self.runner.explain, c, E1)
        return self.do(self.runner.make_questions)

    def assert_error(self, status, fn, *a, text=""):
        with self.assertRaises(JobError) as cm:
            fn(*a)
        self.assertEqual(cm.exception.status, status, str(cm.exception))
        self.assertIn(text, str(cm.exception))


class FlowTests(Base):
    def test_map_then_explain_until_pass_with_hints_only(self):
        s = self.to_explain()
        self.assertEqual((s["stage"], s["active"], s["goal"]), ("explain", True, "present"))
        self.assertEqual([c["status"] for c in s["concepts"]], ["todo", "todo"])
        self.assertEqual((s["map"]["target"]["step"], s["map"]["pages"], len(s["map"]["ladder"])), (4, 2, 5))
        s = self.do(self.runner.explain, "c1", E1, mode="RETRY")
        a = s["concepts"][0]["attempts"][0]
        self.assertEqual((s["concepts"][0]["status"], a["status"]), ("todo", "retry"))
        self.assertEqual(a["wrong"], [{"page": 1, "place": {"kind": "section", "label": "2"}, "yours": "첫째"}])
        self.assertEqual(a["missing"], [{"page": 2, "place": None}])
        req = self.calls("explain")[0]["req"]
        self.assertEqual((req["text"], req["concept"]["first"], req["model"]), (E1, 1, "opus"))
        self.assertEqual(self.calls("explain")[0]["argv"][:3], ["tutor", "--timeout", "180"])
        n = len(self.calls())
        self.assert_error(409, self.runner.explain, CK, "c1", E1, text="다시 부르지 않았습니다")
        self.assertEqual(len(self.calls()), n)
        s = self.do(self.runner.explain, "c1", E2, mode="OK")
        self.assertEqual((s["concepts"][0]["status"], len(s["concepts"][0]["attempts"]), s["stage"]), ("passed", 2, "explain"))
        self.assertEqual(s["note"]["concepts"][0]["text"], E2)                     # 통과한 문장만(앞 시도는 넣지 않음)
        self.assert_error(409, self.runner.explain, CK, "c1", "다른 첫째다. 다른 둘째다.", text="이미 통과")

    def test_sentence_count_and_input_are_checked_before_calling(self):
        self.to_explain()
        n = len(self.calls())
        for text, status in (("한 문장이다.", 400), ("가. 나. 다. 라. 마.", 400), ("", 400), (None, 400), ("   ", 400), ("가" * 1201, 413), (["x"], 400)):
            with self.subTest(text=str(text)[:20]):
                self.assert_error(status, self.runner.explain, CK, "c1", text)
        for cid in ("c9", None, "../x", ["c1"], {}):
            with self.subTest(cid=cid):
                self.assert_error(404, self.runner.explain, CK, cid, E1)
        self.assertEqual(len(self.calls()), n)
        self.assertEqual(len(tm.sentences("p. 3에 e.g. 72.4%라고 적혔다. 그래서 그렇다고 본다.")), 2)
        s = self.do(self.runner.explain, "c1", "첫째\x00 문장이다.\ud800 둘째 문장이다.")     # 저장할 수 없는 글자는 빼고 저장한다
        self.assertEqual(s["concepts"][0]["attempts"][0]["text"], "첫째 문장이다. 둘째 문장이다.")

    def test_leaked_or_invalid_reply_is_hidden_with_reason_and_cost_kept(self):
        self.to_explain()
        s = self.do(self.runner.explain, "c1", E1, mode="LEAK")
        a = s["concepts"][0]["attempts"][0]
        self.assertEqual((a["status"], a["wrong"], a["missing"], s["concepts"][0]["status"]), ("hidden", [], [], "todo"))
        self.assertIn("정답 흘림", a["reason"])
        self.assertEqual(self.runner.store.usage(CK)["cost_usd"], 0.17)            # 지도 0.1 + 버린 응답 0.07
        s = self.do(self.runner.explain, "c1", E1, mode="OK")                      # 같은 설명을 다시 보낼 수 있다(쓸 수 있는 결과가 없었으므로)
        self.assertEqual(s["concepts"][0]["status"], "passed")
        self.mode("WEIRD")
        s = self.do(self.runner.explain, "c2", E1)
        self.assertEqual((s["concepts"][1]["attempts"][0]["status"], s["concepts"][1]["status"]), ("hidden", "todo"))

    def test_skip_then_questions_one_at_a_time_and_note(self):
        self.to_explain()
        self.do(self.runner.explain, "c1", E1)
        self.assert_error(409, self.runner.make_questions, CK)
        self.runner.skip(CK, "c2")
        self.assert_error(409, self.runner.skip, CK, "c2")
        s = self.state()
        self.assertEqual((s["stage"], s["questions_ready"]), ("questions", False))
        s = self.do(self.runner.make_questions)
        self.assertEqual((s["question"]["n"], s["asked"], s["question_total"]), (1, [], 10))
        req = self.calls("questions")[0]["req"]
        self.assertEqual((req["goal"], req["target"], req["security"], len(req["concepts"]), len(req["ladder"])), ("present", 4, True, 2, 5))
        for n in (2, True, 1.5, "1", None, 99):
            with self.subTest(n=n):
                self.assert_error(409, self.runner.answer, CK, n, "답이다")
        for n in range(1, 11):
            s = self.do(self.runner.answer, n, f"{n}번 답이다")
        self.assertEqual((s["stage"], s["active"], s["question"], len(s["asked"])), ("note", False, None, 10))
        self.assertEqual([c["id"] for c in s["note"]["concepts"]], ["c1"])
        self.assertEqual(len(s["note"]["answers"]), 10)
        self.assertEqual(s["note"]["open"], ["건너뛴 개념: 개념2 <b>"])
        self.assertEqual([e["ok"] for e in s["note"]["concepts"][0]["evidence"]], [True, False])
        self.assert_error(409, self.runner.answer, CK, 1, "또 답한다")

    def test_low_score_returns_to_concept_and_is_asked_again_at_the_end(self):
        self.to_questions()
        s = self.do(self.runner.answer, 1, "틀린 답이다", mode="SCORE5")
        self.assertEqual((s["stage"], s["concepts"][0]["status"], s["concepts"][0]["reopen_by"]), ("explain", "reopen", 1))
        self.assertIsNone(s["question"])
        self.assertIsNone(s["asked"][0]["key"])                                    # 6점 미만이면 모범 답안을 보이지 않는다
        self.assertNotIn("c1", [c["id"] for c in s["note"]["concepts"]])           # 다시 설명할 개념은 노트에서 빠진다
        self.assert_error(409, self.runner.answer, CK, 2, "다음 답이다")             # 먼저 설명으로 돌아간다
        self.assert_error(409, self.runner.explain, CK, "c1", E1, text="앞에 보낸 설명과 같아")
        s = self.do(self.runner.explain, "c1", E2, mode="OK")
        self.assertEqual((s["stage"], s["question"]["n"]), ("questions", 2))        # 낮은 질문은 끝으로
        for n in range(2, 11):
            s = self.do(self.runner.answer, n, f"{n}번 답이다")
        self.assertEqual((s["question"]["n"], s["question"]["retry"]), (1, True))
        self.assert_error(409, self.runner.answer, CK, 1, "틀린 답이다", text="앞에 낸 답과 같아")
        s = self.do(self.runner.answer, 1, "고친 답이다", mode="SCORE6")
        self.assertEqual((s["stage"], [a["score"] for a in s["asked"][0]["answers"]]), ("note", [5, 6]))
        self.assertIn("SECRET-ANSWER 1", s["asked"][0]["key"]["answer"])

    def test_skipped_concept_also_reopens(self):
        self.to_explain()
        self.runner.skip(CK, "c1")
        self.runner.skip(CK, "c2")
        self.do(self.runner.make_questions)
        s = self.do(self.runner.answer, 1, "모른다", mode="SCORE0")
        self.assertEqual((s["concepts"][0]["status"], s["stage"]), ("reopen", "explain"))
        self.runner.skip(CK, "c1")                                                 # 다시 건너뛸 수도 있다
        self.assertEqual(self.state()["question"]["n"], 2)

    def test_progress_resumes_after_restart_of_server_and_restart_archives(self):
        self.to_explain()
        self.do(self.runner.explain, "c1", E1)
        sid = self.session()["id"]
        self.swap()
        s = self.state()
        self.assertEqual((s["id"], s["concepts"][0]["status"], s["stage"]), (sid, "passed", "explain"))
        n = len(self.calls())
        self.runner.restart(CK)
        st = self.runner.state(CK)
        self.assertEqual((st["session"], st["archived"]), (None, 1))
        old = self.runner.store.load_session(CK, sid)                              # 앞 기록은 그대로 보관
        self.assertEqual((old["progress"]["c1"]["status"], bool(old["archived"])), ("passed", True))
        s = self.to_explain()
        self.assertNotEqual(s["id"], sid)
        self.assertEqual((len(self.calls()), s["map"]["reused"], s["concepts"][0]["status"]), (n, True, "todo"))   # 지도는 다시 부르지 않는다
        s = self.do(self.runner.explain, "c1", E1)
        self.assertEqual((s["concepts"][0]["attempts"][0]["reused"], len(self.calls())), (True, n))
        self.assert_error(409, self.runner.start, CK, "present", text="이미 지도")

    def test_questions_are_reused_and_goal_locks(self):
        self.to_questions()
        self.assert_error(409, self.runner.set_goal, CK, "apply")
        n = len(self.calls())
        self.runner.restart(CK)
        self.to_questions()
        self.assertEqual(len(self.calls()), n)
        self.assertTrue(self.session()["questions"]["reused"])
        self.runner.restart(CK)
        self.to_explain()
        self.runner.set_goal(CK, "apply")                                          # 목표가 다르면 질문은 새로 만든다
        self.do(self.runner.explain, "c1", E1)
        self.do(self.runner.explain, "c2", E1)
        self.do(self.runner.make_questions)
        self.assertEqual((len(self.calls()), self.calls("questions")[-1]["req"]["goal"]), (n + 1, "apply"))
        for g in ("win", None, ["present"]):
            with self.subTest(g=g):
                self.assert_error(400, self.runner.set_goal, CK, g)

    def test_changed_prompt_or_pdf_is_not_the_same_input(self):
        self.to_explain()
        self.runner.restart(CK)
        (self.env.pipeline / "config" / "prompts" / "tutor.md").write_text("지시문 2판", encoding="utf-8")
        self.to_explain()
        self.assertEqual(len(self.calls("map")), 2)
        # 설명 절만 고쳤는데 지도까지 다시 불렀다 → 공통 규칙과 그 작업 절만 본다
        guide = "# 제목\n\n## 공통 규칙\n규칙\n\n## 작업 map — 지도\n지도 절\n\n## 작업 explain — 확인\n설명 절\n"
        path = self.env.pipeline / "config" / "prompts" / "tutor.md"
        for text, calls in ((guide, 3), (guide.replace("설명 절", "고친 설명 절").replace("# 제목", "# 새 제목"), 3), (guide.replace("지도 절", "고친 지도 절"), 4),
                            (guide.replace("규칙\n\n", "고친 규칙\n\n", 1), 5)):
            path.write_text(text, encoding="utf-8")
            self.runner.restart(CK)
            self.to_explain()
            self.assertEqual(len(self.calls("map")), calls)
        self.env.add_pdf(CK, pages=3)
        self.assert_error(409, self.runner.explain, CK, "c1", E1, text="PDF가")
        self.runner.restart(CK)
        self.to_explain()
        self.assertEqual(len(self.calls("map")), 6)

    def test_goal_and_paper_validation(self):
        for g in ("", None, "win", ["present"], {}):
            self.assert_error(400, self.runner.start, CK, g)
        self.assert_error(404, self.runner.start, "missing2026x", "present")
        self.assert_error(400, self.runner.start, "../x", "present")
        self.assert_error(404, self.runner.explain, CK, "c1", E1)
        self.assertEqual(self.calls(), [])
        (self.env.papers / f"{CK}.pdf").unlink()
        self.assert_error(404, self.runner.start, CK, "present")


class WeeklyContractTest(Base):
    """주간 학습 status(paper-pipeline scripts/weekly_tutor.py)가 읽는 세션 칸. 그 코드를 import하지 않으므로 같은 값·칸 목록을 여기 적는다
    (그쪽 tests/test_weekly_tutor.py의 session()이 같은 꼴을 만든다). 이 시험이 깨지면 FORMAT을 올리고 weekly_tutor도 고친다."""
    def test_session_fields_read_by_weekly_status(self):
        self.assertEqual((tm.FORMAT, tm.PASS_SCORE, tm.ID_RE.pattern), ("paper-tutor/1", 6, r"^\d{8}-\d{6}-[0-9a-f]{6}$"))
        self.to_questions()
        s = self.do(self.runner.answer, 1, "틀린 답이다", mode="SCORE5")            # 6점 미만 → 개념 reopen
        self.assertEqual(s["concepts"][0]["status"], "reopen")
        sid = self.session()["id"]
        raw = json.loads((self.runner.store.root / "sessions" / CK / sid / "session.json").read_text("utf-8"))
        self.assertEqual((raw["format"], raw["id"], raw["citekey"], raw["archived"]), ("paper-tutor/1", sid, CK, None))
        ids = [c["id"] for c in raw["map"]["concepts"]]
        self.assertTrue(ids and all(isinstance(i, str) for i in ids))
        self.assertEqual(set(raw["progress"]), set(ids))
        self.assertTrue({p["status"] for p in raw["progress"].values()} <= {"todo", "reopen", "passed", "skipped"})
        self.assertIn("reopen", {p["status"] for p in raw["progress"].values()})
        for p in raw["progress"].values():
            self.assertTrue(all(re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", a["at"]) for a in p["attempts"]))
        self.assertEqual([q["n"] for q in raw["questions"]["items"]], list(range(1, 11)))
        last = raw["answers"]["1"][-1]
        self.assertEqual((type(last["score"]), bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", last["at"]))), (int, True))
        self.runner.restart(CK)
        raw = json.loads((self.runner.store.root / "sessions" / CK / sid / "session.json").read_text("utf-8"))
        self.assertTrue(isinstance(raw["archived"], str) and raw["archived"])


class SecretTests(Base):
    """U4·U5: 답하기 전에는 요점·모범 답안·채점 기준·근거·다음 질문을 보내지 않는다(모든 응답을 훑는다)."""

    def leak(self, obj, allow=()):
        text = json.dumps(obj, ensure_ascii=False)
        return [x for x in SECRETS if x in text and x not in allow]

    def test_no_secret_before_answering(self):
        c = create_app(self.settings, None, tutor=self.runner).test_client()
        get = lambda: c.get(f"/api/tutor/{CK}", base_url=BASE).get_json()           # noqa: E731
        post = lambda a, d=None: c.post(f"/api/tutor/{CK}/{a}", base_url=BASE, json=d or {}, headers={"X-Paper-Workspace": "1", "Origin": BASE})   # noqa: E731
        self.mode("OK")
        seen = [post("start", {"goal": "present"}).get_json()]
        wait_for(lambda: self.runner.current is None)
        seen.append(get())
        self.mode("RETRY")
        seen.append(post("explain", {"concept": "c1", "text": E1}).get_json())
        wait_for(lambda: self.runner.current is None)
        seen.append(get())
        self.mode("LEAK")
        post("explain", {"concept": "c1", "text": E2})
        wait_for(lambda: self.runner.current is None)
        seen.append(get())
        for d in seen:
            self.assertEqual(self.leak(d), [])
        self.mode("OK")
        for cid in ("c1", "c2"):
            post("explain", {"concept": cid, "text": "다시 쓴 첫째다. 다시 쓴 둘째다."})
            wait_for(lambda: self.runner.current is None)
        self.assertEqual(self.leak(get(), allow=("SECRET-QUOTE",)), [])            # 통과한 설명의 근거 인용은 한 장 노트에 나온다
        post("questions")
        wait_for(lambda: self.runner.current is None)
        d = get()
        self.assertEqual(self.leak(d, allow=("SECRET-QUOTE",)), [])
        self.assertNotIn("SECRET-QUOTE questions", json.dumps(d))                  # 질문의 근거 인용도 채점 기준이라 보내지 않는다
        self.assertIn("질문 1번?", json.dumps(d, ensure_ascii=False))
        self.assertNotIn("질문 2번?", json.dumps(d, ensure_ascii=False))             # 하나씩 묻는다
        self.mode("SCORE3")
        post("answer", {"n": 1, "text": "답이다"})
        wait_for(lambda: self.runner.current is None)
        d = get()
        self.assertEqual(self.leak(d, allow=("SECRET-QUOTE",)), [])                # 6점 미만이면 아직 보내지 않는다
        self.mode("OK")
        post("explain", {"concept": "c1", "text": "새로 쓴 첫째다. 새로 쓴 둘째다."})
        wait_for(lambda: self.runner.current is None)
        post("answer", {"n": 2, "text": "답이다"})
        wait_for(lambda: self.runner.current is None)
        text = json.dumps(get(), ensure_ascii=False)
        self.assertIn("SECRET-ANSWER 2", text)                                     # 6점 이상인 질문만
        for other in (1, 3, 10):
            self.assertIsNone(re.search(rf"SECRET-(?:ANSWER|RUBRIC) {other}(?!\d)", text))
        self.assertNotIn("SECRET-POINT", text)

    def test_files_are_not_served(self):
        self.to_questions()
        cid = self.session()["questions"]["call"]
        c = create_app(self.settings, None, tutor=self.runner).test_client()
        for path in (f"/api/tutor/{CK}/../calls/{cid}/call.json", f"/data/tutor/calls/{cid}/call.json", f"/static/../../data/tutor/calls/{cid}/call.json",
                     f"/api/pdf?citekey=../data/tutor/calls/{cid}/call.json", f"/api/tutor/{CK}/{cid}"):
            with self.subTest(path=path):
                r = c.get(path, base_url=BASE)
                self.assertIn(r.status_code, (400, 404, 405, 308))
                self.assertNotIn(b"SECRET", r.data)


class DataPlacesNotServedTest(unittest.TestCase):
    """#72: 옮긴 자리(library/records·results·web/lan, 저장소 맨 위 dev)의 파일을 정적 경로·PDF 경로로 꺼낼 수 없다(9장 5).
    저장소 기준 상대 경로(../../../library/…)와 시험 자료 폴더의 절대 경로, 글자를 감춘 꼴을 모두 본다."""

    def test_library_and_dev_files_are_not_served(self):
        env = helpers.Env()
        self.addCleanup(env.cleanup)
        rid = f"20261120-100000-{CK}"
        files = {"library/records/registry.json": env.records / "registry.json",
                 f"library/results/runs/{rid}/{CK}.md": env.out / rid / f"{CK}.md",
                 "library/web/lan/secret.json": env.data / "lan" / "secret.json",
                 "dev/review/20261214-x/evidence.txt": env.root / "dev" / "review" / "20261214-x" / "evidence.txt"}
        for f in files.values():
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("SECRET-PLACE", encoding="utf-8")
        c = create_app(env.settings()).test_client()
        with c.get("/static/index.html", base_url=BASE) as r:
            self.assertEqual(r.status_code, 200)                                              # 정적 경로 자체는 돈다
        for rel, f in files.items():
            enc = rel.replace("/", "%2F")
            for path in (f"/static/../../../{rel}", f"/static/..%2F..%2F..%2F{enc}", f"/static/%2e%2e/%2e%2e/%2e%2e/{rel}",
                         f"/static/{f}", f"/static/{str(f).replace('/', '%2F')}", f"/{rel}", f"/{rel.split('/', 1)[1]}",
                         f"/api/pdf?citekey=../../{rel}", f"/api/pdf?citekey={f.with_suffix('')}"):
                with self.subTest(path=path):
                    r = c.get(path, base_url=BASE)
                    self.assertIn(r.status_code, (400, 404, 405, 308))
                    self.assertNotIn(b"SECRET", r.data)


class CallTests(Base):
    def test_reservation_one_at_a_time_cancel_reaps_and_restores_text(self):
        self.to_explain()
        self.mode("SLEEP")
        self.runner.explain(CK, "c1", E1)
        kids_file = self.env.pipeline / "fake-kids.txt"
        self.assertTrue(wait_for(lambda: kids_file.exists() and len(kids_file.read_text().split()) == 2))
        kids = [int(x) for x in kids_file.read_text().split()]
        self.addCleanup(lambda: [os.kill(k, helpers.KILL) for k in kids if alive(k)])
        s = self.session()                                                         # 호출 직전 예약이 파일에 있다
        rec = self.runner.store.load_call(s["pending"]["call"])
        self.assertEqual((rec["status"], rec["counted"], rec["cost_unknown"], rec["session"]), ("pending", True, True, s["id"]))
        self.assertIn(rec["id"], self.runner.store.ledger.read_text("utf-8"))
        self.assertEqual(self.runner.store.usage(CK)["calls"], 2)
        self.assertEqual(self.state()["pending"]["op"], "explain")
        for fn, a in ((self.runner.explain, ("c2", E1)), (self.runner.skip, ("c2",)), (self.runner.restart, ()), (self.runner.set_goal, ("apply",))):
            self.assert_error(409, fn, CK, *a)
        self.env.add_pdf("other2026x")
        self.assert_error(409, self.runner.start, "other2026x", "present", text="한 번에 1건")
        self.assert_error(409, self.runner.cancel, "other2026x")
        self.runner.cancel(CK)
        self.assertTrue(wait_for(lambda: self.runner.current is None))
        self.assertTrue(wait_for(lambda: not any(alive(k) for k in kids), 5))
        rec = self.runner.store.load_call(rec["id"])
        self.assertEqual((rec["status"], rec["counted"], rec["cost_unknown"], sorted(rec["processes"]["tracked"])), ("cancelled", True, True, helpers.tracked(kids)))
        s = self.state()
        self.assertEqual((s["last"]["status"], s["last"]["text"], s["pending"], s["concepts"][0]["attempts"]), ("cancelled", E1, None, []))
        self.assertIsNone(self.runner.hold)
        self.assertEqual(self.runner.store.usage(CK)["cost_unknown"], 1)

    def test_timeout_terminates_and_counts(self):
        self.to_explain()
        self.runner.timeout_grace = 0
        self.mode("SLEEP")
        with mock.patch.dict(tm.TIMEOUTS, {"explain": 1}):
            self.runner.explain(CK, "c1", E1)
            self.assertTrue(wait_for(lambda: self.runner.current is None))
        kids = [int(x) for x in (self.env.pipeline / "fake-kids.txt").read_text().split()]
        self.assertTrue(wait_for(lambda: not any(alive(k) for k in kids), 5))
        s = self.state()
        self.assertEqual((s["last"]["status"], s["last"]["text"]), ("failed", E1))
        self.assertIn("시간 상한", s["last"]["message"])

    def test_daily_paper_and_call_caps_stop_before_calling(self):
        self.to_explain()                                                          # $0.1
        for kw, word in (({"tutor_daily_cost_usd": 0.1}, "오늘 튜터의 확인된 비용"), ({"tutor_paper_cost_usd": 0.1}, "이 논문의 확인된"), ({"tutor_daily_calls": 1}, "1회")):
            with self.subTest(kw=kw):
                self.swap(**kw)
                self.assert_error(429, self.runner.explain, CK, "c1", E1, text=word)
        self.assertEqual(len(self.calls()), 1)
        self.swap(tutor_daily_cost_usd=0.1)
        self.env.add_pdf("other2026x")
        self.assert_error(429, self.runner.start, "other2026x", "present")          # 하루 상한은 논문을 바꿔도 같다
        self.swap(tutor_paper_cost_usd=0.1)
        self.do(lambda ck: self.runner.start("other2026x", "present"))              # 논문 상한은 그 논문만
        self.assertEqual(len(self.calls("map")), 2)
        self.assertEqual((self.settings.tutor_daily_cost_usd, self.settings.tutor_paper_cost_usd), (3.0, 10.0))

    def test_cost_of_other_days_counts_for_paper_only(self):
        self.to_explain()
        rec = self.runner.store.load_call(self.session()["map"]["call"])
        old = dict(rec, id="20200101-000000-abcdef", created="2020-01-01T00:00:00", cost_usd=5.0)
        (self.runner.store.root / "calls" / old["id"]).mkdir()
        self.runner.store.save_call(old)
        u = self.runner.store.usage(CK)
        self.assertEqual((u["cost_usd"], u["paper_cost_usd"], u["calls"], u["paper_calls"]), (0.1, 5.1, 1, 2))

    def test_deleting_ledger_or_records_does_not_reset_usage(self):
        self.to_explain()
        self.do(self.runner.explain, "c1", E1)
        want = (2, 0.2, 0.2)
        usage = lambda: tuple(self.runner.store.usage(CK)[k] for k in ("calls", "cost_usd", "paper_cost_usd"))   # noqa: E731
        self.assertEqual(usage(), want)
        saved = self.runner.store.ledger.read_bytes()
        self.runner.store.ledger.unlink()                                          # 장부를 지워도 호출 기록으로 센다
        self.assertEqual(usage(), want)
        self.runner.store.ledger.write_bytes(saved)
        shutil.rmtree(self.runner.store.root / "calls")                            # 호출 기록을 지워도 장부로 센다
        self.assertEqual(usage(), want)
        self.runner.restart(CK)                                                    # 다시 시작해도 그대로
        self.assertEqual(usage(), want)
        with open(self.runner.store.ledger, "a", encoding="utf-8") as f:
            f.write("{깨진 줄\n[1]\n")
        self.assertEqual(self.runner.store.usage(CK)["calls"], 4)                  # 읽지 못한 줄은 호출로 센다(비용 미확인)
        self.swap(tutor_daily_cost_usd=0.2)
        self.to_explain()                                                          # 저장된 지도는 상한에 걸려도 다시 쓴다(호출 없음)
        self.assert_error(429, self.runner.explain, CK, "c1", E2)

    def test_ledger_or_session_write_failure_stops_the_call(self):
        self.to_explain()
        n = len(self.calls())
        with mock.patch.object(self.runner.store, "log_usage", side_effect=JobError("장부를 쓰지 못함", 500)):
            self.assert_error(500, self.runner.explain, CK, "c1", E1)
        self.assertEqual((len(self.calls()), self.runner.current, self.session()["pending"]), (n, None, None))
        self.assertEqual(self.runner.store.usage(CK)["calls"], 1)                  # 시작하지 않은 호출은 세지 않는다
        with mock.patch.object(self.runner.store, "save_session", side_effect=JobError("기록을 쓰지 못함", 500)):
            self.assert_error(500, self.runner.explain, CK, "c1", E1)
        self.assertEqual((len(self.calls()), self.runner.current), (n, None))
        self.assertEqual(self.runner.store.usage(CK)["calls"], 1)
        link = self.env.root / "ledger"
        self.runner.store.ledger.rename(link)
        self.runner.store.ledger.symlink_to(link)
        self.assert_error(500, self.runner.explain, CK, "c1", E1)                   # 장부가 링크면 부르지 않는다
        self.assertEqual(len(self.calls()), n)

    def test_result_survives_when_session_save_fails_after_call(self):
        self.to_explain()
        real, hits = self.runner.store.save_session, []

        def flaky(s):
            if not s["pending"] and not hits:
                hits.append(1)
                raise JobError("디스크 꽉 참", 500)
            return real(s)
        with mock.patch.object(self.runner.store, "save_session", side_effect=flaky):
            self.runner.explain(CK, "c1", E1)
            self.assertTrue(wait_for(lambda: self.runner.current is None))
        self.assertTrue(hits)
        n = len(self.calls())
        s = self.state()                                                           # 다음에 볼 때 호출 기록의 결과를 반영한다(다시 부르지 않음)
        self.assertEqual((s["concepts"][0]["status"], s["pending"], len(self.calls())), ("passed", None, n))
        self.assertEqual(len(s["concepts"][0]["attempts"]), 1)

    def test_lost_call_after_server_kill(self):
        self.to_explain()
        s = self.session()
        cid = "20261129-010203-abcdef"
        rec = self.runner.store.load_call(s["map"]["call"])
        self.runner.store.save_call(rec | {"id": cid, "op": "explain", "status": "pending", "cost_usd": None, "created": datetime.datetime.now().isoformat(timespec="seconds")})
        s["pending"] = {"op": "explain", "call": cid, "at": "2026-11-29T01:02:03", "target": "c1", "text": E1}
        self.runner.store.save_session(s)
        with self.assertRaises(RunnerBusy):
            tm.TutorRunner(self.settings)
        self.swap()
        st = self.state()
        self.assertEqual((st["pending"], st["last"]["status"], st["last"]["text"]), (None, "lost", E1))
        self.assertEqual((self.runner.store.load_call(cid)["counted"], self.runner.store.usage(CK)["cost_unknown"]), (True, 1))

    def test_unsaved_result_is_settled_as_lost_not_stuck(self):
        self.to_explain()
        with mock.patch.object(self.runner.store, "save_call", side_effect=[None, JobError("디스크 꽉 참", 500)]), \
                mock.patch.object(self.runner.store, "save_cache", side_effect=JobError("디스크 꽉 참", 500)):
            self.runner.explain(CK, "c1", E1)
            self.assertTrue(wait_for(lambda: self.runner.current is None))
        self.assertEqual(self.runner.store.usage(CK)["cost_usd"], 0.2)              # 비용은 장부에 남는다
        st = self.state()                                                          # 호출 기록도 없지만 멈춰 있지 않는다
        self.assertEqual((st["pending"], st["last"]["status"]), (None, "lost"))
        self.assertEqual(self.runner.store.usage(CK)["calls"], 2)                  # 장부로 센다

    def test_paid_result_is_recovered_from_stdout(self):
        # 결과 저장에 실패하거나(디스크 가득) 서버가 강제 종료된 뒤 paper_run이 끝나면 유료 결과를 잃었다
        self.to_explain()
        real, n = self.runner.store.save_call, []

        def flaky(rec):
            n.append(rec["status"])
            if len(n) == 2:                                                        # 예약은 되고 결과 저장만 실패
                raise JobError("디스크 꽉 참", 500)
            return real(rec)
        with mock.patch.object(self.runner.store, "save_call", side_effect=flaky):
            self.runner.explain(CK, "c1", E1)
            self.assertTrue(wait_for(lambda: self.runner.current is None))
        self.assertEqual(n[:2], ["pending", "done"])
        s = self.state()
        self.assertEqual((s["concepts"][0]["status"], s["pending"], s["last"]), ("passed", None, None))
        self.assertEqual((len(self.calls("explain")), self.runner.store.usage(CK)["cost_usd"]), (1, 0.2))
        for mode, want in (("OK", "passed"), ("LEAK", "todo")):                    # 서버 강제 종료 뒤 남은 출력
            with self.subTest(mode=mode):
                s = self.do(self.runner.explain, "c2", f"{mode} 첫째다. 둘째다.", mode=mode)
                sess, pr = self.session(), None
                pr = sess["progress"]["c2"]
                cid = pr["attempts"][-1]["call"]
                pr["attempts"].pop()
                pr["status"] = "todo"
                sess["pending"] = {"op": "explain", "call": cid, "at": "t", "target": "c2", "text": f"{mode} 첫째다. 둘째다."}
                self.runner.store.save_session(sess)
                rec = self.runner.store.load_call(cid)
                self.runner.store.save_call(rec | {"status": "pending", "result": None, "cost_usd": None, "ended": None})
                self.swap()
                s = self.state()
                self.assertEqual((s["concepts"][1]["status"], s["pending"], len(s["concepts"][1]["attempts"])), (want, None, 1))
                self.assertEqual(self.runner.store.load_call(cid)["cost_usd"], rec["cost_usd"])
                if want == "passed":
                    sess = self.session()
                    sess["progress"]["c2"] = {"status": "todo", "attempts": []}
                    self.runner.store.save_session(sess)

    def test_broken_archived_session_does_not_block_the_current_one(self):
        # 보관한 옛 기록이 깨지면 그 논문의 튜터 전체가 막혔다
        self.to_explain()
        old = self.session()["id"]
        self.runner.restart(CK)
        self.to_explain()                                                          # 같은 초에 다시 시작해도 새 세션이 뒤에 온다
        self.assertGreater(self.session()["id"][:15], old[:15])
        (self.runner.store.root / "sessions" / CK / old / "session.json").write_text("{", encoding="utf-8")
        st = self.runner.state(CK)
        self.assertEqual((st["session"]["stage"], st["archived"]), ("explain", 1))

    def test_failure_kinds(self):
        self.to_explain()
        for mode, counted, word in (("LIMIT", True, "다른 모델로 바꾸지 않음"), ("REFUSE", False, "호출 수에 넣지 않음"), ("CRASH", True, "형식이 다름"), ("BUDGET", True, "1회 비용 상한")):
            with self.subTest(mode=mode):
                before = self.runner.store.usage(CK)["calls"]
                s = self.do(self.runner.explain, "c1", E1, mode=mode)
                self.assertIn(word, s["last"]["message"])
                self.assertEqual((s["last"]["text"], s["concepts"][0]["attempts"]), (E1, []))
                self.assertEqual(self.runner.store.usage(CK)["calls"] - before, int(counted))
        self.assertEqual(self.runner.store.usage(CK)["cost_usd"], 0.7)              # BUDGET의 확인된 비용 0.6도 더한다

    def test_spawn_error_is_not_counted(self):
        self.to_explain()
        self.swap(pipeline_python=self.env.root / "no-python")
        s = self.do(self.runner.explain, "c1", E1)
        self.assertIn("시작하지 못함", s["last"]["message"])
        self.assertEqual(self.runner.store.usage(CK)["calls"], 1)

    def test_unreadable_session_is_reported_not_restarted(self):
        self.to_explain()
        f = self.runner.store.root / "sessions" / CK / self.session()["id"] / "session.json"
        f.write_text("{", encoding="utf-8")
        self.assert_error(409, self.runner.start, CK, "present")
        self.assert_error(409, self.runner.state, CK)
        self.assertEqual(len(self.calls()), 1)

    def test_links_are_refused(self):
        self.to_explain()
        d = self.runner.store.root / "sessions" / CK
        outside = self.env.root / "outside"
        d.rename(outside)
        d.symlink_to(outside, target_is_directory=True)
        self.assertEqual(self.runner.store.session_ids(CK), [])
        with self.assertRaises(JobError):
            self.runner.store.load_session(CK, next(outside.iterdir()).name)
        with self.assertRaises(JobError):
            self.runner.store.save_session({"citekey": CK, "id": "20261129-000000-abcdef"})

    def test_timeouts_match_paper_run(self):
        src = (helpers.PROJECT.parent / "paper-pipeline" / "scripts" / "paper_run.py").read_text("utf-8")
        block = src.split("TUTOR_OPS = {", 1)[1].split("TUTOR_GOALS", 1)[0]
        self.assertEqual(dict((k, int(v)) for k, v in re.findall(r'"(\w+)": \{"timeout": (\d+)', block)), tm.TIMEOUTS)

    def test_one_retry_question_order_and_codex_sample(self):
        self.to_questions()
        self.assert_error(409, self.runner.verify, CK, text="채점된 답이 없습니다")
        for n, m in ((1, "SCORE9"), (2, "SCORE7"), (3, "SCORE6"), (4, "SCORE10")):
            self.do(self.runner.answer, n, f"{n}번 답", mode=m)
        s = self.do(self.runner.verify, mode="OK")
        v = s["verifications"][0]
        self.assertEqual([(x["n"], x["claude"], x["score"]) for x in v["items"]], [(1, 9, 5), (3, 6, 5), (4, 10, 5)])   # 최저·중간·최고
        call = self.calls("verify")[0]
        self.assertEqual((call["req"]["model"], call["req"]["effort"]), ("gpt-6.1-sol", "medium"))
        dumped = json.dumps(call["req"], ensure_ascii=False)
        for bad in ("SECRET", "score", "rubric", "answer"):                        # Claude 점수·모범 답안을 주지 않는다
            self.assertNotIn(bad, dumped)
        self.assertEqual(v["tokens"], {"tokens_used": "1,234"})
        u = self.runner.store.usage(CK)
        self.assertEqual((u["codex_today"], u["codex_calls"], u["cost_unknown"], u["cost_usd"]), (1, 1, 0, 0.8))         # Codex는 비용을 따로 센다
        self.assert_error(429, self.runner.verify, CK, text="하루 1회")
        self.runner.restart(CK)
        self.to_questions()
        self.do(self.runner.answer, 1, "1번 답")
        self.assert_error(429, self.runner.verify, CK)                              # 다시 시작해도 하루 1회


class ServerTests(Base):
    LAN_IP, PORT = "192.168.50.21", 8799
    ACTIONS = ("start", "goal", "explain", "skip", "questions", "answer", "verify", "cancel", "restart", "export")

    def app(self, lan=None, runner=True):
        return create_app(self.settings, None, lan=lan, tutor=self.runner if runner else None)

    def post(self, c, action, data=None, headers=None, base=BASE):
        h = {"X-Paper-Workspace": "1", "Origin": base} if headers is None else headers
        return c.post(f"/api/tutor/{CK}/{action}", base_url=base, json=data if data is not None else {}, headers=h)

    def test_write_requests_need_header_origin_host_and_size(self):
        c = self.app().test_client()
        for a in self.ACTIONS:
            with self.subTest(action=a):
                self.assertEqual(self.post(c, a, headers={}).status_code, 403)
                self.assertEqual(self.post(c, a, headers={"X-Paper-Workspace": "1", "Origin": "http://evil.example"}).status_code, 403)
                self.assertEqual(self.post(c, a, base="http://evil.example:8765").status_code, 403)
                self.assertEqual(self.post(c, a, {"pad": "가" * 6000}).status_code, 413)
        self.assertEqual(c.get(f"/api/tutor/{CK}", base_url="http://evil.example:8765").status_code, 403)
        self.assertEqual(self.post(c, "evil").status_code, 404)
        self.assertIn(c.get("/api/tutor/..%2fx", base_url=BASE).status_code, (404, 405))
        self.assertEqual(c.get("/api/tutor/.hidden", base_url=BASE).status_code, 400)
        self.assertEqual(self.calls(), [])

    def test_lan_and_tailscale_require_login(self):
        from test_lan import PW, make_gate
        self.to_explain()
        gate, _ = make_gate(lanmod.lan_dir(self.settings), ip=self.LAN_IP, port=self.PORT)
        app = self.app(lan=gate)
        base, n = f"http://{self.LAN_IP}:{self.PORT}", len(self.calls())
        c = app.test_client()
        c.environ_base.update({"REMOTE_ADDR": "192.168.50.10", "paper_ws.listener": "lan"})
        r = c.get(f"/api/tutor/{CK}", base_url=base)
        self.assertEqual(r.status_code, 401)
        self.assertNotIn("개념1".encode(), r.data)
        for a in self.ACTIONS:
            with self.subTest(action=a):
                self.assertEqual(self.post(c, a, {"goal": "present", "concept": "c1", "text": E1}, base=base).status_code, 401)
        self.assertEqual((len(self.calls()), self.state()["concepts"][0]["status"]), (n, "todo"))
        self.assertEqual(c.post("/api/login", base_url=base, json={"password": PW}, headers={"X-Paper-Workspace": "1", "Origin": base}).status_code, 200)
        self.assertEqual(c.get(f"/api/tutor/{CK}", base_url=base).status_code, 200)
        self.assertEqual(self.post(c, "skip", {"concept": "c1"}, headers={"X-Paper-Workspace": "1", "Origin": BASE}, base=base).status_code, 403)
        gate.ts_ip, gate.ts_iface = "100.64.10.2", "utun3"                          # Tailscale 소켓도 같은 로그인
        ts_base = f"http://{gate.ts_ip}:{self.PORT}"
        ts = app.test_client()
        ts.environ_base.update({"REMOTE_ADDR": "100.101.102.103", "paper_ws.listener": "tailscale"})
        self.assertEqual(ts.get(f"/api/tutor/{CK}", base_url=ts_base).status_code, 401)
        for a in self.ACTIONS:
            with self.subTest(tailscale=a):
                self.assertEqual(self.post(ts, a, {"goal": "present", "concept": "c1", "text": E1}, base=ts_base).status_code, 401)
        self.assertEqual(ts.get(f"/api/tutor/{CK}", base_url=base).status_code, 403)   # 다른 소켓의 Host
        self.assertEqual(ts.post("/api/login", base_url=ts_base, json={"password": PW}, headers={"X-Paper-Workspace": "1", "Origin": ts_base}).status_code, 200)
        self.assertEqual(ts.get(f"/api/tutor/{CK}", base_url=ts_base).status_code, 200)
        self.assertEqual((len(self.calls()), self.state()["concepts"][0]["status"]), (n, "todo"))

    def test_without_runner_reading_works_and_calls_are_503(self):
        self.to_explain()
        c = self.app(runner=False).test_client()
        d = c.get(f"/api/tutor/{CK}", base_url=BASE).get_json()
        self.assertEqual((d["runner"], d["session"]["stage"], d["current"]), (False, "explain", None))
        self.assertEqual(self.post(c, "skip", {"concept": "c1"}).status_code, 503)

    def test_headers_and_json_only(self):
        self.to_explain()
        r = self.app().test_client().get(f"/api/tutor/{CK}", base_url=BASE)
        self.assertEqual((r.headers["Content-Type"], r.headers["Cache-Control"]), ("application/json", "no-store"))
        self.assertIn("default-src 'self'", r.headers["Content-Security-Policy"])
        self.assertEqual(r.get_json()["limits"]["daily_cost_usd"], 3.0)

    def test_export_passes_only_my_text_and_evidence_to_paper_run(self):
        c = self.app().test_client()
        self.assertEqual(self.post(c, "export").status_code, 409)                  # 통과한 설명이 없다
        self.to_explain()
        self.assertEqual(self.post(c, "export").status_code, 409)
        self.do(self.runner.explain, "c1", E1)
        r = self.post(c, "export")
        self.assertEqual((r.status_code, r.get_json()["action"]), (200, "exported"))
        call = self.calls()[-1]
        self.assertEqual(call["argv"], ["tutor-export", "--", CK])                  # 기본은 paper_run이 정한 Vault 폴더
        self.assertEqual((call["req"]["concepts"][0]["text"], call["req"]["goal"], call["req"]["title"], call["req"]["model"]), (E1, "present", CK, "fake-model"))
        for bad in ("SECRET-POINT", "SECRET-ANSWER", "SECRET-RUBRIC"):
            self.assertNotIn(bad, json.dumps(call["req"], ensure_ascii=False))
        s = self.session()                                                         # 노트 내용이 같으면 날짜가 바뀌어도 같은 요청(같은 내용이면 건너뛰게)
        s["progress"]["c1"]["attempts"][0]["at"] = "2026-01-02T03:04:05"
        self.runner.store.save_session(s)
        self.assertEqual(self.post(c, "export").status_code, 200)
        self.assertEqual(self.calls()[-1]["req"]["updated"], "2026-01-02")
        self.mode("EXPORT-FAIL")
        self.assertEqual(self.post(c, "export").status_code, 409)
        tm.export(replace(self.settings, tutor_export_target=("/tmp/v", "/tmp/l")), CK, runner=lambda cmd, **kw: self.assertIn("--vault-dir", cmd) or mock.Mock(stdout='{"action": "skipped"}', stderr=""))

    def test_pages_and_scripts(self):
        html = (STATIC / "paper.html").read_text("utf-8")
        for want in ('id="tabTutor"', 'data-tab="tutor"', 'id="panelTutor"', 'id="explainCover"', "튜터 진행 중입니다", "해설 열기", 'id="tuText"', 'id="tuRestart"', 'id="tuMore"', 'id="tuWarn"'):
            self.assertIn(want, html)
        for tab in ("tabExplain", "tabTranslate", "tabAssistant", "tabMindmap", "tabRelated"):
            self.assertIn(f'id="{tab}"', html)                                     # 기존 탭은 그대로
        js = (STATIC / "js" / "tutor.js").read_text("utf-8")
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "setAttribute(\"on", "createElement(\"script\")",
                    "DOMParser", "http://", "https://", ".href", "2배", "두 배"):
            with self.subTest(bad=bad):
                self.assertNotIn(bad, js)
        for want in ("논문에 없음 · AI가 짠 것", "근거 확인 안 됨", "원문에서 확인 못 함", "설계 원칙", "절대 상한 아님", "보장하지 않습니다"):
            self.assertIn(want, js)
        for f in ("2배", "두 배"):
            self.assertNotIn(f, html)


class RenderJsTest(unittest.TestCase):
    """tutor.js의 그리는 함수를 node로 돌려 악성 글이 요소가 아닌 글로만 들어가고 덮개가 기억되는지 본다(node가 없으면 건너뜀)."""

    def test_render_with_minimal_dom(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node 없음")
        script = r'''
class Node_ { constructor(t){ this.tagName=t; this.children=[]; this.className=""; this.dataset={}; this._text=""; this.hidden=false; this.on={};
    this.classList={ set:new Set(), toggle:(c,v)=>{ v ? this.classList.set.add(c) : this.classList.set.delete(c); } }; }
  append(...xs){ for (const x of xs) this.children.push(x); }
  addEventListener(k,f){ this.on[k]=f; } click(){ this.on.click && this.on.click({}); }
  set textContent(v){ this._text=String(v); this.children=[]; } get textContent(){ return this._text + this.children.map(c=>c.textContent).join(""); } }
class Text_ { constructor(t){ this.tagName="#text"; this.textContent=t; } }
globalThis.document = { createElement: (t)=>new Node_(t.toUpperCase()), createTextNode: (t)=>new Text_(t), getElementById: ()=>null };
const store = new Map();
globalThis.sessionStorage = { getItem: (k)=>store.get(k) ?? null, setItem: (k,v)=>store.set(k,v) };
const m = await import(process.argv[2]);
const X = '<img src=x onerror=alert(1)><script>alert(1)</script>';
const box = new Node_("DIV");
box.append(m.attemptView({ at: "t", text: X, status: "retry", wrong: [{ page: 2, yours: X, place: { kind: "figure", label: X } }], missing: [{ page: 3, place: { kind: X, label: X } }] }, 1));
box.append(m.attemptView({ at: "t", text: X, status: "hidden", wrong: [], missing: [], reason: X }, 2));
box.append(m.questionView({ n: 1, stars: 3, lens: X, question: X, passed: true, answers: [{ at: "t", text: X, score: 7, evidence: [{ page: 2, quote: X, ok: false }, { page: 1, quote: "q", ok: true }] }], key: { answer: X, rubric: [X] } }));
box.append(m.evidenceList([], "원문에서 확인 못 함"));
const tags = [], chips = [];
const walk = (n) => { tags.push(n.tagName); if ((n.className||"").includes("ptag-fact")) chips.push([n.dataset.page, n.textContent]); (n.children||[]).forEach(walk); };
walk(box);
const mk = () => ({ panel: new Node_("DIV"), cover: new Node_("DIV"), open: new Node_("BUTTON"), toTutor: new Node_("BUTTON"), tutorTab: new Node_("BUTTON") });
const a = mk(); const set = m.initCover({ citekey: "ck1", ...a });
const states = [];
set(false); states.push(a.cover.hidden);
set(true); states.push(a.cover.hidden, a.panel.classList.set.has("covered"));
a.open.click(); states.push(a.cover.hidden, a.panel.classList.set.has("covered"));
set(true); states.push(a.cover.hidden);
const b = mk(); m.initCover({ citekey: "ck1", ...b })(true); states.push(b.cover.hidden);
const c = mk(); m.initCover({ citekey: "ck2", ...c })(true); states.push(c.cover.hidden);
globalThis.sessionStorage = { getItem(){ throw new Error("막힘"); }, setItem(){ throw new Error("막힘"); } };
const d = mk(); m.initCover({ citekey: "ck3", ...d })(true); d.open.click(); states.push(d.cover.hidden);
console.log(JSON.stringify({ tags, chips, text: box.textContent, states }));
'''
        tmp = helpers.Env()
        self.addCleanup(tmp.cleanup)
        run, shim = tmp.root / "run.mjs", tmp.root / "tutor.mjs"
        run.write_text(script, encoding="utf-8")
        shim.write_text((STATIC / "js" / "tutor.js").read_text("utf-8").replace('import { getJSON, postJSON, fmtTime, elapsed, engineName, toolNote, NO_COST } from "./common.js";',
                                                                                "const getJSON=null, postJSON=null, fmtTime=(x)=>x, elapsed=()=>'', engineName=(e)=>(e===\"codex\"?\"Codex\":\"Claude\"), toolNote=()=>'도구 없음', NO_COST='비용 미확인';"), encoding="utf-8")
        p = subprocess.run([node, str(run), shim.as_uri()], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout)
        for bad in ("IMG", "SCRIPT", "A"):
            self.assertNotIn(bad, out["tags"])
        self.assertIn("<script>alert(1)</script>", out["text"])                     # 글로만 남는다
        self.assertIn("근거 확인 안 됨", out["text"])
        self.assertIn("원문에서 확인 못 함", out["text"])
        self.assertEqual(out["chips"][0], ["2", "p.2"])
        # 튜터 아님: 안 덮음 / 진행 중: 덮음 / 해설 열기: 열림 / 그 화면에서 기억 / 다시 열어도 기억 / 다른 논문은 덮음 / 저장소가 막혀도 열림
        self.assertEqual(out["states"], [True, False, True, True, False, True, True, False, True])


if __name__ == "__main__":
    unittest.main()
