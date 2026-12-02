"""조교(논문 질의). 논문 보기 화면 "조교" 탭의 서버 쪽.

- 조교 정의: config/assistants.yaml 하나(Settings.assistants_path). 질문·목록 요청마다 다시 읽는다. 조교마다 칸을 검사하고, 잘못된
  조교는 그 조교만 끄고 이유(problem)를 화면에 보인다. 파일 전체가 깨지면 조교 없이 이유만 보인다(load_assistants).
- 모델 호출: paper-pipeline `paper_run.py ask [--citekey <ck>] --timeout N --log-dir <턴 폴더>/cli -- <citekey|PDF>`를 하위
  프로세스로 1회(요청 JSON은 턴 폴더 request.json을 stdin으로). paper_run이 PDF 쪽 텍스트·해설·번역·연구 맥락을 경계값으로 감싼
  데이터 블록으로 넣고 도구 없이 Claude·Codex를 부른 뒤 답을 점검(ask_check)한다. 이 서버는 모델·외부를 직접 부르지 않는다.
- 대화 기록: web/assistant/conversations/<citekey>/<대화 id>/conversation.json(+ 턴마다 turn-NN/: request.json, stdout·stderr,
  cli/prompt.txt·cli.log). 턴마다 조교 id·이름·엔진·모델을 남긴다. 새 대화·삭제(사용자가 화면에서 고른 대화만, 폴더째)를 지원한다.
- 상한: 질문 Settings.ask_question_chars(2,000자)·이전 대화 ask_history_turns(6)·ask_history_chars(24,000자)는 여기서, 원문·프롬프트·
  답 크기는 paper_run(ASK_LIMITS)이 본다. 호출 1회 시간 ask_timeout(600초, 웹은 +60초까지 기다린 뒤 끝냄).
  대화당 호출 수 ask_max_calls(20)·확인된 비용 ask_max_cost_usd($3)는 대화를 만들 때 limits로 고정한다.
- 호출 직전 예약(번역과 같은 방식): 상한 확인 → 턴을 status pending·counted true·cost_unknown으로 먼저 저장 → paper_run 시작.
  끝나면 같은 턴을 answered | failed | cancelled | lost로 고친다. paper_run이 모델 호출 전에 거절했다고 JSON으로 알린 경우(model_called
  false)와 시작 실패(spawn_error)만 counted false. 그 밖의 모든 예외·취소·시간 초과·JSON 없음은 호출로 센다(비용 미확인). 서버가
  강제 종료돼 pending으로 남은 턴은 다음 시작 때 lost(호출로 셈, 비용 미확인)로 바꾼다. 비용 상한은 다음 호출 전에 확인된 비용으로
  보는 임계값이며 절대 청구 상한이 아니다(Codex는 비용을 알려 주지 않아 늘 비용 미확인).
- 1건씩 실행: 이 서버 전체에서 조교 질문은 한 번에 1건(대기열 없음, 실행 중이면 409). 해설·번역 작업 실행기(jobs.JobManager)와는
  따로 돈다(대화형이라 긴 번역 뒤에 줄 세우지 않음). 서버를 둘 켜면 web/assistant/runner.lock(flock)을 못 얻은 쪽은 질문을 받지
  않는다. 잠금 fd를 paper_run에도 넘겨 서버가 강제 종료돼 paper_run이 남아도 새 서버가 질문을 시작하지 않게 한다(jobs와 같음).
- 취소: paper_run은 새 세션으로 띄우고 리더 신원을 기록한다. 취소·시간 초과·서버 종료 때 jobs.JobManager._terminate로
  자손 신원 기록 → SIGTERM(paper_run이 CLI 그룹·자손을 회수하고 interrupted JSON) → 15초 안에 안 끝나면 자손을 한 번 더 기록하고
  그룹 SIGKILL → 신원이 맞는 남은 것 정리(app/proctree.py). 남은 프로세스·ps 실패·관측 불완전이면 hold를 걸어 다음 질문을 받지 않고
  5초 간격으로 다시 확인해 푼다(관측 불완전은 자동으로 풀지 않음, README "다음 작업 보류가 풀리지 않을 때").
- 출력 안전: 답·질문·사유는 글자로만 저장·전달한다. 화면(assistant.js)은 textContent와 DOM 요소로만 넣는다(innerHTML 없음).
  paper_run 출력 JSON은 칸마다 형식·길이를 확인한 것만 기록한다(_clean_*).
- 요청 경계: 모든 경로는 server.py guard(Host·쓰기 머리글·Origin·LAN 로그인·사설 대역)를 그대로 거친다. 조교 id·대화 id·citekey는
  정규식과 목록으로만 받고 경로를 만든다(심볼릭 링크 폴더·파일 거절, 기록은 O_NOFOLLOW).
"""
import datetime
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import unicodedata
from pathlib import Path

import yaml

