"""운영체제 차이(config/paper_os.py). Windows 갈래는 대역(가짜 커널·msvcrt)으로 보고, WindowsRealTests만 실제 Windows에서 정션·Job을 본다(CI)."""
import contextlib
import errno
import io
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
import paper_os as po
import paper_run as pr
from test_library import HANDLES, win_alive

POSIX = os.name != "nt"


@contextlib.contextmanager
def windows(*trusted, **extra):
    """이 안에서는 paper_os가 Windows라고 여긴다. trusted: 쓰기를 허용한 폴더."""
    with mock.patch.object(po, "IS_WINDOWS", True), mock.patch.object(os, "O_BINARY", 0, create=True), mock.patch.object(po, "_ROOTS", {}), \
            mock.patch.object(os, "O_NOINHERIT", 0, create=True), mock.patch.object(po, "REPLACE_WAIT", 0), contextlib.ExitStack() as st:
        for k, v in HANDLES.items():
            st.enter_context(mock.patch.object(po, k, v))
        for d in trusted:
            po.trust(d)
        for k, v in extra.items():
            st.enter_context(mock.patch.object(po, k, v))
        yield


def not_windows():
    """이 안에서는 paper_os가 Windows가 아니라고 여긴다(macOS·Linux 갈래를 Windows에서도 본다)."""
    return mock.patch.object(po, "IS_WINDOWS", False)


class FakeKernel:
    """kernel32 대역. procs: Job 안에 살아 있는 번호. stuck: 끝내도 남는 번호."""

    def __init__(self, procs=(), stuck=(), fail=()):
        self.procs, self.stuck, self.fail, self.log, self.info = list(procs), list(stuck), set(fail), [], None

    def __getattr__(self, name):
        def call(*a):
            self.log.append(name)
            if name in self.fail:
                return 0
            if name == "CreateJobObjectW":
                return 77
            if name == "SetInformationJobObject":
                self.info = a[2]
            if name == "TerminateJobObject":
                self.procs = list(self.stuck)
            if name == "QueryInformationJobObject":
                a[2].listed, a[2].ids = len(self.procs), list(self.procs)
            return 1
        return call


def kernel(k):
    extended = lambda: types.SimpleNamespace(Basic=types.SimpleNamespace(LimitFlags=0, PerProcessUserTimeLimit=0), ProcessMemoryLimit=0)   # noqa: E731
    pids = lambda: types.SimpleNamespace(listed=0, ids=[])                                                                                  # noqa: E731
    return lambda: (k, {"extended": extended, "pids": pids, "byref": lambda x: x, "sizeof": lambda x: 0})


class FakeProc:
    def __init__(self, pid=4321, dies_on_break=True):
        self.pid, self._handle, self.rc, self.dies, self.calls = pid, 9, None, dies_on_break, []

    def poll(self):
        return self.rc

    def wait(self, timeout=None):
        self.calls.append("wait")
        if self.rc is None:
            if timeout is not None and timeout < 10:
                raise subprocess.TimeoutExpired("x", timeout)
            self.rc = 1
        return self.rc

    def kill(self):
        self.calls.append("kill")
        self.rc = 1


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="os 시험 ")
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        po.HELD.clear()


