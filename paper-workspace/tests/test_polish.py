"""시험: 실행 중 작업 취소(실제 프로세스 트리), citekey 제안·검사, 업로드 겹침 거절, Vault 내보내기 호출.
paper-pipeline 대역(stub paper_run.py)은 임시 폴더에 둔다. 진짜 paper-pipeline은 citekey 제안 통합 시험에서만 부르며
(PDF 바이트를 표준 입력으로 주고 JSON만 받는다. 파일을 쓰지 않는다), Vault·registry는 건드리지 않는다."""
import io
import json
import os
import subprocess
import sys
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

import helpers
from app import catalog, citekeys, proctree
from app.config import default_settings
from app.jobs import JobError, JobManager, export_run
from app.server import create_app
from pdfgen import make_pdf
from test_jobs import FakePopen, JobTestBase, passed_out

STUB = textwrap.dedent('''
    """시험용 paper_run 대역. explain: slow* citekey면 하위 프로세스 트리를 만들고 SIGTERM을 받으면 interrupted로 기록하고
    (자식은 남겨 둔 채) 끝난다. 그 밖의 citekey는 바로 통과. citekey -: 고정 제안. export <run-id>: 고정 결과."""
    import datetime, json, os, signal, subprocess, sys, time
    from pathlib import Path
    args = sys.argv[1:]
    root = Path(__file__).resolve().parent.parent
    if args[0] == "citekey":
        data = sys.stdin.buffer.read()
        if not data.startswith(b"%PDF-"):
            print(json.dumps({"error": "PDF 형식이 아니다"})); sys.exit(2)
        print(json.dumps({"citekey": "sample2007how", "author": {"value": "S. Sample", "source": "page1:after-title"},
                          "year": {"value": "2007", "source": "page1:month-year"}, "title": {"value": "How to Read a Sample",
                          "source": "metadata"}, "keyword": "how", "warnings": [], "rule": "stub"}))
        sys.exit(0)
    if args[0] == "export":
        print(json.dumps({"action": "exported", "run_id": args[1], "path": "/vault/x-explain.md", "reason": "새 파일"}))
        sys.exit(0)
    target = args[-1]
    ck = args[args.index("--citekey") + 1] if "--citekey" in args else Path(target).stem
    rid = datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + f"-{ck}-explain"
    d = root.parent / "library" / "records" / "runs" / rid
    d.mkdir(parents=True)
    def state(status, failure=None):
        (d / "state.json").write_text(json.dumps({"run_id": rid, "command": "explain", "citekey": ck, "status": status,
            "current": "explain" if status == "running" else None, "stages": {"explain": {"attempts": 1}},
            "failure": failure, "input": {}}))
    state("running")
    if not ck.startswith("slow"):
        state("passed")
        print(json.dumps({"run_id": rid, "status": "passed", "check": "passed", "attempts": 1, "model": "m",
                          "model_seconds": 1, "cost_usd": 0.1, "attempts_log": [], "export": None}), flush=True)
        sys.exit(0)
    py = sys.executable
    c1 = subprocess.Popen([py, "-c", "import time; time.sleep(600)"])
    c2 = subprocess.Popen([py, "-c", "import subprocess,sys,time; g=subprocess.Popen([sys.executable,'-c',"
                           "'import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(600)']);"
                           " print(g.pid, flush=True); time.sleep(600)"], stdout=subprocess.PIPE, text=True)
    g = int(c2.stdout.readline())
    c3 = subprocess.Popen([py, "-c", "import os,time; os.setsid(); time.sleep(600)"])
    time.sleep(0.5)
    def on_term(*_):
        f = {"stage": "explain", "code": "interrupted", "detail": "사용자 중단 또는 SIGTERM"}
        state("interrupted", f)
        print(json.dumps({"run_id": rid, "status": "interrupted", "failure": f, "attempts_log": []}), flush=True)
        os._exit(2)
    signal.signal(signal.SIGTERM, on_term)
    (root / f"{ck}.pids").write_text(json.dumps({"stub": os.getpid(), "c1": c1.pid, "c2": c2.pid, "g": g, "c3": c3.pid}))
    time.sleep(600)
''')


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    st = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(st) and not st.startswith("Z")


