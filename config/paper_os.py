"""운영체제마다 다른 것을 모은 곳. paper-pipeline과 paper-workspace가 함께 쓴다(표준 라이브러리만).

macOS·Linux는 POSIX 호출을 그대로 쓰고, Windows는 같은 뜻의 구현을 쓴다.
  잠금            flock / msvcrt.locking(첫 바이트, 강제 잠금)
  하위 프로세스    새 세션(그룹 ID = PID) / Job Object(KILL_ON_JOB_CLOSE): 멈춘 채 만들어 Job에 넣고 풀어 준다. 이 프로세스가 어떻게
                  끝나든 Job 손잡이가 닫혀 자손까지 끝난다. 그래서 잠금을 하위 프로세스에 넘기지 않아도 "실행 중인 것이 남은 채 새 실행"이 없다.
  링크 거절        O_NOFOLLOW / 심볼릭 링크·정션 같은 이름 대리(name surrogate) 재분석 지점을 거절한다(OneDrive 자리 표시 파일은 이름 대리가
                  아니라서 받는다). 쓰기는 허용된 폴더(trust) 아래에서만: 부모 폴더의 손잡이를 쥔 채 그 최종 경로를 확인하고, 자르지 않고 연
                  파일의 최종 경로도 확인한 뒤에 쓴다. 확인할 수 없으면 거절한다. 남는 틈: 부모를 확인한 뒤 열기 전에 빈 폴더를 그 자리에서
                  정션으로 바꾸면 빈 파일이 다른 곳에 생길 수 있다(내용은 쓰지 않는다). 폴더 만들기·지우기와 하위 프로그램이 쓰는 파일은 확인하지 않는다.
  바꿔 쓰기        os.replace(Windows에서는 부모를 쥐고, 다른 프로그램이 잠깐 열고 있으면 다시 시도)
  새 이름 붙이기   os.link
  자원 제한        setrlimit / Job의 메모리·CPU 시간 제한
Windows 구현은 Windows에서 실행해 확인하지 못했다(단위 시험은 대역으로 한다)."""
import contextlib
import errno
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time

IS_WINDOWS = os.name == "nt"
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")
O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
CREATE_SUSPENDED, CREATE_NEW_PROCESS_GROUP, CTRL_BREAK_EVENT = 0x4, 0x200, 1
NAME_SURROGATE = 0x20000000                                # 다른 이름을 가리키는 재분석 지점(심볼릭 링크·정션)의 표시 비트
REPLACE_TRIES, REPLACE_WAIT = 20, 0.1
NAME_MAX = 50                                              # Windows에서 파일·폴더 이름으로 쓰는 citekey의 최대 글자(경로 전체 260자)
RESERVED_RE = re.compile(r"(?:con|prn|aux|nul|com[\d¹²³]|lpt[\d¹²³])(?:\..*)?", re.I)          # Windows 예약 이름
NAME_RE = re.compile(r"[0-9A-Za-z가-힣][0-9A-Za-z가-힣_.-]*")
CMD_UNSAFE = set('"&|<>^%!\r\n\0')                         # .cmd·.bat는 cmd.exe가 인자를 다시 읽는다


# ── 파일 ──

def _surrogate(st):
    return bool(getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                and getattr(st, "st_reparse_tag", 0) & NAME_SURROGATE)


def is_link(path):
    """심볼릭 링크(Windows는 정션 포함)인가. 없는 이름은 False."""
    try:
        st = os.lstat(path)
    except (FileNotFoundError, NotADirectoryError, ValueError):
        return False
    except OSError:
        return IS_WINDOWS                                  # 알 수 없으면 Windows에서는 링크로 본다(거절)
    return stat.S_ISLNK(st.st_mode) or (IS_WINDOWS and _surrogate(st))


def find_link(*folders):
    """folders와 그 바로 아래 항목 가운데 링크(정션 포함)인 첫 경로. 없으면 None."""
    for d in folders:
        if is_link(d):
            return d
        try:
            names = os.listdir(d)
        except (FileNotFoundError, NotADirectoryError):
            continue
        for n in names:
            if is_link(os.path.join(d, n)):
                return os.path.join(d, n)
    return None


_ROOTS = {}                                                # Windows: 허용된 폴더(적힌 절대 경로) → 그 폴더의 최종 경로


