"""업로드 PDF의 citekey 제안·검사.

제안: paper-pipeline의 `paper_run.py citekey -`(PDF 바이트를 표준 입력으로)를 하위 프로세스로 부른다. 규칙은 resolve_meta.py와
  같고(첫 저자 성 + 연도 + 제목 첫 핵심어), 정보원은 PDF 메타데이터와 1쪽 텍스트뿐이다(외부 조회 없음, 임시 파일 없음).
  여기서는 그 기본 제안이 겹치면 resolve_meta처럼 a, b, … 접미사를 붙여 첫 빈 이름을 고른다.
같은 파일: 올릴 PDF와 sha256이 같은 파일이 papers에 있으면 알린다(same_as_papers, 이름과 관계없이).
한 규칙: 입력은 catalog.normalize_citekey(NFC·앞뒤 공백)만 하고 catalog.valid_citekey로 판정한다. 응답의 citekey는 그
  정규화 값이며 접수(jobs.confirmed_citekey)·저장도 같은 값을 쓴다. 겹침 비교는 NFC + casefold.
자원 제한: 제안은 SuggestRunner로만 실행한다 — 동시 1건, 새 요청이 오면 앞선 하위 프로세스를 끝내고 그 요청은
  SuggestCancelled(409), 입력 크기 재검사(설정 업로드 상한), 메모리 예산(RSS를 ps로 0.1초마다, 기본 1024MB. 살아 있는 프로세스의
  RSS를 3번 연속 못 읽으면 "메모리 감시 불가"로 중단), 벽시계 60초,
  새 세션으로 띄워 끝낼 때 그룹 전체를 끝낸다. paper_run citekey 쪽은 이미지 추출 안 함·줄/글자 상한·CPU 30초(paper-pipeline).
검사(check): 형식(catalog.CITEKEY_RE, 어기면 거절) + 관례 모양(성+연도+핵심어, 어기면 경고만) + 겹침.
  겹침(대소문자 무시. macOS 파일 시스템이 대소문자를 구별하지 않는다)
    papers   papers/<ck>.pdf가 있다 → 거절(등록된 citekey로 생성하는 경로를 쓴다)
    registry 등록부에 <ck>가 있다 → 거절(paper_run이 등록부 서지를 다른 논문에 붙이게 된다)
    upload   web/uploads/<ck>.pdf·<ck>-N.pdf가 있다 → 같은 파일(sha256)이면 다시 쓸 수 있고, 다른 파일이면 거절
    run      그 citekey의 해설 run이 있다(위 셋에 걸리지 않을 때) → 경고만
"""
import hashlib
import json
import os
import re
import signal
import subprocess
import threading
import time
from pathlib import Path

from . import catalog
from .config import paper_os

CONVENTION_RE = re.compile(r"^(?:[a-z]+|[가-힣]+)(?:\d{4}|nd)[0-9a-z가-힣]+$")
BLOCKING = ("papers", "registry", "upload")
_HASHES = {}                                                 # (경로, 크기, 수정 시각) → sha256 (같은 파일 찾기용)


class SuggestFailed(Exception):
    """제안 명령이 실패했다(사유 문구)."""


class SuggestCancelled(SuggestFailed):
    """더 새 제안 요청이 와서 이 요청의 하위 프로세스를 끝냈다."""


def _rss_mb(pid):
    """pid의 상주 메모리(MB). 못 읽으면 None. Windows는 제안 명령이 스스로 건 Job 메모리 제한을 커널이 지킨다."""
    if paper_os.IS_WINDOWS:
        return 0.0
    try:
        out = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True, encoding="utf-8", timeout=5).stdout
        return int(out.strip()) / 1024 if out.strip() else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