class StubEnv(unittest.TestCase):
    def setUp(self):
        self.env = helpers.Env()
        scripts = self.env.pipeline / "scripts"
        scripts.mkdir(parents=True)
        (scripts / "paper_run.py").write_text(STUB, encoding="utf-8")
        self.s = self.env.settings(pipeline_python=Path(sys.executable))
        self.managers = []

    def tearDown(self):
        for m in self.managers:
            m.shutdown()
        for f in self.env.pipeline.glob("*.pids"):                   # 실패해도 남은 프로세스를 정리한다
            for pid in json.loads(f.read_text()).values():
                try:
                    os.kill(pid, helpers.KILL)
                except OSError:
                    pass
        self.env.cleanup()

    def manager(self):
        m = JobManager(self.s, poll_interval=0.05)
        self.managers.append(m)
        return m


class CancelTreeTests(StubEnv):
    """취소하면 paper_run 하위 프로세스 트리(그룹 안 손자, SIGTERM 무시 손자, setsid로 빠져나간 자식 포함)가 모두 끝나고
    run은 interrupted, 작업은 cancelled로 남으며 다음 작업은 정상 실행된다. 실제 프로세스로 시험한다."""

    @unittest.skipIf(os.name == "nt", "프로세스 그룹·setsid(POSIX). Windows는 아래 Job 시험")
    def test_cancel_running_kills_whole_tree_then_next_job_runs(self):
        self.env.add_pdf("slow2026tree")
        self.env.add_pdf("fast2026ok")
        m = self.manager()
        job = m.submit_citekey("slow2026tree")
        pids_file = self.env.pipeline / "slow2026tree.pids"
        self.assertTrue(helpers.wait_for(pids_file.exists, timeout=20))
        pids = json.loads(pids_file.read_text())
        self.assertTrue(all(alive(p) for p in pids.values()), pids)
        self.assertEqual(os.getpgid(pids["stub"]), pids["stub"])          # 새 세션: 그룹 ID = paper_run PID
        self.assertNotEqual(os.getpgid(pids["c3"]), pids["stub"])         # c3은 그룹을 벗어났다
        res = m.cancel(job["id"])
        self.assertEqual((res["status"], bool(res["cancel_requested"])), ("running", True))
        self.assertTrue(helpers.wait_for(lambda: m.get(job["id"])["status"] == "cancelled", timeout=60))
        j = m.get(job["id"])
        self.assertEqual(j["processes"]["remaining"], [])
        self.assertEqual(set(j["processes"]["tracked"]), {pids["c1"], pids["c2"], pids["g"], pids["c3"]})
        self.assertIn("남은 프로세스 없음", j["message"])
        self.assertEqual(j["failure"]["run_status"], "interrupted")
        st = json.loads((self.env.runs / j["run_id"] / "state.json").read_text())
        self.assertEqual((st["status"], st["failure"]["code"]), ("interrupted", "interrupted"))
        self.assertTrue(helpers.wait_for(lambda: not any(alive(p) for p in pids.values()), timeout=10),
                        {k: alive(p) for k, p in pids.items()})
        nxt = m.submit_citekey("fast2026ok")                              # 다음 작업은 정상
        self.assertTrue(helpers.wait_for(lambda: m.get(nxt["id"])["status"] not in ("queued", "running"), timeout=30))
        self.assertEqual(m.get(nxt["id"])["status"], "passed")

    @unittest.skipUnless(os.name == "nt", "Windows: paper_run을 Job에 넣어 트리 전체를 끝낸다")
    def test_windows_cancel_ends_the_job_tree_then_next_job_runs(self):
        self.env.add_pdf("slow2026tree")
        self.env.add_pdf("fast2026ok")
        m = self.manager()
        job = m.submit_citekey("slow2026tree")
        pids_file = self.env.pipeline / "slow2026tree.pids"
        self.assertTrue(helpers.wait_for(pids_file.exists, timeout=20))
        pids = {k: v for k, v in json.loads(pids_file.read_text()).items() if k != "c3"}     # c3(os.setsid)은 POSIX에서만 산다
        self.assertTrue(all(helpers.win_alive(p) for p in pids.values()), pids)
        m.cancel(job["id"])
        self.assertTrue(helpers.wait_for(lambda: m.get(job["id"])["status"] == "cancelled", timeout=60))
        self.assertEqual(m.get(job["id"])["processes"]["remaining"], [])
        self.assertTrue(helpers.wait_for(lambda: not any(helpers.win_alive(p) for p in pids.values()), timeout=10),
                        {k: helpers.win_alive(p) for k, p in pids.items()})
        self.assertIsNone(m.hold)
        nxt = m.submit_citekey("fast2026ok")
        self.assertTrue(helpers.wait_for(lambda: m.get(nxt["id"])["status"] not in ("queued", "running"), timeout=30))
        self.assertEqual(m.get(nxt["id"])["status"], "passed")

    @unittest.skipIf(os.name == "nt", "POSIX 자손 정리(proctree.reap). Windows는 Job이 끝낸다")
    def test_reap_error_after_leader_ended_holds_next_job(self):
        """실제 프로세스: 리더는 SIGTERM으로 끝났는데 자손 정리(reap)가 예외를 내면, 자손이 남은 채 다음 작업이 돌면 안 된다(Codex 검토 5 M1)."""
        self.env.add_pdf("slow2026tree")
        self.env.add_pdf("fast2026ok")
        m = self.manager()
        m.hold_interval = 0.1
        job = m.submit_citekey("slow2026tree")
        nxt = m.submit_citekey("fast2026ok")
        self.assertTrue(helpers.wait_for((self.env.pipeline / "slow2026tree.pids").exists, timeout=20))
        with mock.patch.object(proctree, "reap", side_effect=OSError("reap 실패")):
            m.cancel(job["id"])
            self.assertTrue(helpers.wait_for(lambda: m.get(job["id"])["status"] not in ("queued", "running"), timeout=60))
        time.sleep(1.0)
        self.assertEqual(m.get(nxt["id"])["status"], "queued")
        self.assertFalse((m.hold or {}).get("auto_release", True))
        self.assertIn("reap 실패", m.get(job["id"])["processes"]["error"])      # 남은 자손은 tearDown이 .pids로 정리한다

    def test_cancel_finished_job_rejected(self):
        self.env.add_pdf("fast2026ok")
        m = self.manager()
        job = m.submit_citekey("fast2026ok")
        self.assertTrue(helpers.wait_for(lambda: m.get(job["id"])["status"] == "passed", timeout=30))
        with self.assertRaises(JobError) as c:
            m.cancel(job["id"])
        self.assertEqual(c.exception.status, 409)


