"""작업 기록(data/jobs/jobs.json)이 깨졌을 때 덮어쓰지 않는다. 깨진 파일은 모두 임시 폴더에서 만든다.

J1 읽을 수 없으면 어떤 저장보다 먼저 보관 이름으로 옮김 · J2 일부만 이상하면 사본을 남기고 나머지를 씀 · J3 보관하지 못하면 실행기 없음 ·
J4 알림 · J5 정상일 때 그대로 · J6 기록을 잃은 동안 웹 횟수는 모름. 화면은 실제 index.html·list.js를 헤드리스 Chrome에서 돌린다(모의 응답).
"""
import contextlib
import datetime
import errno
import io
import json
import os
import types
import unittest
from pathlib import Path
from unittest import mock

import helpers
from app import jobs as jobs_mod
from app import server
from app.jobs import JobManager, RunnerBusy, UnsafePath
from app.server import create_app
from test_jobcards import run_scene
from test_jobs import FakePopen, JobTestBase, passed_out
from test_layout import find_chrome

W = {"X-Paper-Workspace": "1"}
NAME = r"^jobs\.json\.broken-\d{8}-\d{6}(-\d+)?$"
# J1 대상(읽기 오류는 따로): 깨진 JSON, UTF-8 아님, 빈 파일, 목록이 아닌 JSON, 너무 깊은 JSON
BROKEN = {"cut": b'[{"id": "a", "citekey": "x", "sta', "not-utf8": b'[{"id": "\xff\xfe"}]', "utf16": '[{"id": "a"}]'.encode("utf-16"), "empty": b"", "blank": b" \n", "dict": b'{"jobs": []}',
          "null": b"null", "number": b"3", "string": b'"x"', "deep": b"[" * 200000}


def old_job(i, **kw):
    return {"id": f"2026112{i}-000000-aaaaa{i}", "kind": "citekey", "op": "explain", "citekey": f"old{i}", "target": f"old{i}", "status": "passed",
            "created": "2026-11-25T00:00:00", "started": "2026-11-25T00:00:01", "ended": "2026-11-25T00:02:00", "run_id": f"R{i}", "note_run_id": f"R{i}"} | kw


def fixed_clock(*args):
    class Fixed(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(*args)
    return mock.patch.object(jobs_mod, "datetime", types.SimpleNamespace(datetime=Fixed))


class RecordBase(JobTestBase):
    def setUp(self):
        super().setUp()
        self.dir = self.s.jobs_dir
        self.dir.mkdir(parents=True)
        self.file = self.dir / "jobs.json"
        self.err = io.StringIO()                                               # 서버 출력에 남기는 주의 줄
        redirect = contextlib.redirect_stderr(self.err)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)

    def tearDown(self):
        super().tearDown()
        self.assertNotIn(str(self.env.root), self.err.getvalue(), "서버 출력에 경로를 넣지 않는다")

    def start(self, **kw):
        kw.setdefault("start_worker", False)
        return self.manager(lambda cmd: {"code": 0, "stdout": passed_out(cmd[-1])}, **kw)

    def kept(self):
        return {p.name: p.read_bytes() for p in sorted(self.dir.iterdir()) if p.name.startswith("jobs.json.broken")}

    def files(self):
        return {p.name: (p.lstat().st_mode, p.lstat().st_ino, p.lstat().st_mtime_ns) for p in self.dir.iterdir() if p.name != "runner.lock"}

    def blocked(self):
        """실행기를 만들지 못하고 그 사이 폴더에 바뀐 것이 없다 → 사유."""
        before = self.files()
        with self.assertRaises(jobs_mod.JobsFileError) as c:
            self.start()
        self.assertEqual(self.files(), before)
        self.assertNotIn(str(self.env.root), str(c.exception), "사유에 경로를 넣지 않는다")
        return str(c.exception)