from . import catalog, proctree
from .config import paper_os
from .jobs import JobError, JobManager, RunnerBusy, UnsafePath, ensure_real_dir, open_nofollow, parse_output

FORMAT = "paper-assistant-conversation/1"
ASSISTANT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
CONV_ID_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}$")
MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:\[\]-]{0,63}$")       # paper_run ASK_MODEL_RE와 같은 식
ENGINES = ("claude", "codex")
EFFORTS = ("low", "medium", "high", "xhigh")
FIELDS = ("id", "name", "description", "enabled", "engine", "model", "effort", "use_rq", "role")
CONFIG_MAX_BYTES = 65_536
CONV_MAX_BYTES = 8 * 1024 * 1024
MAX_ASSISTANTS = 20
MAX_TURNS = 200                                       # 대화 파일이 끝없이 커지지 않게(호출 상한보다 크다)
ANSWER_MAX_CHARS = 20_000                             # paper_run ASK_LIMITS max_answer_chars와 같다
STDOUT_MAX_BYTES = 4 * 1024 * 1024
STATUS_LABEL = {"pending": "답하는 중", "answered": "답함", "failed": "실패", "cancelled": "취소", "lost": "중단(결과 모름)"}
FAILURE_LABEL = {"usage_limit": "한도 도달", "limit_exceeded": "입력 상한 초과", "output_too_large": "출력 상한 초과",
                 "model_timeout": "시간 초과", "timeout": "시간 초과", "model_call_failed": "모델 호출 실패",
                 "model_safety_stop": "안전 분류기 중단", "tool_used": "도구 사용 감지", "input": "입력 오류",
                 "interrupted": "중단", "spawn_error": "시작 실패", "server_stopped": "서버 종료"}


def now_iso():
    return datetime.datetime.now().isoformat(timespec="seconds")


# ── 조교 설정 ──

def _problem(item, seen):
    """조교 항목 하나 → 문제 문장(없으면 None)."""
    if not isinstance(item, dict):
        return '항목이 "키: 값" 묶음이 아니다'
    unknown = sorted(str(k) for k in item if k not in FIELDS)
    if unknown:
        return f"알 수 없는 칸 {unknown}(허용: {', '.join(FIELDS)})"
    aid = item.get("id")
    if not isinstance(aid, str) or not ASSISTANT_ID_RE.fullmatch(aid):
        return "id는 영문 소문자·숫자·_-로 32자 이하"
    if aid in seen:
        return f"id {aid}이(가) 앞 조교와 겹친다"
    name = item.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 40:
        return "name은 1~40자 글"
    desc = item.get("description")
    if desc is not None and (not isinstance(desc, str) or len(desc) > 200):
        return "description은 200자 이하 글"
    if not isinstance(item.get("enabled", True), bool):
        return "enabled는 true | false"
    if item.get("engine") not in ENGINES:
        return f"engine은 {' | '.join(ENGINES)}"
    if not isinstance(item.get("model"), str) or not MODEL_RE.fullmatch(item["model"]):
        return "model은 영문·숫자·._:-[]로 64자 이하"
    if "effort" in item:
        if item["engine"] != "codex":
            return "effort는 codex 조교에만 쓴다"
        if item["effort"] not in EFFORTS:
            return f"effort는 {' | '.join(EFFORTS)}"
    if not isinstance(item.get("use_rq", False), bool):
        return "use_rq는 true | false"
    role = item.get("role")
    if not isinstance(role, str) or not 20 <= len(role.strip()) <= 4000:
        return "role은 20~4000자 글"
    return None


def load_assistants(path):
    """설정 파일 → {"assistants": [...], "error": 파일 전체 문제|None, "path"}. 조교마다 available·problem을 붙인다."""
    path = Path(path)
    res = {"assistants": [], "error": None, "path": str(path)}
    try:
        if paper_os.is_link(path):
            raise ValueError("심볼릭 링크는 읽지 않는다")
        with open(path, "rb") as f:
            raw = f.read(CONFIG_MAX_BYTES + 1)
        if len(raw) > CONFIG_MAX_BYTES:
            raise ValueError(f"{CONFIG_MAX_BYTES}바이트를 넘는다")
        data = yaml.safe_load(raw.decode("utf-8"))
    except FileNotFoundError:
        res["error"] = f"조교 설정 파일이 없습니다: {path.name}"
        return res
    except (OSError, ValueError, UnicodeDecodeError, yaml.YAMLError) as e:
        res["error"] = f"조교 설정 파일을 읽지 못했습니다({type(e).__name__}): {str(e)[:200]}"
        return res
    items = data.get("assistants") if isinstance(data, dict) else None
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(items, list):
        res["error"] = "조교 설정 파일 형식이 아닙니다(version: 1과 assistants 목록이 필요)"
        return res
    seen = set()
    for k, item in enumerate(items[:MAX_ASSISTANTS], 1):
        problem = _problem(item, seen)
        d = item if isinstance(item, dict) else {}
        aid = d.get("id") if isinstance(d.get("id"), str) and ASSISTANT_ID_RE.fullmatch(d.get("id")) else None
        if aid and not problem:
            seen.add(aid)
        enabled = d.get("enabled", True) is True
        res["assistants"].append({
            "id": aid or f"#{k}", "name": (d.get("name").strip()[:40] if isinstance(d.get("name"), str) and d["name"].strip()
                                           else f"{k}번째 조교"),
            "description": d.get("description")[:200] if isinstance(d.get("description"), str) else "",
            "engine": d.get("engine") if d.get("engine") in ENGINES else None,
            "model": d.get("model") if isinstance(d.get("model"), str) and MODEL_RE.fullmatch(d["model"]) else None,
            "effort": (d.get("effort") or "medium") if d.get("engine") == "codex" else None,
            "use_rq": d.get("use_rq", False) is True, "enabled": enabled,
            "role": d.get("role").strip() if isinstance(d.get("role"), str) else "",
            "available": enabled and problem is None, "problem": problem})
    if len(items) > MAX_ASSISTANTS:
        res["error"] = f"조교는 {MAX_ASSISTANTS}명까지만 읽습니다(나머지 {len(items) - MAX_ASSISTANTS}명은 무시)"
    return res


