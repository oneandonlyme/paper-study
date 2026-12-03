"""설치·실행 기록 한 파일(설치 폴더의 support-log.txt). 막혔을 때 README의 '자주 나는 문제' 절과 함께 열어 본다(어디로도 보내지 않는다).

허용한 것만 적는다: 시각, 단계(STEPS), 정해 둔 코드(CODES), 판 번호, 종료 코드, 부품 이름·판(requirements.lock.txt에 있는 것),
작업 종류·상태·실패 코드(정해 둔 것). 하위 프로그램이 찍은 글·예외 글·경로·파일 이름·주소·환경변수는 적지 않는다(화면에만 보인다)."""
import datetime
import platform
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT / "config"))
import paper_os  # noqa: E402

LOG = ROOT / "support-log.txt"
MAX_BYTES = 512 * 1024
VERSION = "2026.12.02"                                     # 이 배포본의 판
STEPS = ("install", "start")
CODES = {                                                  # 코드 → 뜻(받은 사람이 보낸 기록을 읽을 때)
    "BEGIN": "시작", "DONE": "끝남", "STOPPED": "꺼짐", "VENV_MADE": "가상환경을 만듦", "VENV_KEPT": "가상환경이 이미 있음", "PARTS_OK": "부품 설치됨",
    "LIBRARY_OK": "자료 폴더 준비됨", "CLI": "Claude Code·Codex 확인", "SKILLS": "스킬 연결", "LAST_JOB": "지난 작업", "JOBS_UNREADABLE": "작업 기록을 읽지 못함",
    "NO_PYTHON": "Python 3.14를 찾지 못함", "PYTHON_VERSION": "Python 판이 다름", "PYTHON_BITS": "64비트 Python이 아님", "WINDOWS_OLD": "Windows 판이 낮음",
    "PLACE_OUTSIDE_HOME": "설치·자료 폴더가 사용자 폴더 밖", "PLACE_ONEDRIVE": "OneDrive 안", "PLACE_LONG": "경로가 너무 긺", "PLACE_CHARS": "쓸 수 없는 글자",
    "LIBRARY_RELATIVE": "자료 폴더가 절대 경로가 아님", "LIBRARY_FILE": "자료 폴더 자리에 파일이 있음", "LINK": "링크·정션이 있음",
    "VENV_OTHER": ".venv가 다른 Python", "VENV_FAILED": "가상환경을 만들지 못함",
    "PIP_HASH": "부품 해시가 다름", "PIP_NO_MATCH": "맞는 부품 없음", "PIP_FAILED": "부품을 받지 못함(인터넷 등)", "PARTS_DLL": "Visual C++ 재배포 패키지 없음",
    "PARTS_BROKEN": "부품을 열지 못함", "SETTINGS": "자료 폴더·설정 문제", "LINUX_PARTS": "이 Linux에 맞는 PDF 부품 없음(musl·옛 glibc·CPU)",
    "DOCTOR": "환경 점검(paper-run doctor)",
    "E_PERMISSION": "예상 못 한 오류: 권한", "E_FILE": "예상 못 한 오류: 파일·폴더", "E_IMPORT": "예상 못 한 오류: 부품 불러오기",
    "E_VALUE": "예상 못 한 오류: 값", "E_OTHER": "예상 못 한 오류", "OTHER": "정해 두지 않은 값"}
OPS = ("explain", "translate", "resume")
STATUSES = ("queued", "running", "passed", "failed", "cancelled", "interrupted")
FAILURES = ("budget_exceeded", "cancelled", "check_failed", "cli_missing", "format_unrecognized", "independence", "input", "input_error", "integrity", "internal_error",
            "interrupted", "invalid_output", "limit_exceeded", "model_call_failed", "model_safety_stop", "model_timeout", "model_unavailable", "not_logged_in",
            "output_too_large", "runner_error", "server_stopped", "spawn_error", "timeout", "too_large", "tool_used", "usage_limit")
NUMBERS = re.compile(r"[0-9]{1,5}(?:\.[0-9]{1,5}){0,3}")
KEYS = ("program", "python", "machine", "windows", "macos", "claude", "codex", "exit", "part", "op", "status", "failure")


class Stop(Exception):
    """사용자가 고쳐야 하는 문제. 글은 화면에만, 코드는 기록에도 남긴다."""

    def __init__(self, code, text, **facts):
        super().__init__(text)
        self.code, self.facts = code, facts


def system():
    """판 번호만(컴퓨터 이름 등은 없음)."""
    v = {"program": VERSION, "python": platform.python_version(), "machine": platform.machine()}
    if hasattr(sys, "getwindowsversion"):
        w = sys.getwindowsversion()
        return v | {"windows": f"{w.major}.{w.minor}.{w.build}"}
    return v | {"macos": platform.mac_ver()[0]}


def parts():
    """고정 목록의 부품 {이름: 판}."""
    text = (ROOT / "requirements.lock.txt").read_text(encoding="utf-8")
    return dict(re.findall(r"^([A-Za-z0-9_.-]+)==([0-9][0-9A-Za-z.]*)", text, re.M))


def _allowed(key, value):
    if key == "part":
        return value in {f"{k}=={v}" for k, v in parts().items()}
    if key in ("op", "status", "failure"):
        return value in {"op": OPS, "status": STATUSES, "failure": FAILURES}[key]
    if key in ("python", "windows", "macos", "program", "claude", "codex"):
        return value in ("none", "failed", "unknown") or NUMBERS.fullmatch(value) is not None
    if key == "machine":
        return value in ("AMD64", "ARM64", "arm64", "x86_64")
    return key == "exit" and re.fullmatch(r"-?[0-9]{1,10}", value) is not None


def write(step, code, **facts):
    """한 줄: 시각 단계 코드 이름=값 …. 허용하지 않은 값은 OTHER로 바꾼다. 기록을 못 남겨도 설치·실행은 계속한다."""
    words = [step if step in STEPS else "OTHER", code if code in CODES else "OTHER"]
    try:
        words += [f"{k}={v}" if k in KEYS and _allowed(k, str(v)) else f"{k if k in KEYS else 'OTHER'}=OTHER" for k, v in facts.items() if v not in (None, "")]
        if paper_os.is_link(LOG):
            raise OSError("link")
        paper_os.trust(LOG.parent)
        if LOG.exists() and LOG.stat().st_size > MAX_BYTES:
            paper_os.write_bytes(LOG, LOG.read_bytes()[-MAX_BYTES // 2:])
        with paper_os.open_text(LOG, "a") as f:
            f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {' '.join(words)}\n")
    except (OSError, ValueError) as e:
        print(f"(기록 파일을 쓰지 못했습니다: {type(e).__name__}{'. 기록 파일 자리가 링크입니다' if str(e) == 'link' else ''})", file=sys.stderr)


def error(e, step):
    """예상하지 못한 오류: 종류만 정해 둔 코드로."""
    code = next((c for t, c in ((PermissionError, "E_PERMISSION"), (OSError, "E_FILE"), (ImportError, "E_IMPORT"), (ValueError, "E_VALUE")) if isinstance(e, t)), "E_OTHER")
    write(step, code)


def cli_number(text):
    """claude·codex --version의 첫 줄에서 판 번호만. 모르는 꼴이면 unknown."""
    m = re.fullmatch(r"(?:codex-cli )?([0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,5})(?: \(Claude Code\))?", (text or "").strip())
    return m.group(1) if m else "unknown"