class MoveTests(RecordBase):
    """J1: 읽을 수 없거나 형식이 다른 기록은 먼저 옮겨 둔다."""

    def test_moved_before_any_save_and_bytes_kept(self):
        for name, data in BROKEN.items():
            with self.subTest(name):
                self.file.write_bytes(data)
                ino = self.file.stat().st_ino
                m = self.start()
                kept = self.kept()
                self.assertEqual(list(kept.values()), [data])
                self.assertRegex(next(iter(kept)), NAME)
                self.assertEqual((self.dir / next(iter(kept))).stat().st_ino, ino, "새로 쓰지 않고 그 파일을 옮긴다")
                self.assertFalse(self.file.exists(), "저장할 것이 생기기 전에는 새 파일도 만들지 않는다")
                self.assertEqual(m.list(), [])
                job = m.submit_citekey("alpha2025x")
                self.assertEqual([j["id"] for j in json.loads(self.file.read_text("utf-8"))], [job["id"]])
                self.assertEqual(self.kept(), kept)
                self.assertRegex(self.err.getvalue(), f"주의: 작업 기록 jobs\\.json: .+ 원본을 {next(iter(kept))}")
                m.shutdown()
                self.file.unlink()
                (self.dir / next(iter(kept))).unlink()

    @unittest.skipIf(os.name == "nt", "Windows에는 POSIX 권한 비트가 없어 폴더·파일을 읽기·쓰기 못 하게 만들 수 없다")
    def test_unreadable_file_is_moved(self):
        self.file.write_bytes(b"[1, 2]")
        self.file.chmod(0)
        m = self.start()
        (name,) = [p.name for p in self.dir.iterdir() if p.name.startswith("jobs.json.broken")]
        (self.dir / name).chmod(0o600)
        m.submit_citekey("alpha2025x")
        self.assertEqual(self.kept(), {name: b"[1, 2]"})

    def test_names_are_never_reused_or_followed(self):
        stamp = "20261201-101112"
        victim = self.env.root / "victim.txt"
        victim.write_bytes(b"victim")
        (self.dir / f"jobs.json.broken-{stamp}").write_bytes(b"first")
        (self.dir / f"jobs.json.broken-{stamp}-2").symlink_to(victim)
        (self.dir / f"jobs.json.broken-{stamp}-3").symlink_to(self.env.root / "nowhere")
        (self.dir / f"jobs.json.broken-{stamp}-4").mkdir()
        self.file.write_bytes(b"{second")
        with fixed_clock(2026, 12, 1, 10, 11, 12):
            m = self.start()
        self.assertEqual((self.dir / f"jobs.json.broken-{stamp}-5").read_bytes(), b"{second")
        self.assertEqual((self.dir / f"jobs.json.broken-{stamp}").read_bytes(), b"first")
        self.assertEqual((victim.read_bytes(), (self.env.root / "nowhere").exists()), (b"victim", False))
        self.assertEqual([b["name"] for b in jobs_mod.record_state(self.s)["broken"]], [f"jobs.json.broken-{stamp}-5", f"jobs.json.broken-{stamp}"], "링크·폴더는 보관 파일이 아니다")
        m.shutdown()

    def test_restarts_keep_every_original(self):
        for data in (b"{one", b"{two", b"{one"):
            self.file.write_bytes(data)
            self.start().shutdown()
            self.start().shutdown()                                            # 파일이 없으면 다시 남기지 않는다
        self.assertEqual(sorted(self.kept().values()), [b"{one", b"{one", b"{two"])