@unittest.skipUnless(POSIX, "POSIX 갈래")
class PosixTests(Base):
    def test_links_are_refused(self):
        real, link = self.dir / "a.txt", self.dir / "l.txt"
        real.write_text("원문", encoding="utf-8")
        link.symlink_to(real)
        self.assertEqual((po.is_link(real), po.is_link(link), po.is_link(self.dir / "없음")), (False, True, False))
        with self.assertRaises(OSError) as cm:
            po.open_nofollow(link, os.O_WRONLY | os.O_TRUNC)
        self.assertEqual(cm.exception.errno, errno.ELOOP)
        self.assertEqual(real.read_text("utf-8"), "원문")

    def test_lock_is_exclusive_and_released_on_close(self):
        a, b = (os.open(self.dir / "l", os.O_RDWR | os.O_CREAT) for _ in range(2))
        po.lock(a)
        with self.assertRaises(BlockingIOError):
            po.lock(b)
        os.close(a)
        po.lock(b)
        os.close(b)

    def test_replace_and_new_name(self):
        (self.dir / "n").write_text("새", encoding="utf-8")
        (self.dir / "o").write_text("옛", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            po.link_new(self.dir / "n", self.dir / "o")
        po.replace(self.dir / "n", self.dir / "o")
        self.assertEqual((self.dir / "o").read_text("utf-8"), "새")

    def test_tree_is_a_new_session(self):
        p = po.popen_tree([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.assertEqual(os.getpgid(p.pid), p.pid)
        po.release_tree(p)                                                    # POSIX에서는 아무 일도 하지 않는다
        self.assertIsNone(p.poll())

    def test_argv_is_untouched(self):
        self.assertEqual(po.command_argv(["claude", "--tools", ""]), ["claude", "--tools", ""])


class WindowsFileTests(Base):
    def st(self, attrs=0, tag=0, mode=stat.S_IFREG, ino=1):
        return types.SimpleNamespace(st_file_attributes=attrs, st_reparse_tag=tag, st_mode=mode, st_ino=ino, st_dev=1)

    def test_junction_is_a_link_but_onedrive_placeholder_is_not(self):
        reparse = stat.FILE_ATTRIBUTE_REPARSE_POINT
        for tag, want in ((0xA0000003, True), (0xA000000C, True), (0x9000001A, False), (0x8000001B, False)):   # 정션, 심볼릭 링크, OneDrive, 앱 실행 별칭
            with windows(), mock.patch.object(os, "lstat", return_value=self.st(reparse, tag)):
                self.assertEqual(po.is_link("x"), want, hex(tag))
        with windows(), mock.patch.object(os, "lstat", return_value=self.st(mode=stat.S_IFLNK)):
            self.assertTrue(po.is_link("x"))

    @unittest.skipUnless(POSIX, "심볼릭 링크를 만든다")
    def test_open_never_truncates_through_a_link(self):
        real, link = self.dir / "a.txt", self.dir / "l.txt"
        real.write_text("원문", encoding="utf-8")
        link.symlink_to(real)
        with windows(self.dir):
            with self.assertRaises(OSError) as cm:
                po.open_nofollow(link, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
            self.assertEqual(cm.exception.errno, errno.ELOOP)
            with mock.patch.object(po, "is_link", return_value=False), self.assertRaises(OSError):   # 확인 뒤에 링크로 바뀐 경우
                po.open_nofollow(link, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
            self.assertEqual(real.read_text("utf-8"), "원문")
            fd = po.open_nofollow(real, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
            os.close(fd)
        self.assertEqual(real.read_bytes(), b"")

    def test_exclusive_create(self):
        with windows(self.dir):
            os.close(po.open_nofollow(self.dir / "n", os.O_WRONLY | os.O_CREAT | os.O_EXCL))
            with self.assertRaises(FileExistsError):
                po.open_nofollow(self.dir / "n", os.O_WRONLY | os.O_CREAT | os.O_EXCL)

    def test_replace_retries_while_another_program_holds_the_file(self):
        busy = [PermissionError(13, "busy")] * 3 + [None]
        a, b = self.dir / "a", self.dir / "b"
        with windows(self.dir), mock.patch.object(os, "replace", side_effect=busy) as r:
            po.replace(a, b)
            self.assertEqual(r.call_count, 4)
        with windows(self.dir), mock.patch.object(os, "replace", side_effect=PermissionError(13, "busy")) as r, self.assertRaises(PermissionError):
            po.replace(a, b)
        self.assertEqual(r.call_count, po.REPLACE_TRIES)

    def test_link_new_does_not_use_unsupported_option(self):
        a, b = self.dir / "a", self.dir / "b"
        with windows(self.dir), mock.patch.object(os, "link") as ln:
            po.link_new(a, b)
        ln.assert_called_once_with(a, b)

    def test_lock_uses_first_byte_and_reports_busy(self):
        calls = []
        fake = types.SimpleNamespace(LK_NBLCK=2, locking=lambda fd, mode, n: calls.append((mode, n, os.lseek(fd, 0, os.SEEK_CUR))))
        fd = os.open(self.dir / "l", os.O_RDWR | os.O_CREAT)
        self.addCleanup(os.close, fd)
        os.write(fd, b"xyz")
        with windows(), mock.patch.dict(sys.modules, {"msvcrt": fake}):
            po.lock(fd)
            self.assertEqual(calls, [(2, 1, 0)])
            fake.locking = mock.Mock(side_effect=OSError(13, "locked"))
            with self.assertRaises(BlockingIOError):
                po.lock(fd)
            fake.locking = mock.Mock(side_effect=[OSError(13, "locked"), None])
            with mock.patch.object(po.time, "sleep"):
                po.lock(fd, blocking=True)
            self.assertEqual(fake.locking.call_count, 2)
            fake.locking = mock.Mock(side_effect=OSError(errno.EBADF, "bad"))           # 잡힌 것이 아니라 진짜 오류: 숨기거나 끝없이 기다리지 않는다
            for blocking in (False, True):
                with self.assertRaises(OSError) as cm:
                    po.lock(fd, blocking=blocking)
                self.assertEqual(cm.exception.errno, errno.EBADF)

    def test_unreadable_place_counts_as_link(self):
        with mock.patch.object(os, "lstat", side_effect=PermissionError(13, "x")):
            with not_windows():
                self.assertFalse(po.is_link("a"))
            with windows():
                self.assertTrue(po.is_link("a"))
        with windows(), mock.patch.object(os, "lstat", side_effect=FileNotFoundError(2, "x")):
            self.assertFalse(po.is_link("a"))

    def test_stdio_is_utf8_and_children_inherit(self):
        out = io.TextIOWrapper(io.BytesIO(), encoding="cp949")
        with windows(), mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", None), mock.patch.object(sys, "stdin", None), \
                mock.patch.dict(os.environ):
            po.utf8_stdio()
            print("€ 한글", file=sys.stdout, flush=True)                        # €는 cp949에 없다
            self.assertEqual(os.environ["PYTHONUTF8"], "1")
        self.assertEqual(out.buffer.getvalue().decode("utf-8").strip(), "€ 한글")


@unittest.skipUnless(POSIX, "심볼릭 링크로 정션을 흉내 낸다")
class WindowsPlaceTests(Base):
    """쓰기는 허용된 폴더 안이라고 손잡이로 확인한 뒤에만. 부모를 바꿔치기해도 밖의 파일을 자르거나 쓰지 않는다."""

    def setUp(self):
        super().setUp()
        self.lib, self.out = self.dir / "library", self.dir / "밖"
        (self.lib / "notes").mkdir(parents=True)
        self.out.mkdir()
        (self.out / "note.txt").write_text("private original", encoding="utf-8")

    def swap(self):
        """notes를 밖을 가리키는 링크(정션 대역)로 바꾼다."""
        (self.lib / "notes").rename(self.lib / f"옮김{len(list(self.lib.iterdir()))}")
        (self.lib / "notes").symlink_to(self.out, target_is_directory=True)

    def refused(self, fn):
        with self.assertRaises(OSError) as cm:
            fn()
        self.assertEqual(cm.exception.errno, errno.ELOOP, cm.exception)

    def unchanged(self):
        self.assertEqual((self.out / "note.txt").read_text("utf-8"), "private original")

    def test_write_outside_trusted_folders_is_refused(self):
        with windows(self.lib):
            for fn in (lambda: po.open_nofollow(self.out / "note.txt", os.O_WRONLY | os.O_TRUNC), lambda: po.write_text(self.out / "note.txt", "x"),
                       lambda: po.open_text(self.out / "note.txt", "a"), lambda: po.open_text(self.out / "n", "x"), lambda: po.write_text(self.lib / ".." / "밖" / "note.txt", "x"),
                       lambda: po.replace(self.lib / "notes", self.out / "n"), lambda: po.link_new(self.out / "note.txt", self.out / "n")):
                self.refused(fn)
            os.close(po.open_nofollow(self.out / "note.txt", os.O_RDONLY))          # 읽기는 허용 폴더 밖도 된다(링크만 거절)
            po.write_text(self.lib / "notes" / "a.txt", "한글")
            with po.open_text(self.lib / "notes" / "a.txt", "a") as f:
                f.write("\n둘")
            po.replace(self.lib / "notes" / "a.txt", self.lib / "b.txt")
        self.assertEqual((self.lib / "b.txt").read_bytes(), "한글\n둘".encode("utf-8"))
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["note.txt"])
        self.unchanged()

    def test_swapped_parent_is_refused(self):
        with windows(self.lib):
            self.swap()
            for fn in (lambda: po.open_nofollow(self.lib / "notes" / "note.txt", os.O_WRONLY | os.O_TRUNC), lambda: po.write_text(self.lib / "notes" / "note.txt", "x"),
                       lambda: po.open_text(self.lib / "notes" / "new.txt", "x"), lambda: po.open_text(self.lib / "notes" / "note.txt", "a"),
                       lambda: po.open_nofollow(self.lib / "notes" / "note.txt", os.O_RDONLY),
                       lambda: po.replace(self.lib / "notes" / "note.txt", self.lib / "x"), lambda: po.link_new(self.lib / "notes" / "note.txt", self.lib / "x")):
                self.refused(fn)
            po.trust(self.lib / "notes")                                            # 이미 허용된 폴더 아래는 새로 허용하지 않는다(바뀐 곳을 믿지 않음)
            self.refused(lambda: po.write_text(self.lib / "notes" / "note.txt", "x"))
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["note.txt"])
        self.unchanged()

    def test_parent_swapped_between_check_and_open(self):
        real = os.open
        for flags, name, made in ((os.O_WRONLY | os.O_TRUNC, "note.txt", []), (os.O_WRONLY | os.O_CREAT | os.O_TRUNC, "note.txt", []), (os.O_WRONLY | os.O_CREAT | os.O_EXCL, "new.txt", ["new.txt"])):
            with windows(self.lib):
                def late(path, fl, *a, **k):
                    if os.path.basename(path) == name:
                        self.swap()
                    return real(path, fl, *a, **k)
                with mock.patch.object(os, "open", late):
                    self.refused(lambda: po.open_nofollow(self.lib / "notes" / name, flags))
            self.unchanged()
            self.assertEqual(sorted(p.name for p in self.out.iterdir()), sorted(["note.txt", *made]))      # 새 파일이면 빈 파일이 남을 수 있다(알려진 한계)
            for n in made:
                self.assertEqual((self.out / n).stat().st_size, 0)
                (self.out / n).unlink()
            (self.lib / "notes").unlink()
            (self.lib / "notes").mkdir()

    def test_unknown_place_is_refused(self):
        with windows(self.lib):
            with mock.patch.object(po, "_final_path", side_effect=OSError(5, "모름")), self.assertRaises(OSError):
                po.write_text(self.lib / "notes" / "a.txt", "x")
            with mock.patch.object(po, "_dir_handle", side_effect=OSError(5, "모름")), self.assertRaises(OSError):
                po.write_text(self.lib / "notes" / "a.txt", "x")
        self.assertFalse((self.lib / "notes" / "a.txt").exists())

    def test_short_and_long_spelling_of_a_trusted_folder(self):
        """%TEMP%는 8.3 이름(HONGGI~1)으로 올 수 있다: 짧은 이름으로 허용하고 긴 이름으로 써도 된다."""
        short = self.dir / "LIBRAR~1"
        short.symlink_to(self.lib, target_is_directory=True)                        # 같은 폴더의 다른 적기(대역)
        with windows(short):
            po.write_text(short / "notes" / "a.txt", "하나")
            po.write_text(self.lib / "notes" / "b.txt", "둘")
        self.assertEqual(sorted(p.name for p in (self.lib / "notes").iterdir()), ["a.txt", "b.txt"])

    def test_run_record_cannot_open_another_folder(self):
        """실행 기록(state.json)에 적힌 out_dir은 쓰기 허용이 되지 않는다."""
        (self.lib / "run").mkdir()
        (self.lib / "run" / "state.json").write_text(json.dumps({"run_id": "run", "out_dir": str(self.out / "run")}), encoding="utf-8")
        with windows(self.lib):
            run = pr.Run(self.lib / "run")
            self.refused(lambda: po.write_text(run.out / "note.txt", "x"))
        self.unchanged()

    def test_parent_is_held_while_writing(self):
        held = []
        with windows(self.lib):
            opened, closed = po._dir_handle, po._close_handle
            with mock.patch.object(po, "_dir_handle", lambda p: (held.append(str(p)), opened(p))[1]), mock.patch.object(po, "_close_handle", lambda h: (held.append("놓음"), closed(h))[1]), \
                    mock.patch.object(os, "replace", side_effect=lambda a, b: held.append("바꿈")):
                po.replace(self.lib / "notes" / "a", self.lib / "b")
        self.assertEqual(held, [str(self.lib / "notes"), str(self.lib), "바꿈", "놓음", "놓음"])

    def test_find_link(self):
        self.assertIsNone(po.find_link(self.lib, self.lib / "notes", self.lib / "없음"))
        (self.lib / "records").symlink_to(self.out, target_is_directory=True)
        self.assertEqual(po.find_link(self.lib), str(self.lib / "records"))
        self.assertEqual(po.find_link(self.lib / "records"), self.lib / "records")


class WindowsHandleTests(Base):
    """GetFinalPathNameByHandleW·CreateFileW를 부르는 방법(대역)."""

    def final(self, *answers):
        left = list(answers)

        def get(h, buf, size, flags):
            self.assertEqual((h, flags), (7, 0))
            text = left.pop(0)
            if isinstance(text, int):
                return text
            if len(text) >= size:
                return len(text) + 1
            buf.value = text
            return len(text)
        with mock.patch.object(po, "_file_api", return_value=types.SimpleNamespace(GetFinalPathNameByHandleW=get)), mock.patch.object(po, "_winerror", side_effect=lambda w: OSError(5, w)):
            return po._final_path(7)

    def test_final_path(self):
        self.assertEqual(self.final("\\\\?\\C:\\Users\\홍 길동\\paper-study"), "C:\\Users\\홍 길동\\paper-study")
        self.assertEqual(self.final("\\\\?\\UNC\\srv\\share\\x"), "\\\\srv\\share\\x")
        long = "\\\\?\\C:\\" + "가" * 2000
        self.assertEqual(self.final(long, long), long[4:])
        for bad in ((0,), (long, long + "x" * 5000)):
            with self.assertRaises(OSError):
                self.final(*bad)

    def test_directory_handle(self):
        import ctypes
        calls = []
        invalid = ctypes.c_void_p(-1).value

        def create(*a):
            calls.append(a)
            return invalid if len(calls) < 3 else 99
        with mock.patch.object(po, "_file_api", return_value=types.SimpleNamespace(CreateFileW=create)), mock.patch.object(ctypes, "get_last_error", return_value=32, create=True), \
                mock.patch.object(po, "REPLACE_WAIT", 0):
            self.assertEqual(po._dir_handle(self.dir), 99)                          # 다른 프로그램이 잠깐 쓰는 중이면 다시
        self.assertEqual(calls[0][1:], (0x1, 0x3, None, 3, 0x02000000, None))        # 삭제 공유 없음, 재분석 지점을 따라간다
        calls.clear()
        with mock.patch.object(po, "_file_api", return_value=types.SimpleNamespace(CreateFileW=lambda *a: (calls.append(a), invalid)[1])), \
                mock.patch.object(ctypes, "get_last_error", return_value=5, create=True), self.assertRaises(OSError):
            po._dir_handle(self.dir)
        self.assertEqual(len(calls), 1)


class WindowsNameTests(Base):
    def test_names(self):
        with not_windows():
            self.assertIsNone(po.name_problem("x" * 500))                            # Windows가 아니면 보지 않는다
        with windows():
            for ok in ("hong2026early", "홍길동2026", "a" * 50, "a.b-c_d"):
                self.assertIsNone(po.name_problem(ok), ok)
            for bad in ("a" * 51, "", None, "con", "CON.x", "aux", "com1", "lpt9.pdf", "끝.", "a/b", "a\\b", "..", "a:b", " a", "a b", "a*", "nul"):
                self.assertTrue(po.name_problem(bad), bad)

    def test_new_run_is_refused_before_anything_is_made(self):
        runs, out = self.dir / "runs", self.dir / "out"
        long = "hong2026" + "EarlyPredictionOfLearningProgressUsingOnlineCourseActivityAndAssessmentData"
        with windows(), self.assertRaises(SystemExit) as cm:
            pr.create_run("read", long, {}, {}, runs, out)
        self.assertIn("--citekey", str(cm.exception))
        self.assertFalse(runs.exists() or out.exists())

    def test_every_start_goes_through_the_check(self):
        """read·verify·explain·translate 모두 새 run을 만들기 전에 거절한다."""
        long = "a2026" + "b" * 60
        pdf = self.dir / f"{long}.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        note = self.dir / "n.md"
        note.write_text(f'---\ntype: source\ncitekey: {long}\npdf: "{pdf.as_posix()}"\n---\n', encoding="utf-8")
        args = types.SimpleNamespace(citekey=None, claude_model="m", codex_model="m", codex_effort="low", timeout=1, chunk_chars=6000, chunk_pages=4, runs_dir=None, out_dir=None)
        for name, start, target in (("read", pr.start_read, str(pdf)), ("explain", pr.start_explain, str(pdf)), ("translate", pr.start_translate, str(pdf)), ("verify", pr.start_verify, str(note))):
            with self.subTest(name), windows(), self.assertRaises(SystemExit) as cm:
                start(target, args)
            self.assertIn("짧은 이름", str(cm.exception))


class Stage1AuditTests(Base):
    """Windows의 Codex 1단계 감사: 정해진 파일을 읽는 꼴만 통과."""

    def test_allowed(self):
        wrap = "C:\\WINDOWS\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"
        for cmd in ("Get-Content pages.txt", "get-content -Raw -LiteralPath '.\\pages.txt' -Encoding UTF8", "GC pages.txt -TotalCount 200", "type pages.txt", 'cat "pages.txt"',
                    "Select-String -SimpleMatch -LiteralPath pages.txt -Pattern 'early stopping'", "sls -Pattern \"accuracy\" -Path PAGES.TXT -Context 2,3",
                    f"{wrap} -Command 'Get-Content pages.txt'", f"{wrap} -NoLogo -NoProfile -Command 'Get-Content pages.txt'", f"'{wrap}' -NoProfile -Command \"Select-String -LiteralPath pages.txt -Pattern 'x'\"",
                    "'C:\\Program Files\\PowerShell\\7\\pwsh.exe' -Command 'Get-Content -Encoding utf8 -LiteralPath pages.txt'"):
            self.assertTrue(pr.windows_read_ok(cmd, ("pages.txt",)), cmd)

    def test_everything_else_is_refused(self):
        wrap = "C:\\WINDOWS\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"
        for cmd in ("Get-Content $home\\Documents\\private.txt", "Get-Content $HOME/x", "Get-Content $env:USERPROFILE\\x", "Get-Content %USERPROFILE%\\x", "Get-Content ~\\x", "Get-Content ..\\x",
                    "Get-Content ..\\pages.txt", "Get-Content C:\\Users\\a\\pages.txt", "Get-Content \\\\srv\\s\\pages.txt", "Get-Content /etc/passwd", "Get-Content notes.md", "Get-Content pages.txt, notes.md",
                    "Get-Content pages.txt notes.md", "Get-Content pages.txt pages.txt", "Get-Content", "Get-Content -Raw", "Get-Content pages.txt | Select-Object -First 5", "Get-Content pages.txt; Get-Content notes.md",
                    "Get-Content pages.txt && type x", "Get-Content pages.txt\nGet-Content x", "Get-Content (Get-Item pages.txt)", "Get-Content pages.txt > out.txt", "Get-Content *.txt", "Get-Content pages.tx?",
                    "Get-Content pages.txt:stream", "Get-Content 'pages.txt", "Get-Content -Path pages.txt -Wait", "Get-Content -Filter pages.txt", "Get-ChildItem", "dir", "ls ..", "python -c 1", "rg -n x pages.txt",
                    "Invoke-Expression pages.txt", "Select-String -Pattern x", "Select-String -Path pages.txt -Pattern '$home'", "`Get-Content pages.txt", "@(Get-Content pages.txt)",
                    f"{wrap} -Command 'Get-Content $home\\x'", f"{wrap} -EncodedCommand AAAA", f"{wrap} -File x.ps1", "C:\\evil\\powershell.exe -Command 'Get-Content pages.txt'",
                    "powershell -Command 'Get-Content pages.txt'", "cmd /c type pages.txt", "(알아보지 못한 명령)", "", "GET-CONTENT $HoMe\\x"):
            self.assertFalse(pr.windows_read_ok(cmd, ("pages.txt",)), cmd)

    def test_stage1_stops_on_windows_and_mac_rule_is_unchanged(self):
        work = self.dir / "work"
        work.mkdir()
        pages = self.dir / "pages.txt"
        pages.write_text("=== p.1 ===\nx\n", encoding="utf-8")
        (work / "pages.txt").write_text("x", encoding="utf-8")
        run = types.SimpleNamespace(state={"citekey": "a", "command": "read"}, p=lambda *a: self.dir.joinpath(*a),
                                    role=lambda r: {"engine": "codex" if r == "check" else "claude"})
        (self.dir / "prompt.txt").write_text("p", encoding="utf-8")

        def go(command):
            call = {"commands": [{"command": command, "cwd": str(work)}], "prompt": {"path": "prompt.txt"}, "raw": "raw.json", "files_before": [{"name": "pages.txt"}]}
            with mock.patch.object(pr, "check_stage", return_value=({}, [call], work)), mock.patch.object(pr, "evidence", side_effect=RuntimeError("통과")):
                pr.do_codex_extract(run, pages)
        with windows():
            with self.assertRaisesRegex(RuntimeError, "통과"):
                go("Get-Content pages.txt")
            for bad in ("Get-Content $home\\Documents\\private.txt", "Get-Content pages.txt | Out-String"):
                with self.assertRaises(pr.StageError) as cm:
                    go(bad)
                self.assertEqual(cm.exception.code, "independence")
        with not_windows():
            with self.assertRaisesRegex(RuntimeError, "통과"):
                go("/bin/zsh -lc 'cat pages.txt | head'")
            with self.assertRaises(pr.StageError):
                go("cat ~/x")

    def test_windows_prompt_tells_the_allowed_form(self):
        with windows():
            for cmd in ("Get-Content -Encoding utf8 -LiteralPath pages.txt", "Select-String -SimpleMatch -LiteralPath pages.txt -Pattern '찾을 말'"):
                self.assertIn(cmd, pr.STAGE1_WINDOWS_NOTE)
                self.assertTrue(pr.windows_read_ok(cmd, ("pages.txt",)))
            self.assertTrue(pr.windows_read_ok("Get-Content -Encoding utf8 -LiteralPath pages.txt -TotalCount 100", ("pages.txt",)))


class WindowsCommandTests(Base):
    def test_absolute_path_and_missing(self):
        with windows(), mock.patch.dict(os.environ), mock.patch.object(po.shutil, "which", return_value=r"/u/홍 길동/claude.exe"):
            self.assertEqual(po.command_argv(["claude", "-C", "a&b%c"])[1:], ["-C", "a&b%c"])     # .exe는 cmd.exe를 거치지 않는다
            self.assertTrue(os.path.isabs(po.command_argv(["claude"])[0]))
            self.assertEqual(os.environ["NoDefaultCurrentDirectoryInExePath"], "1")               # 지금 폴더의 claude.exe를 집지 않는다
        with windows(), mock.patch.dict(os.environ), mock.patch.object(po.shutil, "which", return_value=None), self.assertRaises(FileNotFoundError):
            po.command_argv(["claude"])

    def test_batch_file_refuses_characters_cmd_would_interpret(self):
        with windows(), mock.patch.dict(os.environ), mock.patch.object(po.shutil, "which", return_value="/npm/codex.CMD"):
            self.assertEqual(po.command_argv(["codex", "exec", "--tools", "", "한글 값"])[1:], ["exec", "--tools", "", "한글 값"])
            for bad in ('a"b', "R&D", "%PATH%", "x|y", "a>b", "a^b", "a!b", "a\nb"):
                with self.subTest(bad=bad), self.assertRaises(ValueError) as cm:
                    po.command_argv(["codex", bad])
                self.assertIn("codex", str(cm.exception).lower())

    def test_codex_calls_avoid_quotes_for_batch_files(self):
        """npm으로 설치한 codex.cmd로도 부를 수 있는 인자만 쓴다."""
        seen = []
        with windows(), mock.patch.object(pr, "run_cmd", side_effect=lambda argv, *a: (seen.append(argv), (0, "", ""))[1]):
            pr.call_codex(self.dir, "citekey=a. 아래 stdin 지시문의 [1단계]만 수행한다.", "", "s.json", "o.json", "l.log", "m", "high", 5)
        with windows(), mock.patch.object(pr, "run_cmd_bounded", side_effect=lambda argv, *a: (seen.append(argv), (0, "", ""))[1]):
            pr.call_codex_bounded("p", self.dir, self.dir / "o", self.dir / "l", "m", "low", 5, (1, 1))
        for argv in seen:
            self.assertEqual([a for a in argv if po.CMD_UNSAFE & set(a)], [], argv)
        self.assertIn("model_reasoning_effort=high", seen[0])
        self.assertIn("web_search=disabled", seen[1])


class WindowsTreeTests(Base):
    def spawn(self, k, proc=None, resume=None):
        proc, order = proc or FakeProc(), []
        def popen(argv, **kw):
            order.append(kw["creationflags"])
            return proc
        with windows(_kernel32=kernel(k), _resume=resume or (lambda h: order.append("resume"))):
            p = po.popen_tree(["x"], popen, keep_fds=(3,), cwd="d")
        return p, order

    def test_child_is_put_in_the_job_before_it_runs(self):
        k = FakeKernel()
        p, order = self.spawn(k)
        self.assertEqual(order, [po.CREATE_SUSPENDED | po.CREATE_NEW_PROCESS_GROUP, "resume"])
        self.assertEqual(k.log, ["CreateJobObjectW", "SetInformationJobObject", "AssignProcessToJobObject"])
        self.assertTrue(k.info.Basic.LimitFlags & 0x2000)                       # 서버가 어떻게 끝나도 자손이 끝난다
        self.assertEqual(p.tree_job.handle, 77)

    def test_failure_to_assign_or_resume_never_leaves_a_child(self):
        for k, resume in ((FakeKernel(fail={"AssignProcessToJobObject"}), None), (FakeKernel(), mock.Mock(side_effect=OSError("x")))):
            proc = FakeProc()
            with mock.patch.object(po, "_winerror", side_effect=lambda w: OSError(5, w)), self.assertRaises(OSError):
                self.spawn(k, proc, resume)
            self.assertIn("kill", proc.calls)
            self.assertIn("CloseHandle", k.log)

    def test_stop_asks_first_then_ends_everything(self):
        k = FakeKernel(procs=[1, 2, 3])
        p, _ = self.spawn(k)
        with windows(_kernel32=kernel(k)), mock.patch.object(os, "kill") as kill:
            self.assertEqual(po.end_tree(p, grace=2), [])
        kill.assert_called_once_with(4321, po.CTRL_BREAK_EVENT)
        self.assertIn("TerminateJobObject", k.log)
        self.assertEqual(k.log[-1], "CloseHandle")
        po.release_tree(p)                                                      # 두 번 닫지 않는다
        self.assertEqual(k.log.count("CloseHandle"), 1)

    def test_survivors_are_kept_for_a_later_check(self):
        k = FakeKernel(procs=[1, 2], stuck=[2])
        p, _ = self.spawn(k)
        with windows(_kernel32=kernel(k)), mock.patch.object(po.time, "sleep"), mock.patch.object(po.time, "monotonic", side_effect=[0, 1, 9]):
            self.assertEqual(po.end_tree(p), [2])
        self.assertIs(po.HELD[4321], p.tree_job)
        po.release_tree(p)
        self.assertNotIn("CloseHandle", k.log)

    def test_unknown_is_not_reported_as_empty(self):
        k = FakeKernel(fail={"QueryInformationJobObject"})
        p, _ = self.spawn(k)
        with windows(_kernel32=kernel(k)):
            self.assertIsNone(po.end_tree(p))

    def test_memory_and_cpu_limits(self):
        k = FakeKernel()
        with windows(_kernel32=kernel(k)):
            po.limit_self(1024, 3)
        self.addCleanup(setattr, po, "_SELF_JOB", None)
        self.assertEqual((k.info.ProcessMemoryLimit, k.info.Basic.PerProcessUserTimeLimit), (1024, 30_000_000))
        self.assertEqual(k.info.Basic.LimitFlags, 0x2000 | 0x100 | 0x2)

    def test_stop_signals(self):
        with mock.patch.object(signal, "signal") as s, mock.patch.object(signal, "SIGBREAK", 21, create=True):
            po.on_stop_signal("h")
        self.assertEqual([c.args for c in s.call_args_list], [(signal.SIGTERM, "h"), (21, "h")])


class WindowsRunTests(Base):
    """실행기가 Windows에서 고르는 길."""

    def test_every_model_call_uses_the_cancellable_path(self):
        with windows(), mock.patch.object(pr, "run_cmd_bounded", return_value=(0, "o", "e")) as b:
            self.assertEqual(pr.run_cmd(["claude"], ".", "", "l", 5), (0, "o", "e"))
        self.assertEqual(b.call_args.args[:5], (["claude"], ".", "", "l", 5))

    def test_reap_reports_what_the_job_says(self):
        with windows(), mock.patch.object(po, "end_tree", return_value=[9]):
            r = pr._reap_cli_tree(mock.Mock())
        self.assertEqual((r["ps_ok"], r["remaining"]), (True, [9]))
        with windows(), mock.patch.object(po, "end_tree", return_value=None):
            self.assertFalse(pr._reap_cli_tree(mock.Mock())["ps_ok"])

    def test_bad_characters_for_a_batch_file_are_an_input_error(self):
        with mock.patch.object(po, "command_argv", side_effect=ValueError("codex.cmd에 넘길 수 없는 글자")), self.assertRaises(pr.StageError) as cm:
            pr.run_cmd_bounded(["codex"], ".", "", self.dir / "l", 5, 10, 10)
        self.assertEqual(cm.exception.code, "input")

    def test_citekey_limits_and_hint(self):
        import citekey_suggest as cs
        with windows(), mock.patch.object(po, "limit_self") as lim:
            self.assertEqual(cs.apply_limits(), {"cpu": "set", "memory": "set"})
            self.assertTrue(lim.called)
            self.assertIn("paper-run.bat", pr.run_hint("resume", "x"))
        self.assertIn("resume", pr.run_hint("resume", "20260101-000000-a"))

    def test_recorded_paths_use_forward_slashes(self):
        self.assertEqual(pr.rel(pr.LIBRARY / "papers" / "a.pdf"), "papers/a.pdf")


class CallErrorTests(unittest.TestCase):
    """CLI가 없거나 모델·로그인 문제일 때 고칠 곳을 알린다. 사용량 한도·그 밖의 실패는 그대로다."""

    def test_codes(self):
        for detail, code in (("claude rc=1, api_error=404, There's an issue with the selected model (opus-x). It may not exist or you may not have access to it.", "model_unavailable"),
                             ("codex rc=1: The 'gpt-x' model is not supported when using Codex with a ChatGPT account.", "model_unavailable"),
                             ("claude rc=1, subtype=None, Not logged in · Please run /login", "not_logged_in"),
                             ("codex rc=1: 401 Unauthorized", "not_logged_in"),
                             ("claude rc=1: usage limit reached for this model", "model_call_failed"), ("claude rc=1: 알 수 없는 오류", "model_call_failed")):
            e = pr.call_error(detail, "claude", "opus-x")
            self.assertEqual(e.code, code, detail)
            self.assertIn(detail, e.detail)
        self.assertIn("settings.yaml", pr.call_error("model not found", "claude", "x").detail)

    def test_missing_cli(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(pr.SETTINGS, claude_command="no-such-claude-cli"):
            for fn in (pr.call_claude, pr.call_claude_bounded):
                with self.assertRaises(pr.StageError) as cm:
                    fn("p", d, Path(d) / "l", "opus", 5)
                self.assertEqual(cm.exception.code, "cli_missing")
                self.assertIn("claude_command", cm.exception.detail)

    def test_codex_log_with_spaces_in_path(self):
        """공백·한글이 든 설치 경로에서도 1단계가 실행한 명령과 폴더를 읽는다(못 읽으면 독립성 점검이 빈다)."""
        log = "model: m\nexec\n/bin/zsh -lc 'cat pages.txt' in /Users/홍 길동/논문 폴더/work\n"
        with mock.patch.object(pr, "run_cmd", return_value=(0, "", log)):
            r = pr.call_codex("/w", "p", "", "s", "o", "l", "m", "high", 5)
        self.assertEqual(r["commands"], [{"command": "/bin/zsh -lc 'cat pages.txt'", "cwd": "/Users/홍 길동/논문 폴더/work"}])

    def test_codex_log_on_windows(self):
        cmd = "powershell.exe -Command 'Get-Content pages.txt'"
        log = f"model: m\r\nexec\r\n{cmd} in C:\\Users\\홍 길동\\work\r\nexec\r\n{cmd} in \\\\?\\C:\\w\r\ntokens used\r\n1,234\r\n"
        with mock.patch.object(pr, "run_cmd", return_value=(0, "", log)), windows():
            r = pr.call_codex("/w", "p", "", "s", "o", "l", "m", "high", 5)
        self.assertEqual([c["cwd"] for c in r["commands"]], ["C:\\Users\\홍 길동\\work", "C:\\w"])
        self.assertEqual((r["tokens_used"], r["header"]["model"]), ("1,234", "m"))
        odd = "exec\n뭔가 다른 모양\n"
        with not_windows():
            self.assertEqual(pr.codex_commands(odd), [])
        with windows():                                                                 # 알아보지 못하면 폴더를 모르는 명령으로 남겨 검사에 걸리게
            self.assertEqual(pr.codex_commands(odd), [{"command": "(알아보지 못한 명령)", "cwd": ""}])

    def test_cli_version(self):
        self.assertTrue(po.cli_version(sys.executable).startswith("Python 3"))
        with mock.patch.object(po, "command_argv", return_value=[sys.executable, "-c", "import sys; sys.exit(3)"]), self.assertRaises(po.subprocess.CalledProcessError):
            po.cli_version("x")
        with mock.patch.object(po, "command_argv", return_value=[sys.executable, "-c", "import time; time.sleep(30)"]), self.assertRaises(po.subprocess.TimeoutExpired):
            po.cli_version("x", timeout=0.5)



@unittest.skipUnless(os.name == "nt", "실제 Windows 커널(정션·Job Object)에서만. 다른 OS에서는 위의 대역 시험이 같은 갈래를 본다")
class WindowsRealTests(Base):
    """대역 없이: 정션을 거쳐서는 쓰지 않고, Job은 손자까지 끝낸다(취소·시간 초과, 서버가 어떻게 끝나도)."""

    def test_writes_through_a_junction_or_outside_are_refused(self):
        import _winapi
        lib, out = self.dir / "library", self.dir / "밖"
        lib.mkdir()
        out.mkdir()
        (out / "note.txt").write_bytes(b"private original")
        _winapi.CreateJunction(str(out), str(lib / "notes"))
        self.assertTrue(po.is_link(lib / "notes"))
        self.assertEqual(po.find_link(lib), str(lib / "notes"))
        with mock.patch.object(po, "_ROOTS", {}):                           # 시험의 임시 폴더 전체 허용을 빼고 library만
            po.trust(lib)
            for fn in (lambda: po.write_text(lib / "notes" / "note.txt", "x"), lambda: po.open_text(lib / "notes" / "new.txt", "x"),
                       lambda: po.write_text(out / "note.txt", "x")):
                with self.assertRaises(OSError) as cm:
                    fn()
                self.assertEqual(cm.exception.errno, errno.ELOOP, cm.exception)
            po.write_text(lib / "ok.txt", "한글")
        self.assertEqual(((out / "note.txt").read_bytes(), sorted(p.name for p in out.iterdir())), (b"private original", ["note.txt"]))
        self.assertEqual((lib / "ok.txt").read_bytes(), "한글".encode("utf-8"))

    def test_job_ends_grandchildren(self):
        code = ("import subprocess, sys, time; c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
                "print(c.pid, flush=True); time.sleep(60)")
        for how in ("end_tree", "close"):
            with self.subTest(how=how):
                p = po.popen_tree([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
                self.addCleanup(p.stdout.close)
                self.addCleanup(lambda p=p: (po.end_tree(p), po.release_tree(p)))   # 중간에 실패해도 남기지 않는다(두 번 불러도 된다)
                line = p.stdout.readline()
                self.assertTrue(line.strip(), "자식 Python이 시작하지 못함")
                kid = int(line)
                self.assertIn(kid, p.tree_job.pids() or [])
                if how == "end_tree":
                    self.assertEqual(po.end_tree(p, grace=1), [])                # 취소·시간 초과
                po.release_tree(p)                                                # close: 서버가 끝날 때처럼 Job 손잡이만 닫는다
                p.wait(timeout=10)
                end = time.monotonic() + 10
                while win_alive(kid) and time.monotonic() < end:
                    time.sleep(0.1)
                self.assertFalse(win_alive(kid))

if __name__ == "__main__":
    unittest.main()
