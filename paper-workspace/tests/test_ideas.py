"""연구 아이디어 시험: 요청 구성(논문 1~5편·PDF·통과 해설 run·캐시된 연관 서지만), 기록·idea.md,
호출 직전 예약·하루 호출 수·비용 임계값·한 번에 1건·취소 때 자손 회수·시간 상한·다시 켤 때 pending → lost, 호출 전 거절은 세지 않음,
한도 도달, 이상한 출력 정리, 삭제(그 기록만·링크 거절), 요청 경계(머리글·Origin·Host·크기), LAN 로그인 전 거절, XSS(node로 renderIdeas).
paper_run은 임시 폴더의 가짜 스크립트(이 컴퓨터의 python)로 바꾼다. 진짜 paper-pipeline·모델·공용 data·OpenAlex는 쓰지 않는다."""
import json
import os
import shutil
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import helpers
from app import ideas as idm
from app import lan as lanmod
from app.jobs import JobError, RunnerBusy
from app.openalex import RelatedError
from app.server import create_app

CK, CK2 = "sample2007how", "dummy2022sample"
RUN = "20261124-235504-sample2007how-explain"
STATIC = helpers.PROJECT / "app" / "static"
BASE = "http://127.0.0.1:8765"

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
mf = root / "fake-mode.txt"
mode = mf.read_text().strip() if mf.exists() else "OK"
papers = [{"label": f"P{k}", "citekey": p["citekey"], "title": "Paper <b>title</b>", "pages": 2, "pages_included": 2,
           "paper_truncated": False, "explain_run": p.get("explain_run"), "explain_truncated": False, "translate_run": None,
           "evil": "<x>"} for k, p in enumerate(req["papers"], 1)]
base = {"models": ["fake-model"], "papers": papers,
        "context": {"rq": req["use_rq"], "related": len(req["related"]), "prompt_chars": 10, "prompt_sha256": "ab",
                    "warnings": ["P1: 경고"], "evil": "<x>"}}

def done(obj, code=0):
    print(json.dumps(obj, ensure_ascii=False), flush=True)
    sys.exit(code)

if mode.startswith("SLEEP"):
    def term(*_):
        done(base | {"status": "failed", "failure": {"code": "interrupted", "detail": "SIGTERM"}, "model_called": True,
                     "cost_usd": None}, 2)
    signal.signal(signal.SIGTERM, term)
    kids = [subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])]
    if "SETSID" in mode:
        kids.append(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], start_new_session=True))
    (root / "fake-kids.txt").write_text(" ".join(str(k.pid) for k in kids))
    time.sleep(120)
if mode == "LIMIT":
    done(base | {"status": "failed", "failure": {"code": "usage_limit", "detail": "claude rc=1, usage limit reached"},
                 "model_called": True, "cost_usd": None}, 2)
if mode == "REFUSE":
    done({"status": "failed", "failure": {"code": "limit_exceeded", "detail": "프롬프트가 너무 길다"}, "model_called": False}, 2)
if mode == "CRASH":
    print("Traceback: boom", file=sys.stderr)
    sys.exit(1)
text = ("## 아이디어 1. <img src=x onerror=alert(1)>\n\n### 문제 정의\n- <script>alert(1)</script> 문제다 [제안].\n"
        if mode == "XSS" else "# 연구 아이디어: 시험\n\n## 아이디어 1. 시험 아이디어\n\n### 동기와 근거\n- 근거다 [사실-P1-p.1].\n"
                              "- 새 방법이다 [제안].\n")
if mode == "BIG":
    text = "가" * 30001
check = {"pass": False, "errors": ["아이디어가 1개다"], "warnings": [],
         "stats": {"units": 2, "fact": 1, "해석": 0, "제안": 1, "fact_pages": {"P1": [1]},
                   "ideas": [{"n": 1, "title": "시험 아이디어", "units": 2, "fact": 1, "해석": 0, "제안": 1,
                              "scores": {"새로움": 3, "엉뚱": 9, "실현 가능성": True}}],
                   "cited": {"works": ["W4300000001"], "dois": [], "arxiv": [], "papers": ["P1"]}}}
if mode == "WEIRD":
    check = {"pass": "yes", "errors": [1, "e" * 500], "warnings": "w", "stats": {"fact_pages": {"P1": ["1", 2], "../x": [1]},
                                                                                 "ideas": "x"}}