class PartialTests(RecordBase):
    """J2: 목록이지만 쓸 수 없는 항목이 있으면 원본 사본을 먼저 남기고 나머지는 그대로 쓴다."""

    def write(self, *extra):
        items = [old_job(1), *extra, old_job(2)]
        self.file.write_text(json.dumps(items, ensure_ascii=False, indent=2), "utf-8")
        return self.file.read_bytes()

    def test_good_items_stay_and_original_is_copied_once(self):
        data = self.write({"citekey": "no-id", "status": "passed"}, "text", None, 3, [], {"id": ""})
        for _ in range(3):
            m = self.start()
            self.assertEqual([j["id"] for j in m.list()], [old_job(2)["id"], old_job(1)["id"]])
            self.assertEqual(list(self.kept().values()), [data])
            m.shutdown()
        self.assertEqual(json.loads(self.file.read_text("utf-8")), [old_job(1), old_job(2)])
        self.assertIn("6건", self.err.getvalue())
        (name,) = self.kept()
        self.assertFalse(os.path.samefile(self.dir / name, self.file))          # 기록을 고쳐도 사본은 바뀌지 않는다

    def test_copy_is_made_before_the_record_is_replaced(self):
        data, seen, replace = self.write("text"), [], jobs_mod.paper_os.replace

        def spy(path, target):
            seen.append((Path(target).name, list(self.kept().values()), self.file.read_bytes()))
            return replace(path, target)
        with mock.patch.object(jobs_mod.paper_os, "replace", spy):
            self.start()
        self.assertEqual(seen, [("jobs.json", [data], data)])

    def test_same_content_is_not_kept_twice_but_new_content_is(self):
        data = self.write("text")
        self.start().shutdown()
        self.file.write_bytes(data)                                            # 사용자가 사본을 되돌려 놓음
        self.start().shutdown()
        self.assertEqual(list(self.kept().values()), [data])
        data2 = self.write("other")
        self.start().shutdown()
        self.assertEqual(sorted(self.kept().values()), sorted([data, data2]))

    def test_moved_copy_does_not_come_back(self):
        self.write("text")
        self.start().shutdown()
        for p in list(self.dir.glob("jobs.json.broken-*")):
            p.rename(self.env.root / p.name)
        self.start().shutdown()
        self.assertEqual(self.kept(), {})

    def test_save_failure_blocks_and_does_not_pile_up(self):
        data = self.write("text")
        full = OSError(errno.ENOSPC, "No space left on device", str(self.file))
        with mock.patch.object(jobs_mod, "open_nofollow", side_effect=full):   # 새 내용을 쓰지 못하면 아무것도 바꾸지 않는다
            self.assertIn("No space left", self.blocked())
        self.assertEqual((self.kept(), self.file.read_bytes()), ({}, data))
        denied = PermissionError(errno.EACCES, "Permission denied", str(self.file))
        with mock.patch.object(jobs_mod.paper_os, "replace", side_effect=denied):           # 남긴 뒤 바꾸지 못하면 다시 시도해도 하나만 남긴다
            for _ in range(3):
                with self.assertRaises(jobs_mod.JobsFileError) as c:
                    self.start()
        self.assertNotIn(str(self.env.root), str(c.exception))
        self.assertEqual((list(self.kept().values()), self.file.read_bytes()), ([data], data))
        self.start()                                                           # 자리가 나면 이어서 쓴다
        self.assertEqual(list(self.kept().values()), [data])
        self.assertEqual(json.loads(self.file.read_text("utf-8")), [old_job(1), old_job(2)])

    def test_items_with_missing_fields_stay_and_do_not_kill_the_runner(self):
        self.file.write_text(json.dumps([{"id": "only-id"}, old_job(1, status=["odd"])]), "utf-8")
        before = self.file.read_bytes()
        m = self.start(start_worker=True)
        self.assertEqual((self.kept(), self.file.read_bytes()), ({}, before))
        self.assertEqual([j["id"] for j in m.status()[0]], [old_job(1)["id"], "only-id"])
        with self.assertRaises(jobs_mod.JobError):
            m.cancel("only-id")
        job = m.submit_citekey("alpha2025x")
        self.assertTrue(self.done(m, job["id"]))
        self.assertEqual(m.get(job["id"])["status"], "passed")


class TempNameTests(RecordBase):
    """임시 이름(jobs.json.tmp)이 원본·보관 파일과 같은 파일이어도 그 바이트를 건드리지 않는다."""

    def setUp(self):
        super().setUp()
        self.tmp = self.dir / "jobs.json.tmp"

    def test_hard_link_to_partial_record(self):
        data = json.dumps([old_job(1), "text"]).encode()
        self.file.write_bytes(data)
        os.link(self.file, self.tmp)
        m = self.start()
        self.assertEqual((list(self.kept().values()), json.loads(self.file.read_bytes())), ([data], [old_job(1)]))
        m.submit_citekey("alpha2025x")
        self.assertEqual(list(self.kept().values()), [data])

    def test_hard_link_to_broken_record(self):
        self.file.write_bytes(b"{broken")
        os.link(self.file, self.tmp)
        m = self.start()
        self.assertEqual(list(self.kept().values()), [b"{broken"])
        m.submit_citekey("alpha2025x")
        self.assertEqual((list(self.kept().values()), len(json.loads(self.file.read_bytes()))), ([b"{broken"], 1))

    def test_hard_link_to_kept_file(self):
        self.file.write_text(json.dumps([old_job(1)]), "utf-8")
        kept = self.dir / "jobs.json.broken-20261201-000000"
        kept.write_bytes(b"{old")
        m = self.start()
        os.link(kept, self.tmp)
        m.submit_citekey("alpha2025x")
        self.assertEqual((kept.read_bytes(), len(json.loads(self.file.read_bytes()))), (b"{old", 2))

    def test_leftover_temp_file_is_replaced(self):                             # 쓰다 꺼진 임시 파일
        self.tmp.write_bytes(b"[half")
        self.start().submit_citekey("alpha2025x")
        self.assertEqual((len(json.loads(self.file.read_bytes())), self.tmp.exists()), (1, False))

    def test_link_or_folder_is_refused_as_before(self):                        # ·J3
        victim = self.env.root / "victim.txt"
        victim.write_bytes(b"victim")
        for name, make in {"link": lambda: self.tmp.symlink_to(victim), "dangling": lambda: self.tmp.symlink_to(self.env.root / "nowhere"), "folder": self.tmp.mkdir}.items():
            with self.subTest(name):
                self.file.write_text(json.dumps([old_job(1), "text"]), "utf-8")
                make()
                self.blocked()                                                 # 켤 때: 아무것도 바뀌지 않는다
                self.file.write_text(json.dumps([old_job(1)]), "utf-8")
                m, before = self.start(), self.files()
                with self.assertRaises(OSError):                               # 저장할 때
                    m.submit_citekey("alpha2025x")
                self.assertEqual(self.files(), before)
                self.assertEqual((victim.read_bytes(), (self.env.root / "nowhere").exists()), (b"victim", False))
                m.shutdown()
                self.tmp.rmdir() if name == "folder" else self.tmp.unlink()


