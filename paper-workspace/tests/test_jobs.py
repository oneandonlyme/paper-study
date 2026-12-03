"""작업 실행기: 하위 프로세스는 모의 객체(FakePopen)로 바꾼다. paper_run을 실제로 부르지 않는다."""
import json
import os
import subprocess
import sys
import threading
import unicodedata
import unittest
from pathlib import Path

import helpers
from app import jobs as jobs_mod
from app.config import paper_os
from app.jobs import JobError, JobManager, parse_output, sanitize_citekey, save_upload
from pdfgen import make_pdf

PDF = make_pdf([["x"]])


class FakePopen:
    """Popen 대역. script(cmd) → dict(code, stdout, stderr, polls, on_start)."""
    active = 0
    max_active = 0
    calls = []
    lock = threading.Lock()

    def __init__(self, script):
        self.script = script

    def __call__(self, cmd, cwd=None, stdout=None, stderr=None, stdin=None, text=None, pass_fds=(), start_new_session=False):
        FakePopen.pass_fds = pass_fds
        FakePopen.new_session = start_new_session
        spec = self.script(cmd)
        if isinstance(spec, Exception):
            raise spec
        return _Proc(cmd, spec, stdout, stderr, self)


class _Proc:
    def __init__(self, cmd, spec, fo, fe, owner):
        self.cmd, self.spec, self.fo, self.fe, self.owner = cmd, spec, fo, fe, owner
        self.polls = spec.get("polls", 0)
        self.returncode = None
        self.terminated = False
        with FakePopen.lock:
            FakePopen.active += 1
            FakePopen.max_active = max(FakePopen.max_active, FakePopen.active)
            FakePopen.calls.append(cmd)
        if spec.get("on_start"):
            spec["on_start"](cmd)

    def _finish(self, code):
        if self.returncode is None:
            self.fo.write(self.spec.get("stdout", ""))
            self.fe.write(self.spec.get("stderr", ""))
            self.fo.flush()
            self.fe.flush()
            self.returncode = code
            with FakePopen.lock:
                FakePopen.active -= 1

    def poll(self):
        if self.returncode is not None:
            return self.returncode
        if self.spec.get("forever") and not self.terminated:
            return None
        if self.polls > 0:
            self.polls -= 1
            return None
        self._finish(self.spec.get("code", 0))
        return self.returncode

    def wait(self, timeout=None):
        while self.poll() is None:
            if self.spec.get("forever"):
                raise AssertionError("forever 프로세스를 terminate 없이 기다림")
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.spec = dict(self.spec, code=2, stdout=json.dumps({
            "run_id": "x", "status": "interrupted",
            "failure": {"stage": "explain", "code": "interrupted", "detail": "사용자 중단 또는 SIGTERM"}}))
        self._finish(2)

    def kill(self):
        self.terminate()


if os.name == "nt":
    _popen_tree = paper_os.popen_tree

    def _fake_tree(argv, popen=None, keep_fds=(), **kw):
        # 대역은 프로세스가 아니라 Job에 넣을 수 없다. POSIX와 같은 꼴로 넘겨 실행기 논리만 본다(Windows 갈래는 test_windows·test_paper_os)
        if isinstance(popen, FakePopen):
            return popen(argv, pass_fds=tuple(keep_fds), start_new_session=True, **kw)
        return _popen_tree(argv, popen, keep_fds, **kw)
    paper_os.popen_tree = _fake_tree


def passed_out(ck):
    return json.dumps({"run_id": f"20261125-000001-{ck}-explain", "status": "passed", "check": "passed",
                       "attempts": 1, "model": "claude-opus-5-5", "model_seconds": 65.3,
                       "check_stats": {"fact": 40}}, ensure_ascii=False, indent=2)


class JobTestBase(unittest.TestCase):
    def setUp(self):
        FakePopen.active = FakePopen.max_active = 0
        FakePopen.calls = []
        self.env = helpers.Env()
        for ck in ("alpha2025x", "beta2024y", "gamma2026z"):
            self.env.add_pdf(ck)
        self.s = self.env.settings()
        self.managers = []

    def tearDown(self):
        for m in self.managers:
            m.shutdown()
        self.env.cleanup()

    def manager(self, script, **kw):
        kw.setdefault("poll_interval", 0.01)
        m = JobManager(self.s, popen=FakePopen(script), **kw)
        self.managers.append(m)
        return m

    def done(self, m, job_id):
        return helpers.wait_for(lambda: m.get(job_id)["status"] not in ("queued", "running"))


