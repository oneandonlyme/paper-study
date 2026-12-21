"""조교 시험: 설정 파일 검증, 대화 기록, 호출 직전 예약·대화당 호출·비용 상한, 한 번에 1건,
취소 때 자손 회수(방식), 한도 도달(다른 모델로 바꾸지 않음), 다시 켤 때 pending → lost, 요청 경계·LAN 로그인, XSS.
paper_run은 임시 폴더의 가짜 스크립트(이 컴퓨터의 python)로 바꾼다. 진짜 paper-pipeline·모델·공용 data는 쓰지 않는다."""
import json
import os
import re
import subprocess
import sys
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path

import helpers
from app import assistant as asst
from app import lan as lanmod
from app.jobs import JobError, RunnerBusy
from app.server import create_app

CK = "sample2007how"
RUN = "20261124-235504-sample2007how-explain"
STATIC = helpers.PROJECT / "app" / "static"

FAKE = r'''
import json, os, signal, subprocess, sys, time
from pathlib import Path
root = Path(__file__).resolve().parent.parent
argv = sys.argv[1:]
req = json.loads(sys.stdin.read())
log_dir = Path(argv[argv.index("--log-dir") + 1])
(log_dir / "prompt.txt").write_text("fake prompt", encoding="utf-8")
with open(root / "fake-calls.jsonl", "a", encoding="utf-8") as f:
    f.write(json.dumps({"argv": argv, "req": req, "pid": os.getpid()}, ensure_ascii=False) + "\n")
q = req["question"]
base = {"citekey": "x", "assistant": req["assistant"], "models": ["fake-model"],
        "context": {"pages": 2, "explain_run": req.get("explain_run"), "rq": req["use_rq"], "warnings": [], "evil": "<x>"}}

def done(obj, code=0):
    print(json.dumps(obj, ensure_ascii=False), flush=True)
    sys.exit(code)

if "SLEEP" in q:
    def term(*_):
        done(base | {"status": "failed", "failure": {"code": "interrupted", "detail": "SIGTERM"}, "model_called": True,
                     "cost_usd": None}, 2)
    signal.signal(signal.SIGTERM, term)
    kids = [subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])]
    if "SETSID" in q:
        kids.append(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], start_new_session=True))
    (root / "fake-kids.txt").write_text(" ".join(str(k.pid) for k in kids))
    time.sleep(120)
if "LIMIT" in q:
    done(base | {"status": "failed", "failure": {"code": "usage_limit", "detail": "codex rc=1: You've hit your usage limit."},
                 "model_called": True, "cost_usd": None}, 2)
if "REFUSE" in q:
    done(base | {"status": "failed", "failure": {"code": "limit_exceeded", "detail": "원문 텍스트가 너무 길다"},
                 "model_called": False}, 2)
if "CRASH" in q:
    print("Traceback: boom", file=sys.stderr)
    sys.exit(1)
if "XSS" in q:
    answer = '<img src=x onerror=alert(1)><script>alert("x")</script> 결과다 [사실-p.1]. [링크](javascript:alert(1)) 풀이다 [해석].'
elif "BIG" in q:
    answer = "가" * 20001
else:
    answer = "답이다 [사실-p.1]. 풀이다 [해석]."
check = {"pass": True, "errors": [], "warnings": [], "stats": {"units": 2, "fact": 1, "해석": 1, "배경": 0, "pages": 2,
                                                              "fact_pages": [1]}}
if "WEIRD" in q:
    check = {"pass": "yes", "errors": [1, "e" * 500], "warnings": "w", "stats": {"fact_pages": ["1", 2]}}
done(base | {"status": "answered", "answer": answer, "check": check, "model_called": True, "cost_usd": 0.02,
             "model_seconds": 1.0, "wall_seconds": 1.2, "tokens": {"input_tokens": 5}}, 0)
'''

CONFIG = """version: 1
assistants:
  - id: concept
    name: 개념 설명
    engine: claude
    model: opus
    use_rq: true
    role: 개념을 쉽게 풀어 설명하는 조교다. 원문 쪽을 근거로 든다.
  - id: critic
    name: 비판적 리뷰어
    engine: claude
    model: sonnet
    use_rq: false
    role: 비판적으로 읽고 약점을 구체적인 쪽과 함께 짚는 조교다.
  - id: codex-x
    name: Codex 조교
    engine: codex
    model: gpt-6.1-sol
    effort: low
    role: 다른 모델의 시각으로 비판적으로 읽는 조교다(시험용).
  - id: offline
    name: 꺼진 조교
    enabled: false
    engine: claude
    model: opus
    role: 꺼져 있는 조교다. 목록에만 보여야 한다.
  - id: bad
    name: 잘못된 조교
    engine: gpt
    model: opus
    role: 엔진이 잘못된 조교다. 이 조교만 꺼져야 한다.
"""


