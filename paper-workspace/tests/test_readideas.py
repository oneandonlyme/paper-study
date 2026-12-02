"""읽은 논문 → 빈틈·아이디어 시험: 보낸 글만 요청에 들어감(뺀 글·바뀐 글·나중에 생긴 글 제외), 내 글에서 나온 빈틈의 글 요구,
읽음 표시·노트 해시 확인, 같은 입력 알림, 예약·취소·합산 상한·장부·다시 켜기, 출력 정리(지어낸 번호), 기존 아이디어 그대로, 요청 경계·LAN 로그인,
화면(reading.js)의 XSS·칩·보낼 내용 확인(헤드리스 Chrome, 실제 reading.html). paper_run은 가짜 스크립트다. 모델·진짜 data·Vault는 쓰지 않는다."""
import json
import os
import re
import signal
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import helpers
import test_ideas
import test_reading
from app import ideas as idm
from app import lan as lanmod
from app import readideas, reading
from app.jobs import JobError
from app.readmarks import ReadMarks
from app.server import create_app
from test_ideas import alive, wait_for
from test_layout import STATIC, find_chrome, run_outer
from test_reading import CK, CK2, SHA

BASE = "http://127.0.0.1:8765"
GAP_TEXT = "## 빈틈 1. <img src=x onerror=alert(1)>\n- 근거: 결과다 [사실-P1-R1-p.2].\n- 근거: 사용자는 궁금해했다 [내글-P1-M1].\n- 빈틈: 비었다 [해석].\n- 연구 질문: 무엇인가 [제안].\n- 중요성: 크다 [해석]."

# op notes는 test_reading의 가짜, gaps·ideas와 ideas(기존)는 test_ideas의 가짜를 그대로 쓰고 결과만 바꾼다
FAKE = r'''
import json, sys
from pathlib import Path
root = Path(__file__).resolve().parent.parent
if sys.argv[1] == "reading" and "--log-dir" not in sys.argv:
    exec((root / "fake_notes.py").read_text("utf-8"))
    sys.exit(0)
src = (root / "fake_ideas.py").read_text("utf-8")
if sys.argv[1] == "reading":
    src = src.replace('papers = [{"label"', 'papers = [] if True else [{"label"').replace('"related": len(req["related"])', '"related": 0')
    src = src.replace('base = {"models"', 'papers = [{"label": f"P{k}", "citekey": p["citekey"], "chars": 10} for k, p in enumerate(req["papers"], 1)]\nbase = {"models"')
    src = src.split('text = ("## 아이디어 1.')[0] + (root / "fake_tail.py").read_text("utf-8")
exec(compile(src, "fake", "exec"))
'''
TAIL = r'''
gap = {"n": 1, "title": "<img src=x>", "text": GAP, "refs": ["P1-R1", "P1-M1", "../x", "P99-R1", "G1x"], "bad_refs": 0, "evil": "<x>"}
items = {"P1-R1": {"text": "결과다", "pages": [2, "x"], "fact": True, "evil": 1, "result": "결과 | 조건"}, "P0-R1": {"text": "x"}, "bad": 1}
if mode == "BADREF":
    gap["bad_refs"] = 1
if req["op"] == "gaps":
    text = "# 빈틈 후보\n\n" + GAP
    stats = {"gaps": [gap, gap | {"n": 2, "refs": ["P1-R1"], "title": "둘째", "text": "## 빈틈 2. 둘째\n- 근거: x [사실-P1-R1-p.2]."}, "x"], "cited_items": items}
else:
    text = "## 아이디어 1. 시험\n\n### 동기와 근거\n- 출발 [빈틈-G1].\n- 결과다 [사실-P1-R1-p.2].\n\n### 탑티어 기준 자가 평가(일반 기준)\n- 새로움: 3/5 — 근거 [해석]."
    stats = {"ideas": [{"n": 1, "title": "시험", "units": 3, "fact": 1, "해석": 1, "제안": 0, "scores": {"새로움": 3}, "refs": ["G1", "P1-R1", "nope"]}], "cited_items": items}
check = {"pass": True, "errors": [], "warnings": [], "stats": stats}
done(base | {"op": req["op"], "status": "generated", "text": text, "check": check, "model_called": True, "cost_usd": 0.5, "main_model": "fake-main",
             "wall_seconds": 1.2, "tokens": {}}, 0)
'''


class Base(test_reading.Base):
    def setUp(self):
        super().setUp()
        for name, body in (("fake_notes.py", test_reading.FAKE.replace("Path(__file__).resolve().parent.parent", f"Path({str(self.env.pipeline)!r})")),
                           ("fake_ideas.py", test_ideas.FAKE.replace("Path(__file__).resolve().parent.parent", f"Path({str(self.env.pipeline)!r})")),
                           ("fake_tail.py", f"GAP = {GAP_TEXT!r}\n" + TAIL), ("scripts/paper_run.py", FAKE)):
            (self.env.pipeline / name).write_text(body, encoding="utf-8")
        self.memo(memo="내 메모 글")
        self.session()
        for ck in (CK, CK2):
            ReadMarks(self.settings).set(ck, True)
        self.runner = self.make_runner()

    def make_runner(self, **kw):
        r = idm.IdeasRunner(replace(self.settings, **kw) if kw else self.settings)
        r.poll_interval = 0.05
        r.terminate_grace = 5
        self.addCleanup(r.shutdown)
        return r

    def mode(self, m):
        (self.env.pipeline / "fake-mode.txt").write_text(m)

    def model_calls(self):
        p = self.env.pipeline / "fake-calls.jsonl"
        return [json.loads(x) for x in p.read_text("utf-8").splitlines()] if p.exists() else []

    def groups(self, cks=(CK, CK2)):
        return [(k, g) for k, p in enumerate(reading.compare(self.settings, list(cks))["papers"], 1) for g in p["groups"]]

    def send(self, *kinds, cks=(CK, CK2)):
        return [[k, g["kind"], g["sha"]] for k, g in self.groups(cks) if not kinds or g["kind"] in kinds]

    def shas(self, cks):
        return [p["note"].get("sha256") if p["note"]["status"] == "ok" else None for p in reading.compare(self.settings, list(cks))["papers"]]

    def run_op(self, op="gaps", runner=None, **body):
        r = runner or self.runner
        body = {"citekeys": [CK, CK2], "send": self.send(), "use_rq": False} | body
        body.setdefault("notes", self.shas([CK, CK2] if body.get("record") else body["citekeys"]))
        res = readideas.start(r, op, body)
        if "saved" in res:
            return res
        self.assertTrue(wait_for(lambda: r.current is None), "끝나지 않았다")
        return r.store.load(res["id"])