class RunnerTests(JobTestBase):
    def test_command_lines(self):
        m = self.manager(lambda cmd: {}, start_worker=False)
        job = m.submit_citekey("alpha2025x")
        cmd = m.command(job)
        self.assertEqual(cmd[1:], [str(self.s.paper_run), "explain", "--", "alpha2025x"])
        self.assertEqual(cmd[0], str(self.s.pipeline_python))
        up = m.submit_upload(PDF, "My Paper.pdf")
        cmd = m.command(up)
        self.assertEqual(cmd[2:5], ["explain", "--citekey", "My-Paper"])
        self.assertEqual(cmd[5], "--")
        self.assertTrue(Path(cmd[6]).is_absolute() and Path(cmd[6]).is_relative_to(self.s.uploads_dir))

    def test_passed(self):
        m = self.manager(lambda cmd: {"code": 0, "stdout": passed_out("alpha2025x"), "polls": 2})
        job = m.submit_citekey("alpha2025x")
        self.assertTrue(self.done(m, job["id"]))
        j = m.get(job["id"])
        self.assertEqual(j["status"], "passed")
        self.assertEqual(j["status_label"], "통과")
        self.assertEqual(j["note_run_id"], "20261125-000001-alpha2025x-explain")
        self.assertIn("65.3", j["message"])
        self.assertEqual(j["exit_code"], 0)
        self.assertTrue((self.s.jobs_dir / f"{job['id']}.stdout.txt").read_text().startswith("{"))

    def test_failed_with_reason(self):
        out = json.dumps({"run_id": "20261125-000001-alpha2025x-explain", "status": "failed",
                          "failure": {"stage": "explain", "code": "check_failed", "detail": "explain_check 2회 불통과"},
                          "status_report": "/x/status-1.md"})
        m = self.manager(lambda cmd: {"code": 2, "stdout": out})
        job = m.submit_citekey("alpha2025x")
        self.done(m, job["id"])
        j = m.get(job["id"])
        self.assertEqual(j["status"], "failed")
        self.assertEqual(j["failure"]["code"], "check_failed")
        self.assertIn("check_failed", j["message"])
        self.assertEqual(j["status_report"], "/x/status-1.md")

    def test_input_error_uses_stderr(self):
        m = self.manager(lambda cmd: {"code": 1, "stdout": "", "stderr": "citekey x의 PDF 없음: /a/b.pdf\n"})
        job = m.submit_citekey("alpha2025x")
        self.done(m, job["id"])
        j = m.get(job["id"])
        self.assertEqual((j["status"], j["failure"]["code"]), ("failed", "input_error"))
        self.assertIn("PDF 없음", j["message"])

    def test_spawn_error(self):
        m = self.manager(lambda cmd: OSError("no such file"))
        job = m.submit_citekey("alpha2025x")
        self.done(m, job["id"])
        self.assertEqual(m.get(job["id"])["failure"]["code"], "spawn_error")

    def test_one_at_a_time_in_order(self):
        m = self.manager(lambda cmd: {"code": 0, "stdout": passed_out(cmd[-1]), "polls": 5})
        ids = [m.submit_citekey(ck)["id"] for ck in ("alpha2025x", "beta2024y", "gamma2026z")]
        for i in ids:
            self.assertTrue(self.done(m, i))
        self.assertEqual(FakePopen.max_active, 1)
        self.assertEqual([c[-1] for c in FakePopen.calls], ["alpha2025x", "beta2024y", "gamma2026z"])
        self.assertTrue(all(m.get(i)["status"] == "passed" for i in ids))

    def test_progress_from_run_state(self):
        env = self.env
        seen = {}

        def on_start(cmd):
            d = env.add_run("29991231-235959-alpha2025x-explain", "alpha2025x", status="running", note=False,
                            current="explain")
            st = json.loads((d / "state.json").read_text())
            st["stages"] = {"explain": {"status": "running", "attempts": 2}}
            (d / "state.json").write_text(json.dumps(st))

        m = self.manager(lambda cmd: {"code": 0, "stdout": passed_out("alpha2025x"), "polls": 40,
                                      "on_start": on_start})
        job = m.submit_citekey("alpha2025x")

        def running_with_stage():
            j = m.get(job["id"])
            if j["status"] == "running" and j.get("stage"):
                seen.update(j)
                return True
            return False

        self.assertTrue(helpers.wait_for(running_with_stage))
        self.assertEqual((seen["stage"], seen["attempt"], seen["run_id"]),
                         ("explain", 2, "29991231-235959-alpha2025x-explain"))
        self.done(m, job["id"])

    def test_timeout_interrupts(self):
        self.s = self.env.settings(job_timeout=0)
        m = self.manager(lambda cmd: {"forever": True})
        job = m.submit_citekey("alpha2025x")
        self.done(m, job["id"])
        j = m.get(job["id"])
        self.assertEqual(j["status"], "interrupted")
        self.assertEqual(j["failure"]["code"], "interrupted")              # paper_run이 SIGTERM을 interrupted로 보고

    @unittest.skipIf(os.name == "nt", "Windows는 잠금을 넘기지 않고 Job(KILL_ON_JOB_CLOSE)으로 자손을 끝낸다(paper_os 모듈 설명)")
    def test_lock_fd_passed_to_child(self):
        m = self.manager(lambda cmd: {"code": 0, "stdout": passed_out("alpha2025x")})
        job = m.submit_citekey("alpha2025x")
        self.done(m, job["id"])
        self.assertEqual(FakePopen.pass_fds, (m._lock_fd,))

    def test_progress_error_still_terminates_child(self):
        """진행 조회가 예외를 내도 하위 프로세스를 끝내고 나서야 다음 작업을 시작한다."""
        procs = []

        def script(cmd):
            return {"forever": True} if cmd[-1] == "alpha2025x" else {"code": 0, "stdout": passed_out(cmd[-1])}

        class Spy(FakePopen):                                              # FakePopen이어야 Windows에서도 대역 꼴로 넘긴다(위 _fake_tree)
            def __call__(self, *a, **k):
                pr = super().__call__(*a, **k)
                procs.append(pr)
                return pr

        m = self.manager(script)
        m.popen = Spy(script)

        def boom(job, stamp):
            raise RuntimeError("progress boom")

        m._progress = boom
        a = m.submit_citekey("alpha2025x")
        b = m.submit_citekey("beta2024y")
        self.assertTrue(self.done(m, a["id"]))
        self.assertEqual(m.get(a["id"])["failure"]["code"], "runner_error")
        self.assertTrue(procs[0].terminated)                               # A를 끝냈다
        self.assertTrue(self.done(m, b["id"]))
        self.assertEqual(FakePopen.max_active, 1)                          # 겹치지 않았다

    def test_malformed_state_does_not_raise(self):
        def on_start(cmd):
            d = self.env.runs / "29991231-235959-alpha2025x-explain"
            d.mkdir(parents=True)
            (d / "state.json").write_text(json.dumps({"current": "explain", "stages": ["bad"]}))

        m = self.manager(lambda cmd: {"code": 0, "stdout": passed_out("alpha2025x"), "polls": 20, "on_start": on_start})
        job = m.submit_citekey("alpha2025x")
        self.assertTrue(self.done(m, job["id"]))
        self.assertEqual(m.get(job["id"])["status"], "passed")

    @unittest.skipIf(os.name == "nt", "pass_fds는 POSIX 전용. Windows는 서버가 끝나면 Job이 자손을 끝낸다")
    def test_orphan_child_keeps_lock(self):
        """서버가 강제 종료돼 paper_run만 남으면 잠금도 남아 새 실행기가 서지 않는다. 실제 프로세스로 확인."""
        m = JobManager(self.s, popen=FakePopen(lambda cmd: {}), start_worker=False)
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], pass_fds=(m._lock_fd,))
        try:
            os.close(m._lock_fd)                                            # 서버 쪽 fd만 사라짐(SIGKILL 흉내)
            m._lock_fd = None
            with self.assertRaises(jobs_mod.RunnerBusy):
                JobManager(self.s, popen=FakePopen(lambda cmd: {}), start_worker=False)
        finally:
            child.terminate()
            child.wait()
        m2 = self.manager(lambda cmd: {}, start_worker=False)              # 자식이 끝나면 잠금을 얻는다
        self.assertIsNotNone(m2._lock_fd)

    def test_terminate_waits_after_kill(self):
        calls = []

        class Stubborn:
            def terminate(self):
                calls.append("term")

            def wait(self, timeout=None):
                calls.append(("wait", timeout))
                if timeout is not None:
                    raise subprocess.TimeoutExpired("paper_run", timeout)
                return -9

            def kill(self):
                calls.append("kill")

        JobManager._terminate(Stubborn())
        self.assertEqual(calls, ["term", ("wait", 30), "kill", ("wait", None)])

    def test_init_failure_releases_lock(self):
        orig = JobManager._load

        def broken(self):
            raise OSError("disk full")

        JobManager._load = broken
        try:
            with self.assertRaises(OSError):
                JobManager(self.s, popen=FakePopen(lambda cmd: {}), start_worker=False)
        finally:
            JobManager._load = orig
        m = self.manager(lambda cmd: {}, start_worker=False)               # 잠금이 남지 않았다
        self.assertIsNotNone(m._lock_fd)

    def test_shutdown_terminates_running(self):
        m = self.manager(lambda cmd: {"forever": True})
        job = m.submit_citekey("alpha2025x")
        helpers.wait_for(lambda: m.get(job["id"])["status"] == "running" and m.proc is not None)
        m.shutdown()
        self.assertEqual(m.get(job["id"])["status"], "interrupted")