class BlockedTests(RecordBase):
    """J3: 보관하지 못하면 실행기를 시작하지 않고 기록 파일을 쓰지 않는다."""

    @unittest.skipIf(os.name == "nt", "Windows에는 POSIX 권한 비트가 없어 폴더·파일을 읽기·쓰기 못 하게 만들 수 없다")
    def test_folder_without_write_permission(self):
        for data in (b"{broken", b'["x"]'):
            for with_lock in (True, False):
                with self.subTest(data=data, with_lock=with_lock):
                    self.file.write_bytes(data)
                    if with_lock:
                        (self.dir / "runner.lock").touch()
                    else:
                        (self.dir / "runner.lock").unlink()
                    self.dir.chmod(0o500)
                    try:
                        self.assertIn("Permission denied", self.blocked())
                    finally:
                        self.dir.chmod(0o700)
                    self.assertEqual((self.file.read_bytes(), self.kept()), (data, {}))
        self.start().shutdown()                                                # 잠금이 남지 않았고, 고치면 시작한다
        self.assertEqual(list(self.kept().values()), [b'["x"]'])

    def test_keeping_fails(self):
        for code in (errno.ENOSPC, errno.ENOTSUP, errno.EIO):
            for data in (b"", b"[null]"):
                with self.subTest(code=code, data=data):
                    self.file.write_bytes(data)
                    with mock.patch("os.link", side_effect=OSError(code, os.strerror(code), str(self.file))):
                        self.assertIn(os.strerror(code), self.blocked())
                    self.assertEqual(self.file.read_bytes(), data)

    def test_moving_fails_after_link_does_not_pile_up(self):                   # 예: 지우기를 막은 ACL
        self.file.write_bytes(b"{broken")
        with mock.patch.object(Path, "unlink", side_effect=PermissionError(errno.EACCES, "Permission denied", str(self.file))):
            for _ in range(3):
                with self.assertRaises(jobs_mod.JobsFileError):
                    self.start()
        self.assertEqual((list(self.kept().values()), self.file.read_bytes()), ([b"{broken"], b"{broken"))
        self.start()
        self.assertEqual((list(self.kept().values()), self.file.exists()), ([b"{broken"], False))

    def test_all_names_taken(self):
        self.file.write_bytes(b"{broken")
        with fixed_clock(2026, 12, 1, 0, 0, 0):
            for n in range(1, 100):
                (self.dir / ("jobs.json.broken-20261201-000000" + (f"-{n}" if n > 1 else ""))).write_bytes(b"old")
            self.blocked()
        self.assertEqual(set(self.kept().values()), {b"old"})

    def test_links_and_special_files_are_refused(self):
        target = self.env.root / "elsewhere.json"
        target.write_text(json.dumps([old_job(1)]), "utf-8")
        for name, make in {"link": lambda: self.file.symlink_to(target), "broken-link-target": lambda: (target.write_bytes(b"{"), self.file.symlink_to(target)),
                           "dangling": lambda: self.file.symlink_to(self.env.root / "nowhere"), "folder": self.file.mkdir, **({"fifo": lambda: os.mkfifo(self.file)} if hasattr(os, "mkfifo") else {})}.items():
            with self.subTest(name):
                make()
                data = target.read_bytes()
                self.assertIn("일반 파일이 아님", self.blocked())
                jobs, problem = jobs_mod.read_jobs_file(self.s)                # 실행기 없는 서버도 따라가지 않는다
                self.assertEqual(jobs, [])
                self.assertIn("일반 파일이 아님", problem)
                self.assertEqual((target.read_bytes(), (self.env.root / "nowhere").exists()), (data, False))
                self.file.rmdir() if name == "folder" else self.file.unlink()

    @unittest.skipIf(os.name == "nt", "Windows에는 POSIX 권한 비트가 없어 폴더·파일을 읽기·쓰기 못 하게 만들 수 없다")
    def test_server_still_shows_and_tells_why(self):
        self.file.write_text(json.dumps([old_job(1), "text"]), "utf-8")
        self.dir.chmod(0o500)
        self.addCleanup(lambda: self.dir.exists() and self.dir.chmod(0o700))
        app = create_app(self.s, None, jobs_factory=self.start)
        c = app.test_client()
        r = c.get("/api/jobs")
        d = r.get_json()
        self.assertEqual((r.status_code, d["runner"], [j["id"] for j in d["jobs"]]), (200, False, [old_job(1)["id"]]))
        self.assertEqual((d["record"]["blocked"], d["record"]["broken"]), (True, []))
        self.assertIn("Permission denied", d["record"]["problem"])
        self.assertIn("쓸 수 없는 항목 1건", d["record"]["problem"])
        self.assertNotIn(str(self.env.root), r.get_data(as_text=True))
        self.assertEqual(c.get("/api/papers").status_code, 200)
        for path, body in (("/api/jobs", {"citekey": "alpha2025x"}), ("/api/jobs", {"citekey": "alpha2025x", "op": "translate"}), ("/api/jobs/upload", {}),
                           ("/api/runs/x/resume", {}), ("/api/jobs/x/cancel", {})):
            with self.subTest(path):
                r = c.post(path, json=body, headers=W)
                self.assertEqual(r.status_code, 503)
                self.assertIn("작업 기록 파일", r.get_json()["error"])
                self.assertNotIn(str(self.env.root), r.get_json()["error"])
        self.assertEqual(self.err.getvalue().count("Permission denied"), 1, "같은 사유를 되풀이해서 출력하지 않는다")
        self.dir.chmod(0o700)
        real = server.time.monotonic
        with mock.patch.object(server.time, "monotonic", lambda: real() + 6):  # 5초 뒤 다시 시도
            d = c.get("/api/jobs").get_json()
        self.assertEqual((d["runner"], d["record"]["blocked"], d["record"]["problem"], len(d["record"]["broken"])), (True, False, None, 1))

    def test_serve_keeps_running_without_runner(self):
        self.file.symlink_to(self.env.root / "nowhere")

        class Stop(Exception):
            pass
        seen = {}

        def fake_server(port, app):
            seen["jobs"] = app.extensions["paper_ws"]["jobs"]
            seen["api"] = app.test_client().get("/api/jobs").get_json()
            for name in ("assistant", "ideas", "tutor"):
                app.extensions["paper_ws"][name].shutdown()
            raise Stop
        with mock.patch.object(server, "make_local_server", fake_server), self.assertRaises(Stop):
            server.serve(self.s, 0, out=io.StringIO())
        self.assertIsNone(seen["jobs"])
        self.assertEqual((seen["api"]["runner"], seen["api"]["record"]["blocked"]), (False, True))
        self.assertIn("일반 파일이 아님", self.err.getvalue())