class TextTests(Base):
    def test_gaps_request_and_record(self):
        rec = self.run_op()
        self.assertEqual((rec["kind"], rec["status"], rec["counted"], rec["cost_usd"], rec["check"]["pass"]), ("gaps", "generated", True, 0.5, True))
        call = self.model_calls()[0]
        s = self.settings.main_source
        self.assertEqual(call["argv"][:3], ["reading", "--timeout", "900"])
        self.assertEqual(call["argv"][5:], ["--runs-dir", str(s.runs_root), "--out-dir", str(s.out_root), "--notes-dir", str(self.settings.legacy_notes_dir)])
        req = call["req"]
        self.assertEqual(req["papers"], [{"citekey": CK, "title": f"Verified {CK}", "note": {"run_id": test_reading.READ_RUN, "sha256": SHA}}, {"citekey": CK2, "title": CK2, "note": None}])
        self.assertEqual([(t["of"], t["id"], t["text"]) for t in req["texts"]], [("P1", "M1", "내 메모 글"), ("P1", "M2", "세 번 읽기는 훑기부터 시작한다."), ("P1", "M3", "두 번째 읽기에서 그림을 본다.")])
        self.assertEqual((req["op"], req["model"], req["use_rq"], "gaps" in req), ("gaps", "opus", False, False))
        self.assertEqual([(p["label"], p["citekey"], (p["note"] or {}).get("hash"), p["note_reason"], p["chars"]) for p in rec["papers"]],
                         [("P1", CK, "ok", None, 10), ("P2", CK2, None, "검증 노트 없음", 10)])
        g = rec["check"]["stats"]["gaps"]
        self.assertEqual([x["refs"] for x in g], [["P1-R1", "P1-M1"], ["P1-R1"]])                    # 형식이 다른 번호는 버린다
        self.assertNotIn("evil", g[0])
        self.assertEqual(rec["check"]["stats"]["cited_items"], {"P1-R1": {"text": "결과다", "pages": [2], "fact": True, "result": "결과 | 조건"}})
        self.assertIn("만듦 · 번호·쪽·숫자·형식 점검 통과 · 뜻은 확인하지 않음(직접 확인)", rec["message"])
        self.assertEqual([t["text"] for t in rec["texts"]][0], "내 메모 글")                           # 보낸 글 사본을 남긴다
        note = (self.runner.store.dir(rec["id"]) / "idea.md").read_text("utf-8")
        self.assertIn("kind: reading-gaps", note)
        self.assertIn("check: passed\ncheck_scope: 번호·쪽·숫자·형식만(뜻은 확인하지 않음)\n", note)
        self.assertNotIn("self_evaluation", note)
        ov = self.runner.overview()
        self.assertEqual((ov["records"][0]["kind"], ov["records"][0]["ideas"]), ("gaps", ["<img src=x>", "둘째"]))

    def test_excluded_text_is_not_in_the_request(self):
        self.run_op(send=self.send("explain"))
        blob = (self.runner.store.dir(self.runner.store.list()[0]["id"]) / "request.json").read_text("utf-8")
        self.assertIn("세 번 읽기는", blob)
        for gone in ("내 메모 글", "두 번째 읽기에서"):
            self.assertNotIn(gone, blob)
        self.assertEqual(self.model_calls()[0]["req"]["texts"][0]["id"], "M2")                         # 번호는 화면에서 본 그대로
        self.run_op(send=[])
        self.assertEqual(self.model_calls()[1]["req"]["texts"], [])
        with self.assertRaises(JobError):                                                             # 보낼 글 목록이 아예 없으면 거절(모두 보내기로 여기지 않는다)
            readideas.start(self.runner, "gaps", {"citekeys": [CK, CK2], "notes": [SHA, None]})

    def test_note_that_changed_after_confirming_is_refused(self):                       # 읽지 못한 노트가 조용히 '노트 없음'으로 나갔다
        for notes in (None, [], [SHA], ["0" * 64, None], [SHA, SHA], "x"):
            with self.subTest(notes=str(notes)[:20]), self.assertRaises(JobError) as cm:
                self.run_op(notes=notes)
            self.assertEqual(cm.exception.status, 409)
        (self.env.pipeline / "fake-notes.json").write_text(json.dumps({CK: {"status": "unusable", "reason": "해시가 다름"}}), encoding="utf-8")
        with self.assertRaises(JobError):
            self.run_op(notes=[SHA, None])
        self.assertEqual(self.model_calls(), [])

    def test_changed_or_new_text_is_not_sent(self):
        send = self.send()
        self.memo(memo="확인한 뒤 고친 글")
        with self.assertRaises(JobError) as cm:
            readideas.start(self.runner, "gaps", {"citekeys": [CK, CK2], "notes": [SHA, None], "send": send})
        self.assertEqual(cm.exception.status, 409)
        self.memo(memo="내 메모 글")
        self.memo(CK2, memo="나중에 쓴 글", suffix="-v9")                                   # 확인한 뒤 생긴 묶음은 목록에 없다
        rec = self.run_op(send=send)
        self.assertNotIn("나중에 쓴 글", json.dumps(self.model_calls()[0]["req"], ensure_ascii=False))
        self.assertEqual(len(rec["texts"]), 3)

    def test_bad_send_lists(self):
        ok = self.send()
        for send in (None, "x", [["1", "memo", "x"]], [[0, "memo", "x"]], [[3, "memo", "x"]], [[1, "assistant", "x"]], [[1, "memo"]], [[True, "memo", "x"]], [ok[0], ok[0]], [[1, "memo", "0" * 32]],
                     [[2, "memo", "0" * 32]], ok * 40):
            with self.subTest(send=str(send)[:60]), self.assertRaises(JobError):
                readideas.start(self.runner, "gaps", {"citekeys": [CK, CK2], "notes": [SHA, None], "send": send})
        self.assertEqual(self.model_calls(), [])
        self.assertEqual(self.runner.store.list(), [])

    def test_only_read_papers(self):
        ReadMarks(self.settings).set(CK2, False)
        with self.assertRaises(JobError) as cm:
            self.run_op()
        self.assertIn(f"읽음으로 표시한 논문만 쓸 수 있습니다: {CK2}", str(cm.exception))
        (self.env.data / "reading" / "read.json").write_text("{", encoding="utf-8")
        with self.assertRaises(JobError):
            self.run_op()
        self.assertEqual(self.model_calls(), [])

    def test_nothing_to_send(self):
        with self.assertRaises(JobError) as cm:
            self.run_op(citekeys=[CK2], send=[])
        self.assertIn("검증 노트도 보낼 내 글도 없습니다", str(cm.exception))
        (self.env.pipeline / "fake-notes.json").write_text(json.dumps({CK: {"status": "unusable", "reason": "해시가 다름"}}), encoding="utf-8")
        rec = self.run_op(citekeys=[CK], send=self.send("memo", cks=[CK]))
        self.assertIsNone(self.model_calls()[0]["req"]["papers"][0]["note"])                           # 해시가 다른 노트는 보내지 않는다
        self.assertEqual(rec["papers"][0]["note_reason"], "해시가 다름")