class SuggestRunner:
    """제안 하위 프로세스 실행기. subprocess.run과 같은 모양으로 부른다: runner(cmd, input=…, timeout=…, cwd=…)."""

    def __init__(self, mem_mb=1024, poll=0.1, rss_miss_limit=3):
        self.mem_mb, self.poll, self.rss_miss_limit = mem_mb, poll, rss_miss_limit
        self.slot = threading.Lock()                         # 동시 1건
        self.state = threading.Lock()
        self.latest = 0                                      # 가장 최근 요청 번호
        self.current = None                                  # (요청 번호, Popen)
        self.active = self.max_active = 0                    # 시험용 관측

    @staticmethod
    def _kill(proc):
        if proc.poll() is not None:                          # 이미 회수됨: PID가 재사용됐을 수 있어 신호를 보내지 않는다
            return
        if paper_os.IS_WINDOWS:
            paper_os.end_tree(proc)
            return
        try:
            if os.getpgid(proc.pid) == proc.pid != os.getpgrp():
                os.killpg(proc.pid, signal.SIGKILL)
                return
        except OSError:
            pass
        try:
            proc.kill()
        except OSError:
            pass

    def __call__(self, cmd, input=b"", capture_output=True, timeout=60, cwd=None, max_bytes=None):
        if max_bytes is not None and len(input or b"") > max_bytes:
            raise SuggestFailed(f"입력이 너무 큽니다({len(input)} 바이트, 최대 {max_bytes})")
        with self.state:
            self.latest += 1
            me, cur = self.latest, self.current
        if cur:
            self._kill(cur[1])                               # 앞선 요청 취소
        with self.slot:
            if me != self.latest:
                raise SuggestCancelled("더 새 제안 요청이 와서 취소됨")
            proc = paper_os.popen_tree(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd)
            with self.state:
                self.current = (me, proc)
                self.active += 1
                self.max_active = max(self.max_active, self.active)
            result = {}

            def talk():
                try:
                    result["out"], result["err"] = proc.communicate(input)
                except (OSError, ValueError):
                    pass
            t = threading.Thread(target=talk, name="suggest-io", daemon=True)
            t.start()
            started, reason, misses = time.monotonic(), None, 0
            try:
                while t.is_alive():
                    if me != self.latest:
                        reason = "cancelled"
                    elif time.monotonic() - started > timeout:
                        reason = "timeout"
                    else:
                        rss = _rss_mb(proc.pid)
                        if rss is None and proc.poll() is None:  # 살아 있는데 RSS를 못 읽음 → 감시 불가
                            misses += 1
                            if misses >= self.rss_miss_limit:
                                reason = "unmonitored"
                        elif rss is not None:
                            misses = 0
                            if rss > self.mem_mb:
                                reason = f"memory {rss:.0f}MB"
                    if reason:
                        break
                    t.join(self.poll)
            finally:
                if reason or t.is_alive():
                    self._kill(proc)
                t.join(10)
                if proc.poll() is None:
                    self._kill(proc)
                    proc.wait()
                paper_os.release_tree(proc)
                with self.state:
                    self.active -= 1
                    if self.current and self.current[0] == me:
                        self.current = None
            if reason is None and me != self.latest:            # 앞선 요청이 끝나기 전에 새 요청이 와서 끊긴 경우
                reason = "cancelled"
            if reason is None and proc.returncode is not None and proc.returncode < 0:
                reason = f"signal {-proc.returncode}"
            if reason and reason.startswith("signal"):
                raise SuggestFailed(f"citekey 제안 프로세스가 신호로 끝남({reason})")
            if reason == "cancelled":
                raise SuggestCancelled("더 새 제안 요청이 와서 취소됨")
            if reason == "timeout":
                raise SuggestFailed(f"citekey 제안이 {timeout}초를 넘어 중단함")
            if reason == "unmonitored":
                raise SuggestFailed(f"메모리 감시 불가: 하위 프로세스 RSS를 {self.rss_miss_limit}번 연속 읽지 못해 중단함")
            if reason:
                raise SuggestFailed(f"citekey 제안이 메모리 예산({self.mem_mb}MB)을 넘어 중단함({reason})")
            return subprocess.CompletedProcess(cmd, proc.returncode, result.get("out", b""), result.get("err", b""))


RUNNER = SuggestRunner()


def _key(ck):
    return catalog.normalize_citekey(ck).casefold()


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def _file_sha(path):
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def same_file_in(folder, digest, limit_mb=1024):
    """folder의 PDF 가운데 sha256이 같은 첫 파일(없으면 None). 합계가 limit_mb를 넘으면 찾지 않는다."""
    folder = Path(folder)
    if not digest or not folder.is_dir():
        return None
    files = sorted(p for p in folder.glob("*.pdf") if p.is_file())
    if sum(p.stat().st_size for p in files) > limit_mb * 1024 * 1024:
        return None
    for p in files:
        st = p.stat()
        key = (str(p), st.st_size, st.st_mtime_ns)
        if key not in _HASHES:
            _HASHES[key] = _file_sha(p)
        if _HASHES[key] == digest:
            return p
    return None


def conflicts(settings, citekey, digest=None, registry=None, runs=None):
    """→ [{"where", "detail", "same_file", "blocking"}]"""
    low = _key(citekey)
    out = []
    papers = Path(settings.papers_dir)
    if papers.is_dir():
        for p in papers.glob("*.pdf"):
            if _key(p.stem) == low:
                same = bool(digest) and _file_sha(p) == digest
                out.append({"where": "papers", "detail": f"papers/{p.name}", "same_file": same,
                            "blocking": True})
    reg = catalog.load_registry(settings) if registry is None else registry
    hit = next((k for k in reg if _key(k) == low), None)
    if hit:
        out.append({"where": "registry", "detail": f"등록부 {hit}: {str(reg[hit].get('title') or '')[:80]}",
                    "same_file": False, "blocking": True})
    up = Path(settings.uploads_dir)
    if up.is_dir():
        pat = re.compile(rf"^{re.escape(low)}(?:-\d+)?$")
        for p in sorted(up.glob("*.pdf")):
            if pat.match(_key(p.stem)):
                same = bool(digest) and _file_sha(p) == digest
                out.append({"where": "upload", "detail": f"web/uploads/{p.name}", "same_file": same,
                            "blocking": not same})
    if not out:
        runs = catalog.scan_runs(settings) if runs is None else runs
        n = sum(1 for r in runs if _key(str(r.get("citekey") or "")) == low)
        if n:
            out.append({"where": "run", "detail": f"이 citekey의 해설 run {n}개", "same_file": False, "blocking": False})
    return out