class QueueTests(JobTestBase):
    def test_duplicate_and_limit(self):
        m = self.manager(lambda cmd: {}, start_worker=False)
        m.submit_citekey("alpha2025x")
        with self.assertRaises(JobError) as c:
            m.submit_citekey("alpha2025x")
        self.assertEqual(c.exception.status, 409)
        m.submit_citekey("beta2024y")
        m.submit_citekey("gamma2026z")
        with self.assertRaises(JobError) as c:
            m.submit_upload(PDF, "delta.pdf")
        self.assertEqual(c.exception.status, 429)
        self.assertFalse((self.s.uploads_dir / "delta.pdf").exists())         # 거절하면 파일도 남기지 않는다

    def test_unknown_or_bad_citekey(self):
        m = self.manager(lambda cmd: {}, start_worker=False)
        with self.assertRaises(JobError) as c:
            m.submit_citekey("nopdf2026")
        self.assertEqual(c.exception.status, 404)
        for bad in ("-rf", "../x", "", None, "a b"):
            with self.assertRaises(JobError):
                m.submit_citekey(bad)

    def test_cancel_queued_only(self):
        m = self.manager(lambda cmd: {}, start_worker=False)
        j = m.submit_citekey("alpha2025x")
        self.assertEqual(m.cancel(j["id"])["status"], "cancelled")
        with self.assertRaises(JobError):
            m.cancel(j["id"])
        with self.assertRaises(JobError):
            m.cancel("nope")

    def test_restart_marks_unfinished(self):
        m = self.manager(lambda cmd: {}, start_worker=False)
        a = m.submit_citekey("alpha2025x")
        b = m.submit_citekey("beta2024y")
        with m.lock:
            m.jobs[0]["status"] = "running"
            m._save()
        with self.assertRaises(jobs_mod.RunnerBusy):                       # 실행기는 한 서버만
            JobManager(self.s, popen=FakePopen(lambda cmd: {}), start_worker=False)
        m.shutdown()                                                         # 잠금 해제 = 서버 종료
        m2 = self.manager(lambda cmd: {}, start_worker=False)
        self.assertEqual(m2.get(a["id"])["status"], "interrupted")
        self.assertEqual(m2.get(b["id"])["status"], "interrupted")
        self.assertIn("대기", m2.get(b["id"])["message"])
        saved = json.loads((self.s.jobs_dir / "jobs.json").read_text("utf-8"))
        self.assertTrue(all(j["status"] == "interrupted" for j in saved))

    def test_restart_reconciles_from_run_state(self):
        """서버가 꺼진 동안 끝난 run은 state.json의 결과로 맞춘다."""
        m = self.manager(lambda cmd: {}, start_worker=False)
        a = m.submit_citekey("alpha2025x")
        b = m.submit_citekey("beta2024y")
        self.env.add_run("20261125-010000-alpha2025x-explain", "alpha2025x", note=False)
        self.env.add_run("20261125-010100-beta2024y-explain", "beta2024y", status="failed", note=False,
                         failure={"stage": "explain", "code": "check_failed", "detail": "2회 불통과"})
        with m.lock:
            m.jobs[0].update(status="running", run_id="20261125-010000-alpha2025x-explain")
            m.jobs[1].update(status="running", run_id="20261125-010100-beta2024y-explain")
            m._save()
        m.shutdown()
        m2 = self.manager(lambda cmd: {}, start_worker=False)
        self.assertEqual((m2.get(a["id"])["status"], m2.get(a["id"])["note_run_id"]),
                         ("passed", "20261125-010000-alpha2025x-explain"))
        self.assertEqual(m2.get(b["id"])["status"], "failed")
        self.assertEqual(m2.get(b["id"])["failure"]["code"], "check_failed")
        self.assertEqual([j["id"] for j in jobs_mod.read_jobs_file(self.s)[0]], [b["id"], a["id"]])

    def test_list_newest_first(self):
        m = self.manager(lambda cmd: {}, start_worker=False)
        a = m.submit_citekey("alpha2025x")
        b = m.submit_citekey("beta2024y")
        self.assertEqual([j["id"] for j in m.list()], [b["id"], a["id"]])