class IdeaTests(Base):
    def test_ideas_from_gaps_and_own_gap(self):
        gaps = self.run_op()
        rec = self.run_op("ideas", record=gaps["id"], gaps=[2, 1], own="  두 논문 모두\n도구 권한을 안 바꿨다 ", count=4, citekeys=["ignored2020x"])
        req = self.model_calls()[1]["req"]
        self.assertEqual([p["citekey"] for p in req["papers"]], [CK, CK2])                             # 논문과 순서는 빈틈 기록의 것
        self.assertEqual([(g["id"], g["source"], g["refs"]) for g in req["gaps"]], [("G1", "ai", ["P1-R1", "P1-M1"]), ("G2", "ai", ["P1-R1"]), ("G3", "mine", [])])
        self.assertEqual((req["gaps"][0]["text"], req["gaps"][2]["text"], req["count"]), (GAP_TEXT, "두 논문 모두 도구 권한을 안 바꿨다", 4))
        self.assertEqual((rec["kind"], rec["status"]), ("reading", "generated"))
        self.assertEqual([g["from"] for g in rec["gaps"]], [[gaps["id"], 1], [gaps["id"], 2], None])
        i = rec["check"]["stats"]["ideas"][0]
        self.assertEqual((i["refs"], i["scores"]), (["G1", "P1-R1"], {"새로움": 3}))
        self.assertIn("kind: reading-ideas", (self.runner.store.dir(rec["id"]) / "idea.md").read_text("utf-8"))

    def test_own_gap_only(self):
        rec = self.run_op("ideas", citekeys=[CK], send=[], own="직접 쓴 빈틈")
        self.assertEqual([g["source"] for g in rec["gaps"]], ["mine"])

    def test_gap_made_from_my_text_needs_that_text(self):
        gaps = self.run_op()
        with self.assertRaises(JobError) as cm:                                                       # 뺀 글에서 나온 문장이 빈틈에 섞여 나가지 않게
            self.run_op("ideas", record=gaps["id"], gaps=[1], send=self.send("explain", "answer"))
        self.assertIn("뺀 내 글(P1-M1)에서 나왔습니다", str(cm.exception))
        self.run_op("ideas", record=gaps["id"], gaps=[2], send=[])                                    # 내 글과 상관없는 빈틈은 된다
        self.memo(memo="고친 메모")
        with self.assertRaises(JobError) as cm:
            self.run_op("ideas", record=gaps["id"], gaps=[1])
        self.assertIn("그 뒤 바뀌었습니다", str(cm.exception))
        self.assertEqual(len(self.model_calls()), 2)

    def test_refusals(self):
        gaps = self.run_op()
        old = test_ideas.Base.start_wait(self, (CK,), runner=self.runner)
        cases = [({"gaps": []}, "고르거나 직접"), ({"gaps": [3]}, "기록에 없습니다"), ({"gaps": [1, 1]}, "기록에 없습니다"), ({"gaps": [True]}, "기록에 없습니다"), ({"gaps": "1"}, "기록에 없습니다"),
                 ({"gaps": [1], "count": 6}, "아이디어 수"), ({"gaps": [1], "own": "가" * 301}, "직접 쓰는"), ({"own": 3}, "직접 쓰는"), ({"own": "  "}, "직접 쓰는"),
                 ({"record": old["id"], "gaps": [1]}, "기록이 아닙니다"), ({"record": "../x", "gaps": [1]}, "id 형식"), ({"record": "20200101-000000-abcdef", "gaps": [1]}, "없습니다"), ({"record": 3, "gaps": [1]}, "id 형식")]
        n = len(self.model_calls())
        for body, want in cases:
            with self.subTest(body=str(body)[:60]), self.assertRaises(JobError) as cm:
                self.run_op("ideas", **({"record": gaps["id"]} | body))
            self.assertIn(want, str(cm.exception))
        with mock.patch.object(reading, "load_notes", return_value={CK: {"status": "none", "reason": "검증 노트 없음"}, CK2: {"status": "none", "reason": "x"}}):
            with self.assertRaises(JobError) as cm:
                readideas.start(self.runner, "ideas", {"record": gaps["id"], "notes": [None, None], "gaps": [2], "send": []})
        self.assertIn("빈틈을 만든 때와 다릅니다", str(cm.exception))                                     # 노트가 바뀌면 번호가 어긋난다
        self.assertEqual(len(self.model_calls()), n)

    def test_gap_with_invented_reference_cannot_be_used(self):
        self.mode("BADREF")
        gaps = self.run_op()
        with self.assertRaises(JobError) as cm:
            self.run_op("ideas", record=gaps["id"], gaps=[1])
        self.assertIn("지어낸 번호", str(cm.exception))


class LimitTests(Base):
    def test_same_input_is_told_first(self):
        a = self.run_op()
        self.assertEqual(self.run_op()["saved"]["id"], a["id"])
        self.assertEqual(len(self.model_calls()), 1)
        self.assertEqual(self.run_op(send=self.send("memo"))["kind"], "gaps")                          # 다른 입력은 새로 만든다
        b = self.run_op(again=True)
        self.assertNotEqual(b["id"], a["id"])
        (self.env.pipeline / "config" / "prompts").mkdir(parents=True)
        (self.env.pipeline / "config" / "prompts" / "reading.md").write_text("새 지시문")
        self.assertIn("id", self.run_op())                                                            # 지시문이 바뀌면 같은 입력이 아니다
        self.assertEqual(len(self.model_calls()), 4)
        self.mode("CRASH")
        self.run_op(citekeys=[CK], send=[])
        self.mode("OK")
        self.assertEqual(self.run_op(citekeys=[CK], send=[])["status"], "generated")                  # 실패한 기록은 '저장된 결과'가 아니다

    def test_daily_caps_are_shared_with_ideas(self):
        self.runner.shutdown()
        r = self.make_runner(ideas_daily_calls=2)
        test_ideas.Base.start_wait(self, (CK,), runner=r)
        self.run_op(runner=r)
        for go in (lambda: self.run_op(runner=r, again=True), lambda: r.start([CK])):
            with self.assertRaises(JobError) as cm:
                go()
            self.assertEqual(cm.exception.status, 429)
        self.assertEqual((r.overview()["usage"]["calls"], r.overview()["usage"]["cost_usd"]), (2, 1.0))
        for rec in r.store.list():                                                                   # 지워도 초기화되지 않는다
            r.delete(rec["id"])
        with self.assertRaises(JobError):
            self.run_op(runner=r)
        r.shutdown()
        r = self.make_runner(ideas_daily_cost_usd=1.0)
        with self.assertRaises(JobError) as cm:
            self.run_op(runner=r)
        self.assertIn("확인된 비용 $1.0", str(cm.exception))

    def test_reservation_one_at_a_time_cancel_and_restart(self):
        self.mode("SLEEP SETSID")
        s = readideas.start(self.runner, "gaps", {"citekeys": [CK, CK2], "notes": [SHA, None], "send": self.send()})
        kids_file = self.env.pipeline / "fake-kids.txt"
        self.assertTrue(wait_for(lambda: kids_file.exists() and len(kids_file.read_text().split()) == 2))
        kids = [int(x) for x in kids_file.read_text().split()]
        self.addCleanup(lambda: [os.kill(k, signal.SIGKILL) for k in kids if alive(k)])
        saved = self.runner.store.load(s["id"])
        self.assertEqual((saved["status"], saved["counted"], saved["kind"], self.runner.status()["current"]["kind"]), ("pending", True, "gaps", "gaps"))
        for go in (lambda: self.runner.start([CK]), lambda: readideas.start(self.runner, "gaps", {"citekeys": [CK], "notes": [SHA], "send": []})):
            with self.assertRaises(JobError) as cm:
                go()
            self.assertEqual(cm.exception.status, 409)                                               # 기존 아이디어와도 한 번에 1건
        self.runner.cancel(s["id"])
        self.assertTrue(wait_for(lambda: self.runner.current is None))
        rec = self.runner.store.load(s["id"])
        self.assertEqual((rec["status"], rec["counted"], rec["cost_unknown"]), ("cancelled", True, True))
        self.assertTrue(wait_for(lambda: not any(alive(k) for k in kids), 5))
        rec["status"] = "pending"
        self.runner.store.save(rec)
        self.runner.shutdown()
        r = self.make_runner()
        self.assertEqual(r.store.load(s["id"])["status"], "lost")

    def test_failures_are_classified_like_ideas(self):
        for mode, status, counted, code in (("LIMIT", "failed", True, "usage_limit"), ("REFUSE", "failed", False, "limit_exceeded"), ("CRASH", "failed", True, "exit_1")):
            with self.subTest(mode=mode):
                self.mode(mode)
                rec = self.run_op()
                self.assertEqual((rec["status"], rec["counted"], rec["failure"]["code"]), (status, counted, code))

    def test_record_folder_is_private_and_unsaved_reservation_leaves_nothing(self):
        rec = self.run_op()
        for name in ("request.json", "idea.json"):
            self.assertEqual((self.runner.store.dir(rec["id"]) / name).stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.runner.store.dir(rec["id"]) / "cli").stat().st_mode & 0o777, 0o700)      # 프롬프트 사본
        with mock.patch.object(self.runner.store, "save", side_effect=JobError("디스크", 500)):
            with self.assertRaises(JobError):
                self.run_op(again=True)
        self.assertIsNone(self.runner.current)
        self.assertEqual(len(self.model_calls()), 1)

    def test_paper_info_of_another_paper_is_dropped(self):
        papers = [{"citekey": CK}, {"citekey": CK2}]
        self.assertEqual(idm.clean_reading_papers([{"citekey": CK, "chars": 1}, {"citekey": CK2, "chars": "x"}], papers), [{"chars": 1}, {"chars": None}])
        for bad in (None, "x", [], [{"citekey": CK}], [{"citekey": CK2}, {"citekey": CK}], ["x", "y"]):
            self.assertIsNone(idm.clean_reading_papers(bad, papers))

    def test_existing_ideas_are_unchanged(self):
        rec = test_ideas.Base.start_wait(self, (CK, CK2), runner=self.runner, count=4)
        self.assertNotIn("kind", rec)
        self.assertIn("만듦 · 태그·인용 점검 불통과(표시 확인)", rec["message"])                          # 연구 아이디어의 표시는 그대로
        self.assertNotIn("check_scope", (self.runner.store.dir(rec["id"]) / "idea.md").read_text("utf-8"))
        self.assertEqual(self.model_calls()[0]["argv"][:2], ["ideas", "--timeout"])
        self.assertEqual(len(self.model_calls()[0]["argv"]), 5)
        self.assertEqual(rec["papers"][0]["pages"], 2)
        self.assertEqual(self.runner.overview()["records"][0]["kind"], None)
        for key in ("key", "texts", "gaps"):
            self.assertNotIn(key, rec)
        old = {k: v for k, v in rec.items()}                                                         # 옛 기록(새 칸 없음)도 그대로 열린다
        self.runner.store.save(old)
        self.assertEqual(self.runner.record(rec["id"])["text"], rec["text"])


