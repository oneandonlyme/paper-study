"""시험용 임시 작업공간(사용자의 자료를 건드리지 않는다)."""
import json
import os
import signal
import stat
import sys
import tempfile
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(PROJECT.parent / "config"))
import test_library  # noqa: E402,F401  자료 폴더를 임시 폴더로 바꾼다(app보다 먼저)

from app.config import Settings, Source  # noqa: E402
from pdfgen import make_pdf  # noqa: E402

NOTE_BODY = """# {title}

> [!info] 자동 해설(scripts/paper_run.py explain). 점검 안내문.

## 1. 기본정보

- 제목은 "{title}"이다 [사실-p.1].
- 한 줄 요지는 시험이다 [해석].

## 2. 연구 배경

배경 문장이다 [사실-p.2]. 해석 문장이다 [해석].

## 3. 이론적 배경·용어

- **용어**: 일반 지식이다 [배경]

## 4. 방법

손실은 $L = x^2$이다 [사실-p.1].

$$
E = mc^2
$$

## 5. 결과

| 항목 | 값 | 태그 |
|---|---|---|
| 정확도 | 90% | [사실-p.2] |

## 6. 핵심 발견

발견이다 [해석].

## 7. 한계

### 저자가 인정한 한계
없다 [해석].

### AI가 본 한계
- 한계다 [해석]

## 8. 내 연구와의 연결

- 연결이다 [해석]

## 나의 메모
"""


def note_text(citekey, run_id, pdf_rel, pages=2, title="Test Paper", check="passed"):
    # pdf는 제품(paper_run)처럼 JSON 따옴표로: Windows 경로의 \가 YAML 이스케이프로 읽히지 않게
    fm = ["---", "type: source", "kind: paper-explain", f'citekey: "{citekey}"', f'title: "{title}"',
          f"pdf: {json.dumps(pdf_rel, ensure_ascii=False)}", f"pages: {pages}", "agent: claude", 'model: "claude-opus-5-5"', 'created: "2026-11-25"',
          f'source_run: "{run_id}"', f"check: {check}", "status: draft", "---", ""]
    return "\n".join(fm) + NOTE_BODY.format(title=title)


class Env:
    """임시 자료 폴더 모양: papers, records, results/runs, web."""

    def __init__(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self.ws = self.root / "library"
        self.papers = self.ws / "papers"
        self.pipeline = self.root / "paper-pipeline"
        self.records = self.ws / "records"
        self.runs = self.records / "runs"
        self.out = self.ws / "results" / "runs"
        self.data = self.ws / "web"
        for d in (self.papers, self.runs, self.out, self.data):
            d.mkdir(parents=True)
        self.write_registry([])

    def cleanup(self):
        self._tmp.cleanup()

    def settings(self, **kw):
        base = dict(workspace=self.ws, pipeline_root=self.pipeline, pipeline_python=Path("/usr/bin/false"),
                    papers_dir=self.papers, data_dir=self.data,
                    sources=(Source("pipeline", self.runs, self.out),))
        base.update(kw)
        return Settings(**base)

    def write_registry(self, papers):
        p = self.records / "registry.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"generated_at": "2026-11-18", "count": len(papers), "papers": papers},
                                ensure_ascii=False), encoding="utf-8")

    def add_pdf(self, citekey, pages=2, folder=None):
        folder = Path(folder) if folder else self.papers
        folder.mkdir(parents=True, exist_ok=True)
        p = folder / f"{citekey}.pdf"
        p.write_bytes(make_pdf([[f"{citekey} page {i}"] for i in range(1, pages + 1)]))
        return p

    def add_run(self, run_id, citekey, command="explain", status="passed", note=True, failure=None, pdf=None,
                created=None, check="passed", current=None):
        d = self.runs / run_id
        d.mkdir(parents=True)
        pdf = Path(pdf) if pdf else self.papers / f"{citekey}.pdf"
        pdf_rel = pdf.relative_to(self.ws).as_posix() if pdf.is_relative_to(self.ws) else str(pdf)      # 제품 paper_run.rel()과 같은 꼴
        result = None
        if status in ("passed", "verified", "needs-fix"):
            result = {"status": status, "check": check if command == "explain" else None, "model": "claude-opus-5-5"}
        state = {"run_id": run_id, "command": command, "citekey": citekey, "status": status, "current": current,
                 "created": created or f"{run_id[:4]}-{run_id[4:6]}-{run_id[6:8]}T{run_id[9:11]}:{run_id[11:13]}:00",
                 "updated": None, "input": {"pdf": str(pdf), "pdf_rel": pdf_rel}, "result": result, "failure": failure,
                 "stages": {}}
        (d / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        if note:
            o = self.out / run_id
            o.mkdir(parents=True)
            name = f"{citekey}-explain.md" if command == "explain" else f"{citekey}.md"
            text = note_text(citekey, run_id, pdf_rel) if command == "explain" else \
                f'---\ntype: source\npipeline: verified\ncitekey: "{citekey}"\ntitle: "Verified {citekey}"\n---\n\n# x\n'
            (o / name).write_text(text, encoding="utf-8")
        return d


KILL = getattr(signal, "SIGKILL", signal.SIGTERM)          # 시험 뒤 정리용(Windows의 os.kill(pid, SIGTERM)은 TerminateProcess)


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


def assert_mode(case, path, want):
    """권한 비트 확인. Windows에는 POSIX 권한 비트가 없어(읽기 전용 표시만) 건너뛴다."""
    if sys.platform != "win32":
        case.assertEqual(stat.S_IMODE(os.stat(path).st_mode), want, path)


def tracked(kids):
    """취소 기록 processes.tracked의 기대값. Windows는 Job이 자손을 한꺼번에 끝내므로 따로 세지 않는다(jobs._terminate)."""
    return [] if sys.platform == "win32" else sorted(kids)


def wait_for(cond, timeout=5.0, step=0.02):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(step)
    return cond()