class UploadTests(JobTestBase):
    def test_sanitize(self):
        self.assertEqual(sanitize_citekey("My Paper (2024)"), "My-Paper-2024")
        self.assertEqual(sanitize_citekey("--rf"), "rf")
        self.assertEqual(sanitize_citekey(unicodedata.normalize("NFD", "홍길동2024국내")), "홍길동2024국내")
        self.assertEqual(sanitize_citekey("../../etc/passwd"), "etc-passwd")
        self.assertEqual(sanitize_citekey("!!!"), "")

    def test_save_rules(self):
        p, ck = save_upload(self.s, PDF, "Attack Paper.pdf")
        self.assertEqual((p.name, ck), ("Attack-Paper.pdf", "Attack-Paper"))
        self.assertEqual(save_upload(self.s, PDF, "Attack Paper.pdf")[0], p)          # 같은 내용은 그대로
        other = make_pdf([["other"]])
        p2, ck2 = save_upload(self.s, other, "Attack Paper.pdf")
        self.assertEqual((p2.name, ck2), ("Attack-Paper-2.pdf", "Attack-Paper"))       # 다른 내용은 새 이름
        self.assertEqual(p.read_bytes(), PDF)                                           # 덮어쓰지 않음
        p3, ck3 = save_upload(self.s, PDF, "whatever.pdf", citekey="fake2026you")
        self.assertEqual((p3.name, ck3), ("fake2026you.pdf", "fake2026you"))
        self.assertTrue(p3.is_relative_to(self.s.uploads_dir))
        self.assertFalse((self.env.papers / "fake2026you.pdf").exists())               # papers에 쓰지 않음

    def test_rejects(self):
        with self.assertRaises(JobError):
            save_upload(self.s, b"hello", "a.pdf")
        with self.assertRaises(JobError):
            save_upload(self.s, PDF, "a.txt")
        with self.assertRaises(JobError):
            save_upload(self.s, PDF, "!!!.pdf")
        small = self.env.settings(max_upload_mb=0)
        with self.assertRaises(JobError) as c:
            save_upload(small, PDF, "a.pdf")
        self.assertEqual(c.exception.status, 413)


class ParseOutputTests(unittest.TestCase):
    def test_variants(self):
        self.assertEqual(parse_output('{"a": 1}'), {"a": 1})
        self.assertEqual(parse_output('noise line\n{\n  "run_id": "r",\n  "status": "passed"\n}\n'),
                         {"run_id": "r", "status": "passed"})
        self.assertIsNone(parse_output(""))
        self.assertIsNone(parse_output("[1, 2]"))
        self.assertIsNone(parse_output("garbage"))

    def test_labels_cover_states(self):
        for st in ("queued", "running", "passed", "failed", "interrupted", "cancelled"):
            self.assertIn(st, jobs_mod.STATUS_LABEL)


if __name__ == "__main__":
    unittest.main()