class ServerTests(Base):
    LAN_IP, PORT = "192.168.50.21", 8799

    def app(self, lan=None, runner=True):
        return create_app(self.settings, None, lan=lan, ideas=self.runner if runner else None)

    def post(self, c, path, data, headers=None, base=BASE):
        return c.post(path, base_url=base, json=data, headers={"X-Paper-Workspace": "1", "Origin": base} if headers is None else headers)

    def test_flow(self):
        c = self.app().test_client()
        r = c.get("/reading", base_url=BASE)
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"reading.js", r.data)
        r.close()
        d = c.get(f"/api/reading/compare?ck={CK}&ck={CK2}", base_url=BASE).get_json()
        self.assertEqual([p["label"] for p in d["papers"]], ["P1", "P2"])
        self.assertEqual([f[0] for f in d["fields"]], [n for n, _ in reading.NOTE_FIELDS])
        self.assertEqual(self.model_calls(), [])                                                     # 비교표는 모델을 부르지 않는다
        body = {"citekeys": [CK, CK2], "notes": [SHA, None], "send": self.send(), "use_rq": False}
        r = self.post(c, "/api/reading/gaps", body)
        self.assertEqual(r.status_code, 202, r.get_json())
        self.assertTrue(wait_for(lambda: self.runner.current is None))
        r = self.post(c, "/api/reading/gaps", body)
        self.assertEqual((r.status_code, r.get_json()["saved"]["kind"]), (200, "gaps"))
        rec = c.get(f"/api/ideas/{r.get_json()['saved']['id']}", base_url=BASE).get_json()
        self.assertIn("<img src=x", rec["text"])                                                     # 글 그대로 전달(화면은 textContent)
        self.assertEqual(self.post(c, "/api/reading/other", body).status_code, 404)
        self.assertEqual(self.post(c, "/api/reading/gaps", {"citekeys": [CK], "pad": "가" * 6000}).status_code, 413)
        self.assertEqual(self.post(c, f"/api/ideas/{rec['id']}/delete", {}).status_code, 200)

    def test_twenty_papers_fit_in_the_request_limit(self):
        cks = [f"김가나다라마바사아자차카타파하{k:02d}2026verylongcitekeyname" for k in range(20)]
        body = {"citekeys": cks, "notes": ["a" * 64] * 20, "send": [[k, kind, "a" * 32] for k in range(1, 21) for kind in reading.KINDS], "use_rq": True, "again": False, "record": "20261201-000000-abcdef",
                "gaps": list(range(1, 8)), "own": "가" * 300, "count": 5}
        self.assertLess(len(json.dumps(body, ensure_ascii=True)), 16 * 1024)
        self.assertEqual(self.post(self.app().test_client(), "/api/reading/gaps", body).status_code, 409)   # 크기가 아니라 읽음 표시에서 거절

    def test_boundaries(self):
        c = self.app().test_client()
        body = {"citekeys": [CK], "send": []}
        for path in ("/api/reading/gaps", "/api/reading/ideas"):
            with self.subTest(path=path):
                self.assertEqual(self.post(c, path, body, headers={}).status_code, 403)
                self.assertEqual(self.post(c, path, body, headers={"X-Paper-Workspace": "1", "Origin": "http://evil.example"}).status_code, 403)
                self.assertEqual(self.post(c, path, body, base="http://evil.example:8765").status_code, 403)
                self.assertEqual(c.get(path, base_url=BASE).status_code, 405)
        self.assertEqual(c.get(f"/api/reading/compare?ck={CK}", base_url="http://evil.example:8765").status_code, 403)
        self.assertEqual(c.get("/api/reading/compare", base_url=BASE).status_code, 400)
        self.assertEqual(self.model_calls(), [])

    def test_get_writes_nothing(self):
        c = self.app().test_client()
        snap = lambda: {str(p): (p.stat().st_size, p.stat().st_mtime_ns) for p in self.env.ws.rglob("*") if p.is_file() and p.name != "fake-reading.jsonl"}   # noqa: E731
        before = snap()
        for path in ("/reading", "/api/reading", f"/api/reading/compare?ck={CK}&ck={CK2}", "/api/ideas"):
            r = c.get(path, base_url=BASE)
            self.assertEqual(r.status_code, 200, path)
            r.close()
        self.assertEqual(snap(), before)

    def test_lan_requires_login(self):
        from test_lan import PW, make_gate
        gate, _ = make_gate(lanmod.lan_dir(self.settings), ip=self.LAN_IP, port=self.PORT)
        base = f"http://{self.LAN_IP}:{self.PORT}"
        c = self.app(lan=gate).test_client()
        c.environ_base.update({"REMOTE_ADDR": "192.168.50.10", "paper_ws.listener": "lan"})
        for path in ("/reading", "/api/reading", f"/api/reading/compare?ck={CK}"):
            r = c.get(path, base_url=base)
            self.assertEqual(r.status_code, 401, path)
            self.assertNotIn("메모".encode(), r.data)
        for path in ("/api/reading/gaps", "/api/reading/ideas"):
            self.assertEqual(self.post(c, path, {"citekeys": [CK], "send": []}, base=base).status_code, 401)
        self.assertEqual(self.model_calls(), [])
        self.assertEqual(self.post(c, "/api/login", {"password": PW}, base=base).status_code, 200)
        self.assertEqual(c.get(f"/api/reading/compare?ck={CK}", base_url=base).status_code, 200)
        self.assertEqual(self.post(c, "/api/reading/gaps", {"citekeys": [CK], "send": []}, headers={"X-Paper-Workspace": "1", "Origin": BASE}, base=base).status_code, 403)

    def test_without_runner(self):
        c = self.app(runner=False).test_client()
        self.assertEqual(c.get(f"/api/reading/compare?ck={CK}", base_url=BASE).status_code, 200)      # 비교표는 실행기 없이도 본다
        self.assertEqual(self.post(c, "/api/reading/gaps", {"citekeys": [CK], "send": []}).status_code, 503)