class NoticeTests(RecordBase):
    """J4: 보관 파일이 있는 동안 API가 이름·시각을 알린다. 경로는 넣지 않는다."""

    def get(self, app=None):
        r = (app or create_app(self.s, None)).test_client().get("/api/jobs")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn(str(self.env.root), r.get_data(as_text=True))
        return r.get_json()

    def test_listed_until_the_user_moves_it(self):
        self.file.write_bytes(b"{broken")
        with fixed_clock(2026, 12, 1, 9, 8, 7):
            m = self.start()
        app = create_app(self.s, m)
        self.assertEqual(self.get(app)["record"], {"broken": [{"name": "jobs.json.broken-20261201-090807", "at": "2026-12-01T09:08:07"}], "problem": None, "blocked": False})
        (self.dir / "jobs.json.broken-20261201-100000-2").write_bytes(b"x")
        (self.dir / "jobs.json.broken-99999999-999999").write_bytes(b"x")      # 시각이 아닌 이름
        (self.dir / "jobs.json.broken-note.txt").write_bytes(b"x")
        self.assertEqual([(b["name"].removeprefix("jobs.json.broken-"), b["at"]) for b in self.get(app)["record"]["broken"]],
                         [("99999999-999999", None), ("20261201-100000-2", "2026-12-01T10:00:00"), ("20261201-090807", "2026-12-01T09:08:07")])
        for p in list(self.dir.glob("jobs.json.broken-*")):
            p.rename(self.env.root / p.name)
        self.assertEqual(self.get(app)["record"], {"broken": [], "problem": None, "blocked": False})

    def test_viewer_tells_and_does_not_touch(self):
        holder = self.start()                                                  # 다른 서버가 실행기를 쓰는 중
        for name, data in BROKEN.items():
            with self.subTest(name):
                self.file.write_bytes(data)
                before = self.files()
                app = create_app(self.s, None, jobs_factory=self.start)
                with self.assertRaises(RunnerBusy):
                    self.start()
                d = self.get(app)
                self.assertEqual((d["jobs"], d["runner"], d["record"]["blocked"]), ([], False, False))
                self.assertTrue(d["record"]["problem"])
                self.assertIn("실행기가 없습니다", app.test_client().post("/api/jobs", json={"citekey": "x"}, headers=W).get_json()["error"])
                self.assertEqual((self.files(), self.file.read_bytes()), (before, data))
        self.file.write_text(json.dumps([old_job(1), None, {}]), "utf-8")
        d = self.get()
        self.assertEqual([j["id"] for j in d["jobs"]], [old_job(1)["id"]])
        self.assertIn("2건", d["record"]["problem"])
        if os.name != "nt":                                                    # Windows에는 읽기를 막는 권한 비트가 없다
            self.file.chmod(0)
            self.assertIn("Permission denied", self.get()["record"]["problem"])
            self.file.chmod(0o600)
        holder.shutdown()

    @unittest.skipIf(os.name == "nt", "Windows에는 POSIX 권한 비트가 없어 폴더·파일을 읽기·쓰기 못 하게 만들 수 없다")
    def test_folder_that_cannot_be_listed_is_not_reported_as_fine(self):
        self.dir.chmod(0o300)
        try:
            self.assertIn("Permission denied", self.get()["record"]["problem"])
        finally:
            self.dir.chmod(0o700)