def wait_for(cond, timeout=15.0):
    return helpers.wait_for(cond, timeout=timeout, step=0.05)


def alive(pid):
    if os.name == "nt":
        return helpers.win_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    st = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(st) and not st.startswith("Z")


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.env = helpers.Env()
        self.addCleanup(self.env.cleanup)

    def write(self, text):
        p = self.env.root / "assistants.yaml"
        p.write_text(text, encoding="utf-8")
        return p

    def test_shipped_config_has_four_claude_assistants_and_a_commented_codex_example(self):
        path = helpers.PROJECT.parent / "config" / "examples" / "assistants.yaml"
        cfg = asst.load_assistants(path)
        self.assertIsNone(cfg["error"])
        self.assertEqual([(a["id"], a["engine"], a["available"]) for a in cfg["assistants"]],
                         [("concept", "claude", True), ("method", "claude", True), ("critic", "claude", True),
                          ("threat", "claude", True)])
        self.assertEqual([a["name"] for a in cfg["assistants"]], ["개념 설명", "방법론·실험 검토", "비판적 리뷰어", "보안 위협모델"])
        text = path.read_text("utf-8")
        self.assertRegex(text, r"(?m)^  #   engine: codex$")                 # 주석 처리된 Codex 예시
        uncommented = "\n".join(l.replace("  # ", "  ", 1) if l.startswith("  # ") and not l.startswith("  # Codex")
                                and not l.startswith("  # 읽기") and not l.startswith("  # 쓰려면") else l
                                for l in text.splitlines())
        ids = [a["id"] for a in asst.load_assistants(self.write(uncommented))["assistants"] if a["available"]]
        self.assertIn("codex-critic", ids)                                   # 주석을 풀면 바로 쓸 수 있는 형식

    def test_each_bad_assistant_is_disabled_alone_with_reason(self):
        cfg = asst.load_assistants(self.write(CONFIG + """  - id: concept
    name: 겹침
    engine: claude
    model: opus
    role: id가 앞 조교와 겹치는 조교다. 꺼져야 한다.
  - id: extra
    name: 칸 오타
    engine: claude
    model: opus
    rolee: 오타
    role: 알 수 없는 칸이 있는 조교다. 꺼져야 한다.
  - id: eff
    name: effort 잘못
    engine: claude
    model: opus
    effort: high
    role: claude에 effort를 쓴 조교다. 꺼져야 한다.
  - id: short
    name: 짧은 역할
    engine: claude
    model: opus
    role: 짧다
  - id: badmodel
    name: 모델 잘못
    engine: claude
    model: "opus; rm -rf"
    role: 모델 이름이 잘못된 조교다. 꺼져야 한다.
  - just a string
"""))
        by = {}
        for a in cfg["assistants"]:
            by.setdefault(a["id"], a)                                          # 겹친 id는 첫 조교가 기준
        self.assertIsNone(cfg["error"])
        self.assertTrue(by["concept"]["available"] and by["critic"]["available"] and by["codex-x"]["available"])
        self.assertEqual(by["codex-x"]["effort"], "low")
        self.assertFalse(by["offline"]["available"])
        self.assertIsNone(by["offline"]["problem"])
        expect = {"bad": "engine", "extra": "알 수 없는 칸", "eff": "effort는 codex", "short": "role은", "badmodel": "model은"}
        for aid, word in expect.items():
            with self.subTest(aid=aid):
                self.assertFalse(by[aid]["available"])
                self.assertIn(word, by[aid]["problem"])
        dup = [a for a in cfg["assistants"] if a["name"] == "겹침"][0]
        self.assertIn("겹친다", dup["problem"])
        self.assertIn("묶음이 아니다", cfg["assistants"][-1]["problem"])
        self.assertNotIn("role", asst.public_assistant(by["concept"]))     # 역할 지시문은 화면에 보내지 않는다

    def test_yaml_boolean_words_as_id_are_reported(self):
        cfg = asst.load_assistants(self.write(CONFIG.replace("id: offline", "id: off")))
        bad = [a for a in cfg["assistants"] if a["name"] == "꺼진 조교"][0]
        self.assertFalse(bad["available"])
        self.assertIn("id는", bad["problem"])                                 # YAML이 off를 false로 읽는다: 이유를 보인다

    def test_broken_files_show_reason_and_no_assistants(self):
        cases = {"version: 1\nassistants: [\n": "읽지 못했습니다", "assistants: []\n": "형식이 아닙니다",
                 "version: 2\nassistants: []\n": "형식이 아닙니다", "- a\n- b\n": "형식이 아닙니다"}
        for text, word in cases.items():
            with self.subTest(text=text):
                cfg = asst.load_assistants(self.write(text))
                self.assertEqual(cfg["assistants"], [])
                self.assertIn(word, cfg["error"])
        self.assertIn("없습니다", asst.load_assistants(self.env.root / "none.yaml")["error"])
        big = self.write("#" * (asst.CONFIG_MAX_BYTES + 10))
        self.assertIn("넘는다", asst.load_assistants(big)["error"])
        link = self.env.root / "link.yaml"
        link.symlink_to(self.write(CONFIG))
        self.assertIn("링크", asst.load_assistants(link)["error"])