def trust(folder):
    """이 폴더 아래에 쓰는 것을 허용한다(Windows에서만 뜻이 있다). 폴더는 이미 있어야 한다. 이미 허용된 폴더 아래면 그 확인을 그대로 쓴다."""
    if IS_WINDOWS and _expected(os.path.join(folder, "x")) is None:
        h = _dir_handle(folder)
        try:
            final = _final_path(h)
            for name in (os.path.abspath(folder), final):  # 8.3 이름(HONGGI~1)으로 적힌 폴더를 나중에 긴 이름으로 불러도 같은 곳으로 안다
                _ROOTS[os.path.normcase(name)] = final
        finally:
            _close_handle(h)


def _expected(path):
    """path가 실제로 있어야 할 최종 경로(가장 가까운 허용된 폴더 기준). 허용된 폴더 아래가 아니면 None."""
    path = cur = os.path.abspath(path)
    while cur != os.path.dirname(cur):
        cur = os.path.dirname(cur)
        if os.path.normcase(cur) in _ROOTS:
            return _ROOTS[os.path.normcase(cur)] + path[len(cur):]
    return None


def _refuse(why, path):
    return OSError(errno.ELOOP, why, str(path))


def _same(a, b):
    return os.path.normcase(a) == os.path.normcase(b)


@contextlib.contextmanager
def _parent_held(path):
    """Windows: 부모 폴더가 있어야 할 곳에 있는지 확인하고, 쓰는 동안 다른 프로그램이 옮기거나 지우지 못하게 쥔다 → path의 최종 경로."""
    want = _expected(path)
    if want is None:
        raise _refuse("허용된 폴더 밖에는 쓰지 않는다", path)
    h = _dir_handle(os.path.dirname(os.path.abspath(path)))
    try:
        if not _same(_final_path(h), os.path.dirname(want)):
            raise _refuse("폴더가 다른 곳을 가리킨다", path)
        yield want
    finally:
        _close_handle(h)


def open_nofollow(path, flags, mode=0o600, dir_fd=None):
    """마지막 요소가 링크면 따라가지 않고 OSError(ELOOP). 바이너리로 연다. Windows에서 쓰기는 최종 경로를 확인한 뒤에만(모듈 설명)."""
    if not IS_WINDOWS:
        return os.open(path, flags | os.O_NOFOLLOW, mode, dir_fd=dir_fd)
    if _expected(path) is None and not flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
        return _open_checked(path, flags, mode, None)
    with _parent_held(path) as want:
        return _open_checked(path, flags, mode, want)


def _open_checked(path, flags, mode, want):
    if is_link(path):
        raise _refuse("링크는 열지 않는다", path)
    fd = os.open(path, (flags & ~os.O_TRUNC) | os.O_BINARY | os.O_NOINHERIT, mode)
    try:
        st, now = os.fstat(fd), os.lstat(path)
        if _surrogate(now) or stat.S_ISLNK(now.st_mode) or (stat.S_ISREG(st.st_mode) and not os.path.samestat(st, now)):
            raise _refuse("링크는 열지 않는다", path)
        if want is not None and not _same(_final_path(_fd_handle(fd)), want):
            raise _refuse("파일이 다른 곳에 있다", path)
        if flags & os.O_TRUNC:
            os.ftruncate(fd, 0)
    except BaseException:
        os.close(fd)
        raise
    return fd


def write_bytes(path, data):
    """파일 전체를 data로(있으면 바꿔 쓴다)."""
    if not IS_WINDOWS:
        with open(path, "wb") as f:
            f.write(data)
        return
    with os.fdopen(open_nofollow(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o666), "wb") as f:
        f.write(data)


def write_text(path, text):
    write_bytes(path, text.encode("utf-8"))


def open_text(path, mode):
    """UTF-8 글 파일을 쓰려고 연다. mode: "x"(새 파일만) | "a"(덧붙이기)."""
    if not IS_WINDOWS:
        return open(path, mode, encoding="utf-8", newline="\n")
    flags = os.O_WRONLY | os.O_CREAT | (os.O_EXCL if mode == "x" else os.O_APPEND)
    return os.fdopen(open_nofollow(path, flags, 0o666), "w" if mode == "x" else "a", encoding="utf-8", newline="\n")


def replace(src, dst):
    """os.replace. Windows에서는 두 폴더를 확인해 쥐고, 백신·동기화 프로그램이 잠깐 잡고 있으면 다시 시도한다."""
    if not IS_WINDOWS:
        return os.replace(src, dst)
    with _parent_held(src), _parent_held(dst):
        for n in range(REPLACE_TRIES):
            try:
                return os.replace(src, dst)
            except PermissionError:
                if n == REPLACE_TRIES - 1:
                    raise
                time.sleep(REPLACE_WAIT)