class NormalTests(RecordBase):
    """J5: 정상일 때는 그대로다."""

    def test_first_run(self):
        m = self.start()
        d = create_app(self.s, m).test_client().get("/api/jobs").get_json()
        self.assertEqual(d, {"jobs": [], "runner": True, "hold": None, "record": {"broken": [], "problem": None, "blocked": False}})
        self.assertEqual((self.files(), self.err.getvalue()), ({}, ""))
        self.assertEqual(jobs_mod.read_jobs_file(self.s), ([], None))

    def test_no_folder_yet(self):
        self.dir.rmdir()
        self.assertEqual(create_app(self.s, None).test_client().get("/api/jobs").get_json()["record"], {"broken": [], "problem": None, "blocked": False})
        self.assertFalse(self.dir.exists())

    def test_normal_file_is_not_touched(self):
        for items in ([], [old_job(1), old_job(2, status="failed", op=None, 메모="한글")]):
            with self.subTest(len(items)):
                self.file.write_text(json.dumps(items, ensure_ascii=False, indent=1), "utf-8")
                before, data = self.files(), self.file.read_bytes()
                m = self.start()
                self.assertEqual([j["id"] for j in m.list()], [j["id"] for j in reversed(items)])
                self.assertEqual((self.files(), self.file.read_bytes(), self.err.getvalue()), (before, data, ""))
                self.assertEqual([j["id"] for j in jobs_mod.read_jobs_file(self.s)[0]], [j["id"] for j in reversed(items)])
                m.shutdown()

    def test_unfinished_jobs_are_settled_as_before(self):
        self.file.write_text(json.dumps([old_job(1, status="running", ended=None, run_id=None), "text", old_job(2, status="queued", ended=None)]), "utf-8")
        data = self.file.read_bytes()
        m = self.start()
        self.assertEqual({j["status"] for j in m.list()}, {"interrupted"})
        self.assertEqual(list(self.kept().values()), [data], "정리하기 전 내용이 남는다")
        self.assertEqual({j["status"] for j in json.loads(self.file.read_text("utf-8"))}, {"interrupted"})

    def test_links_are_refused_as_before(self):
        self.dir.rmdir()
        (self.env.root / "elsewhere").mkdir()
        self.dir.symlink_to(self.env.root / "elsewhere", target_is_directory=True)
        with self.assertRaises(UnsafePath):
            self.start()


