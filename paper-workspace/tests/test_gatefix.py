"""citekey 규칙 통일, 제안 자원 제한, 프로세스 신원·ps 실패·보류,
심볼릭 링크 거절. 진짜 paper-pipeline·Vault는 건드리지 않는다(임시 폴더·대역 명령)."""
import errno
import json
import os
import subprocess
import sys
import threading
import time
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

import helpers
from app import catalog, citekeys, proctree
from app import jobs as jobs_mod
from app.jobs import JobError, JobManager, UnsafePath, confirmed_citekey, sanitize_citekey, save_upload
from pdfgen import make_pdf
from test_jobs import FakePopen, JobTestBase, passed_out

PDF = make_pdf([["x"]])
M = catalog.CITEKEY_MAX_CHARS                                           # macOS·Linux 100자, Windows 50자(paper_os.NAME_MAX)


class CitekeyRuleTests(JobTestBase):
    """M3: 검사·확정·저장·실행이 같은 규칙과 같은 값을 쓴다(자르지 않는다)."""

    def key(self, n, ch="a"):
        return "hong2026" + ch * (n - 8)

    def test_boundaries_check_and_confirm(self):
        for n in (M - 20, M - 19, M - 10, M):
            ck = self.key(n)
            with self.subTest(n=n):
                self.assertTrue(citekeys.check(self.s, ck)["ok"])
                self.assertEqual(confirmed_citekey(ck), ck)              # 그대로(자르지 않음)
        long = self.key(M + 1)
        c = citekeys.check(self.s, long)
        self.assertFalse(c["ok"])
        self.assertIn(f"{M + 1}자", c["errors"][0])
        with self.assertRaises(JobError):
            confirmed_citekey(long)

    @unittest.skipIf(M * 3 <= catalog.CITEKEY_MAX_BYTES, "글자 상한(Windows 50자)이 바이트 상한보다 먼저 걸려 바이트 상한에 닿지 않는다")
    def test_byte_limit_for_hangul(self):
        ck = "홍" * 60 + "2025"                                         # 64자, UTF-8 184바이트 → 통과
        self.assertTrue(citekeys.check(self.s, ck)["ok"])
        ck = "홍" * 70                                                  # 70자, 210바이트 → 거절
        c = citekeys.check(self.s, ck)
        self.assertFalse(c["ok"])
        self.assertIn("바이트", c["errors"][0])
        with self.assertRaises(JobError):
            confirmed_citekey(ck)

    def test_saved_name_equals_confirmed_81_to_100(self):
        m = self.manager(lambda cmd: {}, start_worker=False)
        for n in (M - 20, M - 19, M - 1, M):
            ck = self.key(n, ch="b") if n % 2 else self.key(n, ch="c")
            with self.subTest(n=n):
                job = m.submit_upload(make_pdf([[str(n)]]), "x.pdf", citekey=ck)
                self.assertEqual(job["citekey"], ck)
                self.assertEqual(Path(job["target"]).stem, ck)
                self.assertTrue((self.s.uploads_dir / f"{ck}.pdf").is_file())
                self.assertEqual(m.command(next(j for j in m.jobs if j["id"] == job["id"]))[4], ck)   # --citekey 값
                m.cancel(job["id"])

    def test_too_long_rejected_without_saving(self):
        m = self.manager(lambda cmd: {}, start_worker=False)
        with self.assertRaises(JobError):
            m.submit_upload(PDF, "x.pdf", citekey=self.key(101))
        self.assertFalse(self.s.uploads_dir.exists() and any(self.s.uploads_dir.iterdir()))

    def test_normalization_collision(self):
        nfc = "홍길동2025zero"
        nfd = unicodedata.normalize("NFD", nfc)
        self.assertNotEqual(nfc, nfd)
        self.env.write_registry([{"citekey": nfc, "title": "등록된 논문"}])
        c = citekeys.check(self.s, nfd)
        self.assertEqual(c["citekey"], nfc)                             # 응답은 정규화 값
        self.assertFalse(c["ok"])
        self.assertEqual(c["conflicts"][0]["where"], "registry")
        m = self.manager(lambda cmd: {}, start_worker=False)
        with self.assertRaises(JobError) as e:
            m.submit_upload(PDF, "x.pdf", citekey=nfd)
        self.assertEqual(e.exception.status, 409)
        fresh = unicodedata.normalize("NFD", "김철수2026quizz")
        job = m.submit_upload(PDF, "x.pdf", citekey=fresh)
        self.assertEqual(job["citekey"], "김철수2026quizz")             # NFC로 저장·실행
        self.assertTrue((self.s.uploads_dir / "김철수2026quizz.pdf").is_file())

    def test_case_and_space_collision(self):
        self.assertFalse(citekeys.check(self.s, "  ALPHA2025X ")["ok"])  # Papers의 alpha2025x와 겹침
        self.assertEqual(citekeys.check(self.s, "  new2026x ")["citekey"], "new2026x")

    def test_sanitize_and_suffix_fit_limits(self):
        s = sanitize_citekey("가" * 150 + ".pdf")
        self.assertTrue(catalog.valid_citekey(s))
        self.assertLessEqual(len(s.encode("utf-8")), catalog.CITEKEY_MAX_BYTES)
        base = self.key(M)
        cand = citekeys._with_suffix(base, "a")
        self.assertTrue(catalog.valid_citekey(cand))
        self.assertEqual((len(cand), cand[-1]), (M, "a"))

    def test_trailing_newline_not_accepted(self):
        self.assertFalse(catalog.valid_citekey("alpha2025x\n"))
        self.assertIsNone(catalog.find_run(self.s, "20261125-000000-alpha2025x-explain\n"))


