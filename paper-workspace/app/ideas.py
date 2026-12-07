"""연구 아이디어 발굴. /ideas 화면의 서버 쪽.

- 모델 호출: paper-pipeline `paper_run.py ideas --timeout N --log-dir <기록 폴더>/cli`를 하위 프로세스로 1회(요청 JSON은 기록 폴더
  request.json을 stdin으로). paper_run이 고른 논문 1~5편의 PDF 쪽 텍스트·해설·번역·캐시된 연관 서지·연구 맥락을 경계값으로 감싼 데이터
  블록으로 넣고 도구 없이 Claude를 부른 뒤 점검(ideas_check: 구조·태그 [사실-Pk-p.N]·[해석]·[제안]·쪽 범위·인용 허용 목록·자가 평가)한다.
  이 서버는 모델·바깥을 부르지 않는다. 연관 서지는 related.lookup(offline=True) — 캐시만 읽고 바깥 요청을 하지 않는다.
- 요청 구성: 고른 citekey마다 목록에 있고 PDF가 허용 폴더 안(링크 아님)일 때만 쓴다. 해설·번역은 공용 기록(main_source)의 통과
  run만(조교와 같다). 연구 맥락은 use_rq일 때 paper_run이 research.md "연구주제 요약"을 그대로 넣는다.
- 기록: web/ideas/<id>/idea.json(날짜·고른 논문·모델·비용·상태·점검·글), 만들어졌으면 idea.md(frontmatter + 글), request.json,
  stdout·stderr, cli/prompt.txt·cli.log. 목록·열기·삭제(사용자가 화면에서 고른 기록 하나만, 폴더째, 만드는 중이면 409).
- 상한: 고른 논문 Settings.ideas_max_papers(5)편, 호출 1회 시간 ideas_timeout(900초, 웹은 +60초까지 기다린 뒤 끝냄), 입력·출력
  글자는 paper_run IDEAS_LIMITS(원문 합계 240,000자·해설/번역 합계 60,000자씩·연관 서지 60개·프롬프트 420,000자·출력 30,000자), 연관
  서지 ideas_related_max(40)개. 하루(이 컴퓨터 날짜) 호출 수 ideas_daily_calls(10)·확인된 비용 ideas_daily_cost_usd($5, Claude로 부를 때만)는 다음 호출 전에
  보는 임계값이다(조교의 대화당 상한과 같은 방식, 절대 청구 상한 아님). 웹 요청·설정 파일로 올릴 수 없다.
- 호출 직전 예약(조교와 같음): 상한 확인 → 기록을 status pending·counted true·cost_unknown으로 먼저 저장 → paper_run 시작. 끝나면
  generated | failed | cancelled | lost로 고친다. paper_run이 모델 호출 전에 거절했다고 JSON으로 알린 경우(model_called false)와 시작
  실패만 counted false. 서버가 강제 종료돼 pending으로 남은 기록은 다음 시작 때 lost(호출로 셈, 비용 미확인)로 바꾼다.
- 1건씩 실행: 이 서버 전체에서 아이디어 생성은 한 번에 1건(대기열 없음, 실행 중이면 409). web/ideas/runner.lock(flock)을 못 얻은
  서버는 생성을 받지 않는다(잠금 fd를 paper_run에도 넘긴다). 해설·번역·조교 실행기와는 따로 돈다.
- 취소·시간 초과·서버 종료: 조교와 같은 jobs.JobManager._terminate(새 세션·리더 신원·SIGTERM → 15초 뒤 그룹 SIGKILL → 신원이 맞는
  남은 것 정리). 남은 프로세스·ps 실패·관측 불완전이면 보류(hold)를 걸고 5초 간격으로 다시 본다. 보류 함수는 AssistantRunner의 것을
  그대로 빌려 쓴다(assistant.py는 고치지 않음).
- 출력 안전: paper_run 출력 JSON은 칸마다 형식·길이를 확인한 것만 기록한다(_clean_*). 화면(ideas.js)은 textContent와 DOM 요소로만
  넣는다(innerHTML 없음). id는 정규식으로만 받아 경로를 만든다(링크 폴더·파일 거절, 기록은 O_NOFOLLOW).
- 읽은 논문: 기록에 kind(gaps 빈틈 후보 | reading 빈틈에서 만든 아이디어)를 더했다. kind가 없는 기록은 지금 연구 아이디어(원문 1~5편)이며
  경로가 그대로다. 예약·하루 상한(합산)·한 번에 1건·취소·보류·장부·삭제는 종류와 관계없이 같은 것을 쓴다. 호출은 `paper_run.py reading`
  (요청 구성·내 글 확인·같은 입력 판단은 app/readideas.py).
- 시험 기록 분리: 시험 인스턴스는 data_dir을 임시 폴더로 두면 web/ideas·잠금·기록이 모두 그쪽에 생긴다(paper_run ideas는 run·cache에
  쓰지 않는다).
"""
import datetime
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import catalog, related
from .config import paper_os
from .assistant import FAILURE_LABEL, AssistantRunner, _clean_tokens, _num, _s, now_iso
from .jobs import JobError, JobManager, RunnerBusy, ensure_real_dir, open_nofollow, parse_output
from .modelprefs import ModelPrefs
from .openalex import RelatedError