SCENES = r"""
  const KEPT = [{ name: "jobs.json.broken-20261201-090807", at: "2026-12-01T09:08:07" }];
  const rec = (x) => { api.jobs.record = { broken: [], problem: null, blocked: false, ...x }; };
  const scenes = {
    normal: () => { rec({}); api.jobs.jobs = [job("alpha2025", "passed", ok("EA2"))]; },
    old_api: () => { api.jobs.jobs = [job("alpha2025", "passed", ok("EA2"))]; },
    kept_empty: () => rec({ broken: KEPT }),
    // 한글이 약 2할 넓은 글꼴(Windows의 Malgun Gothic 등)을 흉내: 글자 사이를 3px 벌린다
    kept_wide: () => { scenes.kept(); document.head.append(Object.assign(document.createElement("style"), { textContent: "#genState { letter-spacing: 3px; }" })); },
    kept: () => { rec({ broken: KEPT }); api.jobs.jobs = [job("alpha2025", "passed", ok("EA2")), job("beta2024", "failed", { message: "x" }), job("gamma2023", "running", { run_id: "G1" })]; },
    many: () => rec({ broken: [{ name: EVIL, at: null }, { name: "jobs.json.broken-" + "9".repeat(120), at: EVIL }, ...KEPT, ...KEPT, ...KEPT] }),
    blocked: () => { api.jobs.runner = false; rec({ blocked: true, problem: `jobs.json을 남기거나 저장할 수 없음(Permission denied ${EVIL})` }); api.jobs.jobs = [job("alpha2025", "passed", ok("EA2"))]; },
    viewer: () => { api.jobs.runner = false; rec({ problem: "JSON으로 읽을 수 없음" }); },
    viewer_partial: () => { api.jobs.runner = false; rec({ problem: "쓸 수 없는 항목 2건" }); api.jobs.jobs = [job("alpha2025", "passed", ok("EA2"))]; },
  };
  api.papers.papers = [paper("alpha2025", { explain: runs(["EA2", "EA1"]), translate: runs(["TA1"]) })];
  const textW = (e) => { const c = document.createElement("canvas").getContext("2d"); c.font = getComputedStyle(e).font; return Math.round(c.measureText(e.textContent).width); };   // 실제로 쓰인 글꼴로 잰 한 줄 폭
  const look = () => ({ note: text($("jobsNote")), seen: $("jobsNote").checkVisibility(), state: text($("genState")), stateSeen: $("genState").checkVisibility() && inView($("genState")),
    clip: $("genState").scrollHeight > $("genState").clientHeight || $("genState").scrollWidth > $("genState").clientWidth,
    box: [$("genState").clientWidth, $("genState").clientHeight, $("genState").scrollWidth, $("genState").scrollHeight], textW: textW($("genState")), row: rows()["alpha2025"], jobs: text($("jobs")), errors: all($("jobs"), ".error-box").map(text),
    role: $("jobsNote").getAttribute("role"), above: $("jobsNote").compareDocumentPosition($("jobs")) & 4, img: all(document, "#jobsNote img, #jobs img").length, xss: window.__xss === undefined, title: all($("rows"), "[title*=작업]").length,
    over: document.documentElement.scrollWidth - document.documentElement.clientWidth /* 세로 스크롤 막대 폭은 빼고(Linux·Windows) */, gen: Math.round(document.querySelector(".gen-more").getBoundingClientRect().height), top: Math.round($("papersTitle").getBoundingClientRect().top) });
  scenes["__SCENE__"]();
  await import("__MODULE__");
  await sleep(300);
  out.first = look();
  if (!$("topGrid").getClientRects().length) $("genMore").click();
  out.open = look();
  if ("__SCENE__" === "kept") {
    api.fail = "/api/jobs"; await sleep(2300); out.failed = look(); api.fail = null; await sleep(10300);
    rec({}); await sleep(2300); out.cleared = look();                          // 사용자가 보관 파일을 옮김
  }
"""
PHONES = [(360, 640), (360, 740), (390, 844), (430, 932)]


