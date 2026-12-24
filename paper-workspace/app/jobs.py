"""해설 생성 작업 실행기. paper_run explain을 하위 프로세스로 한 번에 1개만 돌린다.

- 명령: <paper-pipeline 가상환경 python> <paper-pipeline>/scripts/paper_run.py explain [--citekey <ck>] -- <citekey|PDF 절대 경로>
  (paper-pipeline의 파일은 고치지 않는다. 결과 run·노트는 paper_run이 자기 규칙대로 쓴다)
- 상태: queued(대기) → running(실행 중) → passed(통과) | failed(실패: 사유) | interrupted(중단) | cancelled(취소)
- 취소: 대기 작업은 바로 cancelled. 실행 중 작업은 cancel_requested를 표시하고 실행 스레드가 paper_run 프로세스
  트리를 끝낸다: paper_run은 새 세션(start_new_session)으로 띄워 그룹 ID = PID이고, 취소 때 자손 목록을 먼저 기억한 뒤
  SIGTERM(paper_run이 Claude 호출을 끊고 run을 interrupted로 기록) → 30초 안에 안 끝나면 그룹 SIGKILL → 그룹에 남은 것과
  기억한 자손(그룹을 벗어난 것 포함)을 SIGTERM → SIGKILL(app/proctree.py). 작업은 cancelled, run은 paper_run 기록대로
  interrupted로 남는다. 작업 기록 processes에 찾은·남은 PID를 적는다(남은 것이 있으면 경고).
- 실행 중 진행: records/runs/<시각>-<ck>-explain/state.json을 읽어 단계(extract·explain·finalize)와 시도 횟수를 보여 준다(읽기만).
- 결과 판정: paper_run 표준 출력 JSON(종료 코드 0 passed, 2 failed·interrupted). JSON이 없으면(입력 오류 등, 종료 코드 1)
  표준 오류 마지막 줄을 사유로 남긴다.
- 기록: web/jobs/jobs.json(작업 목록), web/jobs/<id>.stdout.txt·.stderr.txt. 서버를 다시 켜면 대기·실행 중이던 작업은
  interrupted로 바꾼다(대기 작업을 저절로 다시 돌리지 않는다. 비용이 드는 호출이라 사용자가 다시 넣는다).
- 실행기 잠금: web/jobs/runner.lock(flock). 서버를 둘 켜면 두 번째는 실행기 없이(목록·보기만) 뜬다. 한 번에 1건 규칙과
  jobs.json을 지키기 위해서다. 잠금 fd를 paper_run 하위 프로세스에도 넘겨(pass_fds) 잠금의 수명을 "서버 또는 실행 중인
  paper_run 중 오래 사는 쪽"으로 둔다. 서버가 강제 종료(SIGKILL)돼 paper_run만 남아도 새 서버는 잠금을 얻지 못해 새 실행을
  시작하지 않고, 그 paper_run이 끝나면 잠금을 얻는다.
- 다시 켤 때 남은 running 작업은 run-id의 state.json으로 실제 결과(passed·failed·interrupted)를 맞춘다. 알 수 없으면 interrupted.
- 업로드 PDF: web/uploads/<citekey>.pdf(같은 이름의 다른 파일이 있으면 -2, -3 …, 덮어쓰지 않음). papers에는 쓰지 않는다.
  접수 전에 citekey를 검사한다(app/citekeys.py check: 형식, papers·등록부·다른 업로드와 겹침이면 409).
  화면은 먼저 /api/citekey/suggest로 제안을 받아 사용자가 고친 뒤 올린다.
- 안전 장치:
  사용자가 적은 citekey는 catalog.normalize_citekey(NFC·공백)만 하고 catalog.valid_citekey로 검사한다. 어긋나면 거절하고
     자르거나 바꾸지 않는다(검사·확정·저장·실행이 같은 값). 파일 이름에서 만든 기본값만 sanitize_citekey가 한도 안으로 줄인다.
  data·jobs·uploads 폴더가 심볼릭 링크면 거절. 기록·로그·업로드 파일은 O_NOFOLLOW로 열고, 업로드는 O_EXCL로 새 파일만.
     등록 PDF로 접수할 때도 링크가 아니고 허용 폴더(catalog.is_allowed_pdf) 안인지 확인한다.
  paper_run을 띄운 직후 리더 신원(PID·시작 시각·명령)을 기록하고, 끝낼 때 신원이 맞는 것만 신호를 보낸다
     (app/proctree.py). ps 실패·남은 프로세스·신원 불일치가 있으면 hold를 걸어 다음 작업을 시작하지 않고, 5초마다 다시 확인해
     기록한 신원의 프로세스가 모두 사라졌을 때 푼다. 상태는 /api/jobs hold.
  취소된 작업 메시지에 경과 시간과 "비용 미확인"을 적는다(paper_run 회차 기록에도 cost_unknown).
- 노트 폴더 내보내기: paper_run explain이 통과하면 스스로 내보낸다(결과는 표준 출력 export → 작업 기록 export). 이미 끝난 run은
  export_run()이 `paper_run.py export <run-id>`를 부른다. 이 서버는 노트 폴더에 직접 쓰지 않는다.
- 번역: 작업 op = explain(기본, 이전 기록은 op 없음) | translate | resume. 같은 실행기(한 번에 1건, 취소·보류 같음)로
  `paper_run.py translate [--citekey <ck>] [--runs-dir D --out-dir D] -- <citekey|PDF>`, 이어 하기는
  `paper_run.py resume <run-id> [--runs-dir D]`(번역 run의 failed·interrupted만). D는 settings.translate_source(시험 인스턴스
  전용)일 때만 붙인다(평소에는 실제 기록). 진행은 state의 translate_plan·stages로 덩어리 n/N과 회차를 보여 준다.
  같은 citekey라도 해설과 번역은 따로 대기·실행할 수 있다(같은 종류만 한 번에 1건). 번역은 노트 폴더로 내보내지 않는다.
- 깨진 기록: 켤 때 jobs.json을 읽을 수 없거나 목록이 아니면 jobs.json.broken-<시각>으로 옮기고 빈 목록으로 시작한다.
  목록이지만 쓸 수 없는 항목이 있으면 같은 이름으로 원본을 남기고(같은 내용이 이미 있으면 안 함) 나머지로 시작한다. 어느 쪽도 있는
  보관 파일을 덮어쓰지 않으며, 남기지 못하거나 jobs.json이 일반 파일이 아니면(링크 등) JobsFileError = 실행기 없이 보기만.
"""
import datetime
import hashlib
import json
import os
import re
import secrets
import signal
import stat
import subprocess
import sys
import threading
import time
import unicodedata
from pathlib import Path