done(base | {"status": "generated", "text": text, "check": check, "model_called": True, "cost_usd": 0.5, "main_model": "fake-main",
             "model_seconds": 1.0, "wall_seconds": 1.2, "tokens": {"input_tokens": 5}}, 0)
'''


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


def item(wid, title="T", doi=None, tier=None, cited=0, arxiv=None):
    return {"id": wid, "title": title, "year": 2024, "venue": "CCS\nX", "doi": doi, "arxiv": arxiv, "cited_by": cited,
            "tier": {"badge": tier} if tier else None}


class Base(unittest.TestCase):
    def setUp(self):
        self.env = helpers.Env()
        self.addCleanup(self.env.cleanup)
        self.env.add_pdf(CK)
        self.env.add_pdf(CK2)
        self.env.add_run(RUN, CK)
        scripts = self.env.pipeline / "scripts"
        scripts.mkdir(parents=True)
        (scripts / "paper_run.py").write_text(FAKE, encoding="utf-8")
        self.settings = self.env.settings(pipeline_python=Path(sys.executable))
        self.runner = self.make_runner()

    def make_runner(self, **kw):
        r = idm.IdeasRunner(replace(self.settings, **kw) if kw else self.settings)
        r.poll_interval = 0.05
        r.terminate_grace = 5
        self.addCleanup(r.shutdown)
        return r

    def mode(self, m):
        (self.env.pipeline / "fake-mode.txt").write_text(m)

    def calls(self):
        p = self.env.pipeline / "fake-calls.jsonl"
        return [json.loads(x) for x in p.read_text("utf-8").splitlines()] if p.exists() else []

    def start_wait(self, cks=(CK,), runner=None, **kw):
        r = runner or self.runner
        s = r.start(list(cks), **kw)
        self.assertTrue(wait_for(lambda: r.current is None), "생성이 끝나지 않았다")
        return r.store.load(s["id"])


class RunnerTests(Base):
    def test_generated_records_papers_model_cost_and_note(self):
        rec = self.start_wait((CK, CK2), use_rq=True, count=4)
        self.assertEqual((rec["status"], rec["counted"], rec["cost_usd"], rec["cost_unknown"]), ("generated", True, 0.5, False))
        self.assertEqual([(p["label"], p["citekey"]) for p in rec["papers"]], [("P1", CK), ("P2", CK2)])
        self.assertEqual(rec["papers"][0]["explain_run"], RUN)
        self.assertEqual(rec["papers"][0]["pages"], 2)
        self.assertNotIn("evil", rec["papers"][0])
        self.assertNotIn("evil", rec["context"])
        self.assertEqual((rec["model"], rec["models"], rec["count"], rec["use_rq"]), ("opus", ["fake-model"], 4, True))
        self.assertIn("태그·인용 점검 불통과", rec["message"])
        self.assertEqual(rec["check"]["stats"]["ideas"][0]["scores"], {"새로움": 3})      # 정해진 기준·정수만
        self.assertEqual(rec["check"]["stats"]["cited"]["works"], ["W4300000001"])
        call = self.calls()[0]
        self.assertEqual(call["argv"][:3], ["ideas", "--timeout", "900"])
        req = call["req"]
        self.assertEqual([p["citekey"] for p in req["papers"]], [CK, CK2])
        self.assertEqual(req["papers"][0]["pdf"], str(self.env.papers / f"{CK}.pdf"))
        self.assertEqual((req["papers"][0]["title"], req["papers"][1]["title"]), ("Test Paper", CK2))   # 목록의 제목(없으면 citekey)
        self.assertEqual((req["papers"][0]["explain_run"], req["papers"][1]["explain_run"]), (RUN, None))
        self.assertEqual((req["model"], req["count"], req["use_rq"], req["related"]), ("opus", 4, True, []))
        d = self.runner.store.dir(rec["id"])
        self.assertEqual(json.loads((d / "request.json").read_text("utf-8")), req)
        note = (d / "idea.md").read_text("utf-8")
        self.assertEqual(rec["main_model"], "fake-main")                          # 출력 토큰이 가장 많은 모델(paper_run이 알림)
        for want in ("agent: claude", "model: fake-main", f'"P1: {CK}"', f'"P2: {CK2}"', "cost_usd: 0.5", "check: failed",
                     "kind: research-ideas", "## 아이디어 1. 시험 아이디어"):
            self.assertIn(want, note)
        ov = self.runner.overview()
        self.assertEqual((ov["usage"]["calls"], ov["usage"]["cost_usd"]), (1, 0.5))
        self.assertEqual(ov["records"][0]["papers"][1]["citekey"], CK2)

    def test_related_items_come_from_cache_only_and_are_cleaned(self):
        lists = {"references": {"items": [item("W100000", "Ref\nA", doi="10.5555/x", cited=5), item("bad"), item("W200000", tier="Q1 저널")]},
                 "cited_by": {"items": [item("W100000"), item("W300000", doi="not-doi", arxiv="2205.99998")]},
                 "related": {"items": [item("W400000", arxiv="x/1")]}}
        seen = []

        def fake_lookup(settings, ck, client=None, offline=False):
            seen.append((ck, offline))
            if ck == CK2:
                raise RelatedError("캐시 없음", 404)
            return {"found": True, "lists": lists}

        with mock.patch.object(idm.related, "lookup", side_effect=fake_lookup):
            rec = self.start_wait((CK, CK2))
        self.assertEqual(seen, [(CK, True), (CK2, True)])                         # 캐시만(바깥 요청 없음)
        rel = self.calls()[0]["req"]["related"]
        self.assertEqual([r["id"] for r in rel], ["W200000", "W100000", "W300000", "W400000"])   # 탑티어 먼저·피인용 순·중복 제거
        self.assertEqual(rel[0]["tier"], "Q1 저널")
        self.assertEqual((rel[1]["title"], rel[1]["venue"], rel[1]["doi"], rel[1]["of"]), ("Ref A", "CCS X", "10.5555/x", "P1"))
        self.assertEqual((rel[2]["doi"], rel[2]["arxiv"], rel[3]["arxiv"]), (None, "2205.99998", None))
        self.assertEqual([p["related_cache"] for p in rec["papers"]], [4, 0])
        self.assertTrue(any("P2: 연관 논문 캐시를 읽지 못함" in w for w in rec["warnings"]))

    def test_related_share_is_split_by_paper_count(self):
        many = {"references": {"items": [item(f"W{100000 + k}") for k in range(30)]}}
        with mock.patch.object(idm.related, "lookup", return_value={"lists": many}):
            rel, per, _ = self.runner._related([CK, CK2])
        self.assertEqual(per, {"P1": 20, "P2": 10})                               # 40 ÷ 2편, 같은 ID는 한 번만
        self.assertEqual(len({r["id"] for r in rel}), 30)

    def test_request_validation(self):
        cases = [([], 400), ([f"ck{k}" for k in range(6)], 413), ([CK, CK], 400), (["../etc"], 400),
                 (["missing2026x"], 404), ("sample2007how", 400)]
        for cks, status in cases:
            with self.subTest(cks=cks), self.assertRaises(JobError) as cm:
                self.runner.start(cks)
            self.assertEqual(cm.exception.status, status, str(cm.exception))
        for count in (2, 6, "3", True):
            with self.subTest(count=count), self.assertRaises(JobError):
                self.runner.start([CK], count=count)
        (self.env.papers / f"{CK2}.pdf").unlink()
        with self.assertRaises(JobError) as cm:
            self.runner.start([CK2])
        self.assertIn("목록에 없습니다", str(cm.exception))
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.runner.store.list(), [])

    def test_reservation_one_at_a_time_and_cancel_reaps_descendants(self):
        self.mode("SLEEP SETSID")
        s = self.runner.start([CK])
        kids_file = self.env.pipeline / "fake-kids.txt"
        self.assertTrue(wait_for(lambda: kids_file.exists() and len(kids_file.read_text().split()) == 2))
        kids = [int(x) for x in kids_file.read_text().split()]
        self.addCleanup(lambda: [os.kill(k, helpers.KILL) for k in kids if alive(k)])
        saved = self.runner.store.load(s["id"])                                   # 호출 직전 예약이 파일에 있다
        self.assertEqual((saved["status"], saved["counted"], saved["cost_unknown"]), ("pending", True, True))
        self.assertEqual(self.runner.overview()["usage"]["calls"], 1)
        with self.assertRaises(JobError) as cm:
            self.runner.start([CK2])
        self.assertEqual(cm.exception.status, 409)
        with self.assertRaises(JobError):
            self.runner.delete(s["id"])                                           # 만드는 중인 기록은 지우지 않는다
        with self.assertRaises(JobError):
            self.runner.cancel("20200101-000000-abcdef")
        self.assertEqual(self.runner.status()["current"]["id"], s["id"])
        self.runner.cancel(s["id"])
        self.assertTrue(wait_for(lambda: self.runner.current is None))
        rec = self.runner.store.load(s["id"])
        self.assertEqual((rec["status"], rec["counted"], rec["cost_unknown"]), ("cancelled", True, True))
        self.assertIn("남은 프로세스 없음", rec["message"])
        self.assertEqual(sorted(rec["processes"]["tracked"]), helpers.tracked(kids))
        self.assertTrue(wait_for(lambda: not any(alive(k) for k in kids), 5))
        self.assertIsNone(self.runner.hold)
        self.assertFalse((self.runner.store.dir(s["id"]) / "idea.md").exists())
        self.mode("OK")
        self.assertEqual(self.start_wait((CK2,))["status"], "generated")          # 끝난 뒤에는 다시 만든다

    def test_timeout_terminates(self):
        self.runner.shutdown()
        r = self.make_runner(ideas_timeout=1)
        r.timeout_grace = r.extract_grace = 0
        self.assertEqual(idm.IdeasRunner.deadline_seconds(type("R", (), {"settings": self.settings, "timeout_grace": 60,
                                                                         "extract_grace": 30})(), 5), 900 + 60 + 150)
        self.mode("SLEEP")
        rec = self.start_wait(runner=r)
        kids = [int(x) for x in (self.env.pipeline / "fake-kids.txt").read_text().split()]
        self.assertEqual((rec["status"], rec["failure"]["code"], rec["counted"]), ("failed", "timeout", True))
        self.assertTrue(wait_for(lambda: not any(alive(k) for k in kids), 5))

    def test_daily_call_and_cost_caps(self):
        self.runner.shutdown()
        r = self.make_runner(ideas_daily_calls=1)
        self.start_wait(runner=r)
        with self.assertRaises(JobError) as cm:
            r.start([CK])
        self.assertEqual(cm.exception.status, 429)
        r.shutdown()
        r = self.make_runner(ideas_daily_cost_usd=0.5)
        with self.assertRaises(JobError) as cm:
            r.start([CK])
        self.assertIn("확인된 비용 $0.5", str(cm.exception))
        self.assertEqual(len(self.calls()), 1)

    def test_refused_before_call_is_not_counted_crash_and_limit_are(self):
        self.mode("REFUSE")
        rec = self.start_wait()
        self.assertEqual((rec["status"], rec["counted"], rec["failure"]["code"]), ("failed", False, "limit_exceeded"))
        self.assertIn("호출 수에 넣지 않음", rec["message"])
        self.mode("CRASH")
        rec = self.start_wait()
        self.assertEqual((rec["status"], rec["counted"], rec["failure"]["code"]), ("failed", True, "exit_1"))
        self.mode("LIMIT")
        rec = self.start_wait()
        self.assertEqual((rec["failure"]["code"], rec["counted"]), ("usage_limit", True))
        self.assertIn("다른 모델로 바꾸지 않음", rec["message"])
        self.mode("BIG")
        rec = self.start_wait()
        self.assertEqual((rec["status"], rec["counted"]), ("failed", True))
        self.assertEqual(self.runner.overview()["usage"]["calls"], 3)

    def test_weird_output_fields_are_cleaned(self):
        self.mode("WEIRD")
        rec = self.start_wait()
        chk = rec["check"]
        self.assertFalse(chk["pass"])
        self.assertEqual(chk["errors"], ["e" * 300])
        self.assertEqual(chk["warnings"], [])
        self.assertEqual(chk["stats"]["fact_pages"], {"P1": [2]})
        self.assertEqual(chk["stats"]["ideas"], [])

    def test_restart_marks_pending_as_lost_and_second_runner_is_refused(self):
        rec = self.start_wait()
        rec.update(status="pending", counted=True, cost_usd=None, cost_unknown=True)
        self.runner.store.save(rec)
        with self.assertRaises(RunnerBusy):
            idm.IdeasRunner(self.settings)
        self.runner.shutdown()
        r = self.make_runner()
        got = r.store.load(rec["id"])
        self.assertEqual((got["status"], got["counted"], got["cost_unknown"]), ("lost", True, True))
        self.assertEqual(r.overview()["usage"]["cost_unknown"], 1)

    def test_spawn_error_is_not_counted(self):
        self.runner.shutdown()
        r = self.make_runner(pipeline_python=self.env.root / "no-python")
        rec = self.start_wait(runner=r)
        self.assertEqual((rec["status"], rec["counted"], rec["failure"]["code"]), ("failed", False, "spawn_error"))

    def test_delete_removes_only_that_record_and_refuses_links(self):
        a = self.start_wait()
        b = self.start_wait()
        self.runner.delete(a["id"])
        self.assertFalse(self.runner.store.dir(a["id"]).exists())
        self.assertTrue(self.runner.store.dir(b["id"]).exists())
        with self.assertRaises(JobError) as cm:
            self.runner.delete(a["id"])
        self.assertEqual(cm.exception.status, 404)
        for bad in ("../x", "20261127-000000-ABCDEF", "x/../../y"):
            with self.subTest(bad=bad), self.assertRaises(JobError):
                self.runner.delete(bad)
        outside = self.env.root / "outside"
        outside.mkdir()
        (outside / "idea.json").write_text("{}")
        link = self.runner.store.root / "20261127-000000-abcdef"
        link.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(JobError):
            self.runner.delete(link.name)
        self.assertTrue((outside / "idea.json").exists())                          # 링크 너머는 지우지 않는다
        self.assertEqual([r["id"] for r in self.runner.store.list()], [b["id"]])

    def test_finish_failure_still_frees_the_runner(self):
        # _finish에서 JobError·OSError 밖의 예외가 나면 current가 남아 모든 생성이 409가 됐다(재현)
        real, n = self.runner.store.save, []

        def flaky(rec):
            n.append(1)
            if len(n) == 2:                                                       # 예약 저장은 되고 결과 저장에서 예외
                raise TypeError("not serializable")
            return real(rec)

        with mock.patch.object(self.runner.store, "save", side_effect=flaky):
            self.runner.start([CK])
            self.assertTrue(wait_for(lambda: self.runner.current is None, 10), "실행기가 풀리지 않았다")
        self.assertEqual(self.start_wait()["status"], "generated")

    def test_deleting_records_does_not_reset_daily_usage(self):
        # 하루 사용량을 남은 기록으로만 세어 오늘 기록을 지우면 상한이 되살아났다(재현)
        self.runner.shutdown()
        r = self.make_runner(ideas_daily_calls=1)
        rec = self.start_wait(runner=r)
        r.delete(rec["id"])
        self.assertEqual((r.overview()["usage"]["calls"], r.overview()["usage"]["cost_usd"]), (1, 0.5))
        with self.assertRaises(JobError) as cm:
            r.start([CK])
        self.assertEqual(cm.exception.status, 429)

    def test_odd_cached_values_do_not_break_related(self):
        # 캐시 항목의 tier·cited_by 형식이 다르면 AttributeError·TypeError로 500이 났다(재현)
        odd = {"references": {"items": [dict(item("W100001"), tier="Top-4", cited_by="many"), item("W100002", cited=3)]}}
        with mock.patch.object(idm.related, "lookup", return_value={"lists": odd}):
            rel, per, _ = self.runner._related([CK])
        self.assertEqual(([r["id"] for r in rel], rel[0]["tier"]), (["W100002", "W100001"], None))

    def test_unreadable_record_is_counted_not_hidden(self):
        # 읽지 못한 idea.json(손상·0바이트)이 목록·하루 상한에서 조용히 빠졌다
        import datetime
        rid = f"{datetime.date.today():%Y%m%d}-000001-abcdef"
        d = self.runner.store.root / rid
        d.mkdir()
        (d / "idea.json").write_text("")
        ov = self.runner.overview()
        self.assertEqual((ov["unreadable"], ov["usage"]["calls"], ov["usage"]["cost_unknown"]), ([rid], 1, 1))

    def test_missing_related_cache_is_reported(self):
        # 캐시에 없음·목록 오류가 경고 없이 빈 목록이 됐다
        res = {"found": True, "config_error": "tiers 형식", "lists": {"references": {"items": [], "error": "캐시에 없음"}}}
        with mock.patch.object(idm.related, "lookup", side_effect=[{"found": False, "lists": {}}, res]):
            _, per, warns = self.runner._related([CK, CK2])
        self.assertEqual(per, {"P1": 0, "P2": 0})
        self.assertTrue(any("P1: 캐시된 연관 논문 없음" in w for w in warns), warns)
        self.assertTrue(any("P2: 연관 논문 references — 캐시에 없음" in w for w in warns), warns)
        self.assertTrue(any("venues 설정" in w for w in warns), warns)

    def test_main_model_fallback_prefers_requested_model(self):
        # main_model이 없는 이전 기록은 models 첫 칸(CLI 보조 모델)이 모델로 적혀 있을 수 있다
        old = {"models": ["claude-haiku-5-5", "claude-opus-5-5"], "model": "opus"}
        self.assertEqual(idm.main_model(old), "claude-opus-5-5")
        self.assertEqual(idm.main_model(old | {"main_model": "claude-x"}), "claude-x")
        self.assertEqual(idm.main_model({"models": [], "model": "opus"}), "opus")

    def test_candidates_need_pdf_and_show_explain(self):
        self.env.write_registry([{"citekey": "nopdf2026x", "title": "No PDF"}])
        cands = {c["citekey"]: c for c in idm.candidates(self.settings)}
        self.assertEqual(set(cands), {CK, CK2})
        self.assertTrue(cands[CK]["explain"])
        self.assertFalse(cands[CK2]["explain"])


class ServerTests(Base):
    LAN_IP, PORT = "192.168.50.21", 8799

    def app(self, lan=None, runner=True):
        return create_app(self.settings, None, lan=lan, ideas=self.runner if runner else None)

    def post(self, c, path, data=None, headers=None, base=BASE):
        h = {"X-Paper-Workspace": "1", "Origin": base} if headers is None else headers
        return c.post(path, base_url=base, json=data if data is not None else {}, headers=h)

    def test_flow_and_xss_text_is_plain_json(self):
        self.mode("XSS")
        c = self.app().test_client()
        r = c.get("/ideas", base_url=BASE)
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"ideas.js", r.data)
        r.close()
        cands = c.get("/api/ideas/candidates", base_url=BASE).get_json()["papers"]
        self.assertEqual({x["citekey"] for x in cands}, {CK, CK2})
        r = self.post(c, "/api/ideas", {"citekeys": [CK2, CK], "use_rq": False, "count": 3})
        self.assertEqual(r.status_code, 202, r.get_json())
        rid = r.get_json()["id"]
        self.assertTrue(wait_for(lambda: self.runner.current is None))
        r = c.get(f"/api/ideas/{rid}", base_url=BASE)
        rec = r.get_json()
        self.assertEqual(r.headers["Content-Type"], "application/json")
        self.assertIn("default-src 'self'", r.headers["Content-Security-Policy"])
        self.assertIn("<script>", rec["text"])                                    # 글 그대로 저장·전달(화면은 textContent)
        self.assertEqual([p["citekey"] for p in rec["papers"]], [CK2, CK])
        self.assertFalse(self.calls()[0]["req"]["use_rq"])
        ov = c.get("/api/ideas", base_url=BASE).get_json()
        self.assertEqual((ov["runner"], ov["records"][0]["id"], ov["usage"]["calls"]), (True, rid, 1))
        self.assertEqual(self.post(c, f"/api/ideas/{rid}/delete").status_code, 200)
        self.assertEqual(c.get(f"/api/ideas/{rid}", base_url=BASE).status_code, 404)

    def test_write_requests_need_header_origin_host_and_size(self):
        c = self.app().test_client()
        body = {"citekeys": [CK]}
        self.assertEqual(self.post(c, "/api/ideas", body, headers={}).status_code, 403)
        self.assertEqual(self.post(c, "/api/ideas", body, headers={"X-Paper-Workspace": "1", "Origin": "http://evil.example"})
                         .status_code, 403)
        self.assertEqual(self.post(c, "/api/ideas", body, base="http://evil.example:8765").status_code, 403)
        self.assertEqual(self.post(c, "/api/ideas", {"citekeys": [CK], "pad": "가" * 3000}).status_code, 413)
        self.assertEqual(c.get("/api/ideas", base_url="http://evil.example:8765").status_code, 403)
        rid = "20261127-000000-abcdef"
        for p in (f"/api/ideas/{rid}/cancel", f"/api/ideas/{rid}/delete"):
            with self.subTest(path=p):
                self.assertEqual(self.post(c, p, headers={}).status_code, 403)
        self.assertEqual(self.calls(), [])

    def test_lan_requires_login_for_all_idea_paths(self):
        from test_lan import PW, make_gate
        rec = self.start_wait()
        gate, _ = make_gate(lanmod.lan_dir(self.settings), ip=self.LAN_IP, port=self.PORT)
        app = self.app(lan=gate)
        base = f"http://{self.LAN_IP}:{self.PORT}"
        c = app.test_client()
        c.environ_base.update({"REMOTE_ADDR": "192.168.50.10", "paper_ws.listener": "lan"})
        n = len(self.calls())
        for path in ("/ideas", "/api/ideas", "/api/ideas/candidates", f"/api/ideas/{rec['id']}"):
            with self.subTest(path=path):
                r = c.get(path, base_url=base)
                self.assertEqual(r.status_code, 401)
                self.assertNotIn(CK.encode(), r.data)
        for path in ("/api/ideas", f"/api/ideas/{rec['id']}/cancel", f"/api/ideas/{rec['id']}/delete"):
            with self.subTest(path=path):
                self.assertEqual(self.post(c, path, {"citekeys": [CK]}, base=base).status_code, 401)
        self.assertEqual(len(self.calls()), n)
        self.assertTrue(self.runner.store.dir(rec["id"]).exists())                # 로그인 전 삭제 요청은 지우지 않음
        self.assertEqual(self.post(c, "/api/login", {"password": PW}, base=base).status_code, 200)
        self.assertEqual(c.get("/api/ideas", base_url=base).status_code, 200)
        r = self.post(c, "/api/ideas", {"citekeys": [CK]}, headers={"X-Paper-Workspace": "1", "Origin": BASE}, base=base)
        self.assertEqual(r.status_code, 403)                                      # 로그인 뒤에도 출처 검사
        self.assertEqual(len(self.calls()), n)

    def test_without_runner_reads_work_and_writes_are_503(self):
        rec = self.start_wait()
        c = self.app(runner=False).test_client()
        d = c.get("/api/ideas", base_url=BASE).get_json()
        self.assertEqual((d["runner"], d["records"][0]["id"]), (False, rec["id"]))
        self.assertEqual(c.get(f"/api/ideas/{rec['id']}", base_url=BASE).status_code, 200)
        self.assertEqual(self.post(c, "/api/ideas", {"citekeys": [CK]}).status_code, 503)

    def test_pages_and_script_never_build_html(self):
        html = (STATIC / "ideas.html").read_text("utf-8")
        for want in ('id="cands"', 'id="go"', 'id="cancel"', 'id="saved"', 'id="resDoc"', 'id="useRq"', 'id="count"',
                     "실제 심사 결과가 아닙니다"):
            self.assertIn(want, html)
        self.assertIn('href="/ideas"', (STATIC / "index.html").read_text("utf-8"))
        js = (STATIC / "js" / "ideas.js").read_text("utf-8")
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function",
                    "setAttribute(\"on", "createElement(\"script\")", "DOMParser", "http://", "https://"):
            with self.subTest(bad=bad):
                self.assertNotIn(bad, js)
        self.assertEqual(js.count(".href ="), 1)                                  # 링크는 paperLink 한 곳
        self.assertIn("a.href = `/paper/${encodeURIComponent(ck)}`", js)
        self.assertIn(r"/\[(?:사실-P([1-5])-p\.(\d+)|해석|제안)\]/g", js)          # ideas_check.IDEA_TAG_RE와 같은 식


class IdeasRenderJsTest(unittest.TestCase):
    """renderIdeas를 node로 돌려 악성 글이 요소가 아닌 글로만 들어가고 칩·링크·자가 평가 안내가 맞는지 본다(node가 없으면 건너뜀)."""

    def test_render_ideas_with_minimal_dom(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node 없음")
        script = r'''