@unittest.skipUnless(find_chrome(), "Chrome 없음")
class ScreenTests(unittest.TestCase):
    """J4·J6: 실제 list.js + 모의 응답."""

    def scene(self, name, sizes=((1440, 900),)):
        res = run_scene(SCENES, list(sizes), name)
        self.assertEqual(sorted(res), sorted(f"{w}x{h}" for w, h in sizes))
        for r in res.values():
            self.assertNotIn("error", r, r.get("error"))
            self.assertEqual((r["first"]["img"], r["first"]["xss"], r["first"]["over"], r["open"]["over"]), (0, True, 0, 0))
        return list(res.values())

    def test_normal_and_old_api_are_unchanged(self):
        for name in ("normal", "old_api"):
            for r in self.scene(name, PHONES[:1] + [(1440, 900)]):
                v = r["open"]
                self.assertEqual((v["note"], r["first"]["state"], v["errors"], v["row"]["explain"], v["row"]["translate"]), ("", "", [], "통과 2회 · 웹 1", "통과 1회 · 웹 없음"))

    def test_kept_notice_and_unknown_counts(self):
        for r in self.scene("kept_empty", PHONES + [(1440, 900)]):
            first, v = r["first"], r["open"]
            self.assertEqual(v["role"], "status")
            for part in ("2026.12.01. 09:08 jobs.json.broken-20261201-090807", "해설·번역 결과는 그대로입니다"):
                self.assertIn(part, v["note"])
            self.assertTrue(v["seen"] and v["above"])
            self.assertEqual(v["row"], {"explain": "통과 2회", "translate": "통과 1회", "check": "passed", "jobs": None})
            self.assertEqual((v["title"], v["jobs"]), (0, "남아 있는 작업 기록이 없습니다."))
            if r["vp"][0] <= 760:                                              # 접힌 칸 옆
                self.assertFalse(first["seen"])
                self.assertLessEqual(first["top"], 0.2 * r["vp"][1])
                self.assertEqual((first["state"], first["stateSeen"], first["clip"]), ("지난 작업 기록 따로 보관", True, False))

    def test_notice_stays_with_running_jobs_and_failed_reads_then_clears(self):
        for size in (PHONES[0], (1440, 900)):
            (r,) = self.scene("kept", [size])
            if size[0] <= 760:
                f = r["first"]
                self.assertEqual(f["state"], "지난 작업 기록 따로 보관 · 진행 1건 · 최근 실패·중단 1건")
                self.assertTrue(f["stateSeen"], f"상태 글이 화면 안에 보이지 않는다(칸 {f['box']}, 맨 위 {f['top']})")
                self.assertFalse(f["clip"], f"상태 글이 잘린다(칸 폭·높이·글 폭·글 높이 {f['box']}, 한 줄 글 폭 {f['textW']}px)")
            self.assertEqual(r["open"]["row"]["explain"], "통과 2회", "일치하는 작업이 있어도 수를 정할 수 없다")
            self.assertIn("jobs.json.broken-20261201-090807", r["failed"]["note"])
            self.assertEqual(r["failed"]["row"]["explain"], "통과 2회")
            self.assertEqual((r["cleared"]["note"], r["cleared"]["row"]["explain"]), ("", "통과 2회 · 웹 1"))

    def test_status_is_not_cut_with_a_wider_korean_font(self):
        """접힌 칸 옆 상태 글(알림·진행·실패 수)은 글꼴이 넓어도 잘리지 않고, 목록 맨 위는 화면 높이의 20% 안이다(CI 7회차 Windows)."""
        for r in self.scene("kept_wide", PHONES):
            f = r["first"]
            with self.subTest(vp=r["vp"]):
                self.assertTrue(f["stateSeen"], f"상태 글이 화면 안에 보이지 않는다(칸 {f['box']})")
                self.assertFalse(f["clip"], f"상태 글이 잘린다(칸 폭·높이·글 폭·글 높이 {f['box']})")
                self.assertLessEqual(f["top"], 0.2 * r["vp"][1])

    def test_many_and_hostile_names(self):
        for r in self.scene("many", [PHONES[0], (1440, 900)]):
            self.assertIn("외 2개", r["open"]["note"])
            self.assertIn("<img src=x", r["open"]["note"])                     # 글자로만 보인다

    def test_blocked_is_not_shown_as_another_server(self):
        for r in self.scene("blocked", [PHONES[0], (1440, 900)]):
            v = r["open"]
            self.assertIn("작업 기록 파일 문제로 실행기를 시작하지 않았습니다", v["errors"][0])
            self.assertIn("Permission denied", v["errors"][0])
            self.assertEqual((len(v["errors"]), "다른 서버" in v["jobs"]), (1, False))
            self.assertEqual((v["row"]["explain"], v["row"]["jobs"]), ("통과 2회", "작업 1건"))
            if r["vp"][0] <= 760:
                self.assertEqual((r["first"]["state"], r["first"]["stateSeen"], r["first"]["clip"]), ("작업 기록 문제로 실행 안 함", True, False))

    def test_viewer_is_told_the_record_was_not_read(self):
        for r in self.scene("viewer", [PHONES[0], (1440, 900)]):
            v = r["open"]
            self.assertIn("다른 서버가 쓰는 중", v["jobs"])
            self.assertIn("작업 기록을 모두 읽지 못했습니다: JSON으로 읽을 수 없음", v["errors"][0])
            self.assertEqual(v["row"]["explain"], "통과 2회")
            if r["vp"][0] <= 760:
                self.assertEqual((r["first"]["state"], r["first"]["stateSeen"], r["first"]["clip"]), ("작업 기록을 읽지 못함", True, False))
        (r,) = self.scene("viewer_partial")
        self.assertIn("쓸 수 없는 항목 2건", r["open"]["errors"][0])
        self.assertEqual((r["open"]["row"]["explain"], r["open"]["row"]["jobs"]), ("통과 2회", "작업 1건"))


if __name__ == "__main__":
    unittest.main()