class ScriptTests(unittest.TestCase):
    def test_script_never_builds_html(self):
        js = (STATIC / "js" / "reading.js").read_text("utf-8")
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "setAttribute(\"on", "DOMParser", "http://", "https://", ".href =", "localStorage"):
            self.assertNotIn(bad, js)
        pp = (helpers.PROJECT.parent / "paper-pipeline" / "scripts" / "reading_check.py").read_text("utf-8")
        pk = re.search(r'^PK = r"(.*)"$', pp, re.M).group(1)
        want = re.search(r'^TAG_RE = re\.compile\(rf"(.*)"\)$', pp, re.M).group(1).replace("{PK}", pk).replace("{{", "{").replace("}}", "}")
        self.assertIn(f"RTAG_RE = /{want}/g;", js)                                                   # 점검과 같은 태그 식

    def test_pages_link_to_each_other(self):
        for name, want in (("index.html", 'href="/reading"'), ("ideas.html", 'href="/reading"'), ("reading.html", 'href="/ideas"'), ("reading.html", "실제 심사 결과가 아닙니다")):
            self.assertIn(want, (STATIC / name).read_text("utf-8"))
        self.assertNotIn('id="cands"', (STATIC / "reading.html").read_text("utf-8"))                  # ideas.js의 화면이 여기서 돌지 않게
        ideas = (STATIC / "js" / "ideas.js").read_text("utf-8")
        self.assertIn("location.assign(`/reading?rec=${encodeURIComponent(id)}`)", ideas)