class Node_ { constructor(t){ this.tagName=t; this.children=[]; this.className=""; this.dataset={}; this._text=""; this.classList={add:(c)=>{this.className+=" "+c;}}; }
  append(...xs){ for (const x of xs) this.children.push(x); }
  set textContent(v){ this._text=String(v); this.children=[]; } get textContent(){ return this._text + this.children.map(c=>c.textContent).join(""); } }
class Text_ { constructor(t){ this.tagName="#text"; this.textContent=t; } }
globalThis.document = { createElement: (t)=>new Node_(t.toUpperCase()), createTextNode: (t)=>new Text_(t), getElementById: ()=>null };
const { renderIdeas } = await import(process.argv[2]);
const text = '# 연구 아이디어: <b>x</b>\n\n## 아이디어 1. <img src=x onerror=alert(1)>\n\n### 동기와 근거\n- <script>alert(1)</script> 근거다 [사실-P1-p.2].\n- 넘친다 [사실-P1-p.9]. 모른다 [사실-P3-p.1].\n- **굵게** 새 방법이다 [제안]. 풀이다 [해석].\n\n### 탑티어 기준 자가 평가(일반 기준)\n- 새로움: 3/5 — 근거 [해석].';
const box = renderIdeas(text, [{label:"P1", citekey:"a b/../c", pages_included:3}, {label:"P2", citekey:"d", pages_included:2}]);
const tags = [], chips = [], heads = [];
const walk = (n) => { tags.push(n.tagName);
  if ((n.className||"").split(" ").includes("ptag")) chips.push([n.tagName, n.className.trim(), n.href || null, n.textContent]);
  if (/^H[1-6]$/.test(n.tagName)) heads.push([n.tagName, n.textContent]);
  (n.children||[]).forEach(walk); };