def check(settings, citekey, digest=None):
    """citekey 검사 → {"citekey", "ok", "errors", "warnings", "conflicts"}. ok = 형식 맞음 + 막는 겹침 없음."""
    ck = catalog.normalize_citekey(citekey if isinstance(citekey, str) else "")
    errors, warnings = [], []
    problem = catalog.citekey_problem(ck)
    if problem:
        errors.append(problem)
        return {"citekey": ck, "ok": False, "errors": errors, "warnings": warnings, "conflicts": []}
    if not CONVENTION_RE.match(ck):
        warnings.append("관례(첫 저자 성 소문자 + 연도 4자리 + 제목 핵심어, 예 hong2025sample)와 모양이 다르다")
    found = conflicts(settings, ck, digest)
    for c in found:
        if c["where"] == "papers":
            errors.append(f"이미 {c['detail']}가 있다" + (" (같은 파일: 등록된 citekey로 생성한다)" if c["same_file"] else ""))
        elif c["where"] == "registry":
            errors.append(f"이미 {c['detail']}")
        elif c["where"] == "upload":
            (warnings if c["same_file"] else errors).append(
                f"{c['detail']}" + ("는 같은 파일이라 다시 쓴다" if c["same_file"] else "가 다른 파일로 이미 있다"))
        else:
            warnings.append(c["detail"])
    return {"citekey": ck, "ok": not errors, "errors": errors, "warnings": warnings, "conflicts": found}


def run_suggest(settings, data, runner=None, timeout=60):
    """paper_run citekey - 실행 → 제안 JSON(dict). 실패하면 SuggestFailed(새 요청에 밀리면 SuggestCancelled)."""
    limit = settings.max_upload_mb * 1024 * 1024
    if len(data or b"") > limit:                               # 입력 크기 재검사
        raise SuggestFailed(f"PDF가 너무 큽니다(최대 {settings.max_upload_mb}MB)")
    cmd = [str(settings.pipeline_python), str(settings.paper_run), "citekey", "-"]
    runner = RUNNER if runner is None else runner
    kw = {"max_bytes": limit} if isinstance(runner, SuggestRunner) else {}
    try:
        p = runner(cmd, input=data, capture_output=True, timeout=timeout, cwd=str(settings.workspace), **kw)
    except SuggestFailed:
        raise
    except (OSError, subprocess.SubprocessError) as e:
        raise SuggestFailed(f"citekey 제안 명령을 실행하지 못함: {type(e).__name__}")
    try:
        out = json.loads(p.stdout.decode("utf-8") if isinstance(p.stdout, bytes) else p.stdout)
    except (ValueError, AttributeError, UnicodeDecodeError):
        out = None
    if not isinstance(out, dict):
        tail = (p.stderr.decode("utf-8", "replace") if isinstance(p.stderr, bytes) else str(p.stderr or ""))
        raise SuggestFailed("citekey 제안 출력이 JSON이 아님: " + " / ".join(tail.strip().splitlines()[-2:])[:300])
    if p.returncode != 0 or out.get("error"):
        raise SuggestFailed(str(out.get("error") or f"종료 코드 {p.returncode}"))
    return out


def _with_suffix(base, c):
    """base + 접미사 c가 citekey 한도를 넘으면 base 끝을 줄여 맞춘다."""
    stem = base
    while stem and not catalog.valid_citekey(stem + c):
        stem = stem[:-1].rstrip("-_.")
    return stem + c if stem else ""


def suggest(settings, data, runner=None):
    """업로드 바이트 → 제안 + 겹침 검사 결과. 기본 제안이 겹치면 a, b, … 를 붙인 첫 빈 이름(resolve_meta와 같은 방식)."""
    digest = sha256(data)
    raw = run_suggest(settings, data, runner)
    base = str(raw.get("citekey") or "")
    from .jobs import sanitize_citekey                       # 순환 import를 피한다
    base = sanitize_citekey(base) or "anon"
    registry, runs = catalog.load_registry(settings), catalog.scan_runs(settings)
    chosen, notes = None, []
    for cand in [base] + [_with_suffix(base, c) for c in "abcdefghijklmnopqrstuvwxyz"]:
        if not cand:
            continue
        found = conflicts(settings, cand, digest, registry, runs)
        if not any(c["blocking"] for c in found):
            chosen = cand
            break
        notes += [f"{cand}: {c['detail']}" + (" (같은 파일)" if c["same_file"] else "") for c in found if c["blocking"]]
    if chosen is None:
        chosen = ""
        notes.append("a~z 접미사가 모두 겹친다. 직접 적는다")
    same = same_file_in(settings.papers_dir, digest)        # 제안 이름과 다르더라도 같은 파일이 Papers에 있으면 알린다
    result = check(settings, chosen, digest) if chosen else {"ok": False, "errors": notes[-1:], "warnings": [],
                                                              "conflicts": []}
    return {"suggested": chosen, "base": base, "sha256": digest, "parts": raw, "collisions": notes,
            "same_as_papers": f"papers/{same.name}" if same else None,
            "check": result}