EVIL = '"><img src=x onerror="__xss=1">'
PAGE = r"""<script>
const EVIL = __EVIL__, SHA = "ab".repeat(32);
const item = (text, x = {}) => ({ text, page: null, id: null, refs: [], ...x });
const note = (x = {}) => ({ status: "ok", hash: "ok", sha256: SHA, run_id: "r", title: "T", year: "2026", venue: "CCS", prompt_chars: 4321,
  fields: { problem: [item("문제 글", { refs: [{ id: "C1", page: 3 }] })], threat_model: [], method: [item(EVIL)], data: [item("데이터")], benchmark: [], evaluation: [item("평가")], metrics: [],
    key_results: [item("결과 | 조건 | p.2", { id: "R1", page: 2 })], attack: [item("공격")], defense: [] },
  rows: [{ id: "R1", claim: "결과다", page: 2, fact: true, where: "p.2" }, { id: "C1", claim: "주장", page: 3, fact: true, where: "" }, { id: "C2", claim: "해석 행", page: null, fact: false, where: "" }],
  limits: [item("(저자) 한계", { id: "L1", who: "저자", fact: true, page: 4 }), item("(AI) 한계", { id: "L2", who: "AI", fact: false })], ...x });
const text = (id, kind, t) => ({ id, kind, label: kind, text: t });
const P1 = () => ({ label: "P1", citekey: "a b/../c", title: EVIL, authors: "Kim", year: 2026, venue: "CCS", pdf: true, note: note(), texts: [text("M1", "memo", `메모 ${EVIL}`), text("M2", "explain", "설명 글")],
  sources: [{ kind: "memo", label: "나의 메모", file: "f.md", status: "ok", chars: 5 }, { kind: "answer", label: "튜터 내 답", file: "w.md", status: "template" }, { kind: "note", label: "튜터 한 장 노트", file: null, status: "unreadable", reason: "링크" }],
  groups: [{ kind: "memo", label: "나의 메모", ids: ["M1"], chars: 35, sha: "s1" }, { kind: "explain", label: "튜터 내 설명", ids: ["M2"], chars: 4, sha: "s2" }] });
const P2 = () => ({ label: "P2", citekey: "beta2024", title: "Beta", authors: "Lee", year: 2024, venue: "", pdf: false, note: { status: "none", reason: "검증 노트 없음" }, texts: [text("M1", "memo", "둘째 메모")], sources: [],
  groups: [{ kind: "memo", label: "나의 메모", ids: ["M1"], chars: 5, sha: "s3" }] });
const P3 = () => ({ ...P2(), label: "P3", citekey: "gamma2023", note: { status: "unusable", reason: "해시가 다름" }, texts: [], groups: [] });
const gapText = (n, body) => `## 빈틈 ${n}. ${EVIL}\n- 근거: ${body}\n- 빈틈: 비었다 [해석].\n- 연구 질문: 무엇인가 [제안].`;
const papers = [{ label: "P1", citekey: "a b/../c", title: EVIL, note: { hash: "ok", sha256: SHA }, note_reason: null }, { label: "P2", citekey: "beta2024", title: "Beta", note: null, note_reason: "검증 노트 없음" }];
const texts = [{ of: "P1", id: "M1", kind: "memo", label: "memo", text: `메모 ${EVIL}` }, { of: "P2", id: "M1", kind: "memo", label: "memo", text: "옛 메모" }];
const cited = { "P1-R1": { text: `결과다(조건: C1, C9) ${EVIL}`, pages: [2], fact: true, result: "결과 | 3개 모델(C1) | p.2" }, "P1-C1": { text: "모델 3개에서만 시험했다", pages: [3], fact: true, result: "" }, "P1-L2": { text: "AI 한계", pages: [], fact: false } };
const GAPS = { id: "20261201-000000-aaaaaa", kind: "gaps", status: "generated", created: "2026-12-01T10:00:00", model: "opus", models: ["claude-opus-5-5"], cost_usd: 0.4, use_rq: true, papers, texts, gaps: [], message: "만듦",
  text: "# 빈틈 후보", check: { pass: false, errors: ["오류 <b>x</b>"], warnings: [], stats: { cited_items: cited, ideas: [], gaps: [
    { n: 1, title: "첫째", text: gapText(1, "결과다 [사실-P1-R1-p.2].\n- 근거: 사용자는 「메모」라고 적었다 [내글-P1-M1]."), refs: ["P1-R1", "P1-M1"], bad_refs: 0 },
    { n: 2, title: "둘째", text: gapText(2, "AI 한계 [해석-P1-L2]."), refs: ["P1-L2"], bad_refs: 0 }, { n: 3, title: "셋째", text: gapText(3, "없는 것 [사실-P9-R9-p.9]."), refs: [], bad_refs: 1 }] } } };
const IDEAS = { ...GAPS, id: "20261201-000001-bbbbbb", kind: "reading", gaps: [{ id: "G1", source: "ai", title: "첫째", text: gapText(1, "결과다 [사실-P1-R1-p.2]."), refs: ["P1-R1"], from: [GAPS.id, 1] }, { id: "G2", source: "mine", title: "내 빈틈", text: "내 빈틈", refs: [], from: null }],
  text: `# 연구 아이디어\n\n## 아이디어 1. ${EVIL}\n\n### 동기와 근거\n- 출발 [빈틈-G1].\n- 결과다 [사실-P1-R1-p.2]. 사용자는 「옛 메모」라고 적었다 [내글-P2-M1]. 풀이 [해석]. 새것 [제안].\n\n### 탑티어 기준 자가 평가(일반 기준)\n- 새로움: 3/5 — 근거 [해석].`,
  check: { pass: true, errors: [], warnings: [], stats: { cited_items: cited, gaps: [], ideas: [{ n: 1, title: "x", refs: ["G1", "P1-R1", "P2-M1"], scores: { "새로움": 3 } }] } } };
const api = { compare: { papers: [P1(), P2(), P3()], vault: { state: "ok", reason: null }, fields: [], max_papers: 20 }, posts: [], gets: [], reply: null, other: [],
  ideas: { records: [{ id: GAPS.id, kind: "gaps", status: "generated", created: GAPS.created, check_pass: false, papers, ideas: [EVIL], cost_usd: 0.4 }, { id: "old", status: "generated", papers: [] }], usage: { calls: 1, cost_usd: 0.4 }, limits: { model: "opus", timeout_seconds: 900, daily_calls: 10, daily_cost_usd: 5 }, current: null, hold: null, runner: true } };
const list = (ck, x = {}) => ({ citekey: ck, title: ck, authors: "K", year: 2026, venue: "CCS", verified: { source: "run" }, ...x });
window.fetch = async (url, opt) => {
  const j = (d, s = 200) => new Response(JSON.stringify(d), { status: s });
  if (opt?.method === "POST") { api.posts.push([url, opt.headers["X-Paper-Workspace"], JSON.parse(opt.body)]); return api.reply ? j(...api.reply) : j({ id: GAPS.id }, 202); }
  api.gets.push(url);
  if (url === "/api/papers") return j({ papers: [list("a b/../c", { title: EVIL }), list("beta2024", { verified: null }), list("gamma2023"), list("unread2022")] });
  if (url === "/api/reading") return j({ marks: { "a b/../c": { read: true, at: "2026-12-01T09:00:00" }, beta2024: { read: true, at: "2026-11-30T09:00:00" }, gamma2023: { read: true, at: "2026-11-29T09:00:00" }, unread2022: { read: false, at: "2026-11-29T09:00:00" } }, suggest: [], problem: null, max_papers: 20 });
  if (url.startsWith("/api/reading/compare")) { const cks = new URLSearchParams(url.split("?")[1]).getAll("ck"); const by = { "a b/../c": P1, beta2024: P2, gamma2023: P3 };
    return j({ ...api.compare, papers: cks.map((ck, i) => ({ ...(api.edit?.[ck] || by[ck])(), label: `P${i + 1}` })) }); }
  if (url === "/api/ideas") return j(api.ideas);
  if (url.startsWith("/api/ideas/")) return j(url.endsWith(IDEAS.id) ? IDEAS : GAPS);
  api.other.push(url); return j({ error: "없음" }, 404);
};
const $ = (id) => document.getElementById(id), sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const txt = (e) => e ? e.textContent.replace(/\s+/g, " ").trim() : null, all = (sel, root = document) => [...root.querySelectorAll(sel)];
const pick = (ck) => all("#reads label").find((l) => l.dataset.ck === ck).querySelector("input").click();
const dim = (k) => all(`.rd-dim[data-dim="${k}"] .rd-cell`).map((c) => txt(c));
const key = (k) => document.querySelector(`#sendBody [data-key="${k}"] input`);
</script>
"""
SCENE = r"""
  await import("__MODULE__");
  await sleep(200);
  out.reads = all("#reads label").map((l) => l.dataset.ck); out.saved = all("#saved li").length;
  pick("a b/../c"); pick("beta2024"); pick("gamma2023");
  $("goCompare").click(); await sleep(200);
  out.focus = document.activeElement.id;
  out.dims = Object.fromEntries(all(".rd-dim").map((s) => [s.dataset.dim, dim(s.dataset.dim)]));
  out.links = all("#table a").map((a) => a.getAttribute("href"));
  out.cols = new Set(all('.rd-dim[data-dim="problem"] .rd-cell').map((c) => Math.round(c.getBoundingClientRect().left))).size;
  out.width = document.documentElement.scrollWidth;
  // 번호 → 근거 행(접힌 것을 펼친다), 항목을 좁혀 놓았어도 간다
  $("dim").value = "problem"; $("dim").dispatchEvent(new Event("change"));
  out.filtered = all(".rd-dim").filter((s) => !s.hidden).length;
  all('#table button.ptag').find((b) => txt(b) === "C1").click(); await sleep(50);
  out.jump = { ref: document.activeElement.dataset.ref, open: document.activeElement.closest("details")?.open, dim: $("dim").value };
  // 보낼 내용: 누르기 전에는 아무것도 나가지 않는다
  $("makeGaps").click(); await sleep(200);
  out.send1 = { posts: api.posts.length, body: txt($("sendBody")), go: txt($("sendGo")), focus: document.activeElement.id };
  key("2:memo").focus(); key("2:memo").click(); out.one = txt($("sendGo")); out.keep = document.activeElement.closest("[data-key]")?.dataset.key;
  key("kind:memo").click(); key("kind:memo").click(); out.kind = [key("1:memo").checked, key("2:memo").checked, key("1:explain").checked];
  key("paper:1").click(); out.paper = [key("1:memo").checked, key("1:explain").checked];
  key("all").click(); out.allOn = [key("1:memo").checked, key("2:memo").checked, key("1:explain").checked];
  key("1:memo").click();
  api.reply = [{ saved: { id: GAPS.id, created: "2026-12-01T10:00:00" } }];
  $("sendGo").click(); await sleep(100);
  out.sent = api.posts.at(-1); out.same = txt(document.querySelector(".rd-saved"));
  api.reply = [{ error: "P1의 나의 메모이(가) 확인한 뒤 바뀌었습니다" }, 409];
  all(".rd-saved button")[1].click(); await sleep(100);
  out.again = api.posts.at(-1)[2].again; out.err = txt($("sendMsg"));
  $("sendNo").click(); out.closed = $("send").hidden;
  // 빈틈 기록
  all("#saved .btn").find((b) => txt(b) === "열기").click(); await sleep(300);
  out.rec = { gaps: all("#resDoc .rd-gap").length, from: all("#resDoc .rd-from").map(txt), disabled: all(".rd-gappick input").map((c) => c.disabled), chips: all("#resDoc .rd-gap").map((g) => all(".id-body button.ptag, .id-body a.ptag, .id-body span.ptag:not(.ptag-k)", g).map(txt)), err: txt($("resCheck")), url: location.search, badges: all("#resBadges .badge").map(txt), saved: all("#saved li .badge").map(txt), disc: txt($("resDisc")), msg: txt($("resMeta")),
    user: all("#resDoc .rd-user").map(txt), ev: all("#resDoc .rd-gap")[0].querySelectorAll("details.rd-ev").length };
  { const ev = all("#resDoc details.rd-ev"); out.evClosed = ev.every((d) => !d.open); ev[0].querySelector("summary").click(); ev[1].querySelector("summary").click(); await sleep(50);
    out.ev = ev.slice(0, 2).map((d) => [d.open, txt(d)]); out.evLinks = all("a", ev[0]).map((a) => a.getAttribute("href")); out.evPlace = ev[0].closest("li") ? txt(ev[0].closest("li")).startsWith("근거: 결과다") : null; out.evMissing = txt(ev.find((d) => /R9/.test(d.textContent))); }
  out.ideasBtn0 = $("makeIdeas").disabled;
  all(".rd-gappick input")[0].click(); all(".rd-gappick input")[1].click();
  out.picked = txt($("pickedGaps")); out.ideasBtn1 = $("makeIdeas").disabled;
  $("ownGap").value = EVIL; $("ownGap").dispatchEvent(new Event("input"));
  api.reply = null;
  $("makeIdeas").click(); await sleep(200);
  out.send2 = txt($("sendBody"));
  $("sendGo").click(); await sleep(300);
  out.ideasPost = api.posts.at(-1);
  // 확인 칸을 연 뒤: 빈틈·입력을 바꾸면 닫히고, 비교표가 바뀌어도 보인 것 그대로 보내고, 두 번 눌러도 한 번만 보낸다
  all("#saved .btn").find((b) => txt(b) === "열기").click(); await sleep(300);
  out.keptPick = all(".rd-gappick input")[0].checked;
  $("makeGaps").click(); await sleep(200); out.open1 = $("send").hidden;
  all(".rd-gappick input")[0].click(); out.closed1 = [$("send").hidden, txt($("runMsg"))];
  $("makeGaps").click(); await sleep(200); $("useRq").click(); out.closed2 = $("send").hidden; $("useRq").click();
  $("makeGaps").click(); await sleep(200); key("1:memo").click();
  const n0 = api.posts.length; let release; const hold = new Promise((r) => { release = r; }); const f0 = window.fetch;
  window.fetch = async (u, o) => { if (o?.method === "POST") { const r = await f0(u, o); await hold; return r; } return f0(u, o); };
  api.reply = [{ error: "잠시" }, 409];
  $("sendGo").click(); $("sendGo").click(); await sleep(50);
  out.busy = [$("send").inert, api.posts.length - n0];
  all("#resDoc button.ptag").find((b) => txt(b) === "P1·R1").click(); await sleep(100);
  release(); await sleep(100); window.fetch = f0;
  out.frozen = [api.posts.at(-1)[2].citekeys, api.posts.at(-1)[2].send, $("send").inert, txt($("sendMsg"))];
  $("sendNo").click(); api.reply = null;
  // 칩 → 비교표·내 글, 기록 당시 글
  const chip = (t) => all("#resDoc button.ptag").find((b) => txt(b) === t);
  all("#saved .btn").find((b) => txt(b) === "열기").click(); await sleep(300);
  chip("P1·R1").click(); await sleep(100); out.toCell = document.activeElement.dataset.ref;
  chip("사용자의 글 P1·M1").click(); await sleep(100); out.toMine = document.activeElement.dataset.ref;
  api.edit = { "a b/../c": () => ({ ...P1(), note: note({ sha256: "cd".repeat(32) }), texts: [text("M1", "memo", "고친 메모")] }) };
  pick("gamma2023"); $("goCompare").click(); await sleep(200);                              // 다른 비교표를 보는 중
  chip("P1·R1").click(); await sleep(200); out.changedNote = txt($("refNote"));
  chip("사용자의 글 P1·M1").click(); await sleep(200); out.changedMine = txt($("refNote"));
  api.edit = null;
  out.safe = { xss: window.__xss === undefined, img: all("main img").length, other: api.other, bad: all("main a").map((a) => a.getAttribute("href")).filter((h) => !/^(\/|\/#?next|#next|\/paper\/[^"<> ]+)$/.test(h)) };
  out.tap = all("#pickAll, #pickNone, #goCompare, #makeGaps, #makeIdeas, #saved .btn, #dim, #ownGap").filter((e) => e.checkVisibility()).map((e) => Math.round(e.getBoundingClientRect().height));
  out.width2 = document.documentElement.scrollWidth;
"""
IDEA_SCENE = r"""
  api.ideas.records[0] = { ...api.ideas.records[0], id: IDEAS.id, kind: "reading" };
  await import("__MODULE__");
  await sleep(200);
  all("#saved .btn").find((b) => txt(b) === "열기").click(); await sleep(300);
  const chips = () => all("#resDoc .id-body button.ptag, #resDoc .id-body a.ptag").map(txt);
  out.cards = all("#resDoc > .rd-gap").map((c) => [c.dataset.ref, txt(c).includes("내가 쓴 빈틈")]);
  out.user = all("#resDoc .rd-user").map(txt); out.evs = all("#resDoc details.rd-ev").map((d) => { d.open = true; return txt(d); }); out.badges = all("#resBadges .badge").map(txt);
  await sleep(100); out.cardEv = all("#resDoc > .rd-gap details.rd-ev").map(txt);
  out.from = all("#resDoc .rd-from").map(txt); out.chips = chips();
  out.page = all("#resDoc a.ptag").map((a) => a.getAttribute("href"));
  all("#resDoc .rd-from button").filter((b) => txt(b) === "빈틈 G1").at(-1).click(); await sleep(50); out.toGap = document.activeElement.dataset.ref;
  all("#resDoc button.ptag").find((b) => txt(b) === "사용자의 글 P2·M1").click(); await sleep(100); out.old = txt($("refNote"));
  out.disc = txt($("resDisc")); out.note = txt(document.querySelector(".id-selfeval-note"));
  out.safe = { xss: window.__xss === undefined, img: all("main img").length, other: api.other };
  out.posts = api.posts.length; out.width = document.documentElement.scrollWidth;
"""