from . import catalog, citekeys, proctree
from .config import paper_os

ACTIVE = ("queued", "running")
OPS = ("explain", "translate", "resume", "keypoints")     # keypoints: 통과한 해설에 핵심 표시(paper_run keypoints, 해설과 같은 줄)
EXPORT_LABEL = {"exported": "내보냄", "skipped": "이미 있음", "refused": "내보내지 않음", "failed": "내보내기 실패"}
STATUS_LABEL = {"queued": "대기", "running": "실행 중", "passed": "통과", "failed": "실패", "interrupted": "중단",
                "cancelled": "취소"}
KP_LABEL = {"made": "핵심 표시 만듦", "skipped": "핵심 표시 이미 있음"}


def kp_fail(out):
    f = out.get("failure") if isinstance(out.get("failure"), dict) else {}
    return f"핵심 표시 실패({str(f.get('code'))[:40]})" if f.get("code") else "핵심 표시 실패"


def kp_cost(out):
    """작업 글의 핵심 표시 비용 꼬리. 확인된 비용이 없으면 미확인, 일부만 확인되면 그 이상."""
    if not isinstance(out, dict) or out.get("action") == "skipped":
        return ""
    cost = out.get("cost_usd")
    if not isinstance(cost, (int, float)) or isinstance(cost, bool):
        return ", 핵심 표시 비용 미확인"
    return f", 핵심 표시 비용 ${cost}" + (" 이상(일부 미확인)" if out.get("cost_unknown") else "")


BROKEN_RE = re.compile(r"jobs\.json\.broken-([0-9]{8}-[0-9]{6})(-[0-9]+)?")      # 깨진 작업 기록의 보관 이름


class RunnerBusy(Exception):
    """다른 서버 인스턴스가 실행기 잠금을 가지고 있다."""