FORMAT = "paper-ideas/1"
IDEA_ID_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}$")
W_ID_RE = re.compile(r"^W\d{4,12}$")
MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:\[\]-]{0,79}$")     # 모델 이름(frontmatter 줄 주입 방지)
DOI_RE = re.compile(r"^10\.\d{4,9}/\S{1,300}$")                      # paper_run IDEAS_DOI_RE와 같은 범위
ARXIV_ID_RE = re.compile(r"^\d{4}\.\d{4,5}$")
TEXT_MAX_CHARS = 30_000                                               # paper_run IDEAS_LIMITS max_answer_chars와 같다
RECORD_MAX_BYTES = 4 * 1024 * 1024
STDOUT_MAX_BYTES = 4 * 1024 * 1024
COUNTS = (3, 5)
STATUS_LABEL = {"pending": "만드는 중", "generated": "만듦", "failed": "실패", "cancelled": "취소", "lost": "중단(결과 모름)"}
CRITERIA = ("새로움", "의의·영향", "기술적 타당성", "평가의 충실성", "실현 가능성")
READING_KINDS = ("gaps", "reading")                                   # 읽은 논문에서 만든 기록(paper_run reading의 op gaps·ideas)
NOTE_KIND = {"gaps": "reading-gaps", "reading": "reading-ideas"}
REF_RE = re.compile(r"(?:P(?:[1-9]|1\d|20)-[RCLM]\d{1,3}|G\d{1,2})")   # 근거 번호(reading_check와 같은 범위)


def one_line(v, limit):
    return re.sub(r"\s+", " ", v).strip()[:limit] if isinstance(v, str) else None


# ── 기록 ──

def main_model(rec):
    """주 모델: paper_run이 알린 main_model(출력 토큰 최다), 없으면 요청 모델 이름(opus 등)이 든 것, 그다음 첫 칸."""
    ms = [m for m in rec.get("models") or [] if isinstance(m, str)]
    return rec.get("main_model") or next((m for m in ms if rec.get("model") and rec["model"] in m), None) \
        or (ms[0] if ms else rec.get("model"))