class SuggestRunnerTests(unittest.TestCase):
    """동시 1건, 새 요청이 앞선 요청을 취소, 입력 크기 재검사, 메모리 예산, 시간 제한."""

    def py(self, code):
        return [sys.executable, "-c", code]

    def test_newer_request_cancels_older_and_one_at_a_time(self):
        r = citekeys.SuggestRunner(poll=0.05)
        out = {}

        def first():
            try:
                r(self.py("import time,sys; sys.stdin.buffer.read(); time.sleep(20); print('{}')"), input=b"a", timeout=30)
                out["a"] = "done"
            except citekeys.SuggestCancelled:
                out["a"] = "cancelled"
        t = threading.Thread(target=first)
        t.start()
        self.assertTrue(helpers.wait_for(lambda: r.current is not None, timeout=10))
        old = r.current[1]
        res = r(self.py("import sys; sys.stdin.buffer.read(); print('{\"citekey\": \"b2026x\"}')"), input=b"b", timeout=30)
        t.join(10)
        self.assertEqual(out["a"], "cancelled")
        self.assertEqual(json.loads(res.stdout)["citekey"], "b2026x")
        self.assertEqual(r.max_active, 1)                                 # 겹쳐 돌지 않았다
        self.assertIsNotNone(old.poll())                                  # 앞선 하위 프로세스는 끝났다

    @unittest.skipIf(os.name == "nt", "Windows는 RSS를 재지 않고 제안 명령이 스스로 건 Job 메모리 제한(paper_os.limit_self)을 커널이 지킨다")
    def test_memory_budget(self):
        r = citekeys.SuggestRunner(mem_mb=80, poll=0.05)
        code = "import time; b = bytearray(400*1024*1024); [b.__setitem__(i, 1) for i in range(0, len(b), 4096)]; time.sleep(20)"
        t0 = time.monotonic()
        with self.assertRaises(citekeys.SuggestFailed) as c:
            r(self.py(code), input=b"", timeout=30)
        self.assertIn("메모리 예산", str(c.exception))
        self.assertLess(time.monotonic() - t0, 25)
        self.assertEqual(r.active, 0)

    def test_rss_unreadable_stops_as_unmonitored(self):
        """살아 있는 하위 프로세스의 RSS를 못 읽으면 계속 돌리지 않고 감시 불가로 멈춘다."""
        r = citekeys.SuggestRunner(mem_mb=1, poll=0.05)
        t0 = time.monotonic()
        with mock.patch.object(citekeys, "_rss_mb", lambda pid: None):
            with self.assertRaises(citekeys.SuggestFailed) as c:
                r(self.py("import time; time.sleep(20)"), input=b"", timeout=30)
        self.assertIn("감시 불가", str(c.exception))
        self.assertLess(time.monotonic() - t0, 10)
        self.assertEqual(r.active, 0)

    def test_timeout(self):
        r = citekeys.SuggestRunner(poll=0.05)
        with self.assertRaises(citekeys.SuggestFailed) as c:
            r(self.py("import time; time.sleep(20)"), input=b"", timeout=1)
        self.assertIn("1초", str(c.exception))

    def test_input_size_rechecked_before_spawn(self):
        r = citekeys.SuggestRunner()
        with self.assertRaises(citekeys.SuggestFailed):
            r(self.py("print(1)"), input=b"x" * 11, max_bytes=10)
        self.assertEqual(r.max_active, 0)                                 # 하위 프로세스를 띄우지 않았다
        env = helpers.Env()
        try:
            small = env.settings(max_upload_mb=0)
            with self.assertRaises(citekeys.SuggestFailed):
                citekeys.run_suggest(small, PDF)
        finally:
            env.cleanup()