class JobError(Exception):
    """요청 거절(사용자에게 보여 줄 문구). status는 HTTP 코드."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def now_iso():
    return datetime.datetime.now().isoformat(timespec="seconds")


def sanitize_citekey(raw):
    """파일 이름·자동 제안 → citekey 기본값(사용자가 확정한 값에는 쓰지 않는다. 그 값은 confirmed_citekey로 검사만 한다).
    영문·숫자·한글·_ . -만 남기고 나머지는 -로 바꾼 뒤 catalog 한도(100자·UTF-8 200바이트) 안으로 줄인다."""
    s = catalog.normalize_citekey(str(raw or ""))
    s = "".join(c if (c.isascii() and c.isalnum()) or "가" <= c <= "힣" or c in "_.-" else "-" for c in s)
    while "--" in s:
        s = s.replace("--", "-")
    s = s.strip("-_.")[:catalog.CITEKEY_MAX_CHARS]
    while s and len(s.encode("utf-8")) > catalog.CITEKEY_MAX_BYTES:
        s = s[:-1]
    s = s.strip("-_.")
    return s if catalog.valid_citekey(s) else ""


def confirmed_citekey(raw):
    """사용자가 적은(확정한) citekey → NFC·앞뒤 공백만 정리. 규칙에 어긋나면 JobError(자르거나 바꾸지 않는다)."""
    ck = catalog.normalize_citekey(raw if isinstance(raw, str) else "")
    problem = catalog.citekey_problem(ck)
    if problem:
        raise JobError(f"citekey를 쓸 수 없습니다 — {problem}")
    return ck


class UnsafePath(OSError):
    """심볼릭 링크 등 허용하지 않는 경로."""


class JobsFileError(OSError):
    """작업 기록 파일을 지킬 수 없어 실행기를 시작하지 않는다(사유에 경로를 넣지 않는다, 화면에 보인다)."""


def _why(e):
    """오류 사유(경로를 뺀 글). OSError의 str에는 파일 경로가 들어간다."""
    return getattr(e, "strerror", None) or (str(e) if isinstance(e, UnsafePath) else type(e).__name__)


def ensure_real_dir(path, root):
    """root 아래 path까지 각 요소가 심볼릭 링크가 아닌 실제 폴더인지 확인하고(없으면 만든다) path를 돌려준다."""
    path, root = Path(path), Path(root)
    if paper_os.is_link(root):
        raise UnsafePath(f"심볼릭 링크 폴더는 쓰지 않는다: {root}")
    root.mkdir(parents=True, exist_ok=True)
    try:
        parts = path.relative_to(root).parts
    except ValueError:
        raise UnsafePath(f"허용 폴더 밖: {path}")
    cur = root
    for part in parts:
        cur = cur / part
        if paper_os.is_link(cur):
            raise UnsafePath(f"심볼릭 링크 폴더는 쓰지 않는다: {cur}")
        cur.mkdir(exist_ok=True)
    return path


def open_nofollow(path, mode="w", exclusive=False):
    """링크를 따라가지 않고 파일을 연다(텍스트 "w" 또는 바이너리 "wb"). exclusive면 새 파일만."""
    fd = paper_os.open_nofollow(path, os.O_WRONLY | os.O_CREAT | (os.O_EXCL if exclusive else os.O_TRUNC), 0o600)
    return os.fdopen(fd, mode) if "b" in mode else os.fdopen(fd, mode, encoding="utf-8", newline="\n")


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def save_upload(settings, data, filename, citekey=None):
    """업로드 PDF 저장 → (경로, citekey). 기존 파일은 덮어쓰지 않는다."""
    name = unicodedata.normalize("NFC", Path(str(filename or "")).name)
    if not name.lower().endswith(".pdf"):
        raise JobError("PDF 파일(.pdf)만 올릴 수 있습니다.")
    if not data or not data.startswith(b"%PDF-"):
        raise JobError("PDF 형식이 아닙니다(파일 머리 %PDF- 없음).")
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise JobError(f"파일이 너무 큽니다(최대 {settings.max_upload_mb}MB).", 413)
    if citekey is not None and str(citekey).strip():
        ck = confirmed_citekey(citekey)                      # 확정값은 그대로 쓴다(자르지 않음)
    else:
        ck = sanitize_citekey(Path(name).stem)
    if not ck:
        raise JobError("citekey를 만들 수 없습니다. 영문·숫자·한글로 된 citekey를 직접 적어 주세요.")
    try:
        up = ensure_real_dir(settings.uploads_dir, settings.data_dir)
    except UnsafePath as e:
        raise JobError(f"업로드 폴더를 쓸 수 없습니다: {e}", 500)
    digest = _sha256(data)
    for n in range(1, 100):
        path = up / (f"{ck}.pdf" if n == 1 else f"{ck}-{n}.pdf")
        if paper_os.is_link(path):                                # 링크는 읽지도 덮어쓰지도 않는다
            continue
        if path.exists():
            if path.is_file() and _sha256(path.read_bytes()) == digest:
                return path, ck                              # 같은 파일은 다시 쓰지 않고 그대로 쓴다
            continue
        try:
            with open_nofollow(path, "wb", exclusive=True) as f:   # 새 파일만(경합 시 다음 번호)
                f.write(data)
        except FileExistsError:
            continue
        return path, ck
    raise JobError("같은 이름의 업로드가 너무 많습니다.", 409)


def parse_output(stdout_text):
    """paper_run 표준 출력 → 마지막 JSON 객체(dict) 또는 None."""
    text = (stdout_text or "").strip()
    if not text:
        return None
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except ValueError:
        pass
    lines = text.split("\n")
    for i in range(len(lines) - 1, -1, -1):              # 앞에 다른 출력이 섞였으면 마지막 "{" 줄부터
        if lines[i].rstrip() == "{":
            try:
                obj = json.loads("\n".join(lines[i:]))
                return obj if isinstance(obj, dict) else None
            except ValueError:
                return None
    return None


def export_run(settings, run_id, runner=subprocess.run):
    """이미 통과한 해설 run을 노트 폴더로 내보낸다(paper_run.py export <run-id>, 규칙은 paper-pipeline explain_export.py)."""
    run = catalog.find_run(settings, run_id)
    if not run or run["command"] != "explain" or run["source"] != settings.main_source.label:
        raise JobError("해설 run이 없습니다.", 404)
    cmd = [str(settings.pipeline_python), str(settings.paper_run), "export", run["run_id"]]
    try:
        p = runner(cmd, capture_output=True, text=True, encoding="utf-8", timeout=120, cwd=str(settings.workspace))
    except (OSError, subprocess.SubprocessError) as e:
        raise JobError(f"내보내기 명령을 실행하지 못했습니다: {type(e).__name__}", 500)
    out = parse_output(p.stdout)
    if not out:
        raise JobError("내보내기 출력이 JSON이 아닙니다: " + " / ".join((p.stderr or "").strip().splitlines()[-2:])[:300],
                       500)
    if out.get("action") not in ("exported", "skipped"):
        raise JobError(f"내보내지 않았습니다: {out.get('error') or out.get('action')}", 409)
    return out


def job_op(job):
    """작업 종류(op). 이전 기록은 op가 없으며 모두 해설이다."""
    op = job.get("op")
    return op if op in OPS else "explain"


def op_family(op):
    return "translate" if op in ("translate", "resume") else "explain"


def read_record(path):
    """jobs.json → (쓸 수 있는 작업, 문제 또는 None, 목록일 때만 원본 바이트). 파일이 없으면 ([], None, None).
    링크를 따라가지 않으며 일반 파일이 아니면 UnsafePath, 있는지 확인할 수 없으면 OSError."""
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            raise UnsafePath("심볼릭 링크이거나 일반 파일이 아님")
    except FileNotFoundError:
        return [], None, None
    try:
        with os.fdopen(paper_os.open_nofollow(path, os.O_RDONLY), "rb") as f:
            data = f.read()
        items = json.loads(data.decode("utf-8"))
    except OSError as e:
        return [], f"읽지 못함({_why(e)})", None
    except (ValueError, RecursionError):                     # UTF-8 아님·빈 파일·깨진 JSON·너무 깊은 JSON
        return [], "JSON으로 읽을 수 없음", None
    if not isinstance(items, list):
        return [], "작업 목록이 아님", None
    jobs = [j for j in items if isinstance(j, dict) and j.get("id")]
    return jobs, f"쓸 수 없는 항목 {len(items) - len(jobs)}건" if len(jobs) < len(items) else None, data


def read_jobs_file(settings):
    """실행기 없는 서버가 보여 줄 작업 목록(jobs.json 읽기만, 최근 순)과 문제(없으면 None)."""
    try:
        jobs, problem, _ = read_record(Path(settings.jobs_dir) / "jobs.json")
    except OSError as e:
        jobs, problem = [], _why(e)
    return [JobManager._public(j) for j in reversed(jobs)], problem


def broken_files(folder):
    """폴더에 남아 있는 깨진 기록의 보관 파일 이름(최근 순). 링크·폴더는 세지 않는다."""
    with os.scandir(folder) as it:
        return sorted((e.name for e in it if BROKEN_RE.fullmatch(e.name) and e.is_file(follow_symlinks=False)), reverse=True)


def record_state(settings, problem=None, blocked=False):
    """/api/jobs의 record: 보관 파일(이름·시각, 사용자가 옮기면 없어진다)과 지금 기록 파일의 문제. blocked = 그 문제로 실행기가 없음."""
    broken = []
    try:
        for name in broken_files(settings.jobs_dir):
            try:
                at = datetime.datetime.strptime(BROKEN_RE.fullmatch(name)[1], "%Y%m%d-%H%M%S").isoformat()
            except ValueError:
                at = None
            broken.append({"name": name, "at": at})
    except FileNotFoundError:                                # 첫 실행 전
        pass
    except OSError as e:
        problem = problem or f"작업 기록 폴더를 확인하지 못함({_why(e)})"
    return {"broken": broken, "problem": problem, "blocked": blocked}


class JobManager:
    def __init__(self, settings, popen=subprocess.Popen, start_worker=True, poll_interval=1.0):
        self.settings = settings
        self.popen = popen
        self.poll_interval = poll_interval
        self.dir = ensure_real_dir(settings.jobs_dir, settings.data_dir)   # 링크 폴더면 UnsafePath
        try:
            self._lock_fd = paper_os.open_nofollow(self.dir / "runner.lock", os.O_RDWR | os.O_CREAT, 0o600)
        except OSError as e:
            raise JobsFileError(f"실행기 잠금 파일(runner.lock)을 열지 못함({_why(e)})") from e
        try:
            paper_os.lock(self._lock_fd)
        except OSError:
            os.close(self._lock_fd)
            self._lock_fd = None
            raise RunnerBusy(f"다른 서버가 실행기를 쓰는 중: {self.dir / 'runner.lock'}")
        try:                                                 # 잠금을 얻은 뒤 초기화가 실패하면 fd를 닫는다
            self.file = self.dir / "jobs.json"
            self.lock = threading.RLock()
            self.cond = threading.Condition(self.lock)
            self.jobs = self._load()
        except BaseException:
            os.close(self._lock_fd)
            self._lock_fd = None
            raise
        self.proc = None
        self.hold = None                                      # 남은 프로세스·ps 실패 때 다음 작업 보류
        self._hold_checked = 0.0
        self.stopping = False
        self.worker = None
        if start_worker:
            self.worker = threading.Thread(target=self._loop, name="explain-worker", daemon=True)
            self.worker.start()

    # ── 기록 ──

    def _load(self):
        try:
            return self._load_record()
        except (OSError, ValueError) as e:                   # 남기거나 저장하지 못함 → 실행기를 시작하지 않는다
            raise JobsFileError(f"jobs.json을 남기거나 저장할 수 없음({_why(e)})") from e

    def _keep_original(self, problem, data):
        """jobs.json을 보관 이름으로도 연결한다(os.link: 있는 이름이면 실패, 바이트 그대로). 곧 jobs.json은 지우거나 새 파일로 바뀐다.
        이미 남긴 것(같은 파일, data를 주면 같은 내용도)이면 다시 남기지 않는다."""
        st = os.lstat(self.file)
        for name in broken_files(self.dir):
            if os.path.samestat(os.lstat(self.dir / name), st) or (data is not None and self._same(name, data)):
                return
        stamp = f"{datetime.datetime.now():%Y%m%d-%H%M%S}"
        for n in range(1, 100):
            name = f"{self.file.name}.broken-{stamp}" + (f"-{n}" if n > 1 else "")
            try:
                paper_os.link_new(self.file, self.dir / name)
            except FileExistsError:
                continue
            print(f"주의: 작업 기록 {self.file.name}: {problem}. 원본을 {name}(으)로 남겼습니다.", file=sys.stderr, flush=True)
            return
        raise UnsafePath("쓸 수 있는 보관 이름이 없음")

    def _same(self, name, data):
        try:
            with os.fdopen(paper_os.open_nofollow(self.dir / name, os.O_RDONLY), "rb") as f:
                return f.read() == data
        except OSError:                                      # 읽을 수 없으면 같은지 모름 → 새로 남긴다
            return False

    def _load_record(self):
        jobs, problem, data = read_record(self.file)
        if problem and data is None:
            self._keep_original(problem, None)
            self.file.unlink()
        dropped = data is not None and problem                # 빠진 항목 없이 다시 저장한다(다음에 켤 때 되풀이하지 않게)
        changed = bool(dropped)
        for j in jobs:                                       # 지난 실행에서 끝나지 않은 작업
            if j.get("status") == "running" and self._reconcile(j):
                changed = True
            elif j.get("status") in ACTIVE:
                was = j["status"]
                j.update(status="interrupted", ended=j.get("ended") or now_iso(),
                         message=("서버가 꺼져 실행이 중단됨. paper_run 실행 기록에서 실제 상태를 확인한다"
                                  if was == "running" else "서버가 꺼져 대기 작업을 취소함. 필요하면 다시 넣는다"))
                changed = True
        if changed:
            self._write(jobs, (lambda: self._keep_original(problem, data)) if dropped else None)
        return jobs

    def _reconcile(self, job):
        """서버가 꺼진 동안 끝난 run의 결과를 state.json에서 읽어 작업에 반영한다(읽기만). 반영했으면 True."""
        rid = job.get("run_id")
        if job_op(job) == "keypoints" or not isinstance(rid, str) or not catalog.RUN_ID_RE.fullmatch(rid):
            return False                                      # 핵심 표시의 결과는 state.json이 아니다(해설 run은 이미 passed)
        root = self.settings.translate_runs if op_family(job_op(job)) == "translate" else self.settings.main_source
        st = catalog._read_json(Path(root.runs_root) / rid / "state.json")
        if not isinstance(st, dict) or st.get("status") not in ("passed", "failed", "interrupted"):
            return False
        f = st.get("failure") if isinstance(st.get("failure"), dict) else {}
        job.update(status=st["status"], ended=job.get("ended") or st.get("updated") or now_iso(), stage=None,
                   note_run_id=rid if st["status"] == "passed" else None,
                   failure=None if st["status"] == "passed" else {k: f.get(k) for k in ("stage", "code", "detail")},
                   message=("통과(서버가 꺼진 동안 끝남, 실행 기록에서 확인)" if st["status"] == "passed" else
                            f"{f.get('code') or st['status']}: {str(f.get('detail') or '')[:300]} (실행 기록에서 확인)"))
        return True

    def _write(self, jobs=None, keep=None):
        tmp = self.file.with_suffix(".json.tmp")
        if tmp.is_file() and not paper_os.is_link(tmp):            # 남은 임시 파일은 이름만 지운다(원본·보관 파일의 하드 링크일 수 있어 비우지 않는다)
            tmp.unlink()
        with open_nofollow(tmp, "w", exclusive=True) as f:    # 새 파일만. 링크·폴더면 거절
            f.write(json.dumps(jobs if jobs is not None else self.jobs, ensure_ascii=False, indent=2))
        try:
            if keep:                                          # 새 내용을 다 쓴 뒤, 바꾸기 직전에 원본을 남긴다
                keep()
            paper_os.replace(tmp, self.file)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise

    def _save(self):
        with self.lock:
            self._write()

    # ── 조회 ──

    def list(self):
        with self.lock:
            return [self._public(j) for j in reversed(self.jobs)]

    def get(self, job_id):
        with self.lock:
            j = next((x for x in self.jobs if x["id"] == job_id), None)
            return self._public(j) if j else None

    @staticmethod
    def _public(j):
        return dict(j) | {"status_label": STATUS_LABEL.get(str(j.get("status")), j.get("status"))}

    # ── 제출 ──

    def _check_room(self, citekey, op="explain"):
        with self.lock:
            if any(j.get("citekey") == citekey and j.get("status") in ACTIVE and op_family(job_op(j)) == op_family(op)
                   for j in self.jobs):
                what = "번역" if op_family(op) == "translate" else "해설"
                raise JobError(f"{citekey}의 {what}이(가) 이미 대기·실행 중입니다.", 409)
            if sum(j.get("status") == "queued" for j in self.jobs) >= self.settings.max_queued:
                raise JobError(f"대기열이 가득 찼습니다(최대 {self.settings.max_queued}건).", 429)

    def _model_fields(self, op):
        """줄에 넣을 때 이 서버(data_dir)의 설정 화면 값을 고정한다 → 작업 칸. 고른 칸만 model_args(command가 인자로 넘김),
        '기본값 따름'이면 넘기지 않아 파일이 없을 때 argv가 지금과 같다. 엔진도 화면에서 고른 줄만 넘긴다(Claude를 골랐어도 넘겨,
        줄에 넣은 뒤 화면을 Codex로 바꿔도 그 작업의 엔진이 바뀌지 않게).
        대체 경고 문장은 작업 화면에 보인다. 이어 하기는 run state 값."""
        if op not in ("explain", "translate", "keypoints"):
            return {}
        from .modelprefs import ModelPrefs                     # modelprefs가 이 모듈(JobError)을 import한다
        eng, m, e, src = ModelPrefs(self.settings).pick("explain" if op == "keypoints" else op)   # 핵심 표시는 해설 줄
        args = {k: v for k, v in (("model", m), ("effort", e)) if src[k] == "page"} | ({"engine": eng} if src["engine"] == "page" else {})
        return ({"model_args": args} if args else {}) | ({"model_warnings": src["warnings"]} if src.get("warnings") else {})

    def _new_job(self, kind, citekey, target, extra=None, op="explain"):
        extra = (extra or {}) | self._model_fields(op)
        with self.lock:
            self._check_room(citekey, op)
            job = {"id": f"{datetime.datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}", "kind": kind, "op": op,
                   "citekey": citekey, "target": str(target), "status": "queued", "created": now_iso(),
                   "started": None, "ended": None, "run_id": None, "stage": None, "attempt": None,
                   "exit_code": None, "failure": None, "message": None, "note_run_id": None} | (extra or {})
            self.jobs.append(job)
            self._save()
            self.cond.notify_all()
            return self._public(job)

    def submit_citekey(self, citekey):
        ck = catalog.normalize_citekey(citekey)
        if not catalog.valid_citekey(ck):
            raise JobError("citekey 형식이 아닙니다.")
        pdf = catalog.list_pdfs(self.settings).get(ck)          # 링크 PDF는 목록에 없다
        if pdf is None:
            raise JobError(f"papers/{ck}.pdf가 없습니다. PDF를 올려서 만드세요.", 404)
        if paper_os.is_link(pdf) or not catalog.is_allowed_pdf(self.settings, pdf):   # 해설 입력도 허용 폴더 안만
            raise JobError(f"{ck}.pdf가 허용 폴더 밖이거나 링크입니다.", 400)
        return self._new_job("citekey", ck, ck)

    def submit_upload(self, data, filename, citekey=None):
        if citekey is not None and str(citekey).strip():
            ck = confirmed_citekey(citekey)                  # 검사한 값 그대로(자르지 않음)
        else:
            ck = sanitize_citekey(Path(str(filename or "")).stem)
        if ck:
            self._check_room(ck)                             # 받을 수 없는 요청이면 파일을 저장하지 않는다
            if data and data.startswith(b"%PDF-"):
                chk = citekeys.check(self.settings, ck, citekeys.sha256(data))
                if not chk["ok"]:
                    raise JobError(f"citekey {ck}을(를) 쓸 수 없습니다: " + "; ".join(chk["errors"]), 409)
        path, saved = save_upload(self.settings, data, filename, ck or None)
        if ck and saved != ck:                                   # 검사한 값과 저장한 값이 다르면 멈춘다(일어나면 안 됨)
            raise JobError(f"citekey가 저장 중 바뀌었습니다: {ck} → {saved}", 500)
        ck = saved
        rel = path.relative_to(self.settings.workspace).as_posix() if path.is_relative_to(self.settings.workspace) else path
        return self._new_job("upload", ck, path, {"upload": str(rel), "filename": Path(str(filename)).name})

    def submit_translate(self, citekey):
        """번역 작업: 등록 PDF(papers)면 citekey로, 없으면 그 논문 해설 run이 쓴 업로드 PDF로(--citekey)."""
        ck = catalog.normalize_citekey(citekey)
        if not catalog.valid_citekey(ck):
            raise JobError("citekey 형식이 아닙니다.")
        papers = catalog.list_pdfs(self.settings).get(ck)
        pdf = papers or catalog.citekey_pdf(self.settings, ck)
        if pdf is None:
            raise JobError(f"{ck}의 PDF가 없습니다(papers나 업로드).", 404)
        pdf = Path(pdf)
        if paper_os.is_link(pdf) or not catalog.is_allowed_pdf(self.settings, pdf):   # 허용 폴더 안의 실제 파일만
            raise JobError(f"{ck}의 PDF가 허용 폴더 밖이거나 링크입니다.", 400)
        if papers is not None:
            return self._new_job("citekey", ck, ck, op="translate")
        return self._new_job("upload", ck, pdf, {"upload": str(pdf)}, op="translate")

    def submit_resume(self, run_id):
        """중단·실패한 번역 run 이어 하기(paper_run resume). 이 서버의 번역 기록 폴더(translate_runs)에 있는 run만."""
        run = catalog.find_run(self.settings, run_id)
        if not run or run["command"] != "translate" or run["source"] != self.settings.translate_runs.label:
            raise JobError("이어 할 수 있는 번역 run이 없습니다.", 404)
        if run["status"] not in ("failed", "interrupted"):
            raise JobError(f"이어 할 상태가 아닙니다({run['status']}). 중단·실패한 run만 이어 합니다.", 409)
        return self._new_job("citekey", run["citekey"], run["run_id"], {"run_id": run["run_id"]}, op="resume")

    def submit_keypoints(self, run_id):
        """통과한 해설 run에 핵심 표시 만들기(paper_run keypoints). 공용 기록(main_source)의 run만. 같은 노트의 결과가 이미
        있으면 paper_run이 AI를 부르지 않는다."""
        run = catalog.find_run(self.settings, run_id)
        if not run or run["command"] != "explain" or run["source"] != self.settings.main_source.label or not run.get("note"):
            raise JobError("핵심 표시를 만들 해설 run이 없습니다.", 404)
        if run["status"] != "passed":
            raise JobError(f"점검을 통과한 해설에만 만듭니다({run['status']}).", 409)
        return self._new_job("citekey", run["citekey"], run["run_id"], {"run_id": run["run_id"]}, op="keypoints")

    def cancel(self, job_id):
        """대기 작업은 바로 취소, 실행 중 작업은 취소 요청을 표시한다(실행 스레드가 프로세스 트리를 끝내고 cancelled로 기록)."""
        with self.lock:
            j = next((x for x in self.jobs if x["id"] == job_id), None)
            if not j:
                raise JobError("작업이 없습니다.", 404)
            if j.get("status") == "queued":
                j.update(status="cancelled", ended=now_iso(), message="사용자가 대기 작업을 취소함")
            elif j.get("status") == "running":
                if not j.get("cancel_requested"):
                    j.update(cancel_requested=now_iso(), message="취소 요청됨: paper_run과 하위 프로세스를 끝내는 중")
            else:
                raise JobError("이미 끝난 작업입니다.", 409)
            self._save()
            self.cond.notify_all()
            return self._public(j)

    # ── 실행 ──

    def _trial_dirs(self):
        """시험 인스턴스면 번역 기록 폴더 인자(실제 기록에 쓰지 않게), 평소에는 빈 목록."""
        t = self.settings.translate_source
        return ["--runs-dir", str(t.runs_root), "--out-dir", str(t.out_root)] if t else []

    def command(self, job):
        s = self.settings
        op = job_op(job)
        if op in ("resume", "keypoints") and not catalog.RUN_ID_RE.fullmatch(str(job.get("target"))):
            raise JobError("run-id 형식이 아닙니다.")
        if op == "resume":
            return [str(s.pipeline_python), str(s.paper_run), "resume", str(job["target"])] + self._trial_dirs()[:2]
        cmd = [str(s.pipeline_python), str(s.paper_run), op]
        if job["kind"] == "upload":
            cmd += ["--citekey", job["citekey"]]
        if op == "translate":
            cmd += self._trial_dirs()
        ma = job.get("model_args") if isinstance(job.get("model_args"), dict) else {}
        pinned = ma.get("engine") if ma.get("engine") in ("claude", "codex", "agy") else None   # paper_models.ENGINES. 이 기능 전 작업(engine 칸 없음) = 넘기지 않음(claude)
        eng = pinned or "claude"
        given = (["--engine", pinned] if pinned else []) + \
            [x for k in ("model", "effort") if isinstance(ma.get(k), str) for x in (f"--{eng}-{k}", ma[k])]   # paper_run이 줄·엔진별 목록으로 다시 검사한다
        return cmd + (given + ["--model-source", "page"] if given else []) + ["--", str(job["target"])]

    def _loop(self):
        while True:
            with self.cond:
                while not self.stopping and (self.hold or not any(j.get("status") == "queued" for j in self.jobs)):
                    if self.hold:
                        self._recheck_hold()
                        if self.hold:
                            self.cond.wait(timeout=self.hold_interval)
                            continue
                        continue
                    self.cond.wait(timeout=5)
                if self.stopping:
                    return
                job = next(j for j in self.jobs if j.get("status") == "queued")
                job.update(status="running", started=now_iso())
                self._save()
            try:
                self.run_job(job)
            except Exception as e:                           # 실행기 자체 오류도 작업 실패로 남긴다
                with self.lock:
                    job.update(status="failed", ended=now_iso(), failure={"code": "runner_error", "detail": str(e)},
                               message=f"실행기 오류: {type(e).__name__}: {e}")
                    self._save()

    hold_interval = 5.0

    def _recheck_hold(self):
        """보류 중이면 기록한 신원의 프로세스가 아직 있는지 다시 본다.
        풀리는 조건: 처음 관측이 완전했고(리더·자손 신원 기록), 지금 ps가 되고, 신원이 맞는 남은 것도 신원 불일치(mismatched)도
        없을 때. 관측이 불완전했던 보류는 자동으로 풀지 않는다(README "다음 작업 보류가 풀리지 않을 때")."""
        h = self.hold
        if not h:
            return
        tracked = {int(k): tuple(v) for k, v in (h.get("tracked") or {}).items()}
        res = proctree.survey(h.get("pgid"), tracked, tuple(h["leader"]) if h.get("leader") else None)
        h.update(checked=now_iso(), ps_ok=res["ps_ok"], remaining=res["kill"],
                 mismatched=[m["pid"] for m in res["mismatched"]])
        if h.get("observed") and res["ps_ok"] and not res["kill"] and not res["mismatched"]:
            h.update(released=now_iso())
            self.hold = None
            self._save()

    def _set_hold(self, job, report):
        """취소·종료 뒤 ps 실패·남은 프로세스·신원 불일치가 있으면 다음 작업을 보류한다."""
        if not report or not report.get("own"):
            return
        observed = bool(report.get("observed"))
        if observed and report.get("ps_ok", True) and not report.get("remaining"):
            return
        if not observed:
            reason = ("하위 프로세스 신원을 관측하지 못함(ps 실패 또는 리더 신원 없음). 자동으로 풀지 않는다 — "
                      "README '다음 작업 보류가 풀리지 않을 때'")
        elif not report.get("ps_ok", True):
            reason = "ps를 실행하지 못해 하위 프로세스가 끝났는지 확인하지 못함"
        else:
            reason = f"남은 프로세스 {report['remaining']}"
        with self.lock:
            self.hold = {"since": now_iso(), "job": job["id"], "reason": reason, "pgid": report.get("pgid"),
                         "leader": report.get("leader"), "tracked": report.get("tracked_identity") or {},
                         "remaining": report.get("remaining") or [], "observed": observed,
                         "auto_release": observed}
            self._save()

    def status(self):
        """/api/jobs용: 잠금 안에서 jobs와 hold의 일관된 사본(hold의 자손 신원 목록은 뺀다)."""
        with self.lock:
            h = self.hold
            return ([self._public(j) for j in reversed(self.jobs)],
                    {k: v for k, v in h.items() if k != "tracked"} if h else None)

    def _find_run(self, job, stamp):
        op = job_op(job)
        if op == "keypoints":                                # 새 run을 만들지 않는다(진행 단계 없음)
            return None
        root = Path((self.settings.translate_runs if op_family(op) == "translate" else self.settings.main_source).runs_root)
        if not root.is_dir():
            return None
        if op == "resume":                                   # 이어 하기는 run-id가 정해져 있다
            rid = str(job.get("target"))
            return root / rid if catalog.RUN_ID_RE.fullmatch(rid) and (root / rid).is_dir() else None
        suffix = catalog.TRANSLATE_SUFFIX if op == "translate" else catalog.EXPLAIN_SUFFIX
        cands = [p for p in root.glob(f"*-{job['citekey']}{suffix}")
                 if p.is_dir() and p.name[:15] >= stamp and p.name[16:] == job["citekey"] + suffix]
        return max(cands, key=lambda p: p.name) if cands else None

    def _progress(self, job, stamp):
        """진행 표시용으로 run의 state.json을 읽는다. 형식이 이상해도 예외를 내지 않는다(표시만 건너뜀)."""
        try:
            run_dir = self._find_run(job, stamp)
            if not run_dir:
                return
            st = catalog._read_json(run_dir / "state.json")
            st = st if isinstance(st, dict) else {}
            cur = st.get("current") if isinstance(st.get("current"), str) else None
            stages = st.get("stages") if isinstance(st.get("stages"), dict) else {}
            stage = stages.get(cur) if cur and isinstance(stages.get(cur), dict) else {}
            attempts = stage.get("attempts") if isinstance(stage.get("attempts"), int) else None
            chunks = catalog._translate_progress(st) if op_family(job_op(job)) == "translate" else None
        except (OSError, ValueError, TypeError, AttributeError):
            return
        with self.lock:
            job["run_id"] = run_dir.name
            if cur:
                job["stage"] = cur
                job["attempt"] = attempts
            if chunks:
                job["chunks"] = chunks                          # 덩어리 n/N·호출 수·확인된 비용(화면 진행 표시)
            self._save()

    def run_job(self, job):
        out_path = self.dir / f"{job['id']}.stdout.txt"
        err_path = self.dir / f"{job['id']}.stderr.txt"
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        cmd = self.command(job)
        with self.lock:
            job.update(command=cmd, log=out_path.relative_to(self.settings.data_dir.parent).as_posix()
                       if out_path.is_relative_to(self.settings.data_dir.parent) else str(out_path))
            self._save()
        started = time.monotonic()
        timed_out = False
        with open_nofollow(out_path) as fo, open_nofollow(err_path) as fe:
            try:                                             # 새 세션: 그룹 ID = paper_run PID(취소 때 트리 전체를 찾는다)
                proc = paper_os.popen_tree(cmd, self.popen, (self._lock_fd,), cwd=str(self.settings.workspace), stdout=fo,
                                           stderr=fe, stdin=subprocess.DEVNULL, text=True)
            except OSError as e:
                with self.lock:
                    job.update(status="failed", ended=now_iso(), failure={"code": "spawn_error", "detail": str(e)},
                               message=f"paper_run을 시작하지 못함: {e}")
                    self._save()
                return
            self.proc = proc
            leader = self._leader_identity(proc)                 # 리더 신원(PID·시작 시각·명령)
            last = 0.0
            cancelled, report = False, None

            def end(again=False):
                """하위 프로세스 트리를 끝내고 보고를 남긴다. 예외가 나면 끝냈는지 모르므로(리더가 끝난 뒤 자손 확인에서 날 수도 있다)
                '관측 못 함' 보고로 다음 작업을 보류한다(자동으로 풀지 않음). 리더가 아직 돌면 예외를 올려 finally에서 한 번 더 끝낸다."""
                nonlocal report
                try:
                    report = self._terminate(proc, leader=leader)
                except Exception as e:
                    report = {"own": True, "pgid": getattr(proc, "pid", None), "leader": leader, "tracked": [], "tracked_identity": {},
                              "found_after": [], "remaining": [], "mismatched": [], "ps_ok": False, "observed": False,
                              "error": f"{type(e).__name__}: {e}"}
                    if not again and proc.poll() is None:
                        raise
            try:
                while proc.poll() is None:
                    if self.stopping:
                        end()
                        break
                    if job.get("cancel_requested"):
                        cancelled = True
                        end()
                        break
                    limit = (self.settings.translate_timeout if op_family(job_op(job)) == "translate"
                             else self.settings.job_timeout)
                    if time.monotonic() - started > limit:
                        timed_out = True
                        end()
                        break
                    if time.monotonic() - last >= self.poll_interval:
                        self._progress(job, stamp)
                        last = time.monotonic()
                    time.sleep(min(0.2, self.poll_interval))
                code = proc.wait()
            finally:                                         # 어떤 예외로 나가도 하위 프로세스를 남기지 않는다
                try:
                    if proc.poll() is None:
                        end(again=True)
                finally:
                    paper_os.release_tree(proc)
                    self.proc = None
                if report is not None:                       # 예외로 나가도 끝내지 못한 것이 있으면 다음 작업을 보류한다
                    with self.lock:
                        job["processes"] = {k: v for k, v in report.items() if k != "tracked_identity"}
                    self._set_hold(job, report)
        self._progress(job, stamp)
        self._finish(job, code, out_path.read_text(encoding="utf-8", errors="replace"),
                     err_path.read_text(encoding="utf-8", errors="replace"), timed_out, cancelled)

    @staticmethod
    def _own_group(proc):
        """실제 Popen이고 새 세션(그룹 ID = PID, 서버 그룹 아님)인가."""
        pid = getattr(proc, "pid", None)
        if not isinstance(proc, subprocess.Popen) or not isinstance(pid, int):
            return False
        if paper_os.IS_WINDOWS:
            return getattr(proc, "tree_job", None) is not None
        try:
            return os.getpgid(pid) == pid != os.getpgrp()
        except OSError:
            return False

    @classmethod
    def _leader_identity(cls, proc):
        if not cls._own_group(proc):
            return None
        ident = proctree.identity(proc.pid)
        return list(ident) if ident else None

    @classmethod
    def _terminate(cls, proc, grace=30, leader=None):
        """paper_run 프로세스 트리를 끝낸다 → {"own", "pgid", "leader", "tracked", "tracked_identity", "found_after",
        "remaining", "mismatched", "ps_ok"}.
        SIGTERM → paper_run이 Claude 호출을 끊고 interrupted로 기록한다. grace초 안에 끝나지 않으면 그룹 SIGKILL 후 회수까지
        기다린다(회수 확인 전에는 다음 작업으로 넘어가지 않는다). 끝으로 그룹에 남은 것과 미리 기억한 자손을
        정리한다(app/proctree.py). 실제 Popen이 아니거나 새 세션이 아니면 프로세스 하나만 다룬다(시험용 대역)."""
        pid = getattr(proc, "pid", None)
        own = cls._own_group(proc)
        if own and paper_os.IS_WINDOWS:                      # CTRL_BREAK → grace초 → Job 전체 종료. 남은 것은 커널이 센 목록
            left = paper_os.end_tree(proc, grace)
            return {"own": True, "pgid": pid, "leader": None, "tracked": [], "tracked_identity": {}, "found_after": [],
                    "remaining": left or [], "mismatched": [], "ps_ok": left is not None, "observed": True}
        leader = tuple(leader) if leader else None
        procs = proctree.snapshot() if own else None
        tracked = proctree.descendants(pid, procs) if procs else {}
        try:
            proc.terminate()
            proc.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            if own:
                # 번역 CLI는 paper_run과 다른 세션이라 그룹 SIGKILL이 닿지 않는다. 기다리는 동안 생긴 자손도
                # 기록하도록 paper_run이 살아 있을 때 한 번 더 본다(신원 기록, 아래 reap이 신원이 맞는 것만 끝낸다).
                again = proctree.snapshot()
                if again:
                    tracked.update({k: v for k, v in proctree.descendants(pid, again).items() if k not in tracked})
                proctree.kill_group(pid, signal.SIGKILL, leader=leader)
            proc.kill()
            proc.wait()
        except OSError:                                      # 이미 끝난 프로세스
            pass
        if not own:
            return {"own": False, "tracked": [], "found_after": [], "remaining": [], "mismatched": [], "ps_ok": True}
        res = proctree.reap(pid, tracked, leader)
        return {"own": True, "pgid": pid, "leader": list(leader) if leader else None, "tracked": sorted(tracked),
                "tracked_identity": {str(k): list(v) for k, v in tracked.items()},
                "found_after": res["found"], "remaining": res["remaining"], "mismatched": res["mismatched"],
                "ps_ok": bool(procs) and res["ps_ok"],
                "observed": bool(procs) and leader is not None}       # 리더·자손 신원을 모두 관측했는가

    def _finish(self, job, code, stdout, stderr, timed_out=False, cancelled=False):
        out = parse_output(stdout)
        err_tail = [l for l in (stderr or "").strip().split("\n") if l.strip()][-3:]
        with self.lock:
            job.update(ended=now_iso(), exit_code=code)
            if out and out.get("run_id"):
                job["run_id"] = out["run_id"]
            status = (out or {}).get("status")
            if out and out.get("attempts_log") is not None:
                job["attempts_log"] = out.get("attempts_log")
            mw = (out or {}).get("model_warnings")
            if isinstance(mw, list) and mw:                   # paper_run이 실행할 때 본 대체 경고(줄에 넣을 때의 것과 겹치면 하나)
                had = job.get("model_warnings") if isinstance(job.get("model_warnings"), list) else []
                job["model_warnings"] = list(dict.fromkeys([*had, *(str(w)[:300] for w in mw)]))
            if job_op(job) == "keypoints" and not cancelled and not timed_out and not self.stopping and out:
                act, f = out.get("action"), out.get("failure") if isinstance(out.get("failure"), dict) else {}
                cost = kp_cost(out)
                if code == 0 and act in ("made", "skipped"):
                    job.update(status="passed", note_run_id=job.get("target"), stage=None, cost_usd=out.get("cost_usd"),
                               message="핵심 표시를 만듦" + cost if act == "made" else "같은 노트의 핵심 표시가 이미 있음(AI를 부르지 않음)")
                else:
                    why = out.get("error") if act == "refused" else None    # 모델 출력이 섞일 수 있는 failure.detail은 싣지 않는다
                    job.update(status="failed", failure={"code": f.get("code") or act, "detail": why},
                               message=f"핵심 표시 실패: {f.get('code') or act}" + (f" {str(why)[:200]}" if why else "") + cost)
            elif code == 0 and status == "passed" and op_family(job_op(job)) == "translate":
                cost = f", 확인된 비용 ${out['cost_usd']}" if out.get("cost_usd") is not None else ""
                job.update(status="passed", note_run_id=out["run_id"], stage=None, cost_usd=out.get("cost_usd"),
                           translate={k: out.get(k) for k in ("chunks", "calls", "retries", "stopped", "cost_usd",
                                                              "cost_unknown", "model_seconds", "wall_seconds", "warnings")},
                           message=(f"번역 통과(덩어리 {out.get('chunks')}개, 호출 {out.get('calls')}회, "
                                    f"점검 재시도 {out.get('retries')}회{cost})" if out.get("chunks") is not None
                                    else "이미 끝난 번역 run(다시 하지 않음)"))
            elif code == 0 and status == "passed":
                ex = out.get("export") if isinstance(out.get("export"), dict) else None
                cost = f", ${out['cost_usd']}" if out.get("cost_usd") is not None else ""
                kp = out.get("keypoints") if isinstance(out.get("keypoints"), dict) else None
                job.update(status="passed", note_run_id=out["run_id"], stage=None,
                           message=f"통과(시도 {out.get('attempts')}회, 모델 {out.get('model')}, "
                                   f"Claude {out.get('model_seconds')}초{cost})"
                                   + (f" · 노트 폴더 {EXPORT_LABEL.get(ex.get('action'), ex.get('action'))}" if ex else "")
                                   + (f" · {KP_LABEL.get(kp.get('action')) or kp_fail(kp)}{kp_cost(kp)}" if kp else ""),
                           stats=out.get("check_stats"), export=ex, cost_usd=out.get("cost_usd"),
                           keypoints={k: kp.get(k) for k in ("action", "cost_usd", "cost_unknown", "failure")} if kp else None)
            elif cancelled:
                proc = job.get("processes") or {}
                left = proc.get("remaining") or []
                unobserved = bool(proc.get("own")) and not proc.get("observed", True)
                held = bool(proc.get("own")) and (unobserved or not proc.get("ps_ok", True) or bool(left))
                job.update(status="cancelled", stage=None,
                           failure={"code": "cancelled", "run_status": status,
                                    "detail": ((out or {}).get("failure") or {}).get("detail")},
                           status_report=(out or {}).get("status_report"), cost_usd=None, cost_unknown=True,
                           message=("실행 중 취소함" + (f" · run {status}" if status else "")
                                    + f" · 끝낸 하위 프로세스 {len(proc.get('tracked') or [])}개"
                                    + (" · 하위 프로세스 신원 관측 못 함(자동으로 풀리지 않는 보류)" if unobserved
                                       else " · ps 실패로 남은 프로세스 확인 못 함" if proc.get("own") and not proc.get("ps_ok", True)
                                       else f" · 남은 프로세스 {left}" if left else " · 남은 프로세스 없음")
                                    + " · 비용 미확인(호출이 끊김)"
                                    + (" · 다음 작업 보류" if held else "")))
            elif out and status in ("failed", "interrupted"):
                f = out.get("failure") or {}
                job.update(status="interrupted" if status == "interrupted" else "failed",
                           failure={"stage": f.get("stage"), "code": f.get("code"), "detail": f.get("detail")},
                           message=f"{f.get('code') or status}: {(f.get('detail') or '')[:300]}",
                           status_report=out.get("status_report"))
            elif self.stopping or timed_out:
                job.update(status="interrupted", failure={"code": "timeout" if timed_out else "server_stopped"},
                           message=("전체 제한 시간을 넘겨 중단함" if timed_out else "서버가 꺼져 중단함"))
            else:
                detail = " / ".join(err_tail) or f"종료 코드 {code}, 출력 없음"
                job.update(status="failed", failure={"code": "input_error" if code == 1 else f"exit_{code}",
                                                     "detail": detail}, message=detail[:300])
            self._save()

    def shutdown(self, wait=True):
        with self.cond:
            self.stopping = True
            self.cond.notify_all()
        proc = self.proc
        if proc is not None and proc.poll() is None:
            self._terminate(proc)
        if wait and self.worker:
            self.worker.join(timeout=40)
        if self._lock_fd is not None:                         # LOCK_UN은 쓰지 않는다(하위 프로세스가 같은 잠금을 가질 수 있다)
            os.close(self._lock_fd)
            self._lock_fd = None