class RunnerBase(unittest.TestCase):
    def setUp(self):
        self.env = helpers.Env()
        self.addCleanup(self.env.cleanup)
        self.env.add_pdf(CK)
        self.env.add_run(RUN, CK)
        scripts = self.env.pipeline / "scripts"
        scripts.mkdir(parents=True)
        (scripts / "paper_run.py").write_text(FAKE, encoding="utf-8")
        cfg = self.env.root / "assistants.yaml"
        cfg.write_text(CONFIG, encoding="utf-8")
        self.settings = self.env.settings(pipeline_python=Path(sys.executable), assistants_file=cfg)
        self.runner = self.make_runner()

    def make_runner(self, **kw):
        r = asst.AssistantRunner(replace(self.settings, **kw) if kw else self.settings)
        r.poll_interval = 0.05
        r.terminate_grace = 5
        self.addCleanup(r.shutdown)
        return r

    def calls(self):
        p = self.env.pipeline / "fake-calls.jsonl"
        return [json.loads(l) for l in p.read_text("utf-8").splitlines()] if p.exists() else []

    def conv(self, cid, runner=None):
        return (runner or self.runner).store.load(CK, cid)

    def ask_and_wait(self, cid, question, who="concept", use_rq=True, runner=None):
        r = runner or self.runner
        turn = r.ask(CK, cid, who, question, use_rq)
        self.assertTrue(wait_for(lambda: r.current is None), "답이 끝나지 않았다")
        return next(t for t in self.conv(cid, r)["turns"] if t["n"] == turn["n"])