def fake_procs(entries):
    """{pid: (ppid, pgid, start, cmd)} — proctree.snapshot 대역."""
    return dict(entries)


@unittest.skipIf(os.name == "nt", "ps·프로세스 그룹 신원(POSIX). Windows는 Job이 자손을 센다(test_windows)")
class ProcIdentityTests(unittest.TestCase):
    """PID·시작 시각·명령이 모두 맞아야 신호를 보낸다. 불일치는 남은 프로세스로 보고."""

    def setUp(self):
        self.sent = []
        p = mock.patch.object(proctree, "_signal", lambda pids, sig: self.sent.append((list(pids), sig)))
        p.start()
        self.addCleanup(p.stop)

    def test_pid_reuse_same_command_not_killed(self):
        tracked = {987654: ("Wed Nov 25 19:00:00 2026", "python same-worker.py")}
        procs = fake_procs({987654: (1, 4444, "Wed Nov 25 20:30:00 2026", "python same-worker.py")})
        with mock.patch.object(proctree, "snapshot", lambda: procs):
            res = proctree.reap(5555, tracked, leader=("Wed Nov 25 19:00:00 2026", "paper_run"), grace=0.1)
        self.assertEqual(self.sent, [])
        self.assertEqual(res["remaining"], [987654])
        self.assertIn("PID 재사용", res["mismatched"][0]["reason"])

    def test_group_reuse_not_killed(self):
        procs = fake_procs({5555: (1, 5555, "Wed Nov 25 21:00:00 2026", "other-leader"),
                            5556: (5555, 5555, "Wed Nov 25 21:00:01 2026", "other-child")})
        with mock.patch.object(proctree, "snapshot", lambda: procs):
            res = proctree.reap(5555, {}, leader=("Wed Nov 25 19:00:00 2026", "paper_run"), grace=0.1)
        self.assertEqual(self.sent, [])
        self.assertEqual(sorted(m["pid"] for m in res["mismatched"]), [5555, 5556])   # 재사용된 리더도 남은 것으로 보고
        self.assertEqual(res["remaining"], [5555, 5556])

    def test_matching_identity_is_killed(self):
        ident = ("Wed Nov 25 19:00:00 2026", "claude -p")
        state = {"alive": True}

        def snap():
            return fake_procs({777: (1, 5555, *ident)} if state["alive"] else {1: (0, 1, "x", "launchd")})

        def sig(pids, s):
            self.sent.append((list(pids), s))
            state["alive"] = False
        with mock.patch.object(proctree, "snapshot", snap), mock.patch.object(proctree, "_signal", sig):
            res = proctree.reap(5555, {777: ident}, leader=None, grace=0.5)
        self.assertEqual(self.sent[0][0], [777])
        self.assertEqual((res["found"], res["remaining"], res["ps_ok"]), ([777], [], True))

    def test_ps_failure_is_not_nothing_left(self):
        with mock.patch.object(proctree, "snapshot", lambda: None):
            res = proctree.reap(5555, {777: ("x", "y")}, leader=None, grace=0.1)
        self.assertEqual((res["ps_ok"], res["remaining"]), (False, []))
        with mock.patch.object(subprocess, "run", side_effect=OSError("no ps")):
            self.assertIsNone(proctree.snapshot())

    def test_kill_group_checks_leader_identity(self):
        """리더 신원이 다르거나(present 불일치) 조회 실패(unknown)거나 기록이 없으면 그룹 신호를 보내지 않는다."""
        leader = ("earlier", "paper_run")
        cases = [(("present", ("later", "other")), leader, False), (("unknown", None), leader, False),
                 (("present", leader), None, False), (("present", leader), leader, True), (("absent", None), leader, True)]
        for look, rec, expect in cases:
            with self.subTest(look=look, rec=rec), mock.patch.object(proctree, "lookup", lambda pid, procs=None: look), \
                    mock.patch.object(os, "killpg") as kp:
                self.assertEqual(proctree.kill_group(99999, leader=rec), expect)
                self.assertEqual(kp.called, expect)

    def test_lookup_three_states(self):
        procs = fake_procs({10: (1, 10, "t", "cmd")})
        self.assertEqual(proctree.lookup(10, procs), ("present", ("t", "cmd")))
        self.assertEqual(proctree.lookup(11, procs), ("absent", None))
        with mock.patch.object(proctree, "snapshot", lambda: None):
            self.assertEqual(proctree.lookup(10), ("unknown", None))

    def test_exec_vs_reuse_and_unknown_leader_group(self):
        tracked = {700: ("t0", "claude -p"), 701: ("t0", "claude -p")}
        procs = fake_procs({700: (1, 5, "t0", "node other"),        # 같은 시작 시각·다른 명령(exec)
                            701: (1, 5, "t9", "claude -p"),          # 다른 시작 시각(PID 재사용)
                            702: (1, 5, "t1", "child")})             # 그룹 구성원
        res = proctree.survey(5, tracked, leader=None, procs=procs)
        kinds = {m["pid"]: m["kind"] for m in res["mismatched"]}
        self.assertEqual(kinds, {700: "exec", 701: "reused", 702: "group"})   # 리더 신원이 없으면 구성원도 죽이지 않음
        self.assertEqual(res["kill"], [])