def public_assistant(a):
    """화면용(역할 지시문은 내보내지 않는다)."""
    return {k: a[k] for k in ("id", "name", "description", "engine", "model", "effort", "use_rq", "enabled", "available",
                              "problem")}


# ── 대화 기록 ──

def usage(conv):
    """대화 → 호출 수(예약·결과 모름 포함, counted false 제외)·확인된 비용·비용 미확인 호출 수."""
    turns = [t for t in conv.get("turns") or [] if isinstance(t, dict) and t.get("counted", True)]
    cost = sum(t["cost_usd"] for t in turns if isinstance(t.get("cost_usd"), (int, float)))
    return {"calls": len(turns), "cost_usd": round(cost, 4),
            "cost_unknown": sum(1 for t in turns if t.get("cost_unknown", True) and not isinstance(t.get("cost_usd"), (int, float)))}


def summary(conv):
    used, seen = [], set()
    for t in conv.get("turns") or []:
        a = t.get("assistant") or {}
        key = (a.get("id"), a.get("engine"), a.get("model"))
        if key not in seen:
            seen.add(key)
            used.append({k: a.get(k) for k in ("id", "name", "engine", "model")})
    return {"id": conv["id"], "citekey": conv["citekey"], "created": conv.get("created"), "updated": conv.get("updated"),
            "title": conv.get("title") or "", "turns": len(conv.get("turns") or []), "assistants": used,
            "usage": usage(conv), "limits": conv.get("limits")}