class RunnerTests(RunnerBase):
    def test_answer_records_assistant_model_request_and_usage(self):
        cid = self.runner.new_conversation(CK)["id"]
        t = self.ask_and_wait(cid, "정답률은?")
        self.assertEqual(t["status"], "answered", t)
        self.assertEqual(t["answer"], "답이다 [사실-p.1]. 풀이다 [해석].")
        self.assertEqual(t["assistant"], {"id": "concept", "name": "개념 설명", "engine": "claude", "model": "opus",
                                          "effort": None})
        self.assertTrue(t["check"]["pass"])
        self.assertEqual((t["cost_usd"], t["cost_unknown"], t["counted"]), (0.02, False, True))
        self.assertEqual(t["context"]["explain_run"], RUN)
        self.assertNotIn("evil", t["context"])                               # 알려진 칸만 기록
        call = self.calls()[0]
        a = call["argv"]
        self.assertEqual(a[0], "ask")
        self.assertEqual(a[a.index("--timeout") + 1], str(self.settings.ask_timeout))
        self.assertEqual(a[-2:], ["--", CK])
        self.assertNotIn("--citekey", a)
        cli = Path(a[a.index("--log-dir") + 1])
        self.assertTrue(cli.is_relative_to(self.env.data / "assistant" / "conversations" / CK / cid))
        self.assertTrue((cli / "prompt.txt").is_file())
        req = call["req"]
        self.assertEqual(req["question"], "정답률은?")
        self.assertEqual(req["history"], [])
        self.assertTrue(req["use_rq"])
        self.assertEqual((req["explain_run"], req["translate_run"]), (RUN, None))
        self.assertIn("개념을 쉽게", req["assistant"]["role"])
        self.assertNotIn("effort", req["assistant"])
        conv = self.runner.conversation(CK, cid)
        self.assertEqual(conv["usage"], {"calls": 1, "cost_usd": 0.02, "cost_unknown": 0})
        self.assertEqual(conv["title"], "정답률은?")

    def test_history_switching_assistants_and_rq_toggle(self):
        cid = self.runner.new_conversation(CK)["id"]
        self.ask_and_wait(cid, "첫 질문")
        t2 = self.ask_and_wait(cid, "둘째 질문", who="critic")             # 대화 중에 조교를 바꾼다
        t3 = self.ask_and_wait(cid, "셋째 질문", who="concept", use_rq=False)
        self.assertEqual((t2["assistant"]["id"], t2["assistant"]["model"]), ("critic", "sonnet"))
        reqs = [c["req"] for c in self.calls()]
        self.assertEqual(reqs[1]["history"], [{"question": "첫 질문", "answer": "답이다 [사실-p.1]. 풀이다 [해석].",
                                               "assistant": "개념 설명"}])
        self.assertEqual(len(reqs[2]["history"]), 2)
        self.assertFalse(reqs[1]["use_rq"])                                   # critic은 설정에서 use_rq: false
        self.assertFalse(reqs[2]["use_rq"])                                   # 화면에서 끔
        self.assertFalse(t3["use_rq"])
        s = asst.summary(self.conv(cid))
        self.assertEqual([a["id"] for a in s["assistants"]], ["concept", "critic"])
        self.runner.shutdown()
        h = self.make_runner(ask_history_turns=1)._history(self.conv(cid))
        self.assertEqual([x["question"] for x in h], ["셋째 질문"])

    def test_codex_assistant_passes_effort(self):
        cid = self.runner.new_conversation(CK)["id"]
        t = self.ask_and_wait(cid, "질문", who="codex-x")
        self.assertEqual(t["assistant"]["engine"], "codex")
        self.assertEqual(self.calls()[0]["req"]["assistant"]["effort"], "low")

    def test_usage_limit_is_reported_without_switching_models(self):
        cid = self.runner.new_conversation(CK)["id"]
        t = self.ask_and_wait(cid, "LIMIT 질문", who="codex-x")
        self.assertEqual((t["status"], t["failure"]["code"], t["counted"], t["cost_unknown"]),
                         ("failed", "usage_limit", True, True))
        self.assertIn("한도 도달", t["message"])
        self.assertIn("다른 모델로 바꾸지 않음", t["message"])
        self.assertEqual(len(self.calls()), 1)                                # 다시 부르거나 Claude로 바꾸지 않는다
        self.assertEqual(self.calls()[0]["req"]["assistant"]["engine"], "codex")

    def test_refused_before_call_is_not_counted_crash_is(self):
        cid = self.runner.new_conversation(CK)["id"]
        t1 = self.ask_and_wait(cid, "REFUSE")
        t2 = self.ask_and_wait(cid, "CRASH")
        t3 = self.ask_and_wait(cid, "BIG")
        self.assertEqual((t1["status"], t1["counted"]), ("failed", False))
        self.assertIn("모델 호출 전", t1["message"])
        self.assertEqual((t2["status"], t2["failure"]["code"], t2["counted"]), ("failed", "exit_1", True))
        self.assertIn("boom", t2["failure"]["detail"])
        self.assertEqual((t3["status"], t3["counted"], t3["answer"]), ("failed", True, None))   # 출력 상한 넘는 답은 버림
        self.assertEqual(asst.usage(self.conv(cid))["calls"], 2)

    def test_weird_output_fields_are_cleaned(self):
        cid = self.runner.new_conversation(CK)["id"]
        t = self.ask_and_wait(cid, "WEIRD")
        self.assertEqual(t["status"], "answered")
        self.assertEqual(t["check"]["pass"], False)                          # "yes"는 통과로 보지 않는다
        self.assertEqual(t["check"]["errors"], ["e" * 300])
        self.assertEqual((t["check"]["warnings"], t["check"]["stats"]["fact_pages"]), ([], [2]))

    def test_call_cap_and_cost_cap(self):
        self.runner.shutdown()
        r = self.make_runner(ask_max_calls=2)
        cid = r.new_conversation(CK)["id"]
        self.assertEqual(self.conv(cid, r)["limits"], {"max_calls": 2, "max_cost_usd": 3.0})
        self.ask_and_wait(cid, "REFUSE", runner=r)                            # 호출 전 거절은 세지 않는다
        self.ask_and_wait(cid, "하나", runner=r)
        self.ask_and_wait(cid, "둘", runner=r)
        with self.assertRaises(JobError) as cm:
            r.ask(CK, cid, "concept", "셋", True)
        self.assertEqual(cm.exception.status, 429)
        self.assertIn("호출이 상한 2회", str(cm.exception))
        self.assertEqual(len(self.calls()), 3)
        r.shutdown()
        r2 = self.make_runner(ask_max_cost_usd=0.03)
        cid2 = r2.new_conversation(CK)["id"]
        self.ask_and_wait(cid2, "하나", runner=r2)
        self.ask_and_wait(cid2, "둘", runner=r2)                             # $0.02 < $0.03 → 부른 뒤 $0.04
        with self.assertRaises(JobError) as cm:
            r2.ask(CK, cid2, "concept", "셋", True)
        self.assertIn("확인된 비용 $0.04", str(cm.exception))
        old = self.conv(cid, r2)                                              # 대화를 만들 때 정한 상한은 그대로
        self.assertEqual(old["limits"]["max_calls"], 2)

    def test_reservation_one_at_a_time_and_cancel_reaps_descendants(self):
        cid = self.runner.new_conversation(CK)["id"]
        other = self.runner.new_conversation(CK)["id"]
        turn = self.runner.ask(CK, cid, "concept", "SLEEP SETSID", True)
        kids_file = self.env.pipeline / "fake-kids.txt"
        self.assertTrue(wait_for(lambda: kids_file.exists() and len(kids_file.read_text().split()) == 2))
        kids = [int(x) for x in kids_file.read_text().split()]
        self.addCleanup(lambda: [os.kill(k, helpers.KILL) for k in kids if alive(k)])
        saved = self.conv(cid)["turns"][0]                                    # 호출 직전 예약이 파일에 있다
        self.assertEqual((saved["status"], saved["counted"], saved["cost_unknown"]), ("pending", True, True))
        self.assertEqual(asst.usage(self.conv(cid))["calls"], 1)
        for c in (cid, other):                                                # 다른 대화도 한 번에 1건
            with self.subTest(conv=c), self.assertRaises(JobError) as cm:
                self.runner.ask(CK, c, "concept", "또 묻기", True)
            self.assertEqual(cm.exception.status, 409)
        with self.assertRaises(JobError):
            self.runner.delete(CK, cid)                                       # 답하는 중인 대화는 지우지 않는다
        with self.assertRaises(JobError):
            self.runner.cancel(CK, other)
        self.assertEqual(self.runner.status()["current"]["n"], turn["n"])
        self.runner.cancel(CK, cid)
        self.assertTrue(wait_for(lambda: self.runner.current is None))
        t = self.conv(cid)["turns"][0]
        self.assertEqual((t["status"], t["counted"], t["cost_unknown"]), ("cancelled", True, True))
        self.assertIn("남은 프로세스 없음", t["message"])
        self.assertEqual(sorted(t["processes"]["tracked"]), helpers.tracked(kids))
        self.assertTrue(wait_for(lambda: not any(alive(k) for k in kids), 5))
        self.assertIsNone(self.runner.hold)
        t2 = self.ask_and_wait(cid, "다시")                                   # 끝난 뒤에는 다시 묻는다
        self.assertEqual(t2["status"], "answered")

    def test_timeout_terminates(self):
        self.runner.shutdown()
        r = self.make_runner(ask_timeout=1)
        r.timeout_grace = 0
        cid = r.new_conversation(CK)["id"]
        t = self.ask_and_wait(cid, "SLEEP", runner=r)
        kids = [int(x) for x in (self.env.pipeline / "fake-kids.txt").read_text().split()]
        self.assertEqual((t["status"], t["failure"]["code"], t["counted"]), ("failed", "timeout", True))
        self.assertTrue(wait_for(lambda: not any(alive(k) for k in kids), 5))

    def test_restart_marks_pending_as_lost_and_second_runner_is_refused(self):
        cid = self.runner.new_conversation(CK)["id"]
        conv = self.conv(cid)
        conv["turns"].append({"n": 1, "status": "pending", "counted": True, "question": "q", "assistant": {},
                              "cost_usd": None, "cost_unknown": True})
        self.runner.store.save(conv)
        with self.assertRaises(RunnerBusy):
            asst.AssistantRunner(self.settings)
        self.runner.shutdown()
        r = self.make_runner()
        t = self.conv(cid, r)["turns"][0]
        self.assertEqual((t["status"], t["counted"], t["cost_unknown"]), ("lost", True, True))
        self.assertEqual(asst.usage(self.conv(cid, r))["calls"], 1)

    def test_request_validation(self):
        cid = self.runner.new_conversation(CK)["id"]
        cases = [(("concept", ""), 400), (("concept", "가" * 2001), 413), (("nobody", "q"), 404), (("offline", "q"), 409),
                 (("bad", "q"), 409), (("Bad Id", "q"), 400)]
        for (who, q), status in cases:
            with self.subTest(who=who, q=q[:5]), self.assertRaises(JobError) as cm:
                self.runner.ask(CK, cid, who, q, True)
            self.assertEqual(cm.exception.status, status)
        with self.assertRaises(JobError) as cm:
            self.runner.ask(CK, "20990101-000000-abcdef", "concept", "q", True)
        self.assertEqual(cm.exception.status, 404)
        for bad in ("../x", "..", "a/b", ""):
            with self.subTest(ck=bad), self.assertRaises(JobError):
                self.runner.ask(bad, cid, "concept", "q", True)
        with self.assertRaises(JobError):
            self.runner.store.load(CK, "../../etc")
        self.assertEqual(self.calls(), [])

    def test_upload_pdf_uses_citekey_option(self):
        up = self.env.add_pdf("upload2026x", folder=self.env.data / "uploads")
        self.env.add_run("20261125-000000-upload2026x-explain", "upload2026x", pdf=up)
        cid = self.runner.new_conversation("upload2026x")["id"]
        self.runner.ask("upload2026x", cid, "concept", "질문", True)
        self.assertTrue(wait_for(lambda: self.runner.current is None))
        a = self.calls()[0]["argv"]
        self.assertEqual(a[a.index("--citekey") + 1], "upload2026x")
        self.assertEqual(a[-1], str(up))

    def test_delete_removes_only_that_conversation(self):
        keep = self.runner.new_conversation(CK)["id"]
        gone = self.runner.new_conversation(CK)["id"]
        self.ask_and_wait(gone, "질문")
        d = self.runner.store.conv_dir(CK, gone)
        self.assertTrue((d / "turn-01" / "request.json").is_file())
        self.runner.delete(CK, gone)
        self.assertFalse(d.exists())
        self.assertEqual([c["id"] for c in self.runner.store.list(CK)], [keep])
        with self.assertRaises(JobError):
            self.runner.delete(CK, gone)
        link = self.runner.store.conv_dir(CK, "20990101-000000-aaaaaa")
        target = self.env.root / "outside"
        target.mkdir()
        (target / "conversation.json").write_text("{}")
        link.symlink_to(target)
        with self.assertRaises(JobError):
            self.runner.delete(CK, "20990101-000000-aaaaaa")
        self.assertTrue((target / "conversation.json").exists())             # 링크 너머는 지우지 않는다

    def test_spawn_error_is_not_counted(self):
        self.runner.shutdown()
        r = self.make_runner(pipeline_python=self.env.root / "no-python")
        cid = r.new_conversation(CK)["id"]
        t = self.ask_and_wait(cid, "질문", runner=r)
        self.assertEqual((t["status"], t["failure"]["code"], t["counted"]), ("failed", "spawn_error", False))