class HoldTests(JobTestBase):
    """A3: ps 실패·남은 프로세스가 있으면 다음 작업을 보류하고, 다시 확인해 깨끗하면 푼다."""

    def run_with_report(self, report, survey_results):
        results = list(survey_results)

        def fake_terminate(proc, grace=30, leader=None):
            proc.terminate()
            return report

        def fake_survey(pgid, tracked, leader=None, procs=None):
            return results.pop(0) if len(results) > 1 else results[0]
        p1 = mock.patch.object(JobManager, "_terminate", staticmethod(fake_terminate))
        p2 = mock.patch.object(proctree, "survey", fake_survey)
        p1.start()
        p2.start()
        self.addCleanup(p1.stop)
        self.addCleanup(p2.stop)
        m = self.manager(lambda cmd: {"forever": True} if cmd[-1] == "alpha2025x" else
                         {"code": 0, "stdout": passed_out(cmd[-1])})
        m.hold_interval = 0.05
        a = m.submit_citekey("alpha2025x")
        helpers.wait_for(lambda: m.get(a["id"])["status"] == "running" and m.proc is not None)
        m.cancel(a["id"])
        self.assertTrue(self.done(m, a["id"]))
        return m, a

    def test_unobserved_hold_never_auto_released(self):
        """처음 관측이 불완전하면(ps 실패로 자손 신원 없음) 재확인이 깨끗해도 자동으로 풀지 않는다."""
        report = {"own": True, "pgid": 4321, "leader": ["t", "paper_run"], "tracked": [], "tracked_identity": {},
                  "found_after": [], "remaining": [], "mismatched": [], "ps_ok": False, "observed": False}
        m, a = self.run_with_report(report, [{"ps_ok": True, "kill": [], "mismatched": []}])
        j = m.get(a["id"])
        self.assertEqual(j["status"], "cancelled")
        self.assertIn("관측 못 함", j["message"])
        self.assertIn("다음 작업 보류", j["message"])
        self.assertIn("비용 미확인", j["message"])
        self.assertTrue(j["cost_unknown"])
        b = m.submit_citekey("beta2024y")
        time.sleep(0.5)
        self.assertEqual(m.get(b["id"])["status"], "queued")
        self.assertFalse(m.hold["auto_release"])
        self.assertIn("README", m.hold["reason"])

    def test_observed_ps_failure_released_after_clean_recheck(self):
        report = {"own": True, "pgid": 4321, "leader": ["t", "paper_run"], "tracked": [555],
                  "tracked_identity": {"555": ["t", "claude"]}, "found_after": [], "remaining": [], "mismatched": [],
                  "ps_ok": False, "observed": True}
        m, a = self.run_with_report(report, [{"ps_ok": False, "kill": [], "mismatched": []}] * 4 +
                                    [{"ps_ok": True, "kill": [], "mismatched": []}])
        self.assertIn("ps 실패", m.get(a["id"])["message"])
        b = m.submit_citekey("beta2024y")
        self.assertTrue(self.done(m, b["id"]))                           # 재확인이 깨끗해지면 다음 작업이 돈다
        self.assertEqual(m.get(b["id"])["status"], "passed")
        self.assertIsNone(m.hold)

    def test_mismatched_keeps_hold_until_gone(self):
        report = {"own": True, "pgid": 4321, "leader": ["t", "paper_run"], "tracked": [555],
                  "tracked_identity": {"555": ["t", "claude"]}, "found_after": [], "remaining": [555],
                  "mismatched": [{"pid": 555, "kind": "exec"}], "ps_ok": True, "observed": True}
        mism = {"ps_ok": True, "kill": [], "mismatched": [{"pid": 555, "kind": "exec", "reason": "x"}]}
        m, a = self.run_with_report(report, [mism] * 8 + [{"ps_ok": True, "kill": [], "mismatched": []}])
        b = m.submit_citekey("beta2024y")
        self.assertTrue(helpers.wait_for(lambda: m.hold and m.hold.get("mismatched") == [555], timeout=5))
        self.assertTrue(self.done(m, b["id"]))                           # 불일치 프로세스가 사라진 뒤에야 풀린다
        self.assertEqual(m.get(b["id"])["status"], "passed")

    def test_remaining_process_holds(self):
        report = {"own": True, "pgid": 4321, "leader": ["t", "paper_run"], "tracked": [555],
                  "tracked_identity": {"555": ["t", "claude"]}, "found_after": [555], "remaining": [555],
                  "mismatched": [], "ps_ok": True, "observed": True}
        m, a = self.run_with_report(report, [{"ps_ok": True, "kill": [555], "mismatched": []}])
        self.assertIn("남은 프로세스 [555]", m.get(a["id"])["message"])
        b = m.submit_citekey("beta2024y")
        time.sleep(0.5)
        self.assertEqual(m.get(b["id"])["status"], "queued")              # 보류 중
        self.assertEqual(m.hold["remaining"], [555])

    def test_runner_error_while_running_still_holds(self):
        """실행 중 실행기 오류(예: Windows에서 jobs.json이 잠겨 진행 기록 저장 실패)로 나가도, 끝내지 못한 프로세스가 있으면 보류한다."""
        report = {"own": True, "pgid": 4321, "leader": ["t", "paper_run"], "tracked": [555],
                  "tracked_identity": {"555": ["t", "claude"]}, "found_after": [555], "remaining": [555],
                  "mismatched": [], "ps_ok": True, "observed": True}
        for patch in (mock.patch.object(JobManager, "_terminate", staticmethod(lambda proc, grace=30, leader=None: (proc.terminate(), report)[1])),
                      mock.patch.object(proctree, "survey", lambda *a, **k: {"ps_ok": True, "kill": [555], "mismatched": []})):
            patch.start()
            self.addCleanup(patch.stop)
        m = self.manager(lambda cmd: {"forever": True} if cmd[-1] == "alpha2025x" else {"code": 0, "stdout": passed_out(cmd[-1])})
        m.hold_interval = 0.05
        m._progress = mock.Mock(side_effect=OSError(errno.EACCES, "jobs.json 잠김"))
        a = m.submit_citekey("alpha2025x")
        b = m.submit_citekey("beta2024y")
        self.assertTrue(self.done(m, a["id"]))
        self.assertEqual(m.get(a["id"])["failure"]["code"], "runner_error")
        time.sleep(0.5)
        self.assertEqual(m.get(b["id"])["status"], "queued")              # 남은 프로세스가 있는 동안 다음 작업을 시작하지 않는다
        self.assertEqual((m.hold or {}).get("remaining"), [555])

    def test_terminate_error_holds_without_auto_release(self):
        """끝내기 자체가 예외를 내면 남았는지 모르므로 다음 작업을 보류하고 자동으로 풀지 않는다."""
        boom = mock.patch.object(JobManager, "_terminate", staticmethod(mock.Mock(side_effect=OSError("kill 실패"))))
        boom.start()
        self.addCleanup(boom.stop)
        m = self.manager(lambda cmd: {"forever": True} if cmd[-1] == "alpha2025x" else {"code": 0, "stdout": passed_out(cmd[-1])})
        m.hold_interval = 0.05
        m._progress = mock.Mock(side_effect=RuntimeError("progress boom"))
        a = m.submit_citekey("alpha2025x")
        b = m.submit_citekey("beta2024y")
        self.assertTrue(self.done(m, a["id"]))
        self.assertIsNone(m.proc)
        time.sleep(0.5)
        self.assertEqual(m.get(b["id"])["status"], "queued")
        self.assertFalse(m.hold["auto_release"])
        self.assertIn("kill 실패", m.get(a["id"])["processes"]["error"])

    def test_error_after_leader_ended_still_holds(self):
        """취소 때 첫 끝내기가 리더를 끝낸 뒤 자손 확인에서 예외를 내도(리더 poll은 이미 끝남) 다음 작업을 보류하고 자동으로 풀지 않는다(Codex 검토 5 M1)."""
        def end_then_fail(proc, grace=30, leader=None):
            proc.terminate()
            raise OSError("자손 확인 실패")
        p = mock.patch.object(JobManager, "_terminate", staticmethod(end_then_fail))
        p.start()
        self.addCleanup(p.stop)
        m = self.manager(lambda cmd: {"forever": True} if cmd[-1] == "alpha2025x" else {"code": 0, "stdout": passed_out(cmd[-1])})
        m.hold_interval = 0.05
        a = m.submit_citekey("alpha2025x")
        b = m.submit_citekey("beta2024y")
        helpers.wait_for(lambda: m.get(a["id"])["status"] == "running" and m.proc is not None)
        m.cancel(a["id"])
        self.assertTrue(self.done(m, a["id"]))
        time.sleep(0.5)
        self.assertEqual(m.get(b["id"])["status"], "queued")                  # 자손이 남았는지 모르는 동안 다음 작업을 시작하지 않는다
        self.assertFalse((m.hold or {}).get("auto_release", True))
        self.assertIn("자손 확인 실패", m.get(a["id"])["processes"]["error"])