class FakeCancelTests(JobTestBase):
    def test_cancel_running_with_fake_process(self):
        m = self.manager(lambda cmd: {"forever": True})
        job = m.submit_citekey("alpha2025x")
        helpers.wait_for(lambda: m.get(job["id"])["status"] == "running" and m.proc is not None)
        self.assertTrue(FakePopen.new_session)
        m.cancel(job["id"])
        self.assertTrue(self.done(m, job["id"]))
        j = m.get(job["id"])
        self.assertEqual((j["status"], j["failure"]["code"], j["failure"]["run_status"]), ("cancelled", "cancelled",
                                                                                           "interrupted"))

    def test_passed_output_records_export_and_attempts(self):
        out = json.loads(passed_out("alpha2025x")) | {"cost_usd": 0.23, "attempts_log": [{"attempt": 1, "pass": True}],
                                                      "export": {"action": "exported", "path": "/v/alpha-explain.md"}}
        m = self.manager(lambda cmd: {"code": 0, "stdout": json.dumps(out)})
        job = m.submit_citekey("alpha2025x")
        self.assertTrue(self.done(m, job["id"]))
        j = m.get(job["id"])
        self.assertEqual((j["export"]["action"], j["cost_usd"], len(j["attempts_log"])), ("exported", 0.23, 1))
        self.assertIn("노트 폴더 내보냄", j["message"])


