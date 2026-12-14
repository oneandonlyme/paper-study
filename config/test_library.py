"""시험용: import하면 자료 폴더를 빈 임시 폴더로 바꾸고(사용자의 자료를 읽거나 쓰지 않는다) PATH에서 진짜 claude·codex·agy를 뺀다(모델을 부르지 않게. 같은 폴더의 node 등은 남긴다).
시험은 코드보다 이것을 먼저 import한다."""
import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

LIBRARY = Path(tempfile.mkdtemp(prefix="paper-study-test-")).resolve()
atexit.register(shutil.rmtree, LIBRARY, ignore_errors=True)
for name in ("papers", "records/runs", "results/runs", "notes", "web", "config"):
    (LIBRARY / name).mkdir(parents=True)
for name in ("settings.yaml", "research.md", "codebook.md", "venues.yaml", "assistants.yaml"):   # setup/install.py SETTINGS_FILES와 같다
    shutil.copy(Path(__file__).resolve().parent / "examples" / name, LIBRARY / "config")     # 선택 기능(curriculum·sources)은 복사하지 않는다 = 기본 꺼짐
os.environ["PAPER_STUDY_LIBRARY"] = str(LIBRARY)
if os.name == "nt":
    # 제품은 import할 때 자기가 쓰는 폴더만 허용한다(paper_paths → paper_os.trust). 시험은 쓰는 자리를 임시 폴더로 바꿔 끼우므로
    # 임시 폴더를 허용한다(8.3 짧은 이름·긴 이름 둘 다 등록됨). 허용 밖 거절을 보는 시험은 paper_os._ROOTS를 비우고 따로 본다.
    import paper_os
    paper_os.trust(tempfile.gettempdir())
    # 제품의 실행기(.bat의 PYTHONUTF8·-X utf8)와 서버(server.main → utf8_stdio)처럼, 시험이 띄우는 하위 Python(가짜 paper_run 등)도 UTF-8로
    os.environ["PYTHONUTF8"] = "1"
AI_CLIS = ("claude", "codex", "agy")


def without_ai(d):
    """d에서 claude·codex·agy만 뺀 대역 폴더(링크). 같은 폴더의 node 등은 그대로 찾는다(nvm bin에 함께 있다)."""
    s = tempfile.mkdtemp(prefix="paper-study-test-bin-")
    atexit.register(shutil.rmtree, s, ignore_errors=True)
    if os.name == "nt":
        return s    # Windows는 예전처럼 통째로 뺀다: npm.cmd 같은 것은 자기 폴더 기준으로 돌아 링크하면 깨지고, node는 보통 다른 폴더에 있다
    try:
        d = os.path.abspath(d)                                  # 상대 PATH 칸도 링크가 대역 폴더 기준으로 풀리지 않게
        names = os.listdir(d)
    except OSError:
        return s                                                # 못 읽으면 예전처럼 통째로 뺀 것과 같다
    for name in names:
        if os.path.splitext(name)[0].lower() not in AI_CLIS:    # claude.ps1처럼 다른 확장자도 뺀다
            try:
                os.symlink(os.path.join(d, name), os.path.join(s, name))
            except OSError:
                pass                                            # 링크하지 못한 명령만 빠진다(예전처럼)
    return s


os.environ["PATH"] = os.pathsep.join(
    without_ai(d) if any(os.path.lexists(os.path.join(d, n + x)) for n in AI_CLIS for x in ("", ".exe", ".cmd", ".bat", ".com")) else d
    for d in os.environ.get("PATH", os.defpath).split(os.pathsep))


def real_path(fd):
    """Windows GetFinalPathNameByHandle의 대역: 연 것의 실제 경로."""
    if sys.platform == "darwin":
        import fcntl
        return os.fsdecode(fcntl.fcntl(fd, fcntl.F_GETPATH, b"\0" * 1024).split(b"\0")[0])
    return os.readlink(f"/proc/self/fd/{fd}")


# paper_os의 Windows 손잡이 함수 대역(Windows에서 시험하면 진짜를 쓴다)
HANDLES = {} if os.name == "nt" else {"_dir_handle": lambda p: os.open(p, os.O_RDONLY), "_close_handle": os.close, "_fd_handle": lambda fd: fd, "_final_path": real_path}


def win_alive(pid):
    """Windows: pid가 아직 끝나지 않았는가. os.kill(pid, 0)은 Windows에서 CTRL_C 보내기라 쓰지 않는다."""
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype, k.OpenProcess.argtypes = ctypes.c_void_p, (ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32)
    k.WaitForSingleObject.restype, k.WaitForSingleObject.argtypes = ctypes.c_uint32, (ctypes.c_void_p, ctypes.c_uint32)
    k.CloseHandle.argtypes = (ctypes.c_void_p,)
    h = k.OpenProcess(0x00100000, False, pid)                  # SYNCHRONIZE
    if not h:
        return ctypes.get_last_error() != 87                    # 87(잘못된 매개변수) = 그런 프로세스 없음. 그 밖(권한 등)은 살아 있다고 본다
    try:
        return k.WaitForSingleObject(h, 0) == 0x102             # WAIT_TIMEOUT = 아직 돈다
    finally:
        k.CloseHandle(h)