class Conversations:
    """web/assistant/conversations/<citekey>/<대화 id>/conversation.json 읽기·쓰기(링크 거절, O_NOFOLLOW)."""

    def __init__(self, settings):
        self.settings = settings
        self.base = Path(settings.data_dir) / "assistant"
        self.root = self.base / "conversations"

    def _ck_dir(self, citekey, create=False):
        if not catalog.valid_citekey(citekey):
            raise JobError("citekey 형식이 아닙니다.")
        d = self.root / citekey
        if create:
            try:
                return ensure_real_dir(d, self.settings.data_dir)
            except UnsafePath as e:
                raise JobError(f"대화 기록 폴더를 쓸 수 없습니다: {e}", 500)
        return d

    def conv_dir(self, citekey, conv_id):
        if not isinstance(conv_id, str) or not CONV_ID_RE.fullmatch(conv_id):
            raise JobError("대화 id 형식이 아닙니다.", 404)
        return self._ck_dir(citekey) / conv_id

    def create(self, citekey):
        d = self._ck_dir(citekey, create=True)
        for _ in range(5):
            cid = f"{datetime.datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"
            try:
                (d / cid).mkdir()
            except FileExistsError:
                continue
            s = self.settings
            conv = {"format": FORMAT, "id": cid, "citekey": citekey, "created": now_iso(), "updated": now_iso(),
                    "title": "", "limits": {"max_calls": s.ask_max_calls, "max_cost_usd": s.ask_max_cost_usd},
                    "turns": []}
            self.save(conv)
            return conv
        raise JobError("대화를 만들지 못했습니다(이름 겹침).", 500)

    def load(self, citekey, conv_id):
        d = self.conv_dir(citekey, conv_id)
        f = d / "conversation.json"
        if paper_os.is_link(d) or paper_os.is_link(f) or paper_os.is_link(self._ck_dir(citekey)) or paper_os.is_link(self.root):
            raise JobError("대화 기록이 링크입니다(읽지 않음).", 400)
        try:
            with open(f, "rb") as fh:
                raw = fh.read(CONV_MAX_BYTES + 1)
            conv = json.loads(raw.decode("utf-8")) if len(raw) <= CONV_MAX_BYTES else None
        except FileNotFoundError:
            return None
        except (OSError, ValueError, UnicodeDecodeError):
            conv = None
        if not isinstance(conv, dict) or conv.get("format") != FORMAT or conv.get("id") != conv_id \
                or conv.get("citekey") != citekey or not isinstance(conv.get("turns"), list):
            raise JobError("대화 기록 형식이 아닙니다.", 409)
        lim = conv.get("limits") if isinstance(conv.get("limits"), dict) else {}
        conv["limits"] = {"max_calls": lim.get("max_calls") if isinstance(lim.get("max_calls"), int)
                          else self.settings.ask_max_calls,
                          "max_cost_usd": lim.get("max_cost_usd") if isinstance(lim.get("max_cost_usd"), (int, float))
                          else self.settings.ask_max_cost_usd}
        return conv

    def save(self, conv):
        d = self.conv_dir(conv["citekey"], conv["id"])
        try:
            ensure_real_dir(d, self.settings.data_dir)
        except UnsafePath as e:
            raise JobError(f"대화 기록 폴더를 쓸 수 없습니다: {e}", 500)
        conv["updated"] = now_iso()
        tmp = d / "conversation.json.tmp"
        with open_nofollow(tmp, "w") as f:
            f.write(json.dumps(conv, ensure_ascii=False, indent=2))
        paper_os.replace(tmp, d / "conversation.json")

    def turn_dir(self, citekey, conv_id, n):
        d = self.conv_dir(citekey, conv_id) / f"turn-{int(n):02d}"
        try:
            return ensure_real_dir(d, self.settings.data_dir)
        except UnsafePath as e:
            raise JobError(f"턴 기록 폴더를 쓸 수 없습니다: {e}", 500)

    def list(self, citekey):
        d = self._ck_dir(citekey)
        if not d.is_dir() or paper_os.is_link(d):
            return []
        out = []
        for p in sorted(d.iterdir(), reverse=True):
            if not CONV_ID_RE.fullmatch(p.name) or paper_os.is_link(p) or not p.is_dir():
                continue
            try:
                conv = self.load(citekey, p.name)
            except JobError:
                continue
            if conv:
                out.append(summary(conv))
        return out

    def all_files(self):
        """(citekey, 대화 id) 전체(서버 시작 때 남은 pending을 lost로 바꾸는 데 쓴다)."""
        if not self.root.is_dir() or paper_os.is_link(self.root):
            return []
        out = []
        for ck in sorted(self.root.iterdir()):
            if paper_os.is_link(ck) or not ck.is_dir() or not catalog.valid_citekey(ck.name):
                continue
            out += [(ck.name, c.name) for c in sorted(ck.iterdir())
                    if CONV_ID_RE.fullmatch(c.name) and c.is_dir() and not paper_os.is_link(c)]
        return out

    def delete(self, citekey, conv_id):
        """사용자가 화면에서 고른 대화 하나를 폴더째 지운다. 링크·형식이 아닌 폴더는 지우지 않는다."""
        d = self.conv_dir(citekey, conv_id)
        if paper_os.is_link(self.root) or paper_os.is_link(self._ck_dir(citekey)) or paper_os.is_link(d):
            raise JobError("대화 기록이 링크입니다(지우지 않음).", 400)
        if not (d / "conversation.json").is_file():
            raise JobError("대화가 없습니다.", 404)
        if not d.resolve().is_relative_to(self.root.resolve()):
            raise JobError("대화 기록 폴더 밖입니다.", 400)
        shutil.rmtree(d)


# ── paper_run 출력 정리 ──

def _s(v, limit):
    return v[:limit] if isinstance(v, str) else None


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) < 1e9 else None


def _clean_check(c):
    if not isinstance(c, dict):
        return None
    st = c.get("stats") if isinstance(c.get("stats"), dict) else {}
    lst = lambda k: [x[:300] for x in (c.get(k) or [])[:50] if isinstance(x, str)] if isinstance(c.get(k), list) else []  # noqa: E731
    return {"pass": c.get("pass") is True, "errors": lst("errors"), "warnings": lst("warnings"),
            "stats": {"units": _num(st.get("units")), "fact": _num(st.get("fact")), "interp": _num(st.get("해석")),
                      "bg": _num(st.get("배경")), "pages": _num(st.get("pages")),
                      "fact_pages": [p for p in (st.get("fact_pages") or [])[:500] if isinstance(p, int)]
                      if isinstance(st.get("fact_pages"), list) else [],
                      "not_in_source_statement": st.get("not_in_source_statement") is True}}


def _clean_context(c):
    if not isinstance(c, dict):
        return None
    out = {k: _num(c.get(k)) for k in ("pages", "paper_chars", "history_turns", "prompt_chars")}
    out |= {k: _s(c.get(k), 120) for k in ("explain_run", "translate_run", "prompt_sha256")}
    out |= {k: c.get(k) is True for k in ("rq", "explain_truncated", "translation_truncated")}
    out["warnings"] = [w[:300] for w in (c.get("warnings") or [])[:10] if isinstance(w, str)] \
        if isinstance(c.get("warnings"), list) else []
    return out