@unittest.skipIf(os.name == "nt", "ps·프로세스 그룹(POSIX). Windows는 Job이 자손을 센다(test_windows)")
class ProcTreeTests(unittest.TestCase):
    def test_never_targets_self_or_own_group(self):
        me = os.getpid()
        res = proctree.survey(os.getpgrp(), {me: proctree.identity(me)})
        self.assertNotIn(me, res["kill"])
        self.assertFalse(proctree.kill_group(os.getpgrp()))                 # 아무 일도 없어야 한다
        self.assertTrue(alive(me))

    def test_descendants(self):
        p = subprocess.Popen([sys.executable, "-c", "import subprocess,sys,time; subprocess.Popen([sys.executable,'-c',"
                              "'import time; time.sleep(30)']); time.sleep(30)"], start_new_session=True)
        try:
            self.assertTrue(helpers.wait_for(lambda: len(proctree.descendants(p.pid)) == 1, timeout=10))
            res = proctree.reap(p.pid, proctree.descendants(p.pid), proctree.identity(p.pid), grace=2)
            self.assertEqual(res["remaining"], [])
            self.assertIn(p.pid, res["found"])
        finally:
            p.kill()
            p.wait()


class CitekeyCheckTests(JobTestBase):
    """형식 검사와 papers·registry·업로드 겹침."""

    def test_conflicts(self):
        self.env.write_registry([{"citekey": "kim2025reg", "title": "Registered"}])
        up = self.env.add_pdf("upl2025x", folder=self.s.uploads_dir)
        c = citekeys.check(self.s, "ALPHA2025X")                            # 대소문자 무시(Papers)
        self.assertFalse(c["ok"])
        self.assertEqual([x["where"] for x in c["conflicts"]], ["papers"])
        self.assertFalse(citekeys.check(self.s, "kim2025reg")["ok"])
        self.assertFalse(citekeys.check(self.s, "upl2025x", citekeys.sha256(b"%PDF-other"))["ok"])
        same = citekeys.check(self.s, "upl2025x", citekeys.sha256(up.read_bytes()))
        self.assertTrue(same["ok"])
        self.assertIn("같은 파일", same["warnings"][0])
        ok = citekeys.check(self.s, "new2026paper")
        self.assertEqual((ok["ok"], ok["errors"], ok["warnings"]), (True, [], []))

    def test_format(self):
        self.assertFalse(citekeys.check(self.s, "../etc")["ok"])
        self.assertFalse(citekeys.check(self.s, "")["ok"])
        w = citekeys.check(self.s, "My-Paper")
        self.assertTrue(w["ok"])
        self.assertIn("관례", w["warnings"][0])
        self.assertTrue(citekeys.check(self.s, "홍길동2025zero")["ok"])

    def test_run_only_warns(self):
        self.env.add_run("20261125-010000-ghost2026x-explain", "ghost2026x", note=False)
        c = citekeys.check(self.s, "ghost2026x")
        self.assertTrue(c["ok"])
        self.assertIn("해설 run", c["warnings"][-1])

    def test_suggest_adds_suffix_like_resolve_meta(self):
        def runner(cmd, **kw):
            self.assertEqual(cmd[-2:], ["citekey", "-"])
            self.assertTrue(kw["input"].startswith(b"%PDF-"))
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"citekey": "alpha2025x", "warnings": []}).encode(), b"")
        data = make_pdf([["new"]])
        r = citekeys.suggest(self.s, data, runner)
        self.assertEqual((r["base"], r["suggested"], r["check"]["ok"]), ("alpha2025x", "alpha2025xa", True))
        self.assertIsNone(r["same_as_papers"])
        self.env.write_registry([{"citekey": "alpha2025xa"}])
        r = citekeys.suggest(self.s, (self.env.papers / "alpha2025x.pdf").read_bytes(), runner)
        self.assertEqual(r["suggested"], "alpha2025xb")
        self.assertEqual(r["same_as_papers"], "papers/alpha2025x.pdf")

    def test_same_file_found_even_with_different_name(self):
        def runner(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"citekey": "zzz2026other"}).encode(), b"")
        r = citekeys.suggest(self.s, (self.env.papers / "beta2024y.pdf").read_bytes(), runner)
        self.assertEqual((r["suggested"], r["same_as_papers"]), ("zzz2026other", "papers/beta2024y.pdf"))

    def test_suggest_failure(self):
        def runner(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 2, '{"error": "PDF를 열 수 없다"}'.encode(), b"")
        with self.assertRaises(citekeys.SuggestFailed):
            citekeys.suggest(self.s, make_pdf([["x"]]), runner)

    def test_upload_collision_rejected_without_saving(self):
        m = self.manager(lambda cmd: {"code": 0, "stdout": passed_out(cmd[-1])}, start_worker=False)
        with self.assertRaises(JobError) as c:
            m.submit_upload(make_pdf([["other"]]), "x.pdf", citekey="alpha2025x")
        self.assertEqual(c.exception.status, 409)
        self.assertFalse(self.s.uploads_dir.exists() and any(self.s.uploads_dir.iterdir()))
        self.env.write_registry([{"citekey": "reg2025y"}])
        with self.assertRaises(JobError):
            m.submit_upload(make_pdf([["other"]]), "x.pdf", citekey="reg2025y")
        with self.assertRaises(JobError):
            m.submit_upload(make_pdf([["other"]]), "x.pdf", citekey="bad/../key")
        first = m.submit_upload(make_pdf([["a"]]), "a.pdf", citekey="mine2026a")
        m.cancel(first["id"])
        with self.assertRaises(JobError):                                   # 같은 citekey의 다른 파일
            m.submit_upload(make_pdf([["b"]]), "b.pdf", citekey="mine2026a")
        again = m.submit_upload(make_pdf([["a"]]), "a.pdf", citekey="mine2026a")   # 같은 파일은 다시 쓴다
        self.assertEqual(again["upload"], first["upload"])