class ServerTests(RunnerBase):
    LAN_IP, PORT = "192.168.50.21", 8799

    def app(self, lan=None, runner=True):
        return create_app(self.settings, None, lan=lan, assistant=self.runner if runner else None)

    def post(self, c, path, data=None, headers=None, base="http://127.0.0.1:8765"):
        h = {"X-Paper-Workspace": "1", "Origin": base} if headers is None else headers
        return c.post(path, base_url=base, json=data if data is not None else {}, headers=h)

    def test_flow_and_xss_answer_is_plain_json_text(self):
        c = self.app().test_client()
        r = c.get("/api/assistants", base_url="http://127.0.0.1:8765")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        self.assertEqual([a["id"] for a in d["assistants"] if a["available"]], ["concept", "critic", "codex-x"])
        self.assertTrue(all("role" not in a for a in d["assistants"]))
        self.assertEqual(d["limits"]["max_calls"], 20)
        r = self.post(c, f"/api/assistant/{CK}/conversations")
        self.assertEqual(r.status_code, 201)
        cid = r.get_json()["id"]
        r = self.post(c, f"/api/assistant/{CK}/conversations/{cid}/ask", {"assistant": "concept", "question": "XSS?"})
        self.assertEqual(r.status_code, 202, r.get_json())
        self.assertTrue(wait_for(lambda: self.runner.current is None))
        r = c.get(f"/api/assistant/{CK}/conversations/{cid}", base_url="http://127.0.0.1:8765")
        t = r.get_json()["turns"][0]
        self.assertEqual(r.headers["Content-Type"], "application/json")
        self.assertIn("<script>", t["answer"])                               # 글 그대로 저장·전달(화면은 textContent)
        self.assertIn("default-src 'self'", r.headers["Content-Security-Policy"])
        lst = c.get(f"/api/assistant/{CK}/conversations", base_url="http://127.0.0.1:8765").get_json()
        self.assertEqual(lst["conversations"][0]["usage"]["calls"], 1)
        st = c.get("/api/assistant/status", base_url="http://127.0.0.1:8765").get_json()
        self.assertEqual((st["current"], st["runner"]), (None, True))
        r = self.post(c, f"/api/assistant/{CK}/conversations/{cid}/delete")
        self.assertEqual(r.status_code, 200)

    def test_write_requests_need_header_origin_host_and_size(self):
        c = self.app().test_client()
        cid = self.runner.new_conversation(CK)["id"]
        path = f"/api/assistant/{CK}/conversations/{cid}/ask"
        body = {"assistant": "concept", "question": "q"}
        self.assertEqual(self.post(c, path, body, headers={}).status_code, 403)
        self.assertEqual(self.post(c, path, body, headers={"X-Paper-Workspace": "1", "Origin": "http://evil.example"})
                         .status_code, 403)
        self.assertEqual(self.post(c, path, body, base="http://evil.example:8765").status_code, 403)
        big = {"assistant": "concept", "question": "가" * 9000}
        self.assertEqual(self.post(c, path, big).status_code, 413)
        self.assertEqual(self.calls(), [])
        for p in (f"/api/assistant/{CK}/conversations/{cid}/cancel", f"/api/assistant/{CK}/conversations/{cid}/delete",
                  f"/api/assistant/{CK}/conversations"):
            with self.subTest(path=p):
                self.assertEqual(self.post(c, p, headers={}).status_code, 403)

    def test_lan_requires_login_for_all_assistant_paths(self):
        from test_lan import make_gate, PW
        gate, _ = make_gate(lanmod.lan_dir(self.settings), ip=self.LAN_IP, port=self.PORT)
        app = self.app(lan=gate)
        base = f"http://{self.LAN_IP}:{self.PORT}"
        c = app.test_client()
        c.environ_base.update({"REMOTE_ADDR": "192.168.50.10", "paper_ws.listener": "lan"})
        cid = self.runner.new_conversation(CK)["id"]
        for path in ("/api/assistants", "/api/assistant/status", f"/api/assistant/{CK}/conversations",
                     f"/api/assistant/{CK}/conversations/{cid}"):
            with self.subTest(path=path):
                r = c.get(path, base_url=base)
                self.assertEqual(r.status_code, 401)
                self.assertNotIn(b"concept", r.data)
        for path in (f"/api/assistant/{CK}/conversations", f"/api/assistant/{CK}/conversations/{cid}/ask",
                     f"/api/assistant/{CK}/conversations/{cid}/cancel", f"/api/assistant/{CK}/conversations/{cid}/delete"):
            with self.subTest(path=path):
                r = self.post(c, path, {"assistant": "concept", "question": "q"}, base=base)
                self.assertEqual(r.status_code, 401)
        self.assertEqual(self.calls(), [])
        self.assertTrue(self.runner.store.conv_dir(CK, cid).exists())        # 로그인 전 삭제 요청은 지우지 않음
        r = self.post(c, "/api/login", {"password": PW}, base=base)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(c.get("/api/assistants", base_url=base).status_code, 200)
        r = self.post(c, f"/api/assistant/{CK}/conversations/{cid}/ask", {"assistant": "concept", "question": "q"},
                      headers={"X-Paper-Workspace": "1", "Origin": "http://127.0.0.1:8765"}, base=base)
        self.assertEqual(r.status_code, 403)                                 # 로그인 뒤에도 출처 검사
        log = [json.loads(l) for l in gate.log.path.read_text("utf-8").splitlines()]
        self.assertTrue(any(e["path"].startswith("/api/assistant") and e["result"] == "login_required" for e in log))

    def test_without_runner_reads_work_and_writes_are_503(self):
        cid = self.runner.new_conversation(CK)["id"]
        c = self.app(runner=False).test_client()
        self.assertEqual(c.get("/api/assistants", base_url="http://127.0.0.1:8765").get_json()["runner"], False)
        self.assertEqual(c.get(f"/api/assistant/{CK}/conversations/{cid}", base_url="http://127.0.0.1:8765").status_code,
                         200)
        r = self.post(c, f"/api/assistant/{CK}/conversations/{cid}/ask", {"assistant": "concept", "question": "q"})
        self.assertEqual(r.status_code, 503)

    def test_page_has_assistant_tab_and_script_never_builds_html(self):
        html = (STATIC / "paper.html").read_text("utf-8")
        self.assertIn('id="tabAssistant"', html)
        self.assertIn('data-tab="assistant"', html)
        self.assertIn('id="panelAssistant"', html)
        self.assertIn('import { initAssistant } from "./assistant.js";', (STATIC / "js" / "paper.js").read_text("utf-8"))
        js = (STATIC / "js" / "assistant.js").read_text("utf-8")
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function",
                    "setAttribute(\"on", ".href", "createElement(\"a\")", "createElement(\"script\")", "DOMParser"):
            with self.subTest(bad=bad):
                self.assertNotIn(bad, js)
        self.assertIn(r"/\[(?:사실-p\.(\d+)|해석|배경)\]/g", js)              # 해설과 같은 태그 식
        self.assertIn("textContent", js)