class StatusSnapshotTests(JobTestBase):
    """/api/jobs는 잠금 안에서 jobs와 hold를 한 번씩 읽은 일관된 사본을 쓴다(보류 해제와 겹쳐도 500 없음)."""

    def test_hold_read_once_and_tracked_hidden(self):
        from app.server import create_app
        m = self.manager(lambda cmd: {}, start_worker=False)
        reads = []

        class Flip(type(m)):
            @property
            def hold(self):                                       # 첫 읽기는 보류, 그다음은 해제된 것처럼
                reads.append(1)
                return {"reason": "x", "tracked": {"1": ["t", "c"]}} if len(reads) == 1 else None

            @hold.setter
            def hold(self, value):
                pass
        m.__class__ = Flip
        jobs, hold = m.status()
        self.assertEqual((hold, len(reads)), ({"reason": "x"}, 1))
        r = create_app(self.s, m).test_client().get("/api/jobs")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("tracked", r.get_json()["hold"] or {})

    def test_status_waits_for_lock(self):
        m = self.manager(lambda cmd: {}, start_worker=False)
        out = {}
        m.lock.acquire()
        th = threading.Thread(target=lambda: out.update(res=m.status()))
        th.start()
        time.sleep(0.2)
        self.assertTrue(th.is_alive())                                  # 잠금을 기다린다
        m.lock.release()
        th.join(5)
        self.assertIn("res", out)