def link_new(src, dst):
    """src를 dst라는 새 이름으로도 둔다(있으면 FileExistsError, 덮어쓰지 않음). src는 그대로다."""
    if not IS_WINDOWS:
        return os.link(src, dst, follow_symlinks=False)
    with _parent_held(src), _parent_held(dst):
        os.link(src, dst)


def name_problem(name):
    """Windows에서 폴더·파일 이름으로 쓸 수 없는 citekey면 그 이유(한국어). 쓸 수 있거나 Windows가 아니면 None."""
    if not IS_WINDOWS:
        return None
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        return "영문·숫자·한글로 시작하고 영문·숫자·한글·_ . -만 쓸 수 있다"
    if len(name) > NAME_MAX:
        return f"{len(name)}자라 너무 길다(최대 {NAME_MAX}자)"
    if name.endswith(".") or RESERVED_RE.fullmatch(name):
        return "Windows가 쓰는 예약 이름이거나 점으로 끝난다"
    return None


def lock(fd, blocking=False):
    """파일 전체의 독점 잠금. 못 얻으면 OSError. 파일을 닫으면 풀린다."""
    if not IS_WINDOWS:
        import fcntl
        return fcntl.flock(fd, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
    import msvcrt
    while True:
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            return msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as e:
            if e.errno not in (errno.EACCES, errno.EDEADLK):    # 다른 쪽이 잡고 있을 때의 값(그 밖은 진짜 오류)
                raise
            if not blocking:
                raise BlockingIOError(errno.EAGAIN, "다른 프로세스가 잠금을 쓰는 중") from e
            time.sleep(0.1)


def utf8_stdio():
    """표준 입출력을 UTF-8로(Windows의 기본은 cp949 등). 하위 Python에도 물려준다."""
    if IS_WINDOWS:
        os.environ["PYTHONUTF8"] = "1"
        for s in (sys.stdin, sys.stdout, sys.stderr):
            if s is not None and hasattr(s, "reconfigure"):
                s.reconfigure(encoding="utf-8", errors="replace" if s is not sys.stdin else None)


# ── 명령 ──

def command_argv(argv):
    """실행할 argv. Windows에서는 실행 파일을 PATH에서 절대 경로로 찾고(지금 폴더는 보지 않는다), .cmd·.bat면 cmd.exe가 뜻을 바꿀 글자가
    든 인자를 거절한다(ValueError). 셸을 거치지 않는다."""
    if not IS_WINDOWS:
        return list(argv)
    os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"
    exe = shutil.which(argv[0])
    if not exe:
        raise FileNotFoundError(errno.ENOENT, "실행 파일 없음", argv[0])
    exe = os.path.abspath(exe)
    if exe.lower().endswith((".cmd", ".bat")):
        bad = [a for a in (exe, *argv[1:]) if CMD_UNSAFE & set(a)]
        if bad:
            raise ValueError(f"{os.path.basename(exe)}에 넘길 수 없는 글자(& % ^ 등)가 든 값: {bad[0][:120]!r}. 설치 폴더 이름에서 그 글자를 빼거나 "
                             ".exe로 설치된 프로그램을 쓴다(settings.yaml에 절대 경로)")
    return [exe, *argv[1:]]


def cli_version(command, timeout=60, env=None, args=("--version",)):
    """<명령> --version이 찍은 글. 실패하면 OSError·ValueError·subprocess.SubprocessError. 파이프를 쓰지 않아 자손이 남아도 시간 제한에서 끝난다.
    env: 하위 프로세스 환경(agy의 자동 업데이트 끔). 없으면 지금 환경. args: 명령 뒤 인자(agy만 --log-file을 앞에 둔다. 나머지는 기본값)."""
    with tempfile.TemporaryFile() as out:
        r = subprocess.run(command_argv([command, *args]), stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL, timeout=timeout,
                           env=env)
        if r.returncode != 0:
            raise subprocess.CalledProcessError(r.returncode, command)
        out.seek(0)
        return out.read(4096).decode("utf-8", "replace").strip()


# ── 하위 프로세스와 자손 ──

_CLOSE = threading.Lock()


class Job:
    """Windows Job Object. 닫히면(이 프로세스가 끝나도) 안의 프로세스가 모두 끝난다."""

    def __init__(self, memory=None, cpu_seconds=None):
        self._k, self._types = _kernel32()
        self.handle = self._k.CreateJobObjectW(None, None)
        if not self.handle:
            raise _winerror("CreateJobObject")
        info = self._types["extended"]()
        info.Basic.LimitFlags = 0x2000                     # KILL_ON_JOB_CLOSE
        if memory:
            info.Basic.LimitFlags |= 0x100                 # PROCESS_MEMORY
            info.ProcessMemoryLimit = memory
        if cpu_seconds:
            info.Basic.LimitFlags |= 0x2                   # PROCESS_TIME(100나노초)
            info.Basic.PerProcessUserTimeLimit = int(cpu_seconds * 10_000_000)
        if not self._k.SetInformationJobObject(self.handle, 9, self._types["byref"](info), self._types["sizeof"](info)):
            err = _winerror("SetInformationJobObject")
            self.close()
            raise err

    def assign(self, process_handle):
        if not self._k.AssignProcessToJobObject(self.handle, int(process_handle)):
            raise _winerror("AssignProcessToJobObject")

    def pids(self):
        """안에 살아 있는 프로세스 번호 목록. 물어볼 수 없으면 None."""
        info = self._types["pids"]()
        if not self.handle or not self._k.QueryInformationJobObject(self.handle, 3, self._types["byref"](info),
                                                                    self._types["sizeof"](info), None):
            return None
        return [int(info.ids[i]) for i in range(info.listed)]

    def terminate(self, wait=5.0):
        """모두 끝내고 wait초까지 사라지는지 본다 → 남은 번호 목록(물어볼 수 없으면 None)."""
        if self.handle:
            self._k.TerminateJobObject(self.handle, 1)
        end = time.monotonic() + wait
        left = self.pids()
        while left and time.monotonic() < end:
            time.sleep(0.1)
            left = self.pids()
        return left

    def close(self):
        with _CLOSE:                                       # 두 스레드가 함께 닫아도 한 번만(닫힌 번호는 다른 것이 다시 쓴다)
            handle, self.handle = self.handle, None
        if handle:
            self._k.CloseHandle(handle)


def _winerror(what):
    import ctypes
    code = ctypes.get_last_error()
    return OSError(None, f"Windows 호출 {what} 실패({code})", None, code)


_KERNEL = None


def _kernel32():
    global _KERNEL
    if _KERNEL is None:
        import ctypes
        from ctypes import wintypes as w

        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                        ("LimitFlags", w.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t),
                        ("ActiveProcessLimit", w.DWORD), ("Affinity", ctypes.c_size_t), ("PriorityClass", w.DWORD),
                        ("SchedulingClass", w.DWORD)]

        class Extended(ctypes.Structure):
            _fields_ = [("Basic", Basic), ("Io", ctypes.c_ulonglong * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        class Pids(ctypes.Structure):
            _fields_ = [("assigned", w.DWORD), ("listed", w.DWORD), ("ids", ctypes.c_size_t * 1024)]

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        for name, res, args in (("CreateJobObjectW", w.HANDLE, (ctypes.c_void_p, w.LPCWSTR)),
                                ("SetInformationJobObject", w.BOOL, (w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD)),
                                ("AssignProcessToJobObject", w.BOOL, (w.HANDLE, w.HANDLE)),
                                ("QueryInformationJobObject", w.BOOL, (w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, ctypes.c_void_p)),
                                ("TerminateJobObject", w.BOOL, (w.HANDLE, w.UINT)), ("CloseHandle", w.BOOL, (w.HANDLE,)),
                                ("GetCurrentProcess", w.HANDLE, ())):
            fn = getattr(k, name)
            fn.restype, fn.argtypes = res, args
        _KERNEL = (k, {"extended": Extended, "pids": Pids, "byref": ctypes.byref, "sizeof": ctypes.sizeof})
    return _KERNEL


def _file_api():
    """CreateFileW·GetFinalPathNameByHandleW·CloseHandle."""
    import ctypes
    from ctypes import wintypes as w
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    for name, res, args in (("CreateFileW", w.HANDLE, (w.LPCWSTR, w.DWORD, w.DWORD, ctypes.c_void_p, w.DWORD, w.DWORD, w.HANDLE)),
                            ("GetFinalPathNameByHandleW", w.DWORD, (w.HANDLE, w.LPWSTR, w.DWORD, w.DWORD)), ("CloseHandle", w.BOOL, (w.HANDLE,))):
        fn = getattr(k, name)
        fn.restype, fn.argtypes = res, args
    return k


def _dir_handle(path):
    """폴더 손잡이. 삭제 공유를 주지 않아 쥐고 있는 동안 다른 프로그램이 이 폴더를 옮기거나 지우지 못한다. 정션이면 가리키는 폴더가 열린다."""
    import ctypes
    k = _file_api()
    for n in range(REPLACE_TRIES):
        h = k.CreateFileW(os.path.abspath(path), 0x1, 0x3, None, 3, 0x02000000, None)     # LIST_DIRECTORY, 읽기·쓰기 공유, 있는 것만, BACKUP_SEMANTICS
        if h is not None and h != ctypes.c_void_p(-1).value:
            return h
        if ctypes.get_last_error() != 32 or n == REPLACE_TRIES - 1:                       # 32: 다른 프로그램이 잠깐 쓰는 중
            raise _winerror("CreateFile")
        time.sleep(REPLACE_WAIT)


def _final_path(handle):
    """손잡이가 가리키는 것의 최종 경로(드라이브 글자, 링크를 다 따라간 것)."""
    import ctypes
    k = _file_api()
    size = 1024
    for _ in range(2):
        buf = ctypes.create_unicode_buffer(size)
        n = k.GetFinalPathNameByHandleW(handle, buf, size, 0)
        if not n:
            raise _winerror("GetFinalPathNameByHandle")
        if n < size:
            break
        size = n + 1
    else:
        raise OSError(errno.ENAMETOOLONG, "최종 경로를 읽지 못했다")
    path = buf.value
    return "\\\\" + path[8:] if path.startswith("\\\\?\\UNC\\") else path.removeprefix("\\\\?\\")


def _close_handle(handle):
    _file_api().CloseHandle(handle)


def _fd_handle(fd):
    import msvcrt
    return msvcrt.get_osfhandle(fd)


def _resume(process_handle):
    """멈춘 채 만든 프로세스를 푼다."""
    import ctypes
    from ctypes import wintypes as w
    fn = ctypes.WinDLL("ntdll").NtResumeProcess
    fn.restype, fn.argtypes = ctypes.c_long, (w.HANDLE,)
    code = fn(int(process_handle))
    if code != 0:
        raise OSError(f"NtResumeProcess 실패({code & 0xFFFFFFFF:#x})")


def popen_tree(argv, popen=None, keep_fds=(), **kw):
    """자손까지 한 덩어리로 끝낼 수 있게 띄운다. Windows에서는 돌려준 것의 tree_job이 Job이다(keep_fds는 쓰지 않는다: 모듈 설명)."""
    popen = popen or subprocess.Popen
    if not IS_WINDOWS:
        return popen(argv, pass_fds=tuple(keep_fds), start_new_session=True, **kw)
    job = Job()
    try:
        p = popen(argv, creationflags=CREATE_NEW_PROCESS_GROUP | CREATE_SUSPENDED, **kw)
    except BaseException:
        job.close()
        raise
    try:
        job.assign(p._handle)
        _resume(p._handle)
    except BaseException:
        p.kill()
        p.wait()
        job.close()
        raise
    p.tree_job = job
    return p


HELD = {}                                                  # 끝내지 못하고 남은 Job(PID → Job): 손잡이를 쥐고 있어야 다시 물어볼 수 있다


def end_tree(p, grace=0.0):
    """Windows: CTRL_BREAK → grace초 기다림 → Job 전체 종료. → 남은 번호 목록(모르면 None)."""
    job = getattr(p, "tree_job", None)
    if grace and p.poll() is None:
        try:
            os.kill(p.pid, CTRL_BREAK_EVENT)               # signal.CTRL_BREAK_EVENT와 같은 값
            p.wait(timeout=grace)
        except (OSError, subprocess.TimeoutExpired):
            pass
    left = job.terminate() if job else None
    try:
        if job is None:
            p.kill()
        p.wait(timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        left = None
    if job is not None:
        if left:
            HELD[p.pid] = job
        else:
            job.close()
    return left


def release_tree(p):
    """끝난 p의 Job을 닫는다(남은 자손이 있으면 함께 끝난다). 끝내지 못해 쥐고 있는 것(HELD)은 그대로 둔다."""
    job = getattr(p, "tree_job", None)
    if job is not None and HELD.get(p.pid) is not job:
        job.close()


def on_stop_signal(handler):
    """끝내라는 신호(SIGTERM, Windows는 CTRL_BREAK도)에 handler를 건다."""
    signal.signal(signal.SIGTERM, handler)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, handler)


_SELF_JOB = None


def limit_self(memory, cpu_seconds):
    """Windows: 이 프로세스의 메모리·CPU 시간을 커널이 제한하게 한다."""
    global _SELF_JOB
    job = Job(memory, cpu_seconds)
    job.assign(job._k.GetCurrentProcess())
    _SELF_JOB = job                                        # 끝날 때까지 쥔다(닫으면 이 프로세스도 끝난다)