def _cost(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1e6 else None


def usage(items, day):
    """사용 항목(기록·지운 기록 장부·읽지 못한 기록) → 그날(YYYY-MM-DD) 호출 수(예약·결과 모름 포함, counted false 제외)·확인된
    비용·비용 미확인 수. 항목의 날짜는 created(기록) 또는 day(장부·읽지 못한 기록)."""
    rs = [r for r in items if str(r.get("created") or r.get("day") or "")[:10] == day and r.get("counted", True) is not False]
    known = [_cost(r.get("cost_usd")) for r in rs]
    return {"day": day, "calls": len(rs), "cost_usd": round(sum(c for c in known if c is not None), 4),
            "cost_unknown": sum(1 for c in known if c is None)}


def summary(rec):
    chk = rec.get("check") or {}
    return {k: rec.get(k) for k in ("id", "kind", "created", "ended", "status", "model", "models", "main_model", "cost_usd", "cost_unknown", "count",
                                     "use_rq", "message", "counted")} | {
        "papers": [{k: p.get(k) for k in ("label", "citekey", "title")} for p in rec.get("papers") or []],
        "check_pass": chk.get("pass") if rec.get("status") == "generated" and rec.get("check") else None,
        "ideas": [i.get("title") for i in (chk.get("stats") or {}).get("gaps" if rec.get("kind") == "gaps" else "ideas") or []]}


class IdeaStore:
    """web/ideas/<id>/idea.json 읽기·쓰기(링크 거절, O_NOFOLLOW)."""

    def __init__(self, settings):
        self.settings = settings
        self.root = Path(settings.data_dir) / "ideas"

    def dir(self, rid):
        if not isinstance(rid, str) or not IDEA_ID_RE.fullmatch(rid):
            raise JobError("아이디어 기록 id 형식이 아닙니다.", 404)
        return self.root / rid

    def new_id(self):
        for _ in range(5):
            rid = f"{datetime.datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"
            try:
                ensure_real_dir(self.root, self.settings.data_dir)
                (self.root / rid).mkdir()
                return rid
            except FileExistsError:
                continue
            except OSError as e:
                raise JobError(f"아이디어 기록 폴더를 쓸 수 없습니다: {e}", 500)
        raise JobError("아이디어 기록을 만들지 못했습니다(이름 겹침).", 500)

    def load(self, rid):
        d = self.dir(rid)
        f = d / "idea.json"
        if paper_os.is_link(self.root) or paper_os.is_link(d) or paper_os.is_link(f):
            raise JobError("아이디어 기록이 링크입니다(읽지 않음).", 400)
        try:
            with open(f, "rb") as fh:
                raw = fh.read(RECORD_MAX_BYTES + 1)
            rec = json.loads(raw.decode("utf-8")) if len(raw) <= RECORD_MAX_BYTES else None
        except FileNotFoundError:
            return None
        except (OSError, ValueError, UnicodeDecodeError):
            rec = None
        if not isinstance(rec, dict) or rec.get("format") != FORMAT or rec.get("id") != rid:
            raise JobError("아이디어 기록 형식이 아닙니다.", 409)
        return rec

    def save(self, rec):
        d = self.dir(rec["id"])
        try:
            ensure_real_dir(d, self.settings.data_dir)
        except OSError as e:
            raise JobError(f"아이디어 기록 폴더를 쓸 수 없습니다: {e}", 500)
        tmp = d / "idea.json.tmp"
        with open_nofollow(tmp, "w") as f:
            f.write(json.dumps(rec, ensure_ascii=False, indent=2))
            f.flush()
            os.fsync(f.fileno())                         # 전원이 꺼져도 빈 idea.json이 남지 않게(하루 상한이 기록으로 세어진다)
        paper_os.replace(tmp, d / "idea.json")

    def write_note(self, rec):
        """만들어진 아이디어 → idea.md(사람이 읽는 사본, 새 파일만). 기록 폴더 안에만 쓴다(노트 폴더로 내보내지 않음)."""
        papers = "\n".join(f"  - \"{p['label']}: {p['citekey']}\"" for p in rec.get("papers") or [])
        chk = rec.get("check")
        head = ("---\n"
                f"type: source\nkind: {NOTE_KIND.get(rec.get('kind'), 'research-ideas')}\nagent: claude\n"
                f"model: {main_model(rec)}\ncreated: {rec.get('created')}\n"
                f"source: paper-workspace web/ideas/{rec['id']}\npapers:\n{papers}\n"
                f"cost_usd: {rec.get('cost_usd') if rec.get('cost_usd') is not None else 'unknown'}\n"
                f"check: {'none' if not chk else 'passed' if chk.get('pass') else 'failed'}\n"
                + ("check_scope: 번호·쪽·숫자·형식만(뜻은 확인하지 않음)\n" if rec.get("kind") else "")
                + ("" if rec.get("kind") == "gaps" else "self_evaluation: AI 자가 평가(일반 기준, 실제 심사 아님)\n") +
                "status: draft\n---\n\n")
        with open_nofollow(self.dir(rec["id"]) / "idea.md", "w", exclusive=True) as f:
            f.write(head + rec["text"].rstrip() + "\n")

    def scan(self):
        """→ (기록 목록, 읽지 못한 기록 id 목록). 읽지 못한 기록(손상·권한·형식)은 조용히 빼지 않고 따로 알린다(하루 상한에 셈)."""
        if not self.root.is_dir() or paper_os.is_link(self.root):
            return [], []
        out, bad = [], []
        for p in sorted(self.root.iterdir(), reverse=True):
            if not IDEA_ID_RE.fullmatch(p.name) or paper_os.is_link(p) or not p.is_dir():
                continue
            try:
                rec = self.load(p.name)
            except JobError:
                bad.append(p.name)
                continue
            if rec:
                out.append(rec)
            elif any(p.iterdir()):                         # idea.json이 없는데 다른 파일이 있다(지우다 만 폴더 등)
                bad.append(p.name)
        return out, bad

    def list(self):
        return self.scan()[0]

    @property
    def ledger(self):
        return self.root / "usage-deleted.jsonl"

    def deleted_usage(self):
        """지운 기록의 사용 장부(삭제해도 그날 호출 수·비용이 되살아나지 않게). 읽지 못한 줄은 호출 1회·비용 미확인으로 센다."""
        try:
            if paper_os.is_link(self.ledger):
                raise OSError("장부가 링크다")
            with open(self.ledger, "rb") as f:
                raw = f.read(4 * 1024 * 1024)
        except FileNotFoundError:
            return []
        except OSError as e:
            raise JobError(f"아이디어 사용 장부를 읽지 못했습니다: {e}", 500)
        out = []
        for line in raw.decode("utf-8", "replace").splitlines():
            try:
                d = json.loads(line)
                out.append(d if isinstance(d, dict) else {"day": "", "counted": True})
            except ValueError:
                out.append({"day": "", "counted": True})
        return out

    def delete(self, rid):
        """사용자가 화면에서 고른 기록 하나를 폴더째 지운다. 링크·형식이 아닌 폴더는 지우지 않는다. 지우기 전에 그 기록의
        호출·비용을 장부에 더한다(장부를 못 쓰면 지우지 않는다)."""
        d = self.dir(rid)
        if paper_os.is_link(self.root) or paper_os.is_link(d):
            raise JobError("아이디어 기록이 링크입니다(지우지 않음).", 400)
        if not (d / "idea.json").is_file():
            raise JobError("아이디어 기록이 없습니다.", 404)
        if not d.resolve().is_relative_to(self.root.resolve()):
            raise JobError("아이디어 기록 폴더 밖입니다.", 400)
        try:
            rec = self.load(rid) or {}
        except JobError:
            rec = {}
        day = rid[:4] + "-" + rid[4:6] + "-" + rid[6:8]
        entry = {"id": rid, "day": str(rec.get("created") or day)[:10], "counted": rec.get("counted", True) is not False,
                 "cost_usd": _cost(rec.get("cost_usd")), "deleted": now_iso()}
        try:
            fd = paper_os.open_nofollow(self.ledger, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError as e:
            raise JobError(f"사용 장부를 쓰지 못해 지우지 않았습니다: {e}", 500)
        try:
            shutil.rmtree(d)
        except OSError as e:
            raise JobError(f"기록을 다 지우지 못했습니다(남은 파일은 하루 상한에 셈): {e}", 500)


# ── paper_run 출력 정리 ──

def _int_list(v, limit=500):
    return [x for x in v[:limit] if isinstance(x, int) and not isinstance(x, bool)] if isinstance(v, list) else []


def _str_list(v, limit, size):
    return [x[:size] for x in v[:limit] if isinstance(x, str)] if isinstance(v, list) else []


def clean_check(c):
    if not isinstance(c, dict):
        return None
    st = c.get("stats") if isinstance(c.get("stats"), dict) else {}
    ideas = []
    for i in (st.get("ideas") if isinstance(st.get("ideas"), list) else [])[:5]:
        if isinstance(i, dict):
            sc = i.get("scores") if isinstance(i.get("scores"), dict) else {}
            ideas.append({"n": _num(i.get("n")), "title": _s(i.get("title"), 200) or "",
                          "units": _num(i.get("units")), "fact": _num(i.get("fact")), "interp": _num(i.get("해석")),
                          "proposal": _num(i.get("제안")),
                          "scores": {k: sc[k] for k in CRITERIA if isinstance(sc.get(k), int) and not isinstance(sc.get(k), bool)}})
    fp = st.get("fact_pages") if isinstance(st.get("fact_pages"), dict) else {}
    cited = st.get("cited") if isinstance(st.get("cited"), dict) else {}
    return {"pass": c.get("pass") is True, "errors": _str_list(c.get("errors"), 100, 300),
            "warnings": _str_list(c.get("warnings"), 50, 300),
            "stats": {"units": _num(st.get("units")), "fact": _num(st.get("fact")), "interp": _num(st.get("해석")),
                      "proposal": _num(st.get("제안")), "ideas": ideas,
                      "fact_pages": {k: _int_list(v) for k, v in list(fp.items())[:5] if re.fullmatch(r"P[1-5]", str(k))},
                      "cited": {k: _str_list(cited.get(k), 60, 320) for k in ("works", "dois", "arxiv", "papers")}}}


def _refs(v):
    return [x for x in v[:200] if isinstance(x, str) and REF_RE.fullmatch(x)] if isinstance(v, list) else []


def clean_reading_check(c):
    """paper_run reading의 점검 → 아는 칸만(clean_check + 빈틈·근거 번호·가리킨 번호의 글과 쪽)."""
    out = clean_check(c)
    if out is None:
        return None
    st = c.get("stats") if isinstance(c.get("stats"), dict) else {}
    for i, src in zip(out["stats"]["ideas"], [x for x in (st.get("ideas") if isinstance(st.get("ideas"), list) else [])[:5] if isinstance(x, dict)]):
        i["refs"] = _refs(src.get("refs"))
    out["stats"]["gaps"] = [{"n": _num(g.get("n")), "title": _s(g.get("title"), 200) or "", "text": _s(g.get("text"), 6000) or "", "refs": _refs(g.get("refs")),
                             "bad_refs": _num(g.get("bad_refs")) or 0}
                            for g in (st.get("gaps") if isinstance(st.get("gaps"), list) else [])[:10] if isinstance(g, dict)]
    items = st.get("cited_items") if isinstance(st.get("cited_items"), dict) else {}
    out["stats"]["cited_items"] = {k: {"text": _s(v.get("text"), 2000) or "", "pages": _int_list(v.get("pages"), 20), "fact": v.get("fact") is True, "result": _s(v.get("result"), 2000) or ""}
                                   for k, v in list(items.items())[:500] if isinstance(v, dict) and REF_RE.fullmatch(str(k))}
    return out


def clean_reading_papers(ps, papers):
    """paper_run reading이 알려 준 논문별 노트(run·해시)와 글자 수. 순서나 citekey가 다르면 쓰지 않는다."""
    if not isinstance(ps, list) or [p.get("citekey") if isinstance(p, dict) else None for p in ps] != [p["citekey"] for p in papers]:
        return None
    return [{"chars": _num(p.get("chars"))} for p in ps]


def clean_papers(ps, chosen):
    """paper_run이 알려 준 논문 정보 → 형식 확인한 칸만. 고른 citekey와 순서가 다르면 고른 쪽을 믿는다."""
    out = []
    got = ps if isinstance(ps, list) else []
    for k, ck in enumerate(chosen, 1):
        p = next((x for x in got if isinstance(x, dict) and x.get("citekey") == ck), {})
        out.append({"label": f"P{k}", "citekey": ck, "title": one_line(p.get("title"), 300) or ck,
                    "pages": _num(p.get("pages")), "pages_included": _num(p.get("pages_included")),
                    "paper_truncated": p.get("paper_truncated") is True,
                    "explain_run": _s(p.get("explain_run"), 120), "explain_truncated": p.get("explain_truncated") is True,
                    "translate_run": _s(p.get("translate_run"), 120),
                    "translation_truncated": p.get("translation_truncated") is True})
    return out


def clean_context(c):
    if not isinstance(c, dict):
        return None
    return {"rq": c.get("rq") is True, "related": _num(c.get("related")), "texts": _num(c.get("texts")), "text_chars": _num(c.get("text_chars")), "prompt_chars": _num(c.get("prompt_chars")),
            "prompt_sha256": _s(c.get("prompt_sha256"), 80), "warnings": _str_list(c.get("warnings"), 20, 300)}


# ── 화면용 후보 ──

def candidates(settings):
    """아이디어에 고를 수 있는 논문(PDF가 있는 것) + 해설·번역(공용 기록의 통과 run) 여부."""
    cat = catalog.build_catalog(settings)
    main = settings.main_source.label
    trans = {r["citekey"] for r in catalog.scan_runs(settings)
             if r["command"] == "translate" and r["status"] == "passed" and r.get("translation") and r.get("source") == main}
    return [{"citekey": p["citekey"], "title": p["title"], "authors": p["authors"], "year": p["year"], "venue": p["venue"],
             "explain": bool(p["explain"]["passed_run"]), "translation": p["citekey"] in trans, "upload": p["upload"]}
            for p in cat["papers"] if (p["pdf"] or p["upload"]) and not p["demo"]]


# ── 실행기 ──

class IdeasRunner:
    poll_interval = 0.2
    terminate_grace = 15
    timeout_grace = 60                                 # paper_run 자체 제한(ideas_timeout) 뒤에 더 기다리는 시간(초)
    extract_grace = 30                                 # 논문 1편당 더 기다리는 시간(초). --timeout은 모델 호출에만 걸리고 그 앞에 PDF 추출이 있다
    hold_interval = 5.0
    _set_hold = AssistantRunner._set_hold               # 보류(남은 프로세스) 판단·재확인·종료는 조교 실행기와 같은 함수
    _recheck_hold = AssistantRunner._recheck_hold
    shutdown = AssistantRunner.shutdown

    def __init__(self, settings, popen=subprocess.Popen):
        self.settings = settings
        self.popen = popen
        self.store = IdeaStore(settings)
        self.dir = ensure_real_dir(self.store.root, settings.data_dir)
        self._lock_fd = paper_os.open_nofollow(self.dir / "runner.lock", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            paper_os.lock(self._lock_fd)
        except OSError:
            os.close(self._lock_fd)
            self._lock_fd = None
            raise RunnerBusy(f"다른 서버가 아이디어 실행기를 쓰는 중: {self.dir / 'runner.lock'}")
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
        for rec in self.store.list():
            if rec.get("status") == "pending":
                rec.update(status="lost", counted=True, cost_unknown=True, ended=rec.get("ended") or now_iso(),
                           message="서버가 꺼져 결과를 모름(호출로 세고 비용 미확인)")
                self.store.save(rec)

    # ── 조회 ──

    def limits(self):
        s = self.settings
        return {"max_papers": s.ideas_max_papers, "timeout_seconds": s.ideas_timeout, "daily_calls": s.ideas_daily_calls,
                "daily_cost_usd": s.ideas_daily_cost_usd, "engine": (pk := ModelPrefs(s).pick("ideas"))[0], "model": pk[1], "related_max": s.ideas_related_max,
                "counts": list(COUNTS), "reading_max_papers": s.reading_max_papers}

    def status(self):
        with self.lock:
            cur = {k: v for k, v in self.current.items() if k in ("id", "started", "cancel", "kind")} if self.current else None
            if self.hold:
                self._recheck_hold()
            hold = {k: v for k, v in self.hold.items() if k != "tracked"} if self.hold else None
        return {"current": cur, "hold": hold}

    def _usage(self):
        """→ (기록, 읽지 못한 기록 id, 오늘 사용량). 지운 기록(장부)과 읽지 못한 기록(호출 1회·비용 미확인)도 센다."""
        recs, bad = self.store.scan()
        items = recs + self.store.deleted_usage() + [{"day": f"{b[:4]}-{b[4:6]}-{b[6:8]}", "counted": True} for b in bad]
        return recs, bad, usage(items, datetime.date.today().isoformat())

    def overview(self):
        recs, bad, u = self._usage()
        return {"records": [summary(r) for r in recs], "unreadable": bad, "usage": u, "limits": self.limits(),
                "status_labels": STATUS_LABEL} | self.status()

    def record(self, rid):
        rec = self.store.load(rid)
        if not rec:
            raise JobError("아이디어 기록이 없습니다.", 404)
        return rec | {"status_labels": STATUS_LABEL}

    # ── 요청 ──

    def _paper(self, ck):
        """citekey → paper_run 항목(PDF 경로·공용 기록의 통과 해설/번역 run). 목록에 있고 PDF가 허용 폴더 안일 때만."""
        detail = catalog.paper_detail(self.settings, ck)
        if not detail:
            raise JobError(f"논문이 목록에 없습니다: {ck}", 404)
        pdf = catalog.list_pdfs(self.settings).get(ck) or catalog.citekey_pdf(self.settings, ck)
        if pdf is None:
            raise JobError(f"{ck}의 PDF가 없어 아이디어에 쓸 수 없습니다.", 404)
        pdf = Path(pdf)
        if paper_os.is_link(pdf) or not catalog.is_allowed_pdf(self.settings, pdf):
            raise JobError(f"{ck}의 PDF가 허용 폴더 밖이거나 링크입니다.", 400)
        main = self.settings.main_source.label
        er = detail.get("default_run")
        er = er if any(r["run_id"] == er and r.get("source") == main for r in detail.get("runs") or []) else None
        tr = detail.get("default_translation")
        tr = tr if any(r["run_id"] == tr and r.get("source") == main for r in detail.get("translations") or []) else None
        title = one_line(detail.get("title"), 300) or ck
        return {"citekey": ck, "pdf": str(pdf), "title": title, "explain_run": er, "translate_run": tr}, title

    def _related(self, chosen):
        """고른 논문마다 캐시된 OpenAlex 항목(바깥 요청 없음) → paper_run 연관 서지(탑티어 먼저·피인용 순, 합계 ideas_related_max).
        → (항목, 논문별 수, 경고)."""
        share = max(1, self.settings.ideas_related_max // len(chosen))
        out, per, warns, seen = [], {}, [], set()
        for k, ck in enumerate(chosen, 1):
            try:
                res = related.lookup(self.settings, ck, offline=True)
            except (RelatedError, OSError, ValueError) as e:
                warns.append(f"P{k}: 연관 논문 캐시를 읽지 못함({str(e)[:120]})")
                per[f"P{k}"] = 0
                continue
            if res.get("config_error") and not any("venues 설정" in w for w in warns):
                warns.append(f"연관 논문 설정(venues 설정) 문제로 탑티어 표시가 빠질 수 있음: {str(res['config_error'])[:120]}")
            if not res.get("found"):
                warns.append(f"P{k}: 캐시된 연관 논문 없음(연관 논문 탭에서 먼저 조회하면 넣는다)")
            items = []
            for name in related.LISTS:
                lst = (res.get("lists") or {}).get(name) or {}
                if lst.get("error"):
                    warns.append(f"P{k}: 연관 논문 {name} — {str(lst['error'])[:120]}")
                items += [(name, x) for x in lst.get("items") or [] if isinstance(x, dict)]
            num = lambda v: v if isinstance(v, int) and not isinstance(v, bool) else 0          # noqa: E731
            items.sort(key=lambda t: (not isinstance(t[1].get("tier"), dict), -num(t[1].get("cited_by"))))
            n = 0
            for name, x in items:
                wid = x.get("id")
                if n >= share or not isinstance(wid, str) or not W_ID_RE.fullmatch(wid) or wid in seen:
                    continue
                seen.add(wid)
                doi, arx = x.get("doi"), x.get("arxiv")
                out.append({"id": wid, "of": f"P{k}", "list": name, "title": one_line(x.get("title"), 300) or "(제목 없음)",
                            "year": x.get("year") if isinstance(x.get("year"), int) else None,
                            "venue": one_line(x.get("venue"), 200),
                            "doi": doi if isinstance(doi, str) and DOI_RE.fullmatch(doi) else None,
                            "arxiv": arx if isinstance(arx, str) and ARXIV_ID_RE.fullmatch(arx) else None,
                            "tier": one_line(x["tier"].get("badge"), 40) if isinstance(x.get("tier"), dict) else None})
                n += 1
            per[f"P{k}"] = n
        return out, per, warns

    def start(self, citekeys, use_rq=True, count=3):
        s = self.settings
        if not isinstance(citekeys, list) or not citekeys:
            raise JobError("논문을 1편 이상 고르세요.")
        if len(citekeys) > s.ideas_max_papers:
            raise JobError(f"논문은 {s.ideas_max_papers}편까지 고를 수 있습니다({len(citekeys)}편).", 413)
        if not isinstance(count, int) or isinstance(count, bool) or not COUNTS[0] <= count <= COUNTS[1]:
            raise JobError(f"아이디어 수는 {COUNTS[0]}~{COUNTS[1]}개입니다.")
        chosen = []
        for c in citekeys:
            ck = catalog.normalize_citekey(c) if isinstance(c, str) else ""
            if not catalog.valid_citekey(ck):
                raise JobError("citekey 형식이 아닙니다.")
            if ck in chosen:
                raise JobError(f"같은 논문을 두 번 골랐습니다: {ck}")
            chosen.append(ck)
        papers, titles = zip(*(self._paper(ck) for ck in chosen))
        rel, per, warns = self._related(chosen)
        model, source = ModelPrefs(s).request("ideas")                  # 설정 화면의 아이디어 줄(없으면 ideas_model)
        request = {"papers": list(papers), "related": rel, "count": count, "use_rq": use_rq is True} | model
        return self._launch(request, chosen, {"model_source": source,
            "count": count, "use_rq": use_rq is True,
            "papers": [{"label": f"P{k}", "citekey": ck, "title": one_line(t, 300) or ck,
                        "explain_run": p["explain_run"], "translate_run": p["translate_run"], "related_cache": per.get(f"P{k}", 0)}
                       for k, (ck, t, p) in enumerate(zip(chosen, titles, papers), 1)],
            "related_count": len(rel), "warnings": warns + source.get("warnings", [])})   # 모델 설정 대체 경고도 결과 화면에

    def _launch(self, request, chosen, fields, kind=None, cmd=None):
        """(종류와 관계없이) 상한 확인 → 호출 직전 예약 → 시작. fields는 기록에 더할 칸(논문·내 글·빈틈 등), cmd는 (paper_run 명령, 더할 인자)."""
        s = self.settings
        with self.lock:
            if self.stopping:
                raise JobError("서버가 꺼지는 중입니다.", 503)
            if self.hold:
                self._recheck_hold()
                if self.hold:
                    raise JobError(f"다음 생성 보류: {self.hold['reason']}", 409)
            if self.current:
                raise JobError("다른 아이디어를 만드는 중입니다(한 번에 1건). 끝나거나 취소한 뒤 다시 하세요.", 409)
            u = self._usage()[2]
            if u["calls"] >= s.ideas_daily_calls:
                raise JobError(f"오늘 아이디어 호출이 상한 {s.ideas_daily_calls}회에 이르렀습니다.", 429)
            if (request.get("engine") or "claude") == "claude" and u["cost_usd"] >= s.ideas_daily_cost_usd:   # 달러는 Claude만(Codex 검토 M6)
                raise JobError(f"오늘 아이디어의 확인된 비용 ${u['cost_usd']}이(가) 상한 ${s.ideas_daily_cost_usd}에 이르렀습니다.", 429)
            rid = self.store.new_id()
            rec = {"format": FORMAT, "id": rid, "created": now_iso(), "ended": None, "status": "pending", "counted": True,
                   "engine": request.get("engine") or "claude", "model": request["model"], "effort": request.get("effort"), "models": [], "main_model": None, "text": None, "check": None, "cost_usd": None, "cost_unknown": True,
                   "model_seconds": None, "wall_seconds": None, "tokens": None, "context": None, "failure": None,
                   "message": "만드는 중(호출 예약됨)", "processes": None, "limits": self.limits()} | fields
            if kind:
                rec["kind"] = kind
            try:
                self.store.save(rec)                          # 호출 직전 예약: 저장한 뒤에만 시작한다
            except BaseException:
                try:
                    self.store.dir(rid).rmdir()               # 예약을 못 했으면 빈 기록 폴더를 남기지 않는다
                except OSError:
                    pass
                raise
            self.current = {"id": rid, "started": now_iso(), "cancel": False, "chosen": chosen, "kind": kind, "papers": rec["papers"], "cmd": cmd}
            t = threading.Thread(target=self._run, args=(rid, request, chosen), name="ideas-run", daemon=True)
            self.current["thread"] = t
            try:
                t.start()
            except BaseException as e:                         # 시작 실패: 호출하지 않았으므로 세지 않는다
                self.current = None
                rec.update(status="failed", counted=False, ended=now_iso(),
                           failure={"code": "spawn_error", "detail": f"{type(e).__name__}: {e}"[:300]},
                           message="실행 스레드를 시작하지 못함(호출 안 됨)")
                self.store.save(rec)
                raise JobError("아이디어 실행을 시작하지 못했습니다.", 500)
            return summary(rec)

    def cancel(self, rid):
        with self.lock:
            cur = self.current
            if not cur or cur["id"] != rid:
                raise JobError("이 기록은 만드는 중이 아닙니다.", 409)
            cur["cancel"] = True
            return {"ok": True, "id": rid}

    def delete(self, rid):
        with self.lock:
            if self.current and self.current["id"] == rid:
                raise JobError("만드는 중인 기록입니다. 먼저 취소하세요.", 409)
            self.store.delete(rid)
        return {"ok": True, "deleted": rid}

    # ── 실행 ──

    def deadline_seconds(self, n_papers):
        return self.settings.ideas_timeout + self.timeout_grace + self.extract_grace * n_papers

    def command(self, cli_dir):
        s = self.settings
        cmd, extra = (self.current or {}).get("cmd") or ("ideas", [])
        return [str(s.pipeline_python), str(s.paper_run), cmd, "--timeout", str(s.ideas_timeout), "--log-dir", str(cli_dir), *extra]

    def _run(self, rid, request, chosen):
        outcome, report, spawned = None, None, False
        try:
            d = self.store.dir(rid)
            cli = d / "cli"
            cli.mkdir(0o700, exist_ok=False)                  # 프롬프트 사본(내 글 포함)을 이 계정만 읽게
            req_path = d / "request.json"
            with open_nofollow(req_path, "w", exclusive=True) as f:
                f.write(json.dumps(request, ensure_ascii=False))
            out_path, err_path = d / "stdout.txt", d / "stderr.txt"
            cancelled = timed_out = stopped = False
            fin = paper_os.open_nofollow(req_path, os.O_RDONLY)
            try:
                with open_nofollow(out_path) as fo, open_nofollow(err_path) as fe:
                    try:
                        proc = paper_os.popen_tree(self.command(cli), self.popen, (self._lock_fd,), cwd=str(self.settings.workspace),
                                                   stdin=fin, stdout=fo, stderr=fe)
                    except OSError as e:
                        outcome = {"status": "failed", "counted": False, "failure": {"code": "spawn_error", "detail": str(e)},
                                   "message": f"paper_run을 시작하지 못함(호출 안 됨): {e}"}
                        return
                    spawned = True
                    leader = JobManager._leader_identity(proc)
                    with self.lock:
                        if self.current:
                            self.current["proc"] = proc
                    deadline = time.monotonic() + self.deadline_seconds(len(chosen))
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
            with open(err_path, "rb") as f:
                f.seek(max(0, os.fstat(f.fileno()).st_size - 8192))
                stderr = f.read().decode("utf-8", "replace")[-4000:]
            outcome = self._classify(code, parse_output(stdout), stderr, cancelled, timed_out, stopped, report, chosen)
        except BaseException as e:                           # 실행기 자체 오류도 기록에 남긴다(띄운 뒤면 호출로 셈, 비용 미확인)
            if outcome is None:
                outcome = {"status": "failed", "counted": spawned,
                           "failure": {"code": "runner_error", "detail": f"{type(e).__name__}: {e}"[:300]},
                           "message": f"실행기 오류: {type(e).__name__}"}
            if not isinstance(e, Exception):
                raise
        finally:
            self._finish(rid, outcome or {"status": "failed", "counted": True,
                                          "failure": {"code": "runner_error", "detail": "결과 없음"}}, report)

    def _classify(self, code, out, stderr, cancelled, timed_out, stopped, report, chosen):
        out = out if isinstance(out, dict) else None
        called = out.get("model_called") is not False if out else True
        o = out or {}
        kind, papers = (self.current or {}).get("kind"), (self.current or {}).get("papers")
        models = o.get("models") if isinstance(o.get("models"), list) else []
        base = {"cost_usd": _cost(o.get("cost_usd")), "models": [m for m in models if isinstance(m, str) and MODEL_RE.fullmatch(m)][:5],
                "main_model": o.get("main_model") if isinstance(o.get("main_model"), str) and MODEL_RE.fullmatch(o["main_model"]) else None,
                "model_seconds": _num(o.get("model_seconds")), "wall_seconds": _num(o.get("wall_seconds")),
                "tokens": _clean_tokens(o.get("tokens")), "context": clean_context(o.get("context"))}
        if isinstance(o.get("papers"), list):
            base["papers_run"] = clean_reading_papers(o["papers"], papers) if kind else clean_papers(o["papers"], chosen)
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
            return base | {"status": "failed", "counted": True,
                           "failure": {"code": "timeout", "detail": f"{self.deadline_seconds(len(chosen))}초 초과"},
                           "message": "시간 상한을 넘겨 끝냄" + procs + " · 비용 미확인"}
        if out and out.get("status") == "generated" and code == 0 and isinstance(out.get("text"), str) \
                and out["text"].strip() and len(out["text"]) <= TEXT_MAX_CHARS:
            chk = (clean_reading_check if kind else clean_check)(out.get("check"))
            cost = f" · ${round(base['cost_usd'], 4)}" if base["cost_usd"] is not None else " · 비용 미확인"
            return base | {"status": "generated", "counted": True, "text": out["text"], "check": chk,
                           "message": f"만듦 · {'번호·쪽·숫자·형식' if kind else '태그·인용'} 점검 "
                                      + ("결과 없음" if not chk else "통과" if chk["pass"] else "불통과(표시 확인)")
                                      + (" · 뜻은 확인하지 않음(직접 확인)" if kind else "") + cost}
        if out and out.get("status") == "failed" and isinstance(out.get("failure"), dict):
            f = out["failure"]
            fcode, detail = _s(f.get("code"), 60) or "failed", _s(f.get("detail"), 600) or ""
            label = FAILURE_LABEL.get(fcode, fcode)
            msg = f"한도 도달: {detail[:200]} (다른 모델로 바꾸지 않음)" if fcode == "usage_limit" else f"{label}: {detail[:300]}"
            return base | {"status": "failed", "counted": called, "failure": {"code": fcode, "detail": detail},
                           "message": msg + ("" if called else " · 모델 호출 전(호출 수에 넣지 않음)")}
        tail = " / ".join(x for x in stderr.strip().splitlines()[-2:] if x.strip())[:300]
        return base | {"status": "failed", "counted": True, "failure": {"code": f"exit_{code}", "detail": tail},
                       "message": f"paper_run 출력이 없거나 형식이 다름(종료 코드 {code}): {tail} · 비용 미확인"}

    def _save_outcome(self, rid, outcome, report):
        rec = self.store.load(rid)
        if rec is None:
            return
        pr = outcome.pop("papers_run", None)
        if pr:                                               # paper_run이 알려 준 쪽 수·넣은 쪽·참고 run을 더한다
            for p, q in zip(rec["papers"], pr):
                p.update({k: v for k, v in q.items() if k not in ("label", "citekey", "title")})
        rec.update(outcome, ended=now_iso())
        if report is not None:
            rec["processes"] = {k: v for k, v in report.items() if k != "tracked_identity"}
        self.store.save(rec)
        if rec["status"] == "generated":
            try:
                self.store.write_note(rec)
            except OSError as e:                             # 사본 실패는 결과(idea.json)를 바꾸지 않는다(서버 출력에 남김)
                print(f"주의: idea.md를 쓰지 못했습니다({rid}): {e}", file=sys.stderr, flush=True)

    def _finish(self, rid, outcome, report):
        with self.lock:
            try:
                self._save_outcome(rid, outcome, report)
            except Exception as e:                           # 기록이 지워졌거나 쓰기 실패: 실행기 상태만 정리한다(서버 출력에 남김)
                print(f"주의: 아이디어 기록을 고치지 못했습니다({rid}): {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            finally:                                         # 어떤 예외에도 보류 판단과 실행기 해제는 한다
                try:
                    self._set_hold(report)
                finally:
                    self.current = None