walk(box);
console.log(JSON.stringify({ tags, chips, heads, text: box.textContent }));
'''
        tmp = helpers.Env()
        self.addCleanup(tmp.cleanup)
        runner = tmp.root / "run.mjs"
        runner.write_text(script, encoding="utf-8")
        shim = tmp.root / "ideas.mjs"
        src = (STATIC / "js" / "ideas.js").read_text("utf-8").replace(
            'import { getJSON, postJSON, fmtTime, elapsed, engineName, toolNote, costNote } from "./common.js";',
            "const getJSON=null, postJSON=null, fmtTime=(x)=>x, elapsed=()=>'', engineName=(e)=>(e===\"codex\"?\"Codex\":\"Claude\"), toolNote=()=>'도구 없음', costNote=()=>'';").replace(
            'import { initFontSize } from "./view.js";', "const initFontSize=null;")   # 글자 크기 단추는 화면에서만
        shim.write_text(src, encoding="utf-8")
        p = subprocess.run([node, str(runner), shim.as_uri()], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout)
        for bad in ("IMG", "SCRIPT", "B"):
            self.assertNotIn(bad, out["tags"])
        self.assertIn("<script>alert(1)</script>", out["text"])                   # 글로만 남는다
        self.assertIn("<img src=x onerror=alert(1)>", out["text"])
        self.assertIn("STRONG", out["tags"])
        chips = out["chips"]
        self.assertEqual(chips[0], ["A", "ptag ptag-fact", "/paper/a%20b%2F..%2Fc#page=2", "P1p.2"])
        self.assertEqual(chips[1][:3], ["SPAN", "ptag ptag-fact ptag-bad", None])  # 넣은 쪽 밖
        self.assertEqual(chips[2][:3], ["SPAN", "ptag ptag-fact ptag-bad", None])  # 고르지 않은 논문
        self.assertEqual([c[1] for c in chips[3:]], ["ptag ptag-prop", "ptag ptag-interp", "ptag ptag-interp"])
        self.assertIn(["H4", "탑티어 기준 자가 평가(일반 기준)"], out["heads"])
        self.assertIn("실제 심사 결과가 아닙니다", out["text"])                     # ID5: 자가 평가 앞 안내


if __name__ == "__main__":
    unittest.main()