class AnswerRenderJsTest(unittest.TestCase):
    """renderAnswer를 node로 돌려 악성 답이 요소가 아닌 글로만 들어가는지 본다(node가 없으면 건너뜀)."""

    def test_render_answer_with_minimal_dom(self):
        import shutil
        node = shutil.which("node")
        if not node:
            self.skipTest("node 없음")
        script = r'''
class Node_ { constructor(t){ this.tagName=t; this.children=[]; this.className=""; this.dataset={}; this._text=""; this.classList={add:(c)=>{this.className+=" "+c;}}; }
  append(...xs){ for (const x of xs) this.children.push(x); }
  set textContent(v){ this._text=String(v); this.children=[]; } get textContent(){ return this._text + this.children.map(c=>c.textContent).join(""); } }
class Text_ { constructor(t){ this.tagName="#text"; this.textContent=t; } }
globalThis.document = { createElement: (t)=>new Node_(t.toUpperCase()), createTextNode: (t)=>new Text_(t), getElementById: ()=>null };
const { renderAnswer } = await import(process.argv[2]);
const box = renderAnswer('<img src=x onerror=alert(1)><script>alert(1)</script> 결과다 [사실-p.1].\n- **굵게** 항목이다 [해석].\n- 범위 밖 [사실-p.9].\n\n1. 첫째다 [해석].\n   - 하위다 [해석].\n2. 둘째다 [해석].', 2);
const ols = []; const findOl = (n) => { if (n.tagName === "OL") ols.push([n.start ?? 1, n.children.length]); (n.children||[]).forEach(findOl); }; findOl(box);
const tags = []; const walk = (n) => { tags.push(n.tagName); (n.children||[]).forEach(walk); }; walk(box);
const chips = []; const find = (n) => { if (n.dataset && n.dataset.page) chips.push([n.dataset.page, !!n.disabled]); (n.children||[]).forEach(find); }; find(box);
console.log(JSON.stringify({ tags, chips, ols, text: box.textContent }));
'''
        mod = (STATIC / "js" / "assistant.js").as_uri()
        tmp = helpers.Env()
        self.addCleanup(tmp.cleanup)
        runner = tmp.root / "run.mjs"
        runner.write_text(script.replace("from \"./common.js\"", ""), encoding="utf-8")
        shim = tmp.root / "assistant.mjs"
        src = (STATIC / "js" / "assistant.js").read_text("utf-8").replace(
            'import { getJSON, postJSON, fmtTime, elapsed } from "./common.js";',
            "const getJSON=null, postJSON=null, fmtTime=(x)=>x, elapsed=()=>'';").replace(
            'import { autoGrow } from "./view.js";', "const autoGrow=null;")
        shim.write_text(src, encoding="utf-8")
        p = subprocess.run([node, str(runner), shim.as_uri()], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout)
        self.assertNotIn("IMG", out["tags"])
        self.assertNotIn("SCRIPT", out["tags"])
        self.assertIn("<script>alert(1)</script>", out["text"])               # 글로만 남는다
        self.assertIn("STRONG", out["tags"])
        self.assertEqual(out["chips"], [["1", False], ["9", True]])           # 범위 밖 쪽은 눌리지 않음
        self.assertEqual(out["ols"], [[1, 2]])                                 # 하위 항목이 있어도 번호 목록 하나(1·2)
        del mod


if __name__ == "__main__":
    unittest.main()