class SuggestIntegrationTests(unittest.TestCase):
    """진짜 paper-pipeline의 paper_run citekey -(가상환경이 있을 때만). PDF 바이트만 주고 JSON만 받는다."""

    def test_real_pipeline_suggest(self):
        real = default_settings()
        import importlib.util
        if importlib.util.find_spec("pymupdf") is None:
            self.skipTest("이 가상환경에 pymupdf가 없음")
        out = citekeys.run_suggest(real, make_pdf([["A Study of Robust Quizzes"], ["page two"]]))
        self.assertIn("resolve_meta", out["rule"])
        self.assertEqual(out["pages"], 2)
        self.assertTrue(catalog.CITEKEY_RE.match(out["citekey"]))


class ServerTests(StubEnv):
    def client(self):
        app = create_app(self.s, None)
        return app.test_client()

    def test_suggest_check_export_endpoints(self):
        self.env.add_pdf("sample2007how")
        c = self.client()
        pdf = (self.env.papers / "sample2007how.pdf").read_bytes()
        r = c.post("/api/citekey/suggest", data={"file": (io.BytesIO(pdf), "copy.pdf")}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 403)                                 # 쓰기 머리글 없음
        r = c.post("/api/citekey/suggest", data={"file": (io.BytesIO(pdf), "copy.pdf")},
                   headers={"X-Paper-Workspace": "1"}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200, r.get_json())
        body = r.get_json()
        self.assertEqual((body["base"], body["suggested"]), ("sample2007how", "sample2007howa"))
        self.assertEqual(body["same_as_papers"], "papers/sample2007how.pdf")
        self.assertFalse(any(self.s.uploads_dir.glob("*")) if self.s.uploads_dir.exists() else False)   # 저장하지 않음
        r = c.post("/api/citekey/suggest", data={"file": (io.BytesIO(b"nope"), "x.pdf")},
                   headers={"X-Paper-Workspace": "1"}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)
        r = c.get("/api/citekey/check?citekey=sample2007how")
        self.assertFalse(r.get_json()["ok"])
        self.assertEqual(c.get("/api/citekey/check?citekey=x&sha256=zz").status_code, 400)
        self.env.add_run("20261125-010000-sample2007how-explain", "sample2007how")
        r = c.post("/api/runs/20261125-010000-sample2007how-explain/export", headers={"X-Paper-Workspace": "1"})
        self.assertEqual((r.status_code, r.get_json()["action"]), (200, "exported"))
        r = c.post("/api/runs/20991231-000000-none-explain/export", headers={"X-Paper-Workspace": "1"})
        self.assertEqual(r.status_code, 404)

    def test_export_run_refused(self):
        self.env.add_run("20261125-010000-sample2007how-explain", "sample2007how")

        def runner(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 2, json.dumps({"action": "refused", "error": "통과한 run이 아니다"}), "")
        with self.assertRaises(JobError) as c:
            export_run(self.s, "20261125-010000-sample2007how-explain", runner)
        self.assertEqual(c.exception.status, 409)


if __name__ == "__main__":
    unittest.main()
