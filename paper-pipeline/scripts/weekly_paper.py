"""주간 논문 학습 실행기(weekly_paper.py, 선택 기능·기본 꺼짐). 커리큘럼(<자료 폴더>/config/curriculum.yaml)이 있으면 켜진다.
커리큘럼에 따라 다음 논문을 준비(paper_run)하고, 매주 월요일 안내를 안내 폴더(guide_dir)에 새 파일로 만든다. 결과는 JSON으로 표준 출력한다.
macOS·Linux만(Windows에서는 멈춘다). 커리큘럼이 없으면 "꺼져 있음"으로 끝난다(종료 코드 1, 아무것도 쓰지 않음).

명령
  precheck guide|prepare    Orca precheck. 할 일이 있으면 0, 없으면(또는 잠금) 1. 모델 호출 없음
  prepare [--week N] [--dry-run]
                            이번 주 월요일 ~ 오늘+prepare_ahead_days 안의 주차 가운데 PDF가 있고 결과가 없는 가장 이른 1편을
                            paper_run read(멈춘 run이 있으면 resume)로 실행하고 progress.jsonl에 기록한다
  guide [--week N] [--out DIR] [--new-version] [--skeleton]
                            이번 주(월요일 기준) 안내를 만든다. 노트 상태에 따라 full·reading-only·skeleton.
                            그 주 안내 파일이 이미 있으면 만들지 않는다(--new-version이면 " v2"로 새 파일)
                            <자료 폴더>/config/weekly-tutor.yaml이 있으면 0절 뒤에 "이번 주 7일 계획 (튜터)" 절(링크, 모델 없음, weekly_tutor.py)
  check <안내.md>           저장된 안내의 점검(frontmatter, 7절 구조, 산문 근거·쪽·숫자 규칙). 모델 호출 없음
  status                    주차별 PDF·준비·안내 상태. weekly-tutor.yaml이 있으면 주차마다 tutor(튜터 진행, 읽기만, weekly_tutor.py)
  fetch --week N            공식 공개 경로(pdf_urls)에서 PDF를 받는다(robots.txt 준수, 기존 파일은 건드리지 않음).
                            자동화는 이 명령을 부르지 않는다(사용자가 수동 실행). 받은 뒤 쪽수·arXiv 판 표시를 기록한다
  공통: --today YYYY-MM-DD(오늘 날짜 대신 쓸 날짜. 기본은 Asia/Seoul 오늘)

변형(설계 06 3.3~3.5절)
  full          verified run 노트가 있을 때. 결정적 절(0·3·4·5.1·5.2·7·8·9·10)은 노트 행을 그대로 옮기고, 산문 절(1·2·5.3·6)은
                도구 없는 claude -p 1회(점검 불통과면 오류 목록을 붙여 1회 더)로 받아 guide_check를 통과한 것만 싣는다
  reading-only  검증 노트가 없을 때(원문 미확보·준비 전·needs-fix·안전 분류기 중단·실패). 사실 절을 비우고 사유 배너를 단다
  skeleton      노트는 verified인데 Claude 호출 실패·안전 중단·점검 2회 불통과·--skeleton. 산문 절을 "자동 요약 생략"으로 둔다

guide_check(결정적, 모델 없음. check_prose)
  1 요약·[논문 정의]·[배경]·질문·연결 항목은 refs가 비어 있지 않다   2 refs의 ID가 노트에 있다(요약·논문 정의는 [사실-p.N] 행 또는 (저자) 한계 L만)
  3 문장의 p.N이 refs 행의 쪽과 같다   4 문장 속 숫자가 refs 행(주장·쪽·표·인용) 또는 한계 문장에 글자 그대로 있다
  5 사용자 확인 대기 행(state.json result.user_queue, 있을 때만)과 그 행을 근거로 한 한계를 근거로 쓰지 않았다(4절에는 [확인 대기] 표시)
  6 7절(직접 작성)은 템플릿 그대로다. check 명령은 1·2·5.3·6절의 줄을 산문 원본에서 다시 렌더링해 글자 그대로 비교하고(삭제·교체·추가 탐지),
    본문에 찍힌 근거·쪽도 노트와 대조한다
  무인 실행 게이트: scripts/bash_gate.py(PreToolUse 훅)가 permission_mode가 bypassPermissions인 세션에서 허용 목록의 명령만 통과시킨다.
  커리큘럼 gate: true면 precheck가 paper-pipeline/.claude/settings.json을 정적으로 검사하고, 문제가 있으면 거절한다(종료 코드 2, gate_problem):
    disableAllHooks·allowManagedHooksOnly가 켜져 있지 않음, PreToolUse·matcher "Bash"에 type "command"인 훅이 이 저장소의 scripts/bash_gate.py를
    실행 가능한 Python으로 부름, 훅 항목에 "onFailure": "block"이 있음(없음·"continue"·다른 값은 거절),
    동기 차단을 끄는 옵션(async·asyncRewake·if·5초 미만 timeout)이 없음.
    의도한 동작: 기존 settings.json에 onFailure 줄이 없으면 그 줄을 더할 때까지 precheck가 2로 멈춘다(게이트 없이 돌지 않는 쪽으로 멈춤).
    한계: 이 파일 하나만 본다. 사용자·local·관리자 설정과 실행 인자(--settings 등)가 고른 실제 값, 훅이 실제로 막는지는 못 본다 →
    전환 때 무인 세션에서 실제로 막히는지 확인한다(계획서 V9).
  한계: 숫자·행·쪽의 글자 일치만 본다. 조건 누락·해석 오류·원문 자체의 오류는 잡지 못한다. 구조 숫자(p.N, 행 ID R1·C3·L2, S0, RQ1,
  N차·N주차·N단계·N절·N장·N번째. 뒤에 한글이 이어지면 구조 숫자가 아니다)는 숫자 점검에서 뺀다. 숫자 점검은 용어 이름(term)에도 적용한다.
  한계 L은 [사실-p.N] 태그가 있는 (저자) 항목만 사실 근거이고 (AI) [해석] 항목은 질문·연결의 참조로만 쓸 수 있다.

저장·기록
  안내: <guide_dir>/<월요일 YYYY-MM-DD> W<NN> <citekey>.md (새 파일만. 기존 안내는 열지도 고치지도 않는다)
  Notion 사본: 저장 직후 notion_sync.push_guide로 AI 결과 절(7절 제외)을 주간 학습 행 본문에 덮어쓴다(커리큘럼 notion 블록과
    <자료 폴더>/config/.env의 NOTION_TOKEN이 모두 있을 때만). 원본은 안내 파일
  산문 원본·프롬프트·호출 로그·추출본: <기록 폴더>/weekly/{prose,prompts,raw,logs,extract}/   진행 기록: <기록 폴더>/weekly/progress.jsonl(추가만)
  잠금: <기록 폴더>/weekly/lock에 paper_os.lock(flock LOCK_EX|LOCK_NB). 프로세스가 죽으면 커널이 풀어 stale 잠금이 없다. 파일에는 마지막 소유자(pid·명령·시각)만 남는다
  안내 파일은 임시 파일에 다 쓴 뒤 os.link로 공개한다(미완성 파일·덮어쓰기 없음). 산문 원본(prose/)을 먼저 저장한다
  prepare는 paper_run을 새 프로세스 그룹으로 실행하고 시간 초과 때 그룹 전체를 종료한다. 시도 횟수는 시작 기록 기준이다
  읽기 전용: <기록 폴더>/runs/, <기록 폴더>/<citekey>/, <결과 폴더>/runs/, PDF 폴더(fetch는 새 파일만 추가), curriculum.yaml,
    weekly-tutor.yaml과 (그 파일이 있을 때 status만) <웹 상태 폴더>/tutor/sessions/, <기록 폴더>/exports/tutor-export.jsonl
  위치: 기록·결과·PDF·노트 폴더는 설정(settings.yaml)에서, 안내 속 상대 경로는 그 폴더들의 공통 상위 폴더(BASE) 기준이다

이어 하기 정책(prepare): 실패 코드 model_call_failed·model_timeout, 상태 interrupted, 또는 1시간 넘게 갱신이 없는 running만
  다음 슬롯에서 resume한다(run당 max_attempts, 처음 실행 포함). model_safety_stop·invalid_output·integrity 등은 자동 재시도 없이
  사용자 판단으로 남긴다. needs-fix도 재시도하지 않는다(/paper-verify는 사용자가 요청).

종료 코드: precheck 0 할 일 있음 / 1 없음(꺼져 있음 포함) / 2 게이트 확인 실패·설정 오류·예상 못 한 오류 · prepare 0 verified / 1 needs-fix / 2 실패·대상 없음·잠금 · guide 0 저장 / 1 할 일 없음 / 2 실패
          check 0 통과 / 1 불통과 · status·fetch 0(fetch 실패는 2)
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
import traceback
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

import extract_pdf
from check_quotes import load_pages
from common import LIBRARY, NOTES, PAPERS, RECORDS, RESULTS, SETTINGS, config_file, paper_os, read_note, result_path
from pass1_pages import select as pass1_select
import weekly_tutor

HERE = Path(__file__).resolve()
ROOT = HERE.parent.parent                      # paper-pipeline
try:                                           # 안내에 적는 상대 경로의 기준(설정 위치들의 공통 상위 폴더)
    BASE = Path(os.path.commonpath([PAPERS, RECORDS, NOTES, SETTINGS["notes_dir"]]))
except ValueError:                             # 드라이브가 서로 다르면(Windows) 공통 폴더가 없다 → 자료 폴더 기준(그 밖은 절대 경로로 적힌다)
    BASE = LIBRARY
CURRICULUM_KEYS = {"start_monday", "timezone", "guide_time", "guide_dir", "prepare_ahead_days", "max_attempts", "claude_model", "stages", "weeks",
                   "backups", "connection_elements", "notion", "gate", "prepare_slot", "curriculum_label"}   # backups: 예비 논문 목록(사람용, 코드는 읽지 않는다)
RESUMABLE = {"model_call_failed", "model_timeout"}
RUNNING_STALE_SECONDS = 3600
KILL_GRACE_SECONDS = 30
ELEMENTS = ["연구 질문"]                         # 6절 연결 요소. load_curriculum이 커리큘럼 connection_elements로 바꾼다
COUNTS = {"summary": (3, 4), "terms": (3, 6), "questions": (3, 5), "connections": (2, 4)}
KINDS = {"논문 정의", "배경", "배경-출처 없음"}
FACT_RE = re.compile(r"\[사실-p\.(\d+)\]")
ROW_ID = re.compile(r"[RC]\d+")
LIMIT_ID = re.compile(r"L(\d+)")
ROW_ID_ANY = re.compile(r"(?<![A-Za-z0-9])([RC]\d+)(?![0-9])")
REF_TOKEN_RE = re.compile(r"p\.\d+|(?<![A-Za-z0-9])[RCL]\d+(?![0-9])")   # 근거 쪽에서 뺄 참조 토큰(행 ID·쪽)
STRUCT_NUM_RE = re.compile(r"p\.\d+|(?<![A-Za-z0-9])[RCL]\d+(?![0-9])|(?<![A-Za-z0-9])S\d(?![0-9])|RQ\d|\d+(?:차|주차|단계|절|장|번째)(?![가-힣])")
NUM_RE = re.compile(r"\d+(?:\.\d+)?")
FIG_RE = re.compile(r"(?:표|그림|Table|Tab\.|Figure|Fig\.?)\s*\d+[A-Za-z]?", re.I)
CLAUDE_ARGS = [SETTINGS["claude_command"], "-p", "--safe-mode", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
               "--disable-slash-commands", "--output-format", "json"]


class Paths:
    """경로 묶음. 테스트는 임시 폴더로 바꿔 끼운다(weekly_paper.P = Paths(...))."""

    def __init__(self, root=ROOT, workspace=None, guide_dir=None, curriculum=None):
        self.root = Path(root)
        self.workspace = BASE if workspace is None else Path(workspace)     # 시험은 임시 폴더(그 안의 papers)
        self.cache = RECORDS if self.root == ROOT else self.root / "cache"   # 시험용 root는 자기 폴더의 cache
        self.runs = self.cache / "runs"
        self.weekly = self.cache / "weekly"
        self.progress = self.weekly / "progress.jsonl"
        self.lock = self.weekly / "lock"
        self.papers = PAPERS if workspace is None else self.workspace / "papers"
        self._notes = Path(SETTINGS["notes_dir"]) if workspace is None else self.workspace / "notes"   # guide_dir가 비었을 때의 상위
        self.curriculum = Path(curriculum) if curriculum else config_file("curriculum.yaml")
        self.web = Path(SETTINGS["web_dir"]) if workspace is None else self.workspace / "web"          # 튜터 진행(status가 읽기만)
        self.tutor_plan = config_file("weekly-tutor.yaml") if workspace is None else self.workspace / "weekly-tutor.yaml"   # 있으면 7일 계획
        self.prompt = self.root / "config" / "prompts" / "guide.md"
        self.paper_run = self.root / "scripts" / "paper_run.py"
        self._guide_dir = Path(guide_dir) if guide_dir else None

    def guide_dir(self, cur):
        """--out·시험 폴더 → 커리큘럼 guide_dir(이미 있는 폴더의 절대 경로, ~ 허용, 링크 아님) → 비면 <노트 폴더>/weekly(없으면 첫 저장 때 만든다).
        상대 경로·없는 폴더·링크면 멈춘다(오타로 엉뚱한 곳에 새 폴더를 만들지 않게)."""
        if self._guide_dir:
            return self._guide_dir
        given = str(cur.get("guide_dir") or "").strip()
        if not given:
            return self._notes / "weekly"
        g = Path(given).expanduser()
        if not g.is_absolute() or not g.is_dir() or paper_os.is_link(g):
            raise SystemExit(f"curriculum guide_dir는 이미 있는 폴더의 절대 경로여야 한다(~ 허용, 링크 아님, 비우면 <노트 폴더>/weekly): {given!r} ({cur.get('_path')})")
        return g.resolve()


P = Paths()


# ── 공용 ──

def now_iso():
    return datetime.datetime.now().isoformat(timespec="seconds")


def sha_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def code_sha():
    return sha_file(HERE)[:12]


def rel(path):
    p = Path(path)
    try:
        return str(p.resolve().relative_to(P.workspace.resolve()))
    except ValueError:
        return str(p)


def print_json(obj):
    json.dump(obj, sys.stdout, ensure_ascii=False, indent=2, default=str)
    print()


def clean(s):
    """표 칸·한 줄용: 공백 정규화, 표 구분자 치환."""
    return re.sub(r"\s+", " ", str(s if s is not None else "")).replace("|", "｜").strip()


def md_section(text, heading):
    """heading으로 시작하는 Markdown 절(제목 줄 포함) → 같은 수준 이상의 다음 제목 전까지."""
    m = re.search(rf"^(#+) {re.escape(heading)}[^\n]*\n", text, re.M)
    if not m:
        return ""
    end = re.search(rf"^#{{1,{len(m.group(1))}}} ", text[m.end():], re.M)
    return text[m.start():m.end() + (end.start() if end else len(text))].strip()


def section_lines(body, heading):
    sec = md_section(body, heading)
    return [l.rstrip() for l in sec.splitlines()[1:] if l.strip() and not l.strip().startswith("<!--")]


# ── 커리큘럼·날짜 ──

def load_curriculum(path=None):
    global ELEMENTS
    path = Path(path) if path else P.curriculum
    cur = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(cur, dict):
        raise SystemExit(f"curriculum이 '이름: 값' 형식이 아니다: {path}")
    unknown = sorted(str(k) for k in cur if k not in CURRICULUM_KEYS)
    if unknown:                                # 오타(예: gates)로 게이트·Notion이 조용히 꺼지지 않게
        raise SystemExit(f"curriculum에 모르는 칸: {', '.join(unknown)} ({path}. 쓸 수 있는 칸: {', '.join(sorted(CURRICULUM_KEYS))})")
    els = cur.get("connection_elements") or ["연구 질문"]
    if not isinstance(els, (list, dict)):
        raise SystemExit(f"curriculum connection_elements는 목록이나 '이름: 표시 이름'이어야 한다: {els!r}")
    ELEMENTS = list(els)
    ELEMENT_LABELS.clear()
    ELEMENT_LABELS.update({str(k): str(v) for k, v in els.items()} if isinstance(els, dict) else {str(e): str(e) for e in els})
    start = cur.get("start_monday")
    if isinstance(start, str):
        start = datetime.date.fromisoformat(start)
    if not isinstance(start, datetime.date) or start.weekday() != 0:
        raise SystemExit(f"curriculum start_monday가 월요일 날짜가 아니다: {start}")
    weeks = sorted(cur.get("weeks") or [], key=lambda w: int(w["week"]))
    seen = set()
    for i, w in enumerate(weeks, 1):
        if int(w["week"]) != i:
            raise SystemExit(f"curriculum weeks가 1부터 연속이 아니다: {w['week']}")
        if w["citekey"] in seen:
            raise SystemExit(f"curriculum citekey 중복: {w['citekey']}")
        seen.add(w["citekey"])
        w["week"] = i
        w["monday"] = start + datetime.timedelta(days=7 * (i - 1))
        w.setdefault("pdf", rel(P.papers / f"{w['citekey']}.pdf"))
    cur["weeks"], cur["start_monday"], cur["_path"] = weeks, start, str(path)
    return cur


def today_date(override=None, tz="Asia/Seoul"):
    if override:
        return datetime.date.fromisoformat(override)
    return datetime.datetime.now(ZoneInfo(tz)).date()


def monday_of(d):
    return d - datetime.timedelta(days=d.weekday())


def current_week(cur, today):
    m = monday_of(today)
    return next((w for w in cur["weeks"] if w["monday"] == m), None)


def week_entry(cur, n):
    return next((w for w in cur["weeks"] if w["week"] == n), None)


def stage_name(cur, code):
    return f"{code} {(cur.get('stages') or {}).get(code, '')}".strip()


# ── 진행 기록·잠금 ──

def log_progress(**fields):
    P.weekly.mkdir(parents=True, exist_ok=True)
    line = {"ts": now_iso(), **fields}
    with paper_os.open_text(P.progress, "a") as f:
        f.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
    return line


def read_progress():
    if not P.progress.exists():
        return []
    out = []
    for ln in P.progress.read_text(encoding="utf-8").splitlines():
        if ln.strip():
            try:
                out.append(json.loads(ln))
            except json.JSONDecodeError:
                continue
    return out


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _read_lock_info():
    try:
        info = json.loads(P.lock.read_text(encoding="utf-8"))
        return info if isinstance(info, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def lock_holder():
    """잠금이 잡혀 있으면(flock) 마지막 소유자 정보(dict), 아니면 None. 프로세스가 죽으면 커널이 풀어 stale 잠금이 없다."""
    if not P.lock.exists():
        return None
    try:
        fd = os.open(P.lock, os.O_RDONLY)
    except OSError:
        return None
    try:
        try:
            paper_os.lock(fd)
        except OSError:
            return _read_lock_info() or {"pid": None, "cmd": "unknown", "ts": None}
        return None                                # 닫으면 잠금이 풀린다
    finally:
        os.close(fd)


class Locked(Exception):
    pass


class Lock:
    """<기록 폴더>/weekly/lock에 paper_os.lock(flock LOCK_EX|LOCK_NB)을 건다. 잡혀 있으면 Locked. 파일은 지우지 않고 마지막 소유자 정보만 담는다."""

    def __init__(self, cmd):
        self.cmd, self.fd = cmd, None

    def __enter__(self):
        P.weekly.mkdir(parents=True, exist_ok=True)
        fd = paper_os.open_nofollow(P.lock, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            paper_os.lock(fd)
        except OSError:
            holder = _read_lock_info()
            os.close(fd)
            raise Locked(f"다른 실행이 진행 중({holder.get('cmd')} pid {holder.get('pid')} {holder.get('ts')})")
        os.ftruncate(fd, 0)
        os.write(fd, json.dumps({"pid": os.getpid(), "cmd": self.cmd, "ts": now_iso()}, ensure_ascii=False).encode("utf-8"))
        os.fsync(fd)
        self.fd = fd
        return self

    def __exit__(self, *_):
        if self.fd is not None:
            try:
                os.close(self.fd)                  # 닫으면 잠금이 풀린다
            finally:
                self.fd = None


# ── 실행 기록(paper_run) 조회 ──

def run_summaries(ck):
    """<기록 폴더>/runs/*-<citekey>/state.json → 시간순 요약 목록(읽기만)."""
    out = []
    for d in sorted(P.runs.glob(f"*-{ck}")):
        f = d / "state.json"
        if not f.is_file():
            continue
        try:
            st = json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if st.get("citekey") != ck:
            continue
        res = st.get("result") or {}
        note, report = res.get("note"), res.get("report")
        try:                                   # 결과 폴더를 옮겨도 지금 결과 폴더에서 찾는다(링크·해석 못 하는 기록은 쓰지 않음). 시험용 root는 기록 그대로
            if P.root == ROOT:
                note, report = (str(result_path(st, RESULTS, x)) if x and isinstance(x, str) else x for x in (note, report))
        except ValueError:
            note = report = None
        out.append({"run_id": st.get("run_id", d.name), "command": st.get("command"), "status": st.get("status"),
                    "failure": (st.get("failure") or {}).get("code"), "failure_detail": (st.get("failure") or {}).get("detail"),
                    "pipeline": res.get("pipeline"), "note": note if note and Path(note).is_file() else None,
                    "report": report if report and Path(report).is_file() else None, "note_sha256": res.get("note_sha256"), "updated": st.get("updated"),
                    "dir": str(d), "user_sample": res.get("user_sample") or [], "user_queue": res.get("user_queue") or []})
    return out


FAILURE_NAMES = {"model_safety_stop": "안전 분류기 중단(자동 분석 불가, 직접 독해 대상)", "model_call_failed": "모델 호출 실패",
                 "model_timeout": "모델 호출 시간 초과", "invalid_output": "출력 형식 오류(2회)", "integrity": "기록 무결성 오류",
                 "format_unrecognized": "노트 형식 미인식", "interrupted": "중단됨", "running": "실행 중(또는 비정상 종료)"}


def failure_text(run):
    code = run.get("failure") or run.get("status")
    return f"{run['run_id']}: {FAILURE_NAMES.get(code, code)}"


def note_source(entry):
    """안내의 근거 run → (run 요약 또는 None, 없는 사유)."""
    runs = run_summaries(entry["citekey"])
    if entry.get("source_run"):
        r = next((x for x in runs if x["run_id"] == entry["source_run"]), None)
        if not r:
            return None, f"source_run {entry['source_run']} 실행 기록 없음"
        if r["status"] not in ("verified", "needs-fix") or not r["note"]:
            return None, f"source_run {entry['source_run']}에 최종 노트 없음({r['status']})"
        return r, None
    done = [r for r in runs if r["status"] in ("verified", "needs-fix") and r["note"]]
    if done:
        return done[-1], None
    if runs:
        return None, failure_text(runs[-1])
    return None, "검증 run 없음(준비 전)"


def attempts_of(run_id):
    """처음 실행 1회 + resume 시도 수. 시작 기록(status started)을 기준으로 세고, 시작 기록 없이 남은 완료 기록(옛 형식)도 같은 attempt 번호로 합친다."""
    keys = set()
    for i, l in enumerate(read_progress()):
        if l.get("cmd") == "prepare" and l.get("action") == "resume" and l.get("run_id") == run_id:
            keys.add(("attempt", l["attempt"]) if l.get("attempt") is not None else ("line", i))
    return 1 + len(keys)


def _stale_running(run):
    try:
        upd = datetime.datetime.fromisoformat(run.get("updated") or "")
    except ValueError:
        return True
    return (datetime.datetime.now() - upd).total_seconds() > RUNNING_STALE_SECONDS


def prep_status(cur, entry):
    """주차 1건의 준비 상태. state: verified | needs-fix | resumable | blocked | running | no_pdf | ready"""
    ck = entry["citekey"]
    pdf = P.workspace / entry["pdf"]
    s = {"citekey": ck, "pdf": pdf.is_file(), "run_id": None, "state": None, "detail": ""}
    src, _ = note_source(entry)
    if src:
        s.update(state=src["pipeline"] or src["status"], run_id=src["run_id"], detail=f"노트 {Path(src['note']).name}")
        return s
    runs = run_summaries(ck)
    if runs:
        last = runs[-1]
        s["run_id"] = last["run_id"]
        n, maxn = attempts_of(last["run_id"]), int(cur.get("max_attempts", 3))
        if last["status"] in ("verified", "needs-fix"):
            s.update(state="blocked", detail=f"{last['run_id']}: {last['status']}인데 최종 노트 파일이 없다")
        elif last["status"] == "running" and not _stale_running(last):
            s.update(state="running", detail=f"{last['run_id']}: 실행 중(갱신 {last.get('updated')})")
        elif last["status"] in ("interrupted", "running") or last["failure"] in RESUMABLE:
            if n < maxn:
                s.update(state="resumable", detail=f"{failure_text(last)} · 시도 {n}/{maxn}")
            else:
                s.update(state="blocked", detail=f"{failure_text(last)} · 시도 {n}/{maxn} 소진")
        else:
            s.update(state="blocked", detail=failure_text(last))
        return s
    if not pdf.is_file():
        s.update(state="no_pdf", detail="원문 PDF 없음")
        return s
    s.update(state="ready", detail="PDF 있음, 준비 전")
    return s


def select_prepare(cur, today, week=None):
    """준비 대상 1편 → (target 또는 None, 살펴본 주차 목록)."""
    this_m = monday_of(today)
    horizon = today + datetime.timedelta(days=int(cur.get("prepare_ahead_days", 14)))
    cands = [w for w in cur["weeks"] if (w["week"] == week if week else this_m <= w["monday"] <= horizon)]
    checked = []
    for w in cands:
        s = prep_status(cur, w)
        checked.append({"week": w["week"], **s})
        if s["state"] in ("ready", "resumable"):
            return {"week": w["week"], "citekey": w["citekey"], "action": "read" if s["state"] == "ready" else "resume",
                    "run_id": s["run_id"], "detail": s["detail"]}, checked
    return None, checked


# ── 모델·실행기 호출(테스트에서 바꿔 끼운다) ──

def _log(path, argv, rc, out, err, sec=None):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    shown = [a if len(a) < 300 else f"<{len(a)}자>" for a in argv]
    paper_os.write_text(path, f"$ {shown}\n# rc {rc} sec {sec}\n--- stdout ---\n{out}\n--- stderr ---\n{err}")


def call_claude(prompt, model, timeout, log_path):
    """새 Claude 세션 1회(도구 없음, 프롬프트는 stdin). → {"ok", "text" | "code", "detail", ...}. 실패·안전 중단은 다시 부르지 않는다."""
    argv = CLAUDE_ARGS + ["--model", model]
    t0 = time.time()
    try:
        p = subprocess.run(paper_os.command_argv(argv), input=prompt, cwd=P.root, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        _log(log_path, argv, None, "", f"timeout {timeout}s")
        return {"ok": False, "code": "model_timeout", "detail": f"claude {timeout}초 초과"}
    except FileNotFoundError:
        return {"ok": False, "code": "model_call_failed", "detail": "claude 실행 파일 없음"}
    _log(log_path, argv, p.returncode, p.stdout, p.stderr, round(time.time() - t0))
    try:
        data = json.loads(p.stdout)
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict):
        return {"ok": False, "code": "model_call_failed", "detail": f"claude rc={p.returncode}, 출력이 JSON 객체가 아님: {(p.stderr or p.stdout)[-200:]}"}
    if p.returncode != 0 or data.get("is_error") or data.get("subtype") != "success":
        return {"ok": False, "code": "model_call_failed",
                "detail": f"claude rc={p.returncode}, subtype={data.get('subtype')}, api_error={data.get('api_error_status')}"}
    ss = data.get("safety_stops")
    if ss not in (None, 0, False):
        if isinstance(ss, (int, float)) and not isinstance(ss, bool) and ss > 0:
            return {"ok": False, "code": "model_safety_stop",
                    "detail": f"safety_stops={ss}(응답이 안전 분류기로 중단됨, 다시 부르지 않음)"}
        return {"ok": False, "code": "model_call_failed", "detail": f"safety_stops 형식 오류: {ss!r}"}
    result = data.get("result")
    if result is not None and not isinstance(result, str):
        return {"ok": False, "code": "model_call_failed", "detail": f"result가 문자열이 아님: {type(result).__name__}"}
    u = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    mu = data.get("modelUsage") if isinstance(data.get("modelUsage"), dict) else {}
    return {"ok": True, "text": result or "", "cost_usd": data.get("total_cost_usd"),
            "duration_ms": data.get("duration_ms"), "models": sorted(mu),
            "usage": {k: u.get(k) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")}}


def run_paper_run(args, timeout):
    """paper_run.py를 새 프로세스 그룹으로 실행 → {"rc", "stdout", "stderr", "seconds", "timeout"}.
    시간 초과면 그룹 전체(claude·codex 자식 포함)에 SIGTERM(paper_run이 interrupted로 기록) → 유예 뒤 그룹이 남아 있으면 SIGKILL."""
    argv = [sys.executable, str(P.paper_run), *args]
    t0 = time.time()
    try:
        proc = subprocess.Popen(argv, cwd=P.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    except OSError as e:
        return {"rc": 2, "stdout": "", "stderr": f"실행 실패: {e}", "seconds": 0, "timeout": False}
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        try:
            out, err = proc.communicate(timeout=KILL_GRACE_SECONDS)
        except subprocess.TimeoutExpired:                      # 그룹 밖으로 달아난 자손이 파이프를 잡고 있으면 끊는다
            for s in (proc.stdout, proc.stderr):
                try:
                    s.close()
                except OSError:
                    pass
            out, err = "", ""
        return {"rc": 2, "stdout": out or "", "stderr": f"timeout {timeout}s\n{err or ''}", "seconds": round(time.time() - t0), "timeout": True}
    return {"rc": proc.returncode, "stdout": out, "stderr": err, "seconds": round(time.time() - t0), "timeout": False}


def _group_alive(pgid):
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _kill_group(proc):
    """프로세스 그룹에 SIGTERM → KILL_GRACE_SECONDS 안에 그룹이 비지 않으면 SIGKILL(부모가 먼저 죽어도 남은 자식을 본다)."""
    for sig, grace in ((signal.SIGTERM, KILL_GRACE_SECONDS), (signal.SIGKILL, 5)):
        if not _group_alive(proc.pid):
            return
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            return
        for _ in range(max(1, int(grace * 2))):
            proc.poll()
            if not _group_alive(proc.pid):
                return
            time.sleep(0.5)


def last_json(text):
    """표준 출력의 마지막 JSON 객체(dict). 객체가 아니면 None."""
    for cand in (text, text[text.rfind("\n{") + 1:] if text.rfind("\n{") >= 0 else None):
        if cand is None:
            continue
        try:
            d = json.loads(cand)
        except json.JSONDecodeError:
            continue
        if isinstance(d, dict):
            return d
    return None


def parse_prose(text):
    t = text.strip()
    m = re.fullmatch(r"```[a-zA-Z]*\n(.*)\n```", t, re.S)
    if m:
        t = m.group(1).strip()
    try:
        d = json.loads(t)
    except json.JSONDecodeError as e:
        i, j = t.find("{"), t.rfind("}")
        d = None
        if 0 <= i < j:
            try:
                d = json.loads(t[i:j + 1])
            except json.JSONDecodeError:
                pass
        if d is None:
            raise ValueError(f"{e.msg}({e.lineno}행)")
    if not isinstance(d, dict):
        raise ValueError("JSON 최상위가 객체가 아니다")
    return d


# ── 노트 읽기·산문 점검 ──

def parse_note(path):
    fm, body = read_note(path)
    fm = fm or {}
    rows = {}
    for line in body.splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
        if len(cells) >= 5 and ROW_ID.fullmatch(cells[0]) and any(cells[1:]):
            m = FACT_RE.search(cells[2])
            rows[cells[0]] = {"id": cells[0], "claim": cells[1], "tag": cells[2], "where": cells[3], "quote": cells[4],
                              "page": int(m.group(1)) if m else None, "fact": bool(m)}
    lim_lines = [l.strip()[1:].strip() for l in section_lines(body, "한계") if l.strip().startswith("-")]
    if not lim_lines:
        lim_lines = [str(x) for x in (fm.get("limitations") or [])]
    limits = []
    for i, l in enumerate(lim_lines, 1):
        m = FACT_RE.search(l) or re.search(r"\|\s*p\.(\d+)\s*$", l)
        limits.append({"id": f"L{i}", "text": l, "page": int(m.group(1)) if m else None,
                       "fact": l.startswith("(저자)") and bool(FACT_RE.search(l)) and "[해석]" not in l and "[추정]" not in l})
    spin = [l.strip()[1:].strip() for l in section_lines(body, "Spin 점검") if l.strip().startswith("-")]
    summary = [l.strip()[1:].strip() for l in section_lines(body, "핵심 요약") if l.strip().startswith("-")]
    samples = []
    for line in md_section(body, "사용자 표본 대조").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")] if line.lstrip().startswith("|") else []
        if len(cells) >= 3 and cells[0].isdigit() and ROW_ID.fullmatch(cells[1]):
            samples.append({"n": int(cells[0]), "id": cells[1], "page": cells[2], "result": cells[3] if len(cells) > 3 else ""})
    return {"path": str(path), "fm": fm, "body": body, "rows": rows, "limitations": limits, "spin": spin,
            "summary": summary, "samples": samples}


def ref_info(note, ref):
    """참조 ID → {"text", "page", "fact", "basis"} 또는 None. basis = 그 항목이 괄호로 인용한 행 ID들(차단 전파용)."""
    if ref in note["rows"]:
        r = note["rows"][ref]
        return {"text": " ".join((r["claim"], r["where"], r["quote"])), "page": r["page"], "fact": r["fact"], "basis": set()}
    m = LIMIT_ID.fullmatch(ref)
    if m and 1 <= int(m.group(1)) <= len(note["limitations"]):
        l = note["limitations"][int(m.group(1)) - 1]
        return {"text": l["text"], "page": l["page"], "fact": l.get("fact", False), "basis": set(ROW_ID_ANY.findall(l["text"]))}
    return None


def numbers_in(text):
    return NUM_RE.findall(STRUCT_NUM_RE.sub(" ", text).replace(",", ""))


def _has_number(corpus, n):
    return re.search(rf"(?<![\d.]){re.escape(n)}(?![\d.])", corpus) is not None


def check_prose(prose, note, blocked=()):
    """산문 JSON → 오류 문장 목록(비어 있으면 통과). 규칙은 모듈 docstring guide_check."""
    errors = []
    if not isinstance(prose, dict):
        return ["산문 출력이 JSON 객체가 아니다"]
    for key, (lo, hi) in COUNTS.items():
        items = prose.get(key)
        if not isinstance(items, list):
            errors.append(f"{key}: 목록이 없다")
            continue
        if not lo <= len(items) <= hi:
            errors.append(f"{key}: 항목 수 {len(items)}개(허용 {lo}~{hi})")
        for i, it in enumerate(items, 1):
            tag = f"{key}[{i}]"
            if not isinstance(it, dict) or not isinstance(it.get("text"), str) or not it["text"].strip():
                errors.append(f"{tag}: text 없음")
                continue
            text, refs = it["text"], it.get("refs") or []
            if not isinstance(refs, list) or any(not isinstance(r, str) for r in refs):
                errors.append(f"{tag}: refs가 문자열 목록이 아니다")
                continue
            infos = {r: ref_info(note, r) for r in refs}
            unknown = [r for r, v in infos.items() if v is None]
            if unknown:
                errors.append(f"{tag}: 노트에 없는 ID {unknown}")
            blocked = set(blocked)
            bl = [r for r in refs if r in blocked or ((infos.get(r) or {}).get("basis") or set()) & blocked]
            if bl:
                errors.append(f"{tag}: 사용자 확인 대기 행 {bl}(또는 그 행을 근거로 한 한계)을 근거로 썼다")
            kind = it.get("kind") if key == "terms" else None
            if key == "terms":
                if kind not in KINDS:
                    errors.append(f"{tag}: kind 값 오류 {kind!r}")
                if not isinstance(it.get("term"), str) or not it["term"].strip():
                    errors.append(f"{tag}: term 없음")
            need_fact = key == "summary" or (key == "terms" and kind == "논문 정의")
            need_refs = need_fact or key in ("questions", "connections") or (key == "terms" and kind == "배경")
            if need_refs and not refs:
                errors.append(f"{tag}: refs가 비어 있다")
            if need_fact:
                nf = [r for r, v in infos.items() if v and not v["fact"]]
                if nf:
                    errors.append(f"{tag}: 사실 행이 아닌 근거 {nf}([해석]·[추정] 행은 요약·정의의 근거로 쓸 수 없다)")
            if key == "terms" and kind == "배경-출처 없음" and refs:
                errors.append(f"{tag}: 배경-출처 없음인데 refs가 있다")
            if key == "connections" and it.get("element") not in ELEMENTS:
                errors.append(f"{tag}: element 값 오류 {it.get('element')!r}")
            checked_text = text + (" " + it["term"] if key == "terms" and isinstance(it.get("term"), str) else "")
            if "|" in checked_text or "\n" in checked_text:
                errors.append(f"{tag}: 문장에 표 구분자·줄바꿈이 있다")
            valid = {r: v for r, v in infos.items() if v}
            pages = {v["page"] for v in valid.values() if v["page"]}
            for pm in re.finditer(r"p\.(\d+)", checked_text):
                if int(pm.group(1)) not in pages:
                    errors.append(f"{tag}: p.{pm.group(1)}이 근거 행의 쪽{sorted(pages)}과 다르다")
            corpus = REF_TOKEN_RE.sub(" ", " ".join(v["text"] for v in valid.values())).replace(",", "")
            for n in numbers_in(checked_text):
                if not _has_number(corpus, n):
                    errors.append(f"{tag}: 숫자 {n}이 근거 행에 글자 그대로 없다")
    return errors


def research_text():
    """<자료 폴더>/config/research.md의 "연구주제 요약" 절 본문(paper_run research_summary와 같은 글). 없으면 ValueError."""
    path = config_file("research.md")
    sec = md_section(path.read_text(encoding="utf-8"), "연구주제 요약")
    body = sec.split("\n", 1)[1].strip() if "\n" in sec else ""
    if not body:
        raise ValueError(f"{path}에 '## 연구주제 요약' 절이 없거나 비어 있다")
    return body


def render_prompt(cur, entry, note, errors):
    """config/prompts/guide.md를 채운다. {{ELEMENTS}}·{{ELEMENTS_BAR}} = 커리큘럼 connection_elements, {{RESEARCH}} = research.md 연구주제 요약."""
    tpl = P.prompt.read_text(encoding="utf-8")
    fm = note["fm"]
    fm_lines = [f"- {k}: {fm.get(k)}" for k in ("problem", "method", "data", "evaluation") if fm.get(k)]
    fm_lines += [f"- key_results[{i + 1}] = R{i + 1}: {x}" for i, x in enumerate(fm.get("key_results") or [])]
    rows = "\n".join(f"| {r['id']} | {r['claim']} | {r['tag']} | {r['where']} | {r['quote']} |" for r in note["rows"].values())
    lims = "\n".join(f"- {l['id']}: {l['text']}" for l in note["limitations"]) or "- (없음)"
    spin = "\n".join(f"- {s}" for s in note["spin"]) or "- (없음)"
    summ = "\n".join(f"- {s}" for s in note["summary"]) or "- (없음)"
    err = ("### 이전 응답의 점검 오류 (모두 고쳐서 JSON 전체를 다시 낸다)\n\n" + "\n".join(f"- {e}" for e in errors)) if errors else ""
    subs = {"WEEK": entry["week"], "STAGE": stage_name(cur, entry["stage"]), "TITLE": entry["title"], "GOAL": entry.get("goal", ""),
            "CONCEPTS": ", ".join(entry.get("concepts") or []) or "없음", "FRONTMATTER": "\n".join(fm_lines) or "- (없음)",
            "SUMMARY": summ, "ROWS": rows or "(행 없음)", "LIMITATIONS": lims, "SPIN": spin, "ERRORS": err,
            "ELEMENTS_BAR": " | ".join(ELEMENTS), "ELEMENTS": "·".join(ELEMENTS), "RESEARCH": research_text()}
    for k, v in subs.items():
        tpl = tpl.replace("{{" + k + "}}", str(v))
    return tpl


# ── 안내 생성 ──

def guide_base(entry):
    return f"{entry['monday'].isoformat()} W{entry['week']:02d} {entry['citekey']}"


def existing_guides(gdir, entry):
    """그 주 안내 파일 이름 목록(이름만 본다. 내용은 열지 않는다)."""
    return sorted(p.name for p in Path(gdir).glob(f"{guide_base(entry)}*.md")) if Path(gdir).is_dir() else []


def next_guide_path(gdir, entry, names):
    if not names:
        return Path(gdir) / f"{guide_base(entry)}.md"
    vers = [int(m.group(1)) for n in names for m in [re.search(r" v(\d+)\.md$", n)] if m]
    return Path(gdir) / f"{guide_base(entry)} v{(max(vers) if vers else 1) + 1}.md"


def pages_for(entry, src):
    """추출 텍스트({쪽: 본문}) 또는 None. run의 src → cache/<ck> → PDF 직접 추출(cache/weekly/extract) 순."""
    ck = entry["citekey"]
    cands = ([Path(src["dir"]) / "src" / ck / "pages.txt"] if src else []) + [P.cache / ck / "pages.txt"]
    for c in cands:
        if c.is_file():
            return load_pages(c)
    pdf = P.workspace / entry["pdf"]
    if pdf.is_file():
        try:
            extract_pdf.extract(pdf, P.weekly / "extract")
            return load_pages(P.weekly / "extract" / ck / "pages.txt")
        except Exception:                       # 추출 실패는 안내 생성을 막지 않는다(쪽 정보만 빠진다)
            return None
    return None


def decide_variant(src, reason):
    if src and src["pipeline"] == "verified":
        return "full", None
    if src:
        return "reading-only", f"검증 노트가 needs-fix({src['run_id']}). 남은 불일치는 실행 보고서(10절) 참고. 재검증은 /paper-verify"
    return "reading-only", reason or "검증 노트 없음"


def prep_text(cur, entry):
    """8절·9절용 준비 상태 문구."""
    s = prep_status(cur, entry)
    return {"verified": f"준비됨(verified, {s['run_id']})", "needs-fix": f"수정 필요(needs-fix, {s['run_id']}) → reading-only 예정",
            "resumable": f"준비 중({s['detail']})", "running": f"실행 중({s['run_id']})", "blocked": f"자동 준비 불가({s['detail']})",
            "no_pdf": "원문 미확보 → PDF 저장 필요", "ready": "준비 전(PDF 있음, 다음 준비 슬롯에서 실행)"}.get(s["state"], s["state"]), s


def fmt_refs(note, refs):
    parts = []
    for r in refs:
        info = ref_info(note, r) if note else None
        parts.append(f"{r} p.{info['page']}" if info and info.get("page") else r)
    return ", ".join(parts)


def line_summary(note, i, s):
    return f"{i}. {clean(s['text'])} (근거: {fmt_refs(note, s.get('refs') or [])})"


def line_term(note, t):
    k = t.get("kind")
    mark = f"[{k}]" + (f" (근거: {fmt_refs(note, t.get('refs') or [])})" if t.get("refs") else "") + (" 확인 권장" if k == "배경-출처 없음" else "")
    return f"| {clean(t.get('term'))} | {clean(t['text'])} | {mark} |"


def line_question(note, i, q):
    return f"- Q{i}. {clean(q['text'])}" + (f" (관련: {fmt_refs(note, q['refs'])})" if q.get("refs") else "")


ELEMENT_LABELS = {"연구 질문": "연구 질문"}           # 요소 → 6절 표시 이름(load_curriculum이 커리큘럼 connection_elements로 바꾼다)


def line_connection(note, c):
    return f"| {ELEMENT_LABELS.get(c.get('element'), c.get('element'))} | {clean(c['text'])} | {fmt_refs(note, c.get('refs') or [])} |"


def samples_line(samples):
    if samples:
        items = ", ".join(f"{s['id']} {s['page']}" for s in samples)
        return f"노트 사용자 표본: {items} → PDF의 그 쪽을 열어 노트 행의 주장·인용이 맞는지 본다."
    return "검증 노트가 없어 표본이 없다. 원문에서 직접 고른 문장 3개를 적고 쪽을 표시한다."


def section7(samples):
    return "\n".join([
        "## 7. 이번 주 학습 활동 (직접 작성)",
        "",
        "> AI는 이 절을 채우지 않는다. 안내를 다시 만들어도 이 파일은 고치지 않는다(새 파일 v2로 만든다).",
        "",
        "### 7.1 나의 정리",
        "- 이 논문이 푸는 문제(한 문장):",
        "- 가장 설득력 있는 근거(쪽):",
        "- 동의하지 않거나 의심스러운 점:",
        "- 내 연구에 가져올 것:",
        "",
        "### 7.2 질문",
        "| # | 질문 | 다음에 확인할 곳 |",
        "|---|---|---|",
        "| 1 | | |",
        "| 2 | | |",
        "",
        "### 7.3 원문 대조 연습 (선택)",
        samples_line(samples),
        "- 결과(일치/불일치)와 메모:",
    ])


def _page_span(a, b):
    return f"p.{a}" if a == b else f"p.{a}–{b}"


def reading_rows(note, p1, pages):
    """3절 표 줄 목록."""
    rows = []
    if p1 and p1.get("pages"):
        ps = p1["pages"]
        first = _page_span(ps[0], ps[1]) if len(ps) >= 2 and ps[1] == ps[0] + 1 else ", ".join(f"p.{x}" for x in ps[:2])
        concl = f", p.{p1['conclusion_page']}(결론)" if p1.get("conclusion_page") and p1["conclusion_page"] not in ps[:2] else ""
        rows.append(f"| 1차 | 제목·초록·서론·결론 | {first}{concl} | 이 논문이 푸는 문제와 결론 |")
    else:
        rows.append("| 1차 | 제목·초록·서론·결론 | p.1–2, 결론 쪽 | 이 논문이 푸는 문제와 결론 |")
    if note and note["rows"]:
        by_page = {}
        order = [r for r in note["rows"].values() if r["id"].startswith("R")] + [r for r in note["rows"].values() if r["id"].startswith("C")]
        for r in order:
            if not r["page"]:
                continue
            d = by_page.setdefault(r["page"], {"ids": [], "figs": [], "where": r["where"]})
            d["ids"].append(r["id"])
            for f in FIG_RE.findall(r["where"]):
                if f not in d["figs"]:
                    d["figs"].append(f)
        picked = [p for p in dict.fromkeys([r["page"] for r in order if r["page"] and r["id"].startswith("R")] +
                                           [p for p, d in by_page.items() if d["figs"]])][:10]
        for p in picked:
            d = by_page[p]
            what = "·".join(d["figs"]) if d["figs"] else clean(d["where"]).replace(f"p.{p}", "").strip(" ,") or "본문"
            rows.append(f"| 2차 | {what} | p.{p} ({'·'.join(d['ids'][:6])}) | 값과 성립 조건 |")
        allp = [r["page"] for r in note["rows"].values() if r["page"]]
        if allp:
            rows.append(f"| 3차(선택) | 방법·한계 절 전체 | {_page_span(min(allp), max(allp))} | 가정·조건·평가 설계 |")
    elif pages:
        rows.append(f"| 2차·3차 | 본문 전체(검증 노트 없음) | {_page_span(1, len(pages))} | 직접 읽으며 결과·조건·한계를 적는다 |")
    return rows


def render_guide(cur, entry, today, variant, vreason, src, note, pages, p1, prose, model):
    """안내 본문 전체 문자열과 frontmatter dict."""
    ck, n = entry["citekey"], entry["week"]
    blocked = sorted(set((src or {}).get("user_queue") or []))
    monday = entry["monday"].isoformat()
    title = entry["title"]
    fm = note["fm"] if note else {}
    verify = fm.get("verify") or {}
    samples = note["samples"] if note else []
    pdf_rel = entry["pdf"]
    pdf_exists = (P.workspace / pdf_rel).is_file()
    note_rel = rel(src["note"]) if src else None
    report_rel = rel(src["report"]) if src and src.get("report") else None
    run_date = f"{src['run_id'][:4]}-{src['run_id'][4:6]}-{src['run_id'][6:8]}" if src else None
    gen_model = model or "none"
    head = [
        "---", "type: weekly-paper", "kind: weekly-guide", "status: draft",
        f"created: \"{today.isoformat()}\"", f"updated: \"{today.isoformat()}\"", f"week: {n}", f"monday: \"{monday}\"",
        f"stage: {json.dumps(stage_name(cur, entry['stage']), ensure_ascii=False)}", f"citekey: \"{ck}\"",
        f"title: {json.dumps(title, ensure_ascii=False)}", "domain: \"Research\"", "agent: claude", f"model: \"{gen_model}\"",
        f"generator: \"weekly_paper.py {code_sha()}\"", f"source_note: {json.dumps(note_rel, ensure_ascii=False)}",
        f"source_run: {json.dumps(src['run_id'] if src else None)}",
        f"source_note_sha256: {json.dumps((src.get('note_sha256') or '')[:12] if src else None)}",
        f"pipeline: {json.dumps(src['pipeline'] if src else 'none')}", f"guide_variant: {variant}",
        f"guide_check: {'pass' if variant == 'full' else 'na'}", f"variant_reason: {json.dumps(vreason, ensure_ascii=False)}",
        f"open_user_items: {len(blocked)}", f"user_samples: {json.dumps([f'{s['id']} {s['page']}' for s in samples], ensure_ascii=False)}",
        "tags: [논문연구, 주간논문]", "---", "",
    ]
    out = head + [f"# {n}주차 ({monday}) {title}", ""]
    out += [
        "> [!info] 이 안내의 근거와 한계",
        "> - 사실 문장은 검증 노트(10절)의 행 ID와 PDF 물리 쪽으로만 썼다. `(근거: R1 p.3)`은 노트 주장-근거표의 행, `L2`는 노트 한계 절의 항목이다. [해석]·[질문]·[배경]은 AI가 쓴 설명이며 원문 사실이 아니다.",
        "> - 노트의 verified는 자동 게이트(인용 대조·Codex 독립 비교·Spin 점검)를 통과했다는 뜻이고, 사람이 검토한 것이 아니다. 같은 입력도 실행마다 판정이 달라질 수 있다.",
        "> - 안내 점검(guide_check)은 산문의 근거 행·쪽·숫자가 노트와 글자 그대로 맞는지만 본다. 조건 누락, 해석의 오류, 원문 자체의 오류는 잡지 못한다. 중요한 문장은 쪽을 열어 직접 확인한다.",
        "",
    ]
    if variant == "reading-only":
        out += ["> [!warning] 읽기 안내판(reading-only)", f"> 검증 노트가 없어 1·2·4·5·6절에 사실을 싣지 않았다. 사유: {clean(vreason)}. 원문을 직접 읽고 7절을 쓴다. 노트가 준비되면 `weekly_paper.py guide --week {n} --new-version`으로 v2를 만든다.", ""]
    elif variant == "skeleton":
        out += ["> [!warning] 뼈대판(skeleton)", f"> 노트는 verified이지만 AI 산문(1·2·5.3·6절)을 싣지 않았다. 사유: {clean(vreason)}. 4·5절의 노트 표는 그대로 옮겼다.", ""]
    authors = ", ".join(entry.get("authors") or [])
    note_state = ("없음" if not src else
                  f"{src['pipeline']} — run {src['run_id']}({run_date}), 인용 대조 {verify.get('quotes', '?')}, Codex 비교 {verify.get('cross_model', '?')}, "
                  f"Spin {verify.get('spin', '?')}, 재독해 {verify.get('rounds', '?')}회. 사용자 표본 대조 "
                  f"{sum(1 for s in samples if s['result'])}/{len(samples)} 기록(사람 검토 전)")
    out += ["## 0. 서지", "", "| 항목 | 값 |", "|---|---|",
            f"| 제목·저자·연도 | {clean(title)} — {clean(authors)} ({entry.get('year', '')}) |",
            f"| 게재처 | {clean(entry.get('venue', ''))} |",
            f"| 원문 | {entry.get('url', '')} · PDF `{pdf_rel}`{' (총 ' + str(len(pages)) + '쪽, 쪽은 PDF 물리 쪽)' if pages else (' (확보됨)' if pdf_exists else ' (**미확보** — ' + clean(entry.get('access', '')) + ')')} |",
            f"| 이번 주 단계·목표 | {stage_name(cur, entry['stage'])} · {clean(entry.get('goal', ''))} |",
            f"| 분량·난이도·읽을 범위 | {clean(entry.get('load', ''))} · 읽을 범위: {clean(entry.get('read_scope', '전체'))} |",
            f"| 검증 노트 | {clean(note_state)} |",
            f"| 이 논문을 고른 이유 [해석] | {clean(entry.get('reason', ''))} |", ""]
    out += weekly_tutor.plan_lines(P.tutor_plan, entry, pdf_exists)    # 설정 파일이 없으면 빈 목록(안내 글이 지금과 같다)
    # 1절
    out += ["## 1. 쉬운 요약", ""]
    if prose:
        out += [line_summary(note, i, s) for i, s in enumerate(prose["summary"], 1)]
    else:
        out += [f"(생략 — {'검증 노트 없음' if variant == 'reading-only' else '자동 요약 생략: ' + clean(vreason)})"]
    # 2절
    out += ["", "## 2. 배경 지식·용어", "", "| 용어 | 쉬운 설명 | 구분 |", "|---|---|---|"]
    if prose:
        out += [line_term(note, t) for t in prose["terms"]]
    else:
        concepts = entry.get("concepts") or []
        out += [f"| {clean(c)} | (설명 생략 — 직접 찾아본다) | [미리 알 개념] |" for c in concepts] or ["| (없음) | | |"]
    # 3절
    out += ["", "## 3. 읽는 순서와 꼭 볼 그림·표", "", "| 순서 | 무엇을 | PDF 쪽 | 확인할 것 |", "|---|---|---|---|"]
    out += reading_rows(note, p1, pages)
    out += ["", "그림·표는 노트 주장-근거표의 '쪽·표' 칸에 나온 것만 적었다. 1차 읽기 쪽은 추출 텍스트에서 자동으로 고른 것이다(결론 제목이 없으면 참고문헌 앞 쪽)."]
    # 4절
    out += ["", "## 4. 핵심 결과와 성립 조건", ""]
    krs = [str(x) for x in (fm.get("key_results") or [])] if note else []
    if krs and variant != "reading-only":
        out += ["| # | 결과 | 성립 조건 | 쪽 | 노트 행 |", "|---|---|---|---|---|"]
        for i, kr in enumerate(krs, 1):
            parts = [p.strip() for p in kr.split(" | ")]
            res, cond, pg = (parts[0], " | ".join(parts[1:-1]), parts[-1]) if len(parts) >= 3 else (kr, "", "")
            rid = f"R{i}"
            row = note["rows"].get(rid)
            link = rid if row and (not row["page"] or pg == f"p.{row['page']}") else f"{rid}?"
            if rid in blocked:
                res, link = f"**[확인 대기]** {res}", f"{link} (사용자 확인 대기)"
            out.append(f"| {i} | {clean(res)} | {clean(cond)} | {clean(pg)} | {link} |")
        out += ["", "노트 frontmatter의 key_results를 그대로 옮겼다. '노트 행'은 같은 번호의 R행이며, 쪽이 다르면 `?`를 붙였다."
                + (" [확인 대기]는 검증에서 사용자 판단이 남은 행이며 1·2·6절의 근거로 쓰지 않았다." if blocked else "")]
    else:
        out += ["(생략 — 검증 노트 없음)" if variant == "reading-only" else "(노트에 key_results가 없다)"]
    # 5절
    out += ["", "## 5. 한계와 비판적 질문", "", "### 5.1 한계 (노트 그대로)", ""]
    if note and variant != "reading-only":
        out += [f"- **{l['id']}** {clean(l['text'])}" for l in note["limitations"]] or ["- (노트에 한계 항목이 없다)"]
    else:
        out += ["(생략 — 검증 노트 없음. 원문의 한계 절을 직접 찾아 적는다)"]
    out += ["", "### 5.2 Spin 점검 (일반화 범위 · 비교 기준선 · 반복 횟수·분산 · 인과 주장)", ""]
    if note and variant != "reading-only":
        out += [f"- {clean(s)}" for s in note["spin"]] or ["- (노트에 Spin 점검 절이 없다)"]
        out += ["", "flag는 논문 자체의 과대해석 가능성 표시이며 노트의 차단 사유가 아니다."]
    else:
        out += ["(생략 — 검증 노트 없음. 읽으면서 네 항목을 스스로 점검한다)"]
    out += ["", "### 5.3 비판적 질문 [질문]", ""]
    if prose:
        out += [line_question(note, i, q) for i, q in enumerate(prose["questions"], 1)]
    else:
        out += ["(생략)"]
    # 6절
    out += ["", "## 6. 내 연구주제와의 연결 [해석]", "", "| 연구계획 요소 | 이 논문에서 가져올 것 | 근거 행 |", "|---|---|---|"]
    for el in ELEMENTS:
        items = [c for c in (prose or {}).get("connections", []) if c.get("element") == el]
        if items:
            out += [line_connection(note, c) for c in items]
        else:
            out.append(f"| {ELEMENT_LABELS[el]} | (이번 주 해당 없음) | |")
    # 7절
    out += ["", section7(samples)]
    # 8절
    out += ["", "## 8. 다음 주 예고", "", "| 주차 | 논문 | 미리 알 개념 | 준비 상태 |", "|---|---|---|---|"]
    nexts = [w for w in cur["weeks"] if n < w["week"] <= n + 2]
    for w in nexts:
        txt, _ = prep_text(cur, w)
        out.append(f"| {w['week']} | {clean(w['title'])} ({w['citekey']}) | {clean(', '.join(w.get('concepts') or []) or '없음')} | {clean(txt)} |")
    if not nexts:
        out.append("| - | (커리큘럼 마지막 주) | | |")
    # 9절(커리큘럼에 notion 블록이 있을 때만 Notion 행동)
    if cur.get("notion"):
        out += ["", "## 9. Notion에 반영할 행동", "",
                "Notion 연동은 아직 수동이다(1차 결정). 아래를 Notion '📅 학습 일정' 아래 DB에서 직접 처리한다.", "",
                f"- [ ] 논문 관리 DB: 이 논문 행이 없으면 추가(제목 \"{clean(title)}\", 구분 커리큘럼, 학습 주차 {n}, 학습 단계 {stage_name(cur, entry['stage'])}, citekey {ck}). 상태를 \"읽는중\"으로 바꾼다",
                f"- [ ] 논문 관리 DB 검증 상태: {clean(src['pipeline'] + ' (run ' + src['run_id'] + ')') if src else '준비 전·원문 미확보 등(이 안내 0절)'}. 읽기 안내 칸에 이 파일 경로를 적는다",
                f"- [ ] (주간 학습 DB를 만든 경우) W{n:02d} 행 생성: 시작일 {monday}, 학습 단계 {stage_name(cur, entry['stage'])}, 학습 목표는 0절"]
    else:
        out += ["", "## 9. 이번 주 할 일", ""]
    out += [f"- [ ] {n}주차 논문 읽기({clean(entry.get('load', ''))}) → 7.1 나의 정리·7.2 질문 작성 → 읽기 진행(1차·2차·3차·나의 정리) 체크"]
    for w in nexts:
        txt, s = prep_text(cur, w)
        if s["state"] == "no_pdf":
            hint = f" 공식 공개 경로 자동 시도: `weekly_paper.py fetch --week {w['week']}`." if w.get("pdf_urls") else " 자동 내려받기 주소 없음(직접 확보)."
            out.append(f"- [ ] {w['week']}주차 PDF 확보: {w.get('url', '')} → `{w['pdf']}` ({clean(w.get('access', ''))}).{hint} 받은 뒤 {('다음 준비 슬롯(' + str(cur['prepare_slot']) + ')에서 자동 준비') if cur.get('prepare_slot') else '다음 weekly prepare 실행에서 준비'}")
        elif s["state"] == "blocked":
            out.append(f"- [ ] {w['week']}주차 준비 판단: {clean(s['detail'])} → 직접 독해 주간으로 두거나 예비 논문({', '.join(w.get('backups') or []) or '없음'})으로 교체")
    if src and src["pipeline"] == "needs-fix":
        out.append(f"- [ ] 검증 노트 needs-fix 판단: 실행 보고서를 보고 `/paper-verify` 재검증 또는 직접 독해 결정")
    if blocked:
        out.append(f"- [ ] 사용자 확인 대기 {len(blocked)}건 판단({', '.join(blocked)}): 실행 보고서 {('`' + report_rel + '`') if report_rel else ''}")
    if entry.get("activity"):
        out.append(f"- [ ] (선택) {clean(entry['activity'])}")
    # 10절
    out += ["", "## 10. 출처", "", "| # | 출처 | 위치 |", "|---|---|---|",
            f"| 1 | 검증 노트 | {('`' + note_rel + '`') if note_rel else '없음'} |",
            f"| 2 | 실행 보고서·기록 | {('`' + report_rel + '`') if report_rel else '없음'}{(' · state `' + rel(P.runs / src['run_id'] / 'state.json') + '`') if src else ''} |",
            f"| 3 | 커리큘럼 | `{rel(P.curriculum)}` {n}주차{(' · ' + str(cur['curriculum_label'])) if cur.get('curriculum_label') else ''} |",
            f"| 4 | 원문 | {entry.get('url', '')} |",
            f"| 5 | 이 안내 | `weekly_paper.py guide` (코드 {code_sha()}, 산문 모델 {gen_model}, 변형 {variant}). 점검 규칙과 한계는 스크립트 docstring |",
            ""]
    text = "\n".join(out)
    meta = {"variant": variant, "reason": vreason, "model": gen_model, "source_run": src["run_id"] if src else None}
    return text, meta


def build_guide(cur, entry, today, model, timeout, force_skeleton=False):
    src, reason = note_source(entry)
    variant, vreason = decide_variant(src, reason)
    note = parse_note(src["note"]) if src else None
    pages = pages_for(entry, src)
    p1 = pass1_select(pages) if pages else None
    prose, calls, errors = None, [], []
    if variant == "full":
        if force_skeleton:
            variant, vreason = "skeleton", "--skeleton 지정(모델 호출 없음)"
        else:
            blocked = set(src.get("user_queue") or [])
            for attempt in (1, 2):
                prompt = render_prompt(cur, entry, note, errors)
                stamp = f"{datetime.datetime.now():%Y%m%d-%H%M%S}-W{entry['week']:02d}-{attempt}"
                (P.weekly / "prompts").mkdir(parents=True, exist_ok=True)
                paper_os.write_text(P.weekly / "prompts" / f"{stamp}.md", prompt)
                r = call_claude(prompt, model, timeout, P.weekly / "logs" / f"{stamp}.log")
                calls.append({"attempt": attempt, "ok": r["ok"], "code": r.get("code"), "detail": r.get("detail"),
                              "cost_usd": r.get("cost_usd"), "duration_ms": r.get("duration_ms"), "models": r.get("models")})
                if not r["ok"]:
                    variant, vreason = "skeleton", f"Claude 호출 실패: {r.get('code')} — {r.get('detail', '')}"
                    break
                (P.weekly / "raw").mkdir(parents=True, exist_ok=True)
                paper_os.write_text(P.weekly / "raw" / f"{stamp}.txt", r["text"])
                try:
                    cand = parse_prose(r["text"])
                except ValueError as e:
                    errors = [f"JSON 형식 오류: {e}"]
                    continue
                errors = check_prose(cand, note, blocked)
                if not errors:
                    prose = cand
                    break
            else:
                variant, vreason = "skeleton", "안내 점검 2회 불통과: " + " / ".join(errors[:6])
    text, meta = render_guide(cur, entry, today, variant, vreason, src, note, pages, p1, prose, model if prose else None)
    return {"text": text, "meta": meta, "variant": variant, "reason": vreason, "prose": prose, "calls": calls,
            "errors": errors, "src": src}


def sidecar_path(guide_path):
    """산문 원본(JSON) 경로. 같은 주차 안내가 다른 폴더(시험·Vault)에 있어도 겹치지 않게 저장 폴더 해시를 붙인다."""
    guide_path = Path(guide_path)
    tag = hashlib.sha256(str(guide_path.parent.resolve()).encode("utf-8")).hexdigest()[:8]
    return P.weekly / "prose" / f"{guide_path.stem}.{tag}.json"


def notion_copy(path, trial=False, cur=None):
    """저장된 안내의 AI 결과 절을 Notion 주간 학습 행에 읽기 전용 사본으로 올린다(notion_sync). 커리큘럼 notion 블록·토큰이 없으면 건너뛴다.
    실패해도 안내 저장은 유효하므로 결과만 돌려준다(종료 코드에 영향 없음)."""
    if trial:
        return {"status": "skipped", "reason": "--out 시험 저장"}
    if not (cur or {}).get("notion"):
        return {"status": "skipped", "reason": "커리큘럼에 notion 블록 없음(꺼짐)"}
    try:
        import notion_sync
    except Exception as e:                         # 켠 기능이 고장 난 것: failed로 알리되 안내 저장은 막지 않는다
        return {"status": "failed", "error": f"notion_sync를 불러오지 못함({type(e).__name__}: {str(e)[:200]})"}
    try:
        token = notion_sync.load_token()
        if not token:
            return {"status": "skipped", "reason": "NOTION_TOKEN 없음(<자료 폴더>/config/.env)"}
        return notion_sync.push_guide(path, token, notion=cur["notion"])
    except Exception as e:
        return {"status": "failed", "error": f"{type(e).__name__}: {str(e)[:300]}"}


def publish_new_file(path, text):
    """임시 파일에 다 쓴 뒤 os.link로 최종 이름에 공개한다. 최종 이름이 이미 있으면 FileExistsError(덮어쓰지 않음). 미완성 파일을 남기지 않는다."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.stem}.tmp-{os.getpid()}{path.suffix}"
    paper_os.write_text(tmp, text)
    try:
        paper_os.link_new(tmp, path)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
    return path


def cmd_guide(cur, today, week=None, out=None, new_version=False, model=None, timeout=600, skeleton=False):
    entry = week_entry(cur, week) if week else current_week(cur, today)
    if not entry:
        return {"status": "no_week", "today": today.isoformat(), "message": f"이번 주 커리큘럼 항목 없음(시작 {cur['start_monday']}, 마지막 {cur['weeks'][-1]['monday']})"}, 1
    gdir = Path(out) if out else P.guide_dir(cur)
    names = existing_guides(gdir, entry)
    if names and not new_version:
        return {"status": "exists", "week": entry["week"], "citekey": entry["citekey"], "existing": names,
                "message": "이미 안내가 있다(--new-version이면 v2를 만든다)"}, 1
    try:
        with Lock("guide"):
            t0 = time.time()
            names = existing_guides(gdir, entry)                  # 잠금 안에서 다시 본다(그사이 생긴 안내)
            if names and not new_version:
                return {"status": "exists", "week": entry["week"], "citekey": entry["citekey"], "existing": names,
                        "message": "이미 안내가 있다(--new-version이면 v2를 만든다)"}, 1
            try:
                g = build_guide(cur, entry, today, model or cur.get("claude_model") or SETTINGS["claude_model"], timeout, skeleton)
                path = next_guide_path(gdir, entry, names)
                if g["prose"]:                                   # 산문 원본을 먼저, 새 파일로만 저장한다(기존 원본을 덮지 않는다)
                    (P.weekly / "prose").mkdir(parents=True, exist_ok=True)
                    with paper_os.open_text(sidecar_path(path), "x") as f:
                        f.write(json.dumps({"guide": str(path), "guide_sha256": hashlib.sha256(g["text"].encode("utf-8")).hexdigest(),
                                            "source_note": g["src"]["note"], "prose": g["prose"]}, ensure_ascii=False, indent=2))
                publish_new_file(path, g["text"])
            except FileExistsError:
                return {"status": "exists", "week": entry["week"], "citekey": entry["citekey"], "message": "같은 이름의 안내가 그사이 생겼다(덮어쓰지 않음)"}, 1
            except Exception as e:                         # 버그·IO 오류도 기록을 남기고 JSON으로 보고한다
                log_progress(cmd="guide", week=entry["week"], citekey=entry["citekey"], action="guide", status="error",
                             message=f"{type(e).__name__}: {e}")
                return {"status": "failed", "week": entry["week"], "citekey": entry["citekey"], "error": f"{type(e).__name__}: {e}",
                        "traceback": traceback.format_exc()[-1500:]}, 2
            notion = notion_copy(path, trial=out is not None, cur=cur)
            res = {"status": "saved", "week": entry["week"], "citekey": entry["citekey"], "variant": g["variant"], "reason": g["reason"],
                   "path": str(path), "guide_check": "pass" if g["variant"] == "full" else "na", "check_errors": g["errors"],
                   "calls": g["calls"], "source_run": g["meta"]["source_run"], "seconds": round(time.time() - t0), "notion": notion}
            log_progress(cmd="guide", week=entry["week"], citekey=entry["citekey"], action="guide", status="saved", variant=g["variant"],
                         path=str(path), run_id=g["meta"]["source_run"], calls=len(g["calls"]), reason=g["reason"],
                         notion=notion.get("status"), notion_detail=notion.get("error") or notion.get("reason"))
            return res, 0
    except Locked as e:
        return {"status": "locked", "message": str(e)}, 2


# ── prepare ──

def cmd_prepare(cur, today, week=None, dry_run=False, timeout=7200):
    try:
        with Lock("prepare"):
            target, checked = select_prepare(cur, today, week)
            if not target:
                return {"status": "nothing", "today": today.isoformat(), "message": "준비할 논문 없음", "checked": checked}, 2
            if dry_run:
                return {"status": "dry-run", "target": target, "checked": checked}, 0
            entry = week_entry(cur, target["week"])
            if target["action"] == "read":
                args = ["read", entry["citekey"]] + (["--claude-model", str(cur["claude_model"])] if cur.get("claude_model") else [])
                attempt = 1
            else:
                args = ["resume", target["run_id"]]
                attempt = attempts_of(target["run_id"]) + 1
            log_progress(cmd="prepare", week=target["week"], citekey=entry["citekey"], action=target["action"], run_id=target["run_id"],
                         status="started", attempt=attempt)          # 시작을 먼저 기록한다(중단된 시도도 상한에 센다)
            try:
                r = run_paper_run(args, timeout)
            except Exception as e:
                log_progress(cmd="prepare", week=target["week"], citekey=entry["citekey"], action=target["action"], run_id=target["run_id"],
                             status="error", attempt=attempt, message=f"{type(e).__name__}: {e}")
                return {"status": "failed", "week": target["week"], "citekey": entry["citekey"], "action": target["action"], "attempt": attempt,
                        "run_id": target["run_id"], "error": f"{type(e).__name__}: {e}"}, 2
            data = last_json(r["stdout"]) or {}
            run_id = data.get("run_id") or target["run_id"]
            if not run_id:
                newest = run_summaries(entry["citekey"])
                run_id = newest[-1]["run_id"] if newest else None
            status = data.get("status") or ("timeout" if r.get("timeout") else "failed")
            failure = data.get("failure") if isinstance(data.get("failure"), dict) else None
            res = {"status": status, "week": target["week"], "citekey": entry["citekey"], "action": target["action"], "attempt": attempt,
                   "run_id": run_id, "rc": r["rc"], "seconds": r["seconds"], "note": data.get("note"), "report": data.get("report"),
                   "rounds": data.get("rounds"), "reasons": data.get("reasons"), "failure": failure,
                   "stderr_tail": r["stderr"][-400:] if r["rc"] != 0 else ""}
            log_progress(cmd="prepare", week=target["week"], citekey=entry["citekey"], action=target["action"], run_id=run_id,
                         status=status, attempt=attempt, rc=r["rc"], seconds=r["seconds"], note=data.get("note"),
                         failure=(failure or {}).get("code"), message=(failure or {}).get("detail") or r["stderr"][-200:])
            return res, (0 if status == "verified" else 1 if status == "needs-fix" else 2)
    except Locked as e:
        return {"status": "locked", "message": str(e)}, 2


# ── precheck·status·check·fetch ──

def gate_handler_problem(h, gate):
    """게이트 훅 항목 하나 → 문제(글) 또는 None. 필드 뜻은 Claude Code hooks 문서(Hook handler fields, 2026.12.02. 확인)."""
    if h.get("type") != "command":
        return f"게이트 훅의 type이 command가 아니다: {h.get('type')!r}"
    for k in ("async", "asyncRewake", "if"):                  # 뒤에서 돌거나 일부 명령에만 돌면 막지 못한다
        if h.get(k) not in (None, False):
            return f"게이트 훅에 동기 차단을 끄는 옵션이 있다: {k}={h.get(k)!r}"
    if h.get("onFailure") != "block":                          # 없으면 기본 동작에 맡겨진다: 명시한 block만 받는다
        got = repr(h["onFailure"]) if "onFailure" in h else "없음"
        return f"게이트 훅에 \"onFailure\": \"block\"이 없다({got}): 훅이 실패하면 명령이 그대로 실행될 수 있다"
    timeout = h.get("timeout")
    if timeout is not None and (type(timeout) not in (int, float) or timeout < 5):
        return f"게이트 훅의 timeout이 너무 짧거나 숫자가 아니다: {timeout!r}(시간 초과도 실패라 명령이 그대로 실행될 수 있다)"
    try:
        argv = [h["command"], *h["args"]] if "args" in h else shlex.split(h.get("command") or "")
    except (ValueError, TypeError):
        return f"게이트 훅 명령을 읽지 못했다: {str(h.get('command'))[:120]}"
    if len(argv) != 2 or not all(isinstance(a, str) for a in argv):
        return f"게이트 훅 명령이 '<Python> <bash_gate.py>' 꼴이 아니다: {str(argv)[:160]}"
    if not (os.path.isfile(argv[0]) and os.access(argv[0], os.X_OK)):
        return f"게이트 훅의 Python이 없거나 실행할 수 없다: {argv[0]}"
    if Path(argv[1]).resolve() != gate.resolve() or not gate.is_file():
        return f"게이트 훅이 이 저장소의 {gate}가 아닌 스크립트를 부른다: {argv[1]}"
    return None


def gate_problem():
    """커리큘럼 gate: true일 때 paper-pipeline/.claude/settings.json을 정적으로 검사한다 → 문제면 이유(글), 없으면 None.
    훅이 없거나 꺼졌거나 실행되지 않으면 무인 실행이 게이트 없이 돈다. 이 파일 밖(사용자·local·관리자 설정, 실행 인자)은 보지 않는다(모듈 설명)."""
    f = P.root / ".claude" / "settings.json"
    gate = P.root / "scripts" / "bash_gate.py"
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        groups = d["hooks"]["PreToolUse"]
        handlers = [h for g in groups if g.get("matcher") == "Bash" for h in g.get("hooks") or []]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        return f"{f}의 PreToolUse 훅을 읽지 못했다({type(e).__name__})"
    for k in ("disableAllHooks", "allowManagedHooksOnly"):        # 둘 다 이 프로젝트 훅을 돌지 않게 한다
        if d.get(k) not in (None, False):
            return f"{f}에 {k}가 켜져 있다({d.get(k)!r}): 훅이 돌지 않는다"
    gates = [h for h in handlers if not isinstance(h, dict) or "bash_gate.py" in f"{h.get('command')} {h.get('args')}"]
    if not gates:
        return f"{f}에 bash_gate.py 훅(PreToolUse, matcher Bash)이 없다"
    for h in gates:
        why = gate_handler_problem(h, gate) if isinstance(h, dict) else f"게이트 훅 항목이 객체가 아니다: {h!r}"
        if why:
            return why
    return None


def cmd_precheck(cur, what, today):
    if cur.get("gate") is not None and type(cur.get("gate")) is not bool:     # 1·1.0도 == True라 정확히 bool만
        return {"precheck": what, "run": False, "reason": f"게이트 확인 실패: curriculum gate는 true·false여야 한다(따옴표 없이): {cur.get('gate')!r}"}, 2
    if cur.get("gate") is True and (why := gate_problem()):
        return {"precheck": what, "run": False, "reason": f"게이트 확인 실패: {why}"}, 2
    holder = lock_holder()
    if holder:
        return {"precheck": what, "run": False, "reason": f"잠금(다른 실행 진행 중: {holder.get('cmd')} pid {holder.get('pid')})"}, 1
    if what == "guide":
        entry = current_week(cur, today)
        if not entry:
            return {"precheck": what, "run": False, "today": today.isoformat(), "reason": "이번 주 커리큘럼 항목 없음"}, 1
        names = existing_guides(P.guide_dir(cur), entry)
        if names:
            return {"precheck": what, "run": False, "week": entry["week"], "reason": f"이미 안내 있음 {names}"}, 1
        return {"precheck": what, "run": True, "week": entry["week"], "citekey": entry["citekey"]}, 0
    target, checked = select_prepare(cur, today)
    if not target:
        return {"precheck": what, "run": False, "today": today.isoformat(), "reason": "준비할 논문 없음", "checked": checked}, 1
    return {"precheck": what, "run": True, "target": target}, 0


def cmd_status(cur, today):
    gdir = P.guide_dir(cur)
    cw = current_week(cur, today)
    rows = []
    for w in cur["weeks"]:
        s = prep_status(cur, w)
        rows.append({"week": w["week"], "monday": w["monday"].isoformat(), "stage": w["stage"], "citekey": w["citekey"],
                     "pdf": s["pdf"], "prepare": s["state"], "run_id": s["run_id"], "detail": s["detail"],
                     "guides": existing_guides(gdir, w)} | weekly_tutor.status_field(P.tutor_plan, w, today, P.web, P.cache))
    return {"today": today.isoformat(), "current_week": cw["week"] if cw else None, "start_monday": cur["start_monday"].isoformat(),
            "guide_dir": str(gdir), "lock": lock_holder(), "progress_lines": len(read_progress()), "weeks": rows}, 0


def cmd_check(path):
    path = Path(path)
    if not path.is_file():
        return {"path": str(path), "pass": False, "errors": ["파일 없음"]}, 1
    text = path.read_text(encoding="utf-8")
    fm, body = read_note(path)
    errors, info = [], {}
    if not fm or fm.get("type") != "weekly-paper":
        errors.append("frontmatter type이 weekly-paper가 아니다")
        fm = fm or {}
    for k in ("week", "citekey", "guide_variant", "source_note", "user_samples"):
        if k not in fm:
            errors.append(f"frontmatter {k} 없음")
    sec7 = md_section(body, "7. 이번 주 학습 활동")
    if not sec7:
        errors.append("7절(이번 주 학습 활동)이 없다")
    else:
        samples = [{"id": s.split()[0], "page": s.split()[1] if len(s.split()) > 1 else ""} for s in (fm.get("user_samples") or [])]
        info["section7"] = "template" if sec7.strip() == section7(samples).strip() else "edited(사용자 작성)"
        for h in ("### 7.1 나의 정리", "### 7.2 질문", "### 7.3 원문 대조 연습"):
            if h not in sec7:
                errors.append(f"7절 소제목 없음: {h}")
    side = sidecar_path(path)
    if not side.is_file() and (P.weekly / "prose" / f"{path.stem}.json").is_file():   # 2026-11-23 이전 이름
        side = P.weekly / "prose" / f"{path.stem}.json"
    if fm.get("guide_variant") == "full":
        if not side.is_file():
            errors.append(f"산문 원본(sidecar) 없음: {side}")
        else:
            sc = json.loads(side.read_text(encoding="utf-8"))
            note_path = Path(sc.get("source_note") or "")
            if not note_path.is_file():
                errors.append(f"근거 노트 없음: {note_path}")
            else:
                note = parse_note(note_path)
                prose = sc["prose"]
                errors += check_prose(prose, note)
                errors += rendered_ref_errors(body, note)
                errors += protected_section_errors(body, note, prose)
                info["prose_items"] = {k: len(prose.get(k) or []) for k in COUNTS}
    return {"path": str(path), "variant": fm.get("guide_variant"), "pass": not errors, "errors": errors, **info}, (0 if not errors else 1)


def protected_section_errors(body, note, prose):
    """1·2·5.3·6절의 산문 줄이 원본(sidecar)에서 렌더링한 줄과 글자 그대로 같고, 줄 수도 같은지 본다(삭제·교체·추가 탐지)."""
    errors = []
    sec1 = [l for l in md_section(body, "1. 쉬운 요약").splitlines() if re.match(r"^\d+\. ", l)]
    want1 = [line_summary(note, i, s) for i, s in enumerate(prose.get("summary") or [], 1)]
    sec2 = [l for l in md_section(body, "2. 배경 지식·용어").splitlines() if l.startswith("| ") and not l.startswith("| 용어 |")]
    want2 = [line_term(note, t) for t in prose.get("terms") or []]
    sec53 = [l for l in md_section(body, "5.3 비판적 질문").splitlines() if l.startswith("- Q")]
    want53 = [line_question(note, i, q) for i, q in enumerate(prose.get("questions") or [], 1)]
    sec6 = [l for l in md_section(body, "6. 내 연구주제와의 연결").splitlines()
            if l.startswith("| ") and not l.startswith("| 연구계획 요소 |") and "(이번 주 해당 없음)" not in l]
    want6 = [line_connection(note, c) for c in prose.get("connections") or []]
    for name, got, want in (("1절", sec1, want1), ("2절", sec2, want2), ("5.3절", sec53, want53), ("6절", sec6, want6)):
        if len(got) != len(want):
            errors.append(f"{name} 줄 수 {len(got)}개가 산문 원본 {len(want)}개와 다르다")
        for w in want:
            if w not in got:
                errors.append(f"{name}: 원본과 다른 줄 — {w[:80]}")
    return errors


def rendered_ref_errors(body, note):
    """본문의 (근거: …)·(관련: …)·6절 근거 행 칸에 찍힌 'R1 p.6' 토큰이 노트의 행·쪽과 맞는지 본다(7절 제외)."""
    errors = []
    # 5.1 한계·5.2 Spin은 노트 문장을 그대로 옮긴 절이라 저자가 쓴 괄호 "(근거: …)"가 섞일 수 있다 → 산문 절(1·2·5.3)만 본다
    protected = "\n".join(md_section(body, h) for h in ("1. 쉬운 요약", "2. 배경 지식·용어", "5.3 비판적 질문"))
    for m in re.finditer(r"\((?:근거|관련): ([^)]*)\)", protected):
        for tok in [t.strip() for t in m.group(1).split(",") if t.strip()]:
            parts = tok.split()
            info = ref_info(note, parts[0])
            if info is None:
                errors.append(f"본문 근거 {tok}: 노트에 없는 ID")
            elif len(parts) > 1 and parts[1] != f"p.{info['page']}":
                errors.append(f"본문 근거 {tok}: 노트 쪽 p.{info['page']}과 다르다")
    sec6 = md_section(body, "6. 내 연구주제와의 연결")
    for line in sec6.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")] if line.startswith("|") else []
        if len(cells) == 3 and cells[2] and not cells[2].startswith("-") and cells[0] != "연구계획 요소":
            for tok in [t.strip() for t in cells[2].split(",") if t.strip()]:
                parts = tok.split()
                info = ref_info(note, parts[0])
                if info is None:
                    errors.append(f"6절 근거 {tok}: 노트에 없는 ID")
                elif len(parts) > 1 and parts[1] != f"p.{info['page']}":
                    errors.append(f"6절 근거 {tok}: 노트 쪽 p.{info['page']}과 다르다")
    return errors


def pdf_info(pdf):
    """cache/weekly/extract/<ck>에 추출해 쪽수·arXiv 판 표시를 읽는다(모델 없음)."""
    meta = extract_pdf.extract(pdf, P.weekly / "extract")
    pages = load_pages(P.weekly / "extract" / Path(pdf).stem / "pages.txt")
    m = re.search(r"arXiv:(\d{4}\.\d{4,5})(v\d+)", pages.get(1, "").replace("\n", ""))
    return {"pages": meta.get("pages"), "arxiv_stamp": f"{m.group(1)}{m.group(2)}" if m else None, "sha256": sha_file(pdf)[:12],
            "scanned_suspect": meta.get("scanned_suspect")}


def fetch_week(entry):
    import fetch_pdf                                    # requests·robots 판정은 기존 스크립트 그대로 쓴다
    ck = entry["citekey"]
    dest = P.papers / f"{ck}.pdf"
    if dest.exists():
        return {"status": "exists", "citekey": ck, "path": str(dest)}
    urls = entry.get("pdf_urls") or []
    if not urls:
        return {"status": "manual", "citekey": ck, "reason": entry.get("access") or "자동 내려받기 주소 없음(유료·접근 제한)", "url": entry.get("url")}
    tried = []
    for url in urls:
        try:
            r, hops, stop = fetch_pdf.get_following(url)
        except Exception as e:
            tried.append({"url": url, "reason": f"요청 오류 {type(e).__name__}: {str(e)[:120]}"})
            continue
        if stop:
            tried.append({"url": url, "reason": stop, "hops": hops})
            continue
        if r.status_code != 200:
            tried.append({"url": url, "reason": f"HTTP {r.status_code}", "hops": hops})
            continue
        if not r.content.startswith(b"%PDF"):
            tried.append({"url": url, "reason": "PDF 아님(HTML 등. 로그인·유료 안내 페이지일 수 있음)", "hops": hops})
            continue
        P.papers.mkdir(parents=True, exist_ok=True)
        with os.fdopen(paper_os.open_nofollow(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644), "wb") as f:
            f.write(r.content)
        return {"status": "downloaded", "citekey": ck, "path": str(dest), "bytes": len(r.content), "url": url, "hops": hops,
                "tried": tried, **pdf_info(dest)}
    return {"status": "failed", "citekey": ck, "tried": tried, "url": entry.get("url"), "reason": "모든 주소 실패 → 미확보(사용자 직접 확보)"}


def cmd_fetch(cur, week):
    entry = week_entry(cur, week)
    if not entry:
        return {"status": "no_week", "message": f"{week}주차 없음"}, 2
    res = fetch_week(entry)
    log_progress(cmd="fetch", week=week, citekey=entry["citekey"], action="fetch", status=res["status"], path=res.get("path"),
                 url=res.get("url"), pages=res.get("pages"), arxiv_stamp=res.get("arxiv_stamp"), sha256=res.get("sha256"),
                 message=res.get("reason") or "; ".join(t.get("reason", "") for t in res.get("tried", [])))
    return res, (0 if res["status"] in ("downloaded", "exists") else 2)


# ── 진입점 ──

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--today", help="오늘 대신 쓸 날짜 YYYY-MM-DD(시험·수동 실행용)")
    ap.add_argument("--curriculum", help="커리큘럼 YAML 경로(기본 <자료 폴더>/config/curriculum.yaml)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("precheck")
    sp.add_argument("what", choices=["guide", "prepare"])
    sp = sub.add_parser("prepare")
    sp.add_argument("--week", type=int)
    sp.add_argument("--dry-run", action="store_true")
    sp.add_argument("--timeout", type=int, default=7200, help="paper_run 전체 제한 시간(초)")
    sp = sub.add_parser("guide")
    sp.add_argument("--week", type=int)
    sp.add_argument("--out", help="안내를 저장할 폴더(기본: 커리큘럼 guide_dir, 비우면 <노트 폴더>/weekly)")
    sp.add_argument("--new-version", action="store_true", help="그 주 안내가 있어도 v2·v3로 새 파일을 만든다")
    sp.add_argument("--skeleton", action="store_true", help="모델을 부르지 않고 뼈대판을 만든다")
    sp.add_argument("--model", help="산문 모델(기본: 커리큘럼 claude_model)")
    sp.add_argument("--timeout", type=int, default=600, help="Claude 호출 1회 제한 시간(초)")
    sub.add_parser("check").add_argument("path")
    sub.add_parser("status")
    sub.add_parser("fetch").add_argument("--week", type=int, required=True)
    args = ap.parse_args(argv)
    if paper_os.IS_WINDOWS:
        raise SystemExit("주간 학습은 macOS·Linux에서만 쓸 수 있다(Windows는 지원하지 않는다)")
    path = Path(args.curriculum) if args.curriculum else P.curriculum
    if (args.curriculum or os.path.lexists(path)) and not path.is_file():      # 적은 경로가 없음·폴더·끊어진 링크 = 설정 오류(꺼짐이 아니다)
        print_json({"status": "failed", "error": f"커리큘럼 {path}을 읽을 수 없다(없거나 일반 파일이 아니다)"})
        return 2
    if not path.is_file() and args.cmd != "check":
        print_json({"status": "off", "message": f"주간 학습이 꺼져 있다: 커리큘럼 {path}이 없다. 켜려면 config/examples/curriculum.yaml을 복사해 고친다"})
        return 1
    try:
        return _run(args, load_curriculum(path) if path.is_file() else {})
    except SystemExit as e:                    # 설정 오류: precheck가 "할 일 없음"(1)과 헷갈리지 않게 2
        if isinstance(e.code, int):
            raise
        print_json({"status": "failed", "error": str(e.code)})
        return 2
    except Exception as e:
        print_json({"status": "failed", "error": f"{type(e).__name__}: {e}", "traceback": traceback.format_exc()[-1500:]})
        return 2


def _run(args, cur):
    today = today_date(args.today, cur.get("timezone") or "Asia/Seoul")
    if args.cmd == "precheck":
        res, rc = cmd_precheck(cur, args.what, today)
    elif args.cmd == "prepare":
        res, rc = cmd_prepare(cur, today, args.week, args.dry_run, args.timeout)
    elif args.cmd == "guide":
        res, rc = cmd_guide(cur, today, args.week, args.out, args.new_version, args.model, args.timeout, args.skeleton)
    elif args.cmd == "check":
        res, rc = cmd_check(args.path)
    elif args.cmd == "status":
        res, rc = cmd_status(cur, today)
    else:
        res, rc = cmd_fetch(cur, args.week)
    print_json(res)
    return rc


if __name__ == "__main__":
    sys.exit(main())