def run_page(scene, sizes):
    res = {}
    with tempfile.TemporaryDirectory(prefix="pw-reading-", ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        page = re.sub(r"<script\b[^>]*>.*?</script>\s*", "", (STATIC / "reading.html").read_text("utf-8"), flags=re.S).replace('"/static/', f'"{STATIC.as_uri()}/')
        body = ('<script type="module">const out = {vp: [innerWidth, innerHeight]}; history.replaceState = () => {}; addEventListener("error", (e) => { out.error = e.message; });'
                'addEventListener("unhandledrejection", (e) => { out.error = String(e.reason && e.reason.stack || e.reason); });\ntry {' + scene.replace("__MODULE__", (STATIC / "js" / "reading.js").as_uri())
                + '} catch (e) { out.error = String(e && e.stack || e); }\nparent.postMessage(JSON.stringify(out), "*");</script>')
        (tmp / "page.html").write_text(page.replace("</body>", PAGE.replace("__EVIL__", json.dumps(EVIL).replace("</", "<\\/")) + body + "</body>"), "utf-8")
        for size in sizes:                                                    # 초점이 iframe끼리 옮겨 다니지 않게 크기마다 따로
            for k in range(8):
                got = run_outer(find_chrome(), tmp, ("--allow-file-access-from-files", "--virtual-time-budget=90000", f"--user-data-dir={tmp / f'profile{k}'}"), [size])
                if got:
                    break
            res |= got
    return list(res.values())


@unittest.skipUnless(find_chrome(), "Chrome 없음")
class ScreenTests(unittest.TestCase):
    SIZES = [(360, 640), (768, 1024), (1440, 900)]

    @classmethod
    def setUpClass(cls):
        cls.res = run_page(SCENE, cls.SIZES)

    def each(self):
        self.assertEqual([tuple(r["vp"]) for r in self.res], self.SIZES)
        for r in self.res:
            self.assertNotIn("error", r, r.get("error"))
            yield r

    def test_compare_shows_values_and_missing_ones(self):
        for r in self.each():
            self.assertEqual(r["reads"], ["a b/../c", "beta2024", "gamma2023"])      # 읽음으로 표시한 논문만, 최근 순
            self.assertEqual(r["saved"], 1)                                          # 읽은 논문에서 만든 기록만
            d = r["dims"]
            self.assertEqual(list(d), ["problem", "threat", "method", "data", "eval", "results", "attack", "limits", "rows", "mine"])
            self.assertIn("노트에 없음", d["threat"][0])
            self.assertEqual(d["data"][0].count("노트에 없음"), 1)                     # 벤치마크만 없음
            self.assertIn("검증 노트 없음", d["problem"][1])
            self.assertIn("검증 노트를 쓰지 않음: 해시가 다름", d["problem"][2])
            self.assertIn("L1 저자", d["limits"][0])
            self.assertIn("L2 AI", d["limits"][0])
            self.assertIn("p.4", d["limits"][0])
            self.assertIn("C2 해석", d["rows"][0])
            self.assertIn("메모", d["mine"][0])
            self.assertIn("튜터 내 답(w.md): 양식 그대로(미작성)", d["mine"][0])
            self.assertIn("튜터 한 장 노트: 읽을 수 없음 — 링크", d["mine"][0])
            self.assertIn("내 글이 아직 없습니다", d["mine"][2])
            self.assertIn("/paper/a%20b%2F..%2Fc#page=2", r["links"])
            self.assertEqual(r["cols"], 1 if r["vp"][0] <= 360 else 2 if r["vp"][0] <= 768 else 3)
            self.assertLessEqual(r["width"], r["vp"][0])
            self.assertEqual((r["focus"], r["filtered"]), ("cmpTitle", 1))
            self.assertEqual(r["jump"], {"ref": "P1-C1", "open": True, "dim": ""})

    def test_nothing_is_sent_before_confirming(self):
        for r in self.each():
            s = r["send1"]
            self.assertEqual((s["posts"], s["focus"]), (0, "sendTitle"))
            for want in ("검증 노트 1편", "4,321자", "내 글 3묶음 · 44자", "P1 a b/../c", "나의 메모 · 1개 · 35자", "튜터 내 설명 · 1개 · 4자", "P2 beta2024", "보내지 않는 것: 원문 PDF", "검증 노트 없이 넣는 논문: P2 beta2024, P3 gamma2023"):
                self.assertIn(want, s["body"])
            self.assertIn("내 글 44자를 넣어", s["go"])
            self.assertIn("내 글 39자를 넣어", r["one"])
            self.assertEqual(r["keep"], "2:memo")                                    # 다시 그려도 초점이 남는다
            self.assertEqual(r["kind"], [False, False, True])
            self.assertEqual(r["paper"], [True, True])                                # 한 종류를 뺐던 논문을 누르면 그 논문의 글을 모두 넣는다
            self.assertEqual(r["allOn"], [True, True, True])
            url, head, body = r["sent"]
            self.assertEqual((url, head), ("/api/reading/gaps", "1"))
            self.assertEqual(body["notes"], ["ab" * 32, None, None])
            self.assertEqual(body["send"], [[1, "explain", "s2"], [2, "memo", "s3"]])   # 뺀 묶음은 요청에 없다
            self.assertNotIn("메모", json.dumps(body, ensure_ascii=False))             # 글 자체는 브라우저가 보내지 않는다
            for want in ("같은 입력으로 만든 결과가 있습니다(2026.12.01. 10:00)", "번호·쪽·숫자·형식 점검", "뜻은 확인하지 않음(직접 확인)"):
                self.assertIn(want, r["same"])
            self.assertEqual((r["again"], r["closed"]), (True, True))
            self.assertIn("확인한 뒤 바뀌었습니다", r["err"])

    def test_gap_record_and_ideas_request(self):
        for r in self.each():
            g = r["rec"]
            self.assertEqual((g["gaps"], g["disabled"]), (3, [False, False, True]))
            self.assertEqual(g["from"], ["나온 곳 P1·R1p.2 사용자의 글 P1·M1", "나온 곳 해석 P1·L2", "나온 곳 번호로 가리킨 근거가 없습니다."])
            self.assertEqual(g["chips"][0][:2], ["P1·R1", "p.2"])
            self.assertIn("사용자의 글 P1·M1", g["chips"][0])
            self.assertEqual(g["user"], ["근거: 사용자는 「메모」라고 적었다"])               # 내 글 문장은 '사용자의 글'로 따로 보인다
            self.assertIn("오류 <b>x</b>", g["err"])
            self.assertEqual((r["ideasBtn0"], r["ideasBtn1"], r["picked"]), (True, False, "고른 빈틈 2개"))
            self.assertIn("후보 1. 첫째 — 내 글에서 나온 문장이 들어 있습니다", r["send2"])
            self.assertIn(f"내가 쓴 빈틈: {EVIL}", r["send2"])
            self.assertIn("보낼 빈틈 글 보기", r["send2"])                              # 보낼 빈틈 글을 그대로 볼 수 있다
            self.assertIn("뺀 글의 내용이 문장에 풀려 있을 수 있습니다", r["send2"])
            url, _, body = r["ideasPost"]
            self.assertEqual(url, "/api/reading/ideas")
            self.assertEqual((body["record"], body["gaps"], body["own"], body["count"]), ("20261201-000000-aaaaaa", [1, 2], EVIL, 3))

    def test_number_check_and_meaning_are_shown_apart(self):                  # 점검 통과가 뜻까지 확인한 것처럼 보였다
        for r in self.each():
            g = r["rec"]
            self.assertEqual(g["badges"], ["만듦", "번호·쪽·숫자·형식 점검 불통과", "뜻은 확인하지 않음(직접 확인)"])
            self.assertIn("번호·쪽·숫자·형식 점검 불통과", g["saved"])
            self.assertIn("뜻은 확인하지 않음(직접 확인)", g["saved"])
            for want in ("번호·쪽·숫자·형식만 기계로 점검", "뜻은 확인하지 않았습니다", "근거 보기"):
                self.assertIn(want, g["disc"])                                       # 마우스를 올리지 않아도 보이는 글

    def test_evidence_opens_next_to_the_sentence(self):
        for r in self.each():
            self.assertTrue(r["evClosed"])
            (open1, row), (open2, mine) = r["ev"]
            self.assertTrue(open1 and open2 and r["evPlace"])
            for want in ("P1·R1 노트의 사실", f"결과다(조건: C1, C9) {EVIL}", "핵심 결과와 조건: 결과 | 3개 모델(C1) | p.2", "조건 C1", "모델 3개에서만 시험했다", "조건 C9", "노트에서 찾지 못함"):
                self.assertIn(want, row)
            self.assertIn("/paper/a%20b%2F..%2Fc#page=3", r["evLinks"])
            self.assertIn("P1·M1 사용자의 글", mine)
            self.assertIn(f"메모 {EVIL}", mine)
            self.assertIn("노트에 없는 번호", r["evMissing"])

    def test_what_is_shown_is_what_is_sent(self):                             # 확인 칸과 보내는 것이 어긋날 수 있던 것
        for r in self.each():
            self.assertTrue(r["keptPick"])                                           # 같은 기록을 다시 열어도 고른 빈틈이 남는다
            self.assertFalse(r["open1"])
            self.assertTrue(r["closed1"][0])
            self.assertIn("다시 눌러 확인하세요", r["closed1"][1])
            self.assertTrue(r["closed2"])
            self.assertEqual(r["busy"], [True, 1])                                   # 두 번 눌러도 요청은 하나
            self.assertEqual(r["frozen"], [["a b/../c", "beta2024"], [[1, "explain", "s2"], [2, "memo", "s3"]], False, "시작하지 못했습니다: 잠시"])

    def test_chips_go_to_the_place_or_show_the_saved_text(self):
        for r in self.each():
            self.assertEqual((r["toCell"], r["toMine"]), ("P1-R1", "P1-M1"))
            self.assertIn("바뀌었습니다. 기록 당시 글: 결과다(조건", r["changedNote"])
            self.assertIn(f"바뀌었습니다. 기록 당시 글: 메모 {EVIL}", r["changedMine"])

    def test_safe_and_fits(self):
        for r in self.each():
            self.assertEqual(r["safe"], {"xss": True, "img": 0, "other": [], "bad": []})
            self.assertLessEqual(r["width2"], r["vp"][0])
            if r["vp"][0] <= 900:
                self.assertTrue(all(h >= 44 for h in r["tap"]), r["tap"])

    def test_idea_record(self):
        for r in run_page(IDEA_SCENE, [(390, 844), (1440, 900)]):
            self.assertNotIn("error", r, r.get("error"))
            self.assertEqual(r["cards"], [["G1", False], ["G2", True]])
            self.assertEqual(r["from"], ["나온 곳 P1·R1p.2", "나온 곳 빈틈 G1 P1·R1p.2 사용자의 글 P2·M1"])
            self.assertEqual(r["user"], ["사용자는 「옛 메모」라고 적었다"])
            self.assertTrue(any("옛 메모" in e and "모델 3개에서만 시험했다" in e for e in r["evs"]), r["evs"])
            self.assertTrue(any("모델 3개에서만 시험했다" in e for e in r["cardEv"]), r["cardEv"])               # 고른 빈틈의 근거는 그 빈틈 기록에서 읽는다
            self.assertEqual(r["badges"], ["만듦", "번호·쪽·숫자·형식 점검 통과", "뜻은 확인하지 않음(직접 확인)"])
            self.assertIn("빈틈 G1", r["chips"])
            self.assertIn("/paper/a%20b%2F..%2Fc#page=2", r["page"])
            self.assertEqual(r["toGap"], "G1")
            self.assertIn("기록 당시 글: 옛 메모", r["old"])                          # 글이 바뀌었으면 기록 당시 글
            self.assertIn("실제 심사 결과가 아닙니다", r["disc"])
            self.assertIn("실제 심사 결과가 아닙니다", r["note"])
            self.assertEqual((r["safe"], r["posts"]), ({"xss": True, "img": 0, "other": []}, 0))
            self.assertLessEqual(r["width"], r["vp"][0])


if __name__ == "__main__":
    unittest.main()