def _clean_tokens(t):
    if not isinstance(t, dict):
        return None
    return {str(k)[:40]: (v if isinstance(v, int) else _s(v, 40)) for k, v in list(t.items())[:8]}


# ── 실행기 ──

class AssistantRunner:
    poll_interval = 0.2
    terminate_grace = 15
    timeout_grace = 60                                 # paper_run 자체 제한(ask_timeout) 뒤에 더 기다리는 시간(초)
    hold_interval = 5.0

    def __init__(self, settings, popen=subprocess.Popen):
        self.settings = settings
        self.popen = popen
        self.store = Conversations(settings)
        self.dir = ensure_real_dir(self.store.base, settings.data_dir)
        self._lock_fd = paper_os.open_nofollow(self.dir / "runner.lock", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            paper_os.lock(self._lock_fd)
        except OSError:
            os.close(self._lock_fd)
            self._lock_fd = None
            raise RunnerBusy(f"다른 서버가 조교 실행기를 쓰는 중: {self.dir / 'runner.lock'}")
        self.lock = threading.RLock()
        self.current = None
        self.hold = None
        self.stopping = False
        try:
            self._mark_lost()
        except BaseException:
            os.close(self._lock_fd)
            self._lock_fd = None
            raise

    def _mark_lost(self):
        """지난 실행에서 끝나지 않은 턴(pending) → lost(호출로 세고 비용 미확인)."""
        for ck, cid in self.store.all_files():
            try:
                conv = self.store.load(ck, cid)
            except JobError:
                continue
            changed = False
            for t in (conv or {}).get("turns") or []:
                if isinstance(t, dict) and t.get("status") == "pending":
                    t.update(status="lost", counted=True, cost_unknown=True, ended=t.get("ended") or now_iso(),
                             message="서버가 꺼져 결과를 모름(호출로 세고 비용 미확인)")
                    changed = True
            if changed:
                self.store.save(conv)

    # ── 조회 ──

    def assistants(self):
        cfg = load_assistants(self.settings.assistants_path)
        return {"assistants": [public_assistant(a) for a in cfg["assistants"]], "error": cfg["error"],
                "limits": self.limits()}

    def limits(self):
        s = self.settings
        return {"question_chars": s.ask_question_chars, "history_turns": s.ask_history_turns,
                "timeout_seconds": s.ask_timeout, "max_calls": s.ask_max_calls, "max_cost_usd": s.ask_max_cost_usd}

    def status(self):
        with self.lock:
            cur = {k: v for k, v in (self.current or {}).items() if k in ("citekey", "conv", "n", "started", "cancel")} \
                if self.current else None
            if self.hold:
                self._recheck_hold()
            hold = {k: v for k, v in self.hold.items() if k != "tracked"} if self.hold else None
        return {"current": cur, "hold": hold}

    def conversation(self, citekey, conv_id):
        conv = self.store.load(citekey, conv_id)
        if not conv:
            raise JobError("대화가 없습니다.", 404)
        return conv | {"usage": usage(conv), "status_labels": STATUS_LABEL}

    # ── 요청 ──

    def _paper(self, citekey):
        """citekey → (paper_run 대상, 업로드 여부, explain_run, translate_run). 목록에 있고 PDF가 허용 폴더 안일 때만."""
        ck = catalog.normalize_citekey(citekey)
        if not catalog.valid_citekey(ck):
            raise JobError("citekey 형식이 아닙니다.")
        detail = catalog.paper_detail(self.settings, ck)
        if not detail:
            raise JobError("논문이 목록에 없습니다.", 404)
        papers = catalog.list_pdfs(self.settings).get(ck)
        pdf = papers or catalog.citekey_pdf(self.settings, ck)
        if pdf is None:
            raise JobError(f"{ck}의 PDF가 없어 조교에게 물을 수 없습니다.", 404)
        pdf = Path(pdf)
        if paper_os.is_link(pdf) or not catalog.is_allowed_pdf(self.settings, pdf):
            raise JobError(f"{ck}의 PDF가 허용 폴더 밖이거나 링크입니다.", 400)
        main = self.settings.main_source.label
        er = detail.get("default_run")
        er = er if any(r["run_id"] == er and r.get("source") == main for r in detail.get("runs") or []) else None
        tr = detail.get("default_translation")
        tr = tr if any(r["run_id"] == tr and r.get("source") == main for r in detail.get("translations") or []) else None
        return (ck if papers is not None else str(pdf)), papers is None, er, tr

    def new_conversation(self, citekey):
        self._paper(citekey)
        return summary(self.store.create(catalog.normalize_citekey(citekey)))

    def delete(self, citekey, conv_id):
        with self.lock:
            cur = self.current
            if cur and cur["citekey"] == citekey and cur["conv"] == conv_id:
                raise JobError("이 대화의 질문에 답하는 중입니다. 먼저 취소하세요.", 409)
            self.store.delete(citekey, conv_id)
        return {"ok": True, "deleted": conv_id}

    def _history(self, conv):
        s = self.settings
        turns = [t for t in conv["turns"] if t.get("status") == "answered" and isinstance(t.get("answer"), str)]
        hist = [{"question": t["question"], "answer": t["answer"][:4000],
                 "assistant": (t.get("assistant") or {}).get("name") or ""} for t in turns[-s.ask_history_turns:]]
        while hist and sum(len(h["question"]) + len(h["answer"]) + len(h["assistant"]) for h in hist) > s.ask_history_chars:
            hist.pop(0)
        return hist

    def ask(self, citekey, conv_id, assistant_id, question, use_rq=True):
        s = self.settings
        q = unicodedata.normalize("NFC", question).strip() if isinstance(question, str) else ""
        if not q:
            raise JobError("질문이 비었습니다.")
        if len(q) > s.ask_question_chars:
            raise JobError(f"질문이 {len(q)}자로 상한 {s.ask_question_chars}자를 넘습니다.", 413)
        if not isinstance(assistant_id, str) or not ASSISTANT_ID_RE.fullmatch(assistant_id):
            raise JobError("조교 id 형식이 아닙니다.")
        cfg = load_assistants(s.assistants_path)
        a = next((x for x in cfg["assistants"] if x["id"] == assistant_id), None)
        if not a:
            raise JobError("설정 파일에 없는 조교입니다.", 404)
        if not a["available"]:
            raise JobError(f"쓸 수 없는 조교입니다: {a['problem'] or '꺼짐(enabled: false)'}", 409)
        target, upload, er, tr = self._paper(citekey)
        ck = catalog.normalize_citekey(citekey)
        with self.lock:
            if self.stopping:
                raise JobError("서버가 꺼지는 중입니다.", 503)
            if self.hold:
                self._recheck_hold()
                if self.hold:
                    raise JobError(f"다음 질문 보류: {self.hold['reason']}", 409)
            if self.current:
                raise JobError("다른 질문에 답하는 중입니다(조교 질문은 한 번에 1건). 끝나거나 취소한 뒤 다시 물어 주세요.", 409)
            conv = self.store.load(ck, conv_id)
            if not conv:
                raise JobError("대화가 없습니다.", 404)
            u, lim = usage(conv), conv["limits"]
            if u["calls"] >= lim["max_calls"]:
                raise JobError(f"이 대화의 호출이 상한 {lim['max_calls']}회에 이르렀습니다. 새 대화를 시작하세요.", 429)
            if u["cost_usd"] >= lim["max_cost_usd"]:
                raise JobError(f"이 대화의 확인된 비용 ${u['cost_usd']}이(가) 상한 ${lim['max_cost_usd']}에 이르렀습니다. "
                               "새 대화를 시작하세요.", 429)
            if len(conv["turns"]) >= MAX_TURNS:
                raise JobError(f"대화가 {MAX_TURNS}턴에 이르렀습니다. 새 대화를 시작하세요.", 429)
            rq = bool(a["use_rq"] and use_rq is not False)
            n = len(conv["turns"]) + 1
            turn = {"n": n, "at": now_iso(), "ended": None, "status": "pending", "counted": True,
                    "assistant": {k: a[k] for k in ("id", "name", "engine", "model", "effort")}, "use_rq": rq,
                    "question": q, "answer": None, "check": None, "cost_usd": None, "cost_unknown": True,
                    "models": [], "model_seconds": None, "wall_seconds": None, "tokens": None, "context": None,
                    "failure": None, "message": "답하는 중(호출 예약됨)", "processes": None}
            request = {"question": q, "history": self._history(conv), "use_rq": rq, "explain_run": er,
                       "translate_run": tr, "assistant": {k: a[k] for k in ("id", "name", "role", "engine", "model")}
                       | ({"effort": a["effort"]} if a["engine"] == "codex" else {})}
            conv["turns"].append(turn)                       # 호출 직전 예약: 저장한 뒤에만 시작한다
            if not conv.get("title"):
                conv["title"] = q[:60]
            self.store.save(conv)
            self.current = {"citekey": ck, "conv": conv_id, "n": n, "started": now_iso(), "cancel": False}
            t = threading.Thread(target=self._run, args=(ck, conv_id, n, request, target, upload),
                                 name="assistant-ask", daemon=True)
            self.current["thread"] = t
            t.start()
            return dict(turn)

    def cancel(self, citekey, conv_id):
        with self.lock:
            cur = self.current
            if not cur or cur["citekey"] != citekey or cur["conv"] != conv_id:
                raise JobError("이 대화에서 답하는 중인 질문이 없습니다.", 409)
            cur["cancel"] = True
            return {"ok": True, "n": cur["n"]}

    # ── 실행 ──

    def command(self, citekey, target, upload, cli_dir):
        """paper_run ask 명령. 등록 PDF는 citekey, 업로드 PDF는 --citekey <ck> -- <PDF 경로>(번역과 같은 방식)."""
        s = self.settings
        cmd = [str(s.pipeline_python), str(s.paper_run), "ask", "--timeout", str(s.ask_timeout), "--log-dir", str(cli_dir)]
        if upload:
            cmd += ["--citekey", citekey]
        return cmd + ["--", str(target)]

    def _run(self, ck, cid, n, request, target, upload):
        outcome, report = None, None
        try:
            tdir = self.store.turn_dir(ck, cid, n)
            cli = tdir / "cli"
            cli.mkdir(exist_ok=False)
            req_path = tdir / "request.json"
            with open_nofollow(req_path, "w", exclusive=True) as f:
                f.write(json.dumps(request, ensure_ascii=False))
            out_path, err_path = tdir / "stdout.txt", tdir / "stderr.txt"
            cmd = self.command(ck, target, upload, cli)
            cancelled = timed_out = stopped = False
            fin = paper_os.open_nofollow(req_path, os.O_RDONLY)
            try:
                with open_nofollow(out_path) as fo, open_nofollow(err_path) as fe:
                    try:
                        proc = paper_os.popen_tree(cmd, self.popen, (self._lock_fd,), cwd=str(self.settings.workspace),
                                                   stdin=fin, stdout=fo, stderr=fe)
                    except OSError as e:
                        outcome = {"status": "failed", "counted": False, "failure": {"code": "spawn_error", "detail": str(e)},
                                   "message": f"paper_run을 시작하지 못함(호출 안 됨): {e}"}
                        return
                    leader = JobManager._leader_identity(proc)
                    with self.lock:
                        if self.current:
                            self.current["proc"] = proc
                    deadline = time.monotonic() + self.settings.ask_timeout + self.timeout_grace
                    try:
                        while proc.poll() is None:
                            if self.stopping:
                                stopped = True
                            elif (self.current or {}).get("cancel"):
                                cancelled = True
                            elif time.monotonic() > deadline:
                                timed_out = True
                            if stopped or cancelled or timed_out:
                                report = JobManager._terminate(proc, grace=self.terminate_grace, leader=leader)
                                break
                            time.sleep(self.poll_interval)
                        code = proc.wait()
                    finally:                                 # 어떤 예외로 나가도 하위 프로세스를 남기지 않는다
                        if proc.poll() is None:
                            report = JobManager._terminate(proc, grace=self.terminate_grace, leader=leader)
                        paper_os.release_tree(proc)
            finally:
                os.close(fin)
            with open(out_path, "rb") as f:
                stdout = f.read(STDOUT_MAX_BYTES).decode("utf-8", "replace")
            stderr = err_path.read_text(encoding="utf-8", errors="replace")[-4000:]
            outcome = self._classify(code, parse_output(stdout), stderr, cancelled, timed_out, stopped, report)
        except BaseException as e:                           # 실행기 자체 오류도 턴에 남긴다(호출로 셈, 비용 미확인)
            if outcome is None:
                outcome = {"status": "failed", "counted": True, "failure": {"code": "runner_error",
                                                                            "detail": f"{type(e).__name__}: {e}"[:300]},
                           "message": f"실행기 오류: {type(e).__name__}"}
            if not isinstance(e, Exception):
                raise
        finally:
            self._finish(ck, cid, n, outcome or {"status": "failed", "counted": True,
                                                 "failure": {"code": "runner_error", "detail": "결과 없음"}}, report)

    def _classify(self, code, out, stderr, cancelled, timed_out, stopped, report):
        out = out if isinstance(out, dict) else None
        called = out.get("model_called") is not False if out else True
        base = {"cost_usd": _num((out or {}).get("cost_usd")), "models": [m[:80] for m in (out or {}).get("models") or []
                                                                         if isinstance(m, str)][:5],
                "model_seconds": _num((out or {}).get("model_seconds")),
                "wall_seconds": _num((out or {}).get("wall_seconds")), "tokens": _clean_tokens((out or {}).get("tokens")),
                "context": _clean_context((out or {}).get("context"))}
        base["cost_unknown"] = base["cost_usd"] is None
        procs = ""
        if report and report.get("own"):
            left = report.get("remaining") or []
            procs = (f" · 끝낸 하위 프로세스 {len(report.get('tracked') or [])}개"
                     + (" · 하위 프로세스 신원 관측 못 함" if not report.get("observed", True)
                        else " · ps 실패로 남은 프로세스 확인 못 함" if not report.get("ps_ok", True)
                        else f" · 남은 프로세스 {left}" if left else " · 남은 프로세스 없음"))
        if cancelled:
            return base | {"status": "cancelled", "counted": called, "failure": {"code": "cancelled", "detail": None},
                           "message": "사용자가 취소함" + procs + (" · 비용 미확인(호출이 끊김)" if called else " · 모델 호출 전")}
        if stopped:
            return base | {"status": "lost", "counted": called, "failure": {"code": "server_stopped", "detail": None},
                           "message": "서버가 꺼져 중단함" + procs + " · 비용 미확인"}
        if timed_out:
            return base | {"status": "failed", "counted": True, "failure": {"code": "timeout",
                                                                            "detail": f"{self.settings.ask_timeout + self.timeout_grace}초 초과"},
                           "message": "시간 상한을 넘겨 끝냄" + procs + " · 비용 미확인"}
        if out and out.get("status") == "answered" and code == 0 and isinstance(out.get("answer"), str) \
                and out["answer"].strip() and len(out["answer"]) <= ANSWER_MAX_CHARS:
            chk = _clean_check(out.get("check"))
            cost = f" · ${round(base['cost_usd'], 4)}" if base["cost_usd"] is not None else " · 비용 미확인"
            return base | {"status": "answered", "counted": True, "answer": out["answer"], "check": chk,
                           "message": ("답함 · 태그·쪽 범위 점검 통과" if chk and chk["pass"] else "답함 · 태그·쪽 범위 점검 불통과(표시 확인)") + cost}
        if out and out.get("status") == "failed" and isinstance(out.get("failure"), dict):
            f = out["failure"]
            fcode, detail = _s(f.get("code"), 60) or "failed", _s(f.get("detail"), 600) or ""
            label = FAILURE_LABEL.get(fcode, fcode)
            msg = (f"한도 도달: {detail[:200]} (다른 모델로 바꾸지 않음)" if fcode == "usage_limit"
                   else f"{label}: {detail[:300]}")
            return base | {"status": "failed", "counted": called, "failure": {"code": fcode, "detail": detail},
                           "message": msg + ("" if called else " · 모델 호출 전(호출 수에 넣지 않음)")}
        tail = " / ".join(l for l in stderr.strip().splitlines()[-2:] if l.strip())[:300]
        return base | {"status": "failed", "counted": True, "failure": {"code": f"exit_{code}", "detail": tail},
                       "message": f"paper_run 출력이 없거나 형식이 다름(종료 코드 {code}): {tail} · 비용 미확인"}

    def _finish(self, ck, cid, n, outcome, report):
        with self.lock:
            try:
                conv = self.store.load(ck, cid)
                t = next((x for x in (conv or {}).get("turns") or [] if x.get("n") == n), None)
                if t is not None:
                    t.update({k: v for k, v in outcome.items()}, ended=now_iso())
                    if report is not None:
                        t["processes"] = {k: v for k, v in report.items() if k != "tracked_identity"}
                    self.store.save(conv)
            except (JobError, OSError):                      # 대화가 지워졌거나 기록 실패: 실행기 상태만 정리한다
                pass
            self._set_hold(report)
            self.current = None

    # ── 보류(남은 프로세스) ──

    def _set_hold(self, report):
        if not report or not report.get("own"):
            return
        observed = bool(report.get("observed"))
        if observed and report.get("ps_ok", True) and not report.get("remaining"):
            return
        reason = ("하위 프로세스 신원을 관측하지 못함(자동으로 풀지 않음, README '다음 작업 보류가 풀리지 않을 때')" if not observed
                  else "ps를 실행하지 못해 하위 프로세스가 끝났는지 확인하지 못함" if not report.get("ps_ok", True)
                  else f"남은 프로세스 {report['remaining']}")
        self.hold = {"since": now_iso(), "reason": reason, "pgid": report.get("pgid"), "leader": report.get("leader"),
                     "tracked": report.get("tracked_identity") or {}, "remaining": report.get("remaining") or [],
                     "observed": observed}
        self._hold_checked = time.monotonic()

    def _recheck_hold(self):
        h = self.hold
        if not h or time.monotonic() - getattr(self, "_hold_checked", 0) < self.hold_interval:
            return
        self._hold_checked = time.monotonic()
        tracked = {int(k): tuple(v) for k, v in (h.get("tracked") or {}).items()}
        res = proctree.survey(h.get("pgid"), tracked, tuple(h["leader"]) if h.get("leader") else None)
        h.update(checked=now_iso(), remaining=res["kill"], mismatched=[m["pid"] for m in res["mismatched"]])
        if h.get("observed") and res["ps_ok"] and not res["kill"] and not res["mismatched"]:
            self.hold = None

    def shutdown(self, wait=True):
        with self.lock:
            self.stopping = True
            cur = self.current
        t = (cur or {}).get("thread")
        if wait and t:
            t.join(timeout=self.terminate_grace + 20)
        if self._lock_fd is not None:
            os.close(self._lock_fd)
            self._lock_fd = None