class SymlinkTests(JobTestBase):
    """업로드·jobs·기록 경로의 심볼릭 링크 거절, 등록 PDF 링크 거절."""

    def test_uploads_dir_symlink_rejected(self):
        elsewhere = self.env.root / "elsewhere"
        elsewhere.mkdir()
        self.s.data_dir.mkdir(parents=True, exist_ok=True)
        self.s.uploads_dir.symlink_to(elsewhere, target_is_directory=True)
        with self.assertRaises(JobError) as c:
            save_upload(self.s, PDF, "x.pdf", citekey="new2026x")
        self.assertEqual(c.exception.status, 500)
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_upload_target_symlink_not_followed(self):
        outside = self.env.root / "outside.pdf"
        outside.write_bytes(b"%PDF-outside")
        self.s.uploads_dir.mkdir(parents=True)
        (self.s.uploads_dir / "new2026x.pdf").symlink_to(outside)
        path, ck = save_upload(self.s, PDF, "x.pdf", citekey="new2026x")
        self.assertEqual(path.name, "new2026x-2.pdf")
        self.assertEqual(outside.read_bytes(), b"%PDF-outside")

    def test_jobs_dir_symlink_rejected(self):
        elsewhere = self.env.root / "jobs-elsewhere"
        elsewhere.mkdir()
        self.s.data_dir.mkdir(parents=True, exist_ok=True)
        self.s.jobs_dir.symlink_to(elsewhere, target_is_directory=True)
        with self.assertRaises(UnsafePath):
            JobManager(self.s, popen=FakePopen(lambda cmd: {}), start_worker=False)
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_jobs_tmp_symlink_not_followed(self):
        m = self.manager(lambda cmd: {}, start_worker=False)
        victim = self.env.root / "victim.txt"
        victim.write_text("원래 내용", encoding="utf-8")
        tmp = m.file.with_suffix(".json.tmp")
        tmp.symlink_to(victim)
        with self.assertRaises(OSError):
            m.submit_citekey("alpha2025x")
        self.assertEqual(victim.read_text("utf-8"), "원래 내용")

    def test_symlinked_registered_pdf_rejected(self):
        outside = self.env.root / "outside.pdf"
        outside.write_bytes(make_pdf([["outside"]]))
        (self.env.papers / "link2026x.pdf").symlink_to(outside)
        self.assertNotIn("link2026x", catalog.list_pdfs(self.s))
        m = self.manager(lambda cmd: {}, start_worker=False)
        with self.assertRaises(JobError) as c:
            m.submit_citekey("link2026x")
        self.assertEqual(c.exception.status, 404)


class ListJsStaticTests(unittest.TestCase):
    """A4: 수동 검사 응답이 지금 입력과 맞을 때만 반영한다(정적 확인, 브라우저 확인은 NOTES)."""

    def test_check_response_matches_input(self):
        js = (Path(__file__).resolve().parent.parent / "app" / "static" / "js" / "list.js").read_text("utf-8")
        self.assertIn("checkSeq", js)
        self.assertIn('normalize("NFC")', js)
        self.assertIn("AbortController", js)


if __name__ == "__main__":
    unittest.main()
