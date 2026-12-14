"""튜터 탭 — 먼저 설명하고 한 단계씩. 논문 보기 화면 "튜터" 탭의 서버 쪽.

- 흐름: 지도 → 설명 → 질문 → 한 장 노트. 단계는 저장하지 않고 진행 기록에서 계산한다(stage). 개념이 하나라도 "다시 설명 필요"면
  질문보다 설명이 먼저다(U5: 6점 미만이면 그 개념으로 돌아가고, 열 개가 끝난 뒤 그 질문을 다시 묻는다).
- 모델 호출: paper-pipeline `paper_run.py tutor --timeout N --log-dir <호출 폴더>/cli [--citekey <ck>] -- <citekey|PDF>`를 하위 프로세스로
  1회(요청 JSON은 호출 폴더 request.json을 stdin으로). 점검(쪽 범위·힌트·정답 흘림·인용 대조)은 paper_run이 tutor_check로 한다. 걸린
  응답은 paper_run이 내보내지 않으므로 이 서버도 이유만 안다. 이 서버는 모델·바깥을 직접 부르지 않는다.
- 정답 비노출: 개념의 요점(points)·질문의 모범 답안(answer)·채점 기준(rubric)·근거(evidence)와 아직 묻지 않은 질문은 서버 기록에만
  있다. 화면에는 public()이 허용 목록으로 고른 칸만 보낸다. 모범 답안은 그 질문이 6점 이상이 된 뒤에만 보낸다.
- 형식 계약: session.json(FORMAT)과 PASS_SCORE는 주간 학습 status(paper-pipeline scripts/weekly_tutor.py)가 읽는다. 칸을 바꾸면 FORMAT을 올리고
  그쪽도 고친다(tests/test_tutor.py WeeklyContractTest).
- 기록: web/tutor/sessions/<citekey>/<세션 id>/session.json(진행), web/tutor/calls/<호출 id>/(call.json·request.json·stdout·stderr·cli/),
  web/tutor/usage.jsonl(사용 장부, 추가만), web/tutor/cache/(같은 입력의 결과). 다시 시작하면 세션에 archived 시각을 적어 보관하고 새
  세션을 만든다(지우지 않는다). PDF가 바뀌면(sha256) 그 세션으로는 더 부르지 않는다.
- 다시 부르지 않음: 같은 입력(작업·요청·PDF·지시문 해시)의 쓸 수 있는 결과는 cache에서 꺼내 쓴다. 같은 설명·답을 다시 보내면 거절한다.
- 상한: 하루 tutor_daily_cost_usd($3)·논문 1편 tutor_paper_cost_usd($10)는 다음 호출 전에 보는 확인된 비용 임계값(절대 상한 아님),
  하루 tutor_daily_calls(80회). 1회 시간·입력·출력·비용(CLI --max-budget-usd)은 paper_run TUTOR_OPS. 표본 검증은 논문마다 하루 1회.
  엔진(튜터·표본 검증)은 세션을 시작할 때 설정 화면 값으로 고정하고, 둘이 같은 엔진이면 시작·검증을 400으로 거절한다(모델을 부르지 않음).
  Codex 호출은 비용을 알 수 없어(토큰 수만) 달러 임계값에 잡히지 않고 호출 수 상한만 걸린다.
- 호출 직전 예약: 호출 기록(pending·counted true) → 장부 → 세션의 pending을 저장한 뒤에만 시작한다. 끝나면 호출 기록(결과 포함)을 먼저
  저장하고 세션에 반영한다(_settle). 반영 전에 꺼져도 다음에 열 때 같은 기록으로 다시 반영한다. 사용량은 장부와 호출 기록을 호출 id로
  합쳐 세므로 어느 한쪽을 지워도 초기화되지 않는다. 다시 켤 때 pending은 lost(호출로 셈, 비용 미확인).
- 1건씩·취소·보류: 이 서버 전체에서 한 번에 1건(대기열 없음). 실행 루프·결과 분류·보류는 ideas.IdeasRunner·assistant.AssistantRunner의
  함수를 그대로 빌려 쓴다(두 파일은 고치지 않음). web/tutor/runner.lock(flock)을 못 얻은 서버는 보기만 한다.
- 요청 경계: 모든 경로는 server.py guard(Host·쓰기 머리글·Origin·LAN·Tailscale 로그인)를 그대로 거친다. id·citekey는 정규식과 목록으로만
  받고 경로를 만든다(링크 거절, 기록은 O_NOFOLLOW). 화면(tutor.js)은 textContent와 DOM 요소로만 넣는다.
"""
import datetime
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import unicodedata
from pathlib import Path

from . import catalog
from .config import paper_os
from .assistant import AssistantRunner, _num, _s, now_iso
from .ideas import IdeasRunner, _cost, _str_list, main_model, one_line
from .jobs import JobError, RunnerBusy, ensure_real_dir, open_nofollow, parse_output
from .modelprefs import VERIFY_CLAUDE_BUDGET, ModelPrefs, paper_models

FORMAT, CALL_FORMAT, CACHE_FORMAT = "paper-tutor/1", "paper-tutor-call/1", "paper-tutor-cache/1"
ID_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}$")
MAX_BYTES = 8 * 1024 * 1024
STAGES = (("map", "지도"), ("explain", "설명"), ("questions", "질문"), ("note", "한 장 노트"))
GOALS = {"understand": "이해", "present": "발표", "apply": "연구 적용"}
# 작업별 웹 제한 시간(초). paper_run TUTOR_OPS의 timeout과 같다(넘으면 paper_run이 호출 전에 거절한다)
TIMEOUTS = {"map": 300, "explain": 180, "questions": 420, "grade": 180, "verify": 420}
OP_LABEL = {"map": "지도 만들기", "explain": "설명 확인", "questions": "질문 만들기", "grade": "답 채점", "verify": "Codex 표본 검증"}
PASS_SCORE, VERIFY_MAX = 6, 3
QUEUE_STATES = ("todo", "reopen")                                    # 설명이 남은 개념 상태(그 밖: passed·skipped)
LENSES = ("threat_model", "assumption", "evaluation", "generalization", "concept")
PLACES = ("section", "paragraph", "figure", "table", "equation", "algorithm", "list", "box", "footnote", "caption")
# 줄임말(e.g. 등)의 마침표와 숫자 뒤 마침표는 문장 끝으로 보지 않는다
SENTENCE_END_RE = re.compile(r"(?<!\be\.g)(?<!\bi\.e)(?<!\bet al)(?<!\bvs)(?<!\bcf)(?<!\bFig)(?<!\bSec)(?<!\bp)(?<!\bpp)(?<!\bNo)(?<!\d)[.!?。](?=\s)|\n+")


def sentences(text):
    return [s for s in SENTENCE_END_RE.split(text) if s and re.search(r"\w", s)]


def clean_input(text, limit, what):
    """사용자 글 → NFC·제어 문자 정리. 비었거나 길거나 저장할 수 없는 글이면 거절(모델 호출 전)."""
    t = unicodedata.normalize("NFC", text) if isinstance(text, str) else ""
    t = "".join(c for c in t if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cs")).strip()
    if not t:
        raise JobError(f"{what}이 비었습니다.")
    if len(t) > limit:
        raise JobError(f"{what}이 {len(t)}자로 상한 {limit}자를 넘습니다.", 413)
    return t


def _sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode("utf-8")).hexdigest()


def new_id(after=None):
    """시각-난수 id. after(앞 세션 id)가 있으면 같은 초에 만들어도 그보다 뒤로 정렬되게 한다(가장 최근 세션을 이름으로 고르므로)."""
    t = datetime.datetime.now()
    if after and after[:15] >= f"{t:%Y%m%d-%H%M%S}":
        t = datetime.datetime.strptime(after[:15], "%Y%m%d-%H%M%S") + datetime.timedelta(seconds=1)
    return f"{t:%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"


# ── paper_run 결과 정리(칸마다 형식을 확인한 것만 기록한다. 다르면 ValueError) ──

def _need(ok, what):
    if not ok:
        raise ValueError(what)


def _page(v):
    _need(isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 100_000, "쪽")
    return v


def _line(v, limit):
    t = one_line(v, limit)
    _need(bool(t), "글")
    return t


def _evidence(v, lo=0, hi=3):
    _need(isinstance(v, list) and lo <= len(v) <= hi, "근거")
    out = []
    for e in v:
        _need(isinstance(e, dict) and isinstance(e.get("ok"), bool), "근거")
        out.append({"page": _page(e.get("page")), "quote": _line(e.get("quote"), 400), "ok": e["ok"],
                    "verdict": e["verdict"] if e.get("verdict") in ("exact", "near_page", "fuzzy", "missing") else "missing"})
    return out


def _score(v):
    _need(isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 10, "점수")
    return v


def _hints(v, yours):
    _need(isinstance(v, list) and len(v) <= 5, "지적")
    out = []
    for x in v:
        _need(isinstance(x, dict), "지적")
        pl = x.get("place") if isinstance(x.get("place"), dict) else {}
        item = {"page": _page(x.get("page")), "place": {"kind": pl["kind"], "label": one_line(pl.get("label"), 20)}
                if pl.get("kind") in PLACES else None}
        out.append(item | ({"yours": one_line(x.get("yours"), 160)} if yours else {}))
    return out


def clean_result(op, r):
    """paper_run tutor의 result → 아는 칸만. 형식이 다르면 ValueError."""
    _need(isinstance(r, dict), "결과")
    if op == "map":
        _need(isinstance(r.get("security"), bool) and isinstance(r.get("concepts"), list) and 1 <= len(r["concepts"]) <= 7, "개념")
        cs = []
        for k, c in enumerate(r["concepts"], 1):
            _need(isinstance(c, dict) and c.get("id") == f"c{k}" and isinstance(c.get("points"), list) and 1 <= len(c["points"]) <= 4, "개념")
            first, last = _page(c.get("first")), _page(c.get("last"))
            _need(1 <= first <= last, "쪽 범위")
            cs.append({"id": c["id"], "name": _line(c.get("name"), 60), "term": _line(c.get("term"), 80), "term_found": c.get("term_found") is True,
                       "first": first, "last": last,
                       "points": [{"text": _line(p.get("text"), 240), "page": _page(p.get("page"))} for p in c["points"] if isinstance(p, dict)]})
            _need(len(cs[-1]["points"]) == len(c["points"]), "요점")
        _need(isinstance(r.get("ladder"), list) and len(r["ladder"]) == 5 and all(isinstance(s, dict) for s in r["ladder"]), "사다리")
        ladder = [{"step": k, "title": _line(s.get("title"), 20), "focus": one_line(s.get("focus"), 40), "can_do": _line(s.get("can_do"), 160)}
                  for k, s in enumerate(r["ladder"], 1)]
        t = r.get("targets")
        _need(isinstance(t, dict) and all(isinstance(t.get(g), dict) and t[g].get("step") in (1, 2, 3, 4, 5) for g in GOALS), "목표")
        return {"security": r["security"], "concepts": cs, "ladder": ladder,
                "targets": {g: {"step": t[g]["step"], "why": _line(t[g].get("why"), 160)} for g in GOALS}}
    if op == "explain":
        _need(isinstance(r.get("pass"), bool), "통과")
        wrong, missing = _hints(r.get("wrong"), True), _hints(r.get("missing"), False)
        _need(r["pass"] == (not wrong and not missing), "통과")
        return {"pass": r["pass"], "wrong": wrong, "missing": missing, "evidence": _evidence(r.get("evidence"), 1 if r["pass"] else 0, 3 if r["pass"] else 0)}
    if op == "questions":
        _need(isinstance(r.get("questions"), list) and len(r["questions"]) == 10, "질문")
        qs = []
        for k, q in enumerate(r["questions"], 1):
            _need(isinstance(q, dict) and q.get("n") == k and q.get("stars") in (1, 2, 3, 4, 5) and q.get("lens") in LENSES
                  and isinstance(q.get("concept"), str) and re.fullmatch(r"c[1-7]", q["concept"]) and isinstance(q.get("rubric"), list)
                  and 1 <= len(q["rubric"]) <= 5, "질문")
            qs.append({"n": k, "stars": q["stars"], "concept": q["concept"], "lens": q["lens"], "question": _line(q.get("question"), 400),
                       "answer": _line(q.get("answer"), 900), "rubric": [_line(x, 240) for x in q["rubric"]],
                       "evidence": _evidence([q.get("evidence")], 1, 1)[0]})
        return {"questions": qs}
    if op == "grade":
        return {"score": _score(r.get("score")), "evidence": _evidence(r.get("evidence"), 1)}
    _need(op == "verify" and isinstance(r.get("items"), list) and 1 <= len(r["items"]) <= VERIFY_MAX, "표본 검증")
    out = []
    for x in r["items"]:
        _need(isinstance(x, dict) and isinstance(x.get("n"), int) and 1 <= x["n"] <= 10, "표본 검증")
        out.append({"n": x["n"], "score": _score(x.get("score")), "evidence": _evidence(x.get("evidence"), 1)})
    return {"items": out}


# ── 진행 계산 ──

def stage(s):
    """세션 → 지금 단계. 개념이 남아 있으면 설명, 질문이 남아 있으면 질문, 다 끝나면 한 장 노트."""
    if not s.get("map"):
        return "map"
    if any(s["progress"][c["id"]]["status"] in QUEUE_STATES for c in s["map"]["concepts"]):
        return "explain"
    return "questions" if not s.get("questions") or next_question(s) else "note"


def last_answer(s, n):
    a = s["answers"].get(str(n)) or []
    return a[-1] if a else None


def next_question(s):
    """다음에 물을 질문: 아직 답하지 않은 것(쉬운 순서) → 다 물은 뒤 6점 미만이었던 것(적게 물은 순서, U5 '끝에 다시 묻는다')."""
    qs = (s.get("questions") or {}).get("items") or []
    fresh = [q for q in qs if not last_answer(s, q["n"])]
    if fresh:
        return fresh[0]
    low = [q for q in qs if last_answer(s, q["n"])["score"] < PASS_SCORE]
    return min(low, key=lambda q: (len(s["answers"][str(q["n"])]), q["n"])) if low else None


def concept_of(s, cid):
    return next((c for c in ((s.get("map") or {}).get("concepts") or []) if c["id"] == cid), None)


def passed_attempt(p):
    """통과한 설명(지금 통과 상태일 때만. 다시 설명이 필요하면 한 장 노트에 넣지 않는다)."""
    if p["status"] != "passed":
        return None
    return next((a for a in reversed(p["attempts"]) if a["status"] == "passed"), None)


def note(s):
    """한 장 노트: 통과한 내 설명과 6점 이상 답만 + 근거 + 남은 것. AI가 쓴 글은 넣지 않는다(질문·인용 제외)."""
    out = {"concepts": [], "answers": [], "open": []}
    for c in ((s.get("map") or {}).get("concepts") or []):
        p = s["progress"][c["id"]]
        a = passed_attempt(p)
        if a:
            out["concepts"].append({"id": c["id"], "name": c["name"], "term": c["term"], "first": c["first"], "last": c["last"],
                                    "text": a["text"], "evidence": a["evidence"], "at": a["at"]})
        else:
            out["open"].append(f"{'건너뛴' if p['status'] == 'skipped' else '다시 설명할' if p['status'] == 'reopen' else '남은'} 개념: {c['name']}"[:80])
    for q in ((s.get("questions") or {}).get("items") or []):
        a = last_answer(s, q["n"])
        if a and a["score"] >= PASS_SCORE:
            out["answers"].append({"n": q["n"], "stars": q["stars"], "question": q["question"], "text": a["text"], "score": a["score"],
                                   "evidence": a["evidence"], "at": a["at"]})
        else:
            out["open"].append(f"Q{q['n']}: " + (f"{a['score']}/10(다시 답할 질문)" if a else "아직 묻지 않음"))
    return out


AGY_ASSURANCE = "도구를 끄지 못함: 거부 규칙 6개 + strict + 출력 감사, 답한 모델 미확인"   # agy 표본 검증의 보장 수준(paper_run 독립성 기록과 같은 말)


def claude_effort(s):
    """세션에 고정한 강도 → 요청 칸. 고르지 않았거나 옛 세션이면 빈 dict(지금과 같은 요청·재사용 키)."""
    e = s.get("effort")
    return {"effort": e} if isinstance(e, str) and e else {}


def author_engine(s):
    """세션에 고정한 튜터(작성) 엔진(claude·codex·agy). 이 기능 전에 만든 세션은 Claude."""
    e = s.get("engine")
    return e if e in paper_models.ENGINES else "claude"


def author(s):
    """튜터 요청의 엔진·모델·강도 칸. Claude(기본)면 엔진 칸을 넣지 않는다(지금과 같은 요청·재사용 키)."""
    e = author_engine(s)
    return ({"engine": e} if e != "claude" else {}) | {"model": s["model"]} | claude_effort(s)


def verify_engine(settings, s):
    """표본 검증 (엔진, 모델, 강도): 세션에 고정한 값. 이 기능 전에 만든 세션은 Codex, #94 전 세션은 지금 설정 화면 값."""
    v = s.get("verify")
    if isinstance(v, dict) and isinstance(v.get("model"), str):
        e = v.get("engine") if v.get("engine") in paper_models.ENGINES else "codex"
        eff = v.get("effort") if isinstance(v.get("effort"), str) and v.get("effort") else None
        if e == "claude" or eff:                                     # Codex는 강도가 늘 있다(-c 인자)
            return e, v["model"], eff
    return ModelPrefs(settings).pick("tutor_verify")[:3]


def pair_refusal(tutor, check):
    """튜터·표본 검증 엔진이 같거나 Windows에서 agy면(agy_unsupported_platform) JobError(400) — 예약(호출 수) 전에 거절한다."""
    pair = {"tutor": tutor, "tutor_verify": check}
    why = paper_models.pair_problem(pair) or paper_models.platform_problem(pair)
    if why:
        raise JobError(f"{why}. AI 모델 설정 화면(/settings)에서 고친 뒤 '다시 시작'하세요(모델을 부르지 않았습니다).")


def public(s):
    """세션 → 화면에 보낼 칸만(허용 목록). 요점·모범 답안·채점 기준·질문 근거·아직 묻지 않은 질문은 넣지 않는다."""
    st = stage(s)
    done = {"map": bool(s.get("map")), "explain": st in ("questions", "note"), "questions": st == "note", "note": False}
    out = {k: s.get(k) for k in ("id", "citekey", "created", "updated", "goal")}
    out.update(stage=st, active=bool(s.get("map")) and st != "note",
               stages=[{"id": k, "label": v, "state": "current" if k == st else "done" if done[k] else "todo",
                        "open": k == "map" or bool(s.get("map")) and (k != "questions" or bool(s.get("questions")) or st == "questions")}
                      for k, v in STAGES],
               map=None, concepts=[], question=None, asked=[], questions_ready=bool(s.get("questions")), question_total=0,
               note=note(s) if s.get("map") else None, pending=None, last=None, verifications=[])
    if s.get("pending"):
        out["pending"] = {k: s["pending"].get(k) for k in ("op", "at", "target")} | {"label": OP_LABEL.get(s["pending"].get("op"))}
    if s.get("last"):
        out["last"] = {k: s["last"].get(k) for k in ("op", "at", "target", "status", "message", "text")}
    if s.get("map"):
        m = s["map"]
        out["map"] = {"security": m["security"], "ladder": m["ladder"], "targets": m["targets"], "target": m["targets"][s["goal"]],
                      "pages": m.get("pages"), "pages_included": m.get("pages_included"), "reused": m.get("reused") is True}
        for c in m["concepts"]:
            p = s["progress"][c["id"]]
            out["concepts"].append({k: c[k] for k in ("id", "name", "term", "term_found", "first", "last")} | {
                "status": p["status"], "reopen_by": p.get("reopen_by"),
                "attempts": [{k: a.get(k) for k in ("at", "text", "status", "wrong", "missing", "reason", "reused")} for a in p["attempts"]]})
    qs = (s.get("questions") or {}).get("items") or []
    out["question_total"] = len(qs)
    for q in qs:
        ans = s["answers"].get(str(q["n"])) or []
        if not ans:
            continue
        ok = ans[-1]["score"] >= PASS_SCORE
        out["asked"].append({k: q[k] for k in ("n", "stars", "lens", "question", "concept")} | {
            "passed": ok, "answers": [{k: a.get(k) for k in ("at", "text", "score", "evidence", "reused")} for a in ans],
            "key": {"answer": q["answer"], "rubric": q["rubric"]} if ok else None})
    q = next_question(s) if st == "questions" and qs else None
    if q:
        out["question"] = {k: q[k] for k in ("n", "stars", "lens", "question", "concept")} | {"retry": bool(last_answer(s, q["n"]))}
    out["verifications"] = [{k: v.get(k) for k in ("at", "items", "tokens", "model", "engine", "assurance")} for v in s.get("verifications") or []]
    return out


# ── 저장 ──

def _read(path, fmt, what):
    """JSON 기록 읽기(링크 거절). 없으면 None, 형식이 다르면 JobError 409."""
    path = Path(path)
    if paper_os.is_link(path) or paper_os.is_link(path.parent) or paper_os.is_link(path.parent.parent):
        raise JobError(f"튜터 {what}이(가) 링크입니다(읽지 않음).", 400)
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_BYTES + 1)
        d = json.loads(raw.decode("utf-8")) if len(raw) <= MAX_BYTES else None
    except FileNotFoundError:
        return None
    except (OSError, ValueError, UnicodeDecodeError):
        d = None
    if not isinstance(d, dict) or d.get("format") != fmt:
        raise JobError(f"튜터 {what} 형식이 아닙니다.", 409)
    return d


def _write(path, d, root):
    path = Path(path)
    try:
        ensure_real_dir(path.parent, root)
        tmp = path.with_name(path.name + ".tmp")
        with open_nofollow(tmp, "w") as f:
            f.write(json.dumps(d, ensure_ascii=False, indent=2))
            f.flush()
            os.fsync(f.fileno())
        paper_os.replace(tmp, path)
    except OSError as e:
        raise JobError(f"튜터 기록을 쓰지 못했습니다: {e}", 500)


class TutorStore:
    def __init__(self, settings):
        self.settings = settings
        self.root = Path(settings.data_dir) / "tutor"

    # 호출 기록(실행 루프는 dir()만 쓴다)
    def dir(self, cid):
        if not isinstance(cid, str) or not ID_RE.fullmatch(cid):
            raise JobError("튜터 호출 id 형식이 아닙니다.", 404)
        return self.root / "calls" / cid

    def new_call_id(self):
        for _ in range(5):
            cid = new_id()
            try:
                ensure_real_dir(self.root / "calls", self.settings.data_dir)
                (self.root / "calls" / cid).mkdir()
                return cid
            except FileExistsError:
                continue
            except OSError as e:
                raise JobError(f"튜터 기록 폴더를 쓸 수 없습니다: {e}", 500)
        raise JobError("튜터 호출 기록을 만들지 못했습니다(이름 겹침).", 500)

    def load_call(self, cid):
        rec = _read(self.dir(cid) / "call.json", CALL_FORMAT, "호출 기록")
        if rec is not None and rec.get("id") != cid:
            raise JobError("튜터 호출 기록 형식이 아닙니다.", 409)
        return rec

    def save_call(self, rec):
        _write(self.dir(rec["id"]) / "call.json", rec, self.settings.data_dir)

    def calls(self):
        """→ (호출 기록, 읽지 못한 호출 id). shortcut: 요청마다 전체를 읽는다, 호출이 수천 건이 되면 날짜별로 나눈다."""
        base, out, bad = self.root / "calls", [], []
        if not base.is_dir() or paper_os.is_link(base) or paper_os.is_link(self.root):
            return out, bad
        for p in sorted(base.iterdir()):
            if not ID_RE.fullmatch(p.name) or paper_os.is_link(p) or not p.is_dir():
                continue
            try:
                rec = self.load_call(p.name)
            except JobError:
                rec = None
            if rec:
                out.append(rec)
            else:
                bad.append(p.name)                                   # 기록이 깨졌거나 사라졌다: 조용히 빼지 않는다
        return out, bad

    # 사용 장부(추가만)
    @property
    def ledger(self):
        return self.root / "usage.jsonl"

    def log_usage(self, rec):
        line = {k: rec.get(k) for k in ("id", "citekey", "op", "engine", "counted", "cost_usd", "status")} | {"day": str(rec.get("created"))[:10]}
        try:
            ensure_real_dir(self.root, self.settings.data_dir)
            fd = paper_os.open_nofollow(self.ledger, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(line, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
        except OSError as e:
            raise JobError(f"튜터 사용 장부를 쓰지 못했습니다: {e}", 500)

    def usage_items(self):
        """호출 id → 사용 항목. 장부(마지막 줄)와 호출 기록을 합친다: 어느 한쪽이 지워져도 호출 수·비용이 되살아나지 않는다."""
        items = {}
        try:
            if paper_os.is_link(self.ledger) or paper_os.is_link(self.root):
                raise OSError("장부가 링크다")
            with open(self.ledger, "rb") as f:
                raw = f.read()
        except FileNotFoundError:
            raw = b""
        except OSError as e:
            raise JobError(f"튜터 사용 장부를 읽지 못했습니다: {e}", 500)
        today = datetime.date.today().isoformat()
        for k, line in enumerate(raw.decode("utf-8", "replace").splitlines()):
            try:
                d = json.loads(line)
                cid = d["id"]
                _need(isinstance(cid, str), "id")
            except (ValueError, TypeError, KeyError):
                cid, d = f"line-{k}", {"day": today}                 # 읽지 못한 줄: 오늘 호출 1회·비용 미확인으로 센다
            items[cid] = d
        recs, bad = self.calls()
        for r in recs:
            led = items.get(r["id"]) or {}
            items[r["id"]] = {"id": r["id"], "day": str(r.get("created"))[:10], "citekey": r.get("citekey"), "op": r.get("op"),
                              "engine": r.get("engine"), "counted": r.get("counted") is not False or led.get("counted") is True and led.get("status") != "pending",
                              "cost_usd": max((c for c in (_cost(r.get("cost_usd")), _cost(led.get("cost_usd"))) if c is not None), default=None)}
        for cid in bad:
            items.setdefault(cid, {"id": cid, "day": f"{cid[:4]}-{cid[4:6]}-{cid[6:8]}"})
        return list(items.values()), bad

    def usage(self, citekey):
        items, bad = self.usage_items()
        items = [i for i in items if i.get("counted") is not False]
        day = datetime.date.today().isoformat()
        today, paper = [i for i in items if i.get("day") == day], [i for i in items if i.get("citekey") == citekey]
        cost = lambda xs: round(sum(_cost(i.get("cost_usd")) or 0 for i in xs), 4)                                   # noqa: E731
        unknown = lambda xs: sum(1 for i in xs if i.get("engine") not in ("codex", "agy") and _cost(i.get("cost_usd")) is None)    # noqa: E731
        codex, agy = [i for i in paper if i.get("engine") == "codex"], [i for i in paper if i.get("engine") == "agy"]   # 둘 다 달러를 알 수 없다
        return {"day": day, "calls": len(today), "cost_usd": cost(today), "cost_unknown": unknown(today), "paper_calls": len(paper),
                "paper_cost_usd": cost(paper), "paper_cost_unknown": unknown(paper), "codex_calls": len(codex),
                "codex_today": sum(1 for i in codex if i.get("day") == day), "agy_calls": len(agy),
                "verify_today": sum(1 for i in paper if i.get("op") == "verify" and i.get("day") == day), "unreadable": len(bad)}

    # 세션
    def _ck_dir(self, ck):
        if not catalog.valid_citekey(ck):
            raise JobError("citekey 형식이 아닙니다.")
        return self.root / "sessions" / ck

    def load_session(self, ck, sid):
        d = self._ck_dir(ck)
        if not ID_RE.fullmatch(sid or "") or paper_os.is_link(d):
            raise JobError("튜터 세션 id 형식이 아닙니다.", 404)
        s = _read(d / sid / "session.json", FORMAT, "진행 기록")
        if s is not None and (s.get("id") != sid or s.get("citekey") != ck or not isinstance(s.get("answers"), dict)
                              or not isinstance(s.get("progress"), dict)):
            raise JobError("튜터 진행 기록 형식이 아닙니다.", 409)
        return s

    def save_session(self, s):
        s["updated"] = now_iso()
        _write(self._ck_dir(s["citekey"]) / s["id"] / "session.json", s, self.settings.data_dir)

    def session_ids(self, ck):
        d = self._ck_dir(ck)
        if not d.is_dir() or paper_os.is_link(d) or paper_os.is_link(d.parent) or paper_os.is_link(self.root):
            return []
        return sorted((p.name for p in d.iterdir() if ID_RE.fullmatch(p.name) and p.is_dir() and not paper_os.is_link(p)), reverse=True)

    def current(self, ck):
        """→ (보관하지 않은 최근 세션 또는 None, 보관한 세션 수). 보관하지 않은 세션은 가장 최근 것 하나뿐이다(다시 시작할 때만 새로 만든다).
        최근 세션 기록이 깨졌으면 JobError(조용히 새로 시작하지 않는다). 그 앞의 것은 깨졌어도 보관한 것으로 센다."""
        ids = self.session_ids(ck)
        if not ids:
            return None, 0
        s = self.load_session(ck, ids[0])
        if s is None:
            raise JobError(f"튜터 진행 기록이 없습니다: web/tutor/sessions/{ck}/{ids[0]}/session.json을 확인하세요.", 409)
        return (None, len(ids)) if s.get("archived") else (s, len(ids) - 1)

    def all_current(self):
        """(서버 시작 때) 진행 중인 세션 전부. 깨진 기록은 건너뛰고 서버 출력에 알린다."""
        base, out = self.root / "sessions", []
        for d in sorted(base.iterdir()) if base.is_dir() and not paper_os.is_link(base) else []:
            if paper_os.is_link(d) or not catalog.valid_citekey(d.name):
                continue
            try:
                s = self.current(d.name)[0]
            except JobError as e:
                print(f"주의: 튜터 진행 기록을 읽지 못했습니다({d.name}): {e}", file=sys.stderr, flush=True)
                continue
            if s:
                out.append(s)
        return out

    # 같은 입력의 결과
    def cached(self, key):
        try:
            d = _read(self.root / "cache" / f"{key}.json", CACHE_FORMAT, "재사용 기록")
            return d if d and d.get("key") == key else None
        except JobError as e:                                        # 깨진 재사용 기록은 없는 것으로 보고 알린다(다시 부른다)
            print(f"주의: 튜터 재사용 기록을 읽지 못했습니다: {e}", file=sys.stderr, flush=True)
            return None

    def save_cache(self, key, rec):
        _write(self.root / "cache" / f"{key}.json", {"format": CACHE_FORMAT, "key": key, "call": rec["id"], "op": rec["op"], "result": rec["result"],
                                                     "context": rec.get("context")}, self.settings.data_dir)


def paper(settings, citekey):
    """citekey → {citekey, title, pdf, target, upload}. 목록에 있고 PDF가 허용 폴더 안(링크 아님)일 때만."""
    ck = catalog.normalize_citekey(citekey)
    if not catalog.valid_citekey(ck):
        raise JobError("citekey 형식이 아닙니다.")
    detail = catalog.paper_detail(settings, ck)
    if not detail:
        raise JobError("논문이 목록에 없습니다.", 404)
    own = catalog.list_pdfs(settings).get(ck)
    pdf = own or catalog.citekey_pdf(settings, ck)
    if pdf is None:
        raise JobError(f"{ck}의 PDF가 없어 튜터를 시작할 수 없습니다.", 404)
    pdf = Path(pdf)
    if paper_os.is_link(pdf) or not catalog.is_allowed_pdf(settings, pdf):
        raise JobError(f"{ck}의 PDF가 허용 폴더 밖이거나 링크입니다.", 400)
    return {"citekey": ck, "title": one_line(detail.get("title"), 300) or ck, "pdf": pdf, "target": ck if own is not None else str(pdf),
            "upload": own is None}


def state(settings, citekey, store=None):
    """GET용 상태(실행기 없이도 본다)."""
    store = store or TutorStore(settings)
    ck = catalog.normalize_citekey(citekey)
    s, archived = store.current(ck)
    st, pm = settings, ModelPrefs(settings)
    if s:                                                            # 진행 중인 세션은 시작할 때 고정한 값
        engine, model, effort = author_engine(s), s.get("model"), claude_effort(s).get("effort")
        vengine, vmodel, _ = verify_engine(settings, s)
        ms = s.get("model_source") if isinstance(s.get("model_source"), dict) else {}
        srcs = [ms.get("tutor"), ms.get("tutor_verify")]
    else:                                                            # 새로 시작하면 쓸 값
        engine, model, effort, src = pm.pick("tutor")
        vengine, vmodel, _, vsrc = pm.pick("tutor_verify")
        srcs = [src, vsrc]
    warns = list(dict.fromkeys(w for x in srcs if isinstance(x, dict) and isinstance(x.get("warnings"), list)
                               for w in x["warnings"] if isinstance(w, str)))       # 기본값으로 대신 부른 까닭(화면은 textContent)
    return {"session": public(s) if s else None, "archived": archived, "usage": store.usage(ck), "goals": GOALS, "model_warnings": warns,
            "limits": {"daily_cost_usd": st.tutor_daily_cost_usd, "paper_cost_usd": st.tutor_paper_cost_usd, "daily_calls": st.tutor_daily_calls,
                       "text_chars": st.tutor_text_chars, "pass_score": PASS_SCORE, "engine": engine, "model": model, "effort": effort,
                       "verify_engine": vengine, "verify_model": vmodel, "verify_max": VERIFY_MAX, "verify_budget_usd": VERIFY_CLAUDE_BUDGET,
                       "pair_problem": paper_models.pair_problem({"tutor": engine, "tutor_verify": vengine})}}


def export(settings, citekey, runner=subprocess.run):
    """한 장 노트 → 노트 폴더(paper_run tutor-export가 쓴다. 인용은 paper_run이 PDF로 다시 대조, 덮어쓰지 않음)."""
    p = paper(settings, citekey)
    store = TutorStore(settings)
    s = store.current(p["citekey"])[0]
    n = note(s) if s and s.get("map") else None
    if not n or not n["concepts"]:
        raise JobError("통과한 설명이 없어 내보낼 노트가 없습니다.", 409)
    try:
        model = main_model(store.load_call(s["map"]["call"]) or s)   # 별칭(opus)이 아니라 실제로 답한 모델 이름
    except JobError:
        model = s["model"]
    # 노트에 든 마지막 설명·답의 날짜(진행 기록의 저장 시각이 아님): 노트 내용이 같으면 다른 날 내보내도 새 파일이 생기지 않는다
    updated = max(x["at"] for x in n["concepts"] + n["answers"])[:10]
    body = {"session": s["id"], "created": s["created"][:10], "updated": updated, "model": model, "goal": s["goal"], "title": p["title"]} | n
    cmd = [str(settings.pipeline_python), str(settings.paper_run), "tutor-export"]
    if settings.tutor_export_target:
        cmd += ["--vault-dir", str(settings.tutor_export_target[0]), "--export-log", str(settings.tutor_export_target[1])]
    cmd += (["--citekey", p["citekey"]] if p["upload"] else []) + ["--", p["target"]]
    try:
        r = runner(cmd, input=json.dumps(body, ensure_ascii=False), capture_output=True, text=True, encoding="utf-8", timeout=120, cwd=str(settings.workspace))
    except subprocess.TimeoutExpired:
        raise JobError("내보내기가 120초 안에 끝나지 않았습니다. 파일이 이미 써졌을 수 있으니 다시 눌러 확인하세요(같은 내용이면 건너뜁니다).", 504)
    except (OSError, subprocess.SubprocessError) as e:
        raise JobError(f"내보내기 명령을 실행하지 못했습니다: {type(e).__name__}", 500)
    out = parse_output(r.stdout)
    if not out:
        raise JobError("내보내기 출력이 JSON이 아닙니다: " + " / ".join((r.stderr or "").strip().splitlines()[-2:])[:300], 500)
    if out.get("action") not in ("exported", "skipped"):
        raise JobError(f"내보내지 않았습니다: {out.get('error') or out.get('action')}", 500 if out.get("action") == "failed" else 409)
    return {k: out.get(k) for k in ("action", "path", "reason", "sha256", "log_error")}


# ── 실행기 ──

class TutorRunner:
    poll_interval = 0.2
    terminate_grace = 15
    timeout_grace = 60                                               # paper_run 자체 제한 뒤에 더 기다리는 시간(초). PDF 추출 포함
    hold_interval = 5.0
    _run = IdeasRunner._run                                          # 하위 프로세스 실행·취소·시간 상한·회수
    _set_hold = AssistantRunner._set_hold
    _recheck_hold = AssistantRunner._recheck_hold
    shutdown = AssistantRunner.shutdown

    def __init__(self, settings, popen=subprocess.Popen):
        self.settings, self.popen, self.store = settings, popen, TutorStore(settings)
        self.dir = ensure_real_dir(self.store.root, settings.data_dir)
        self._lock_fd = paper_os.open_nofollow(self.dir / "runner.lock", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            paper_os.lock(self._lock_fd)
        except OSError:
            os.close(self._lock_fd)
            self._lock_fd = None
            raise RunnerBusy(f"다른 서버가 튜터 실행기를 쓰는 중: {self.dir / 'runner.lock'}")
        self.lock = threading.RLock()
        self.current = self.hold = None
        self.stopping = False
        try:
            self._mark_lost()
        except BaseException:
            os.close(self._lock_fd)
            self._lock_fd = None
            raise

    def _mark_lost(self):
        for rec in self.store.calls()[0]:
            if rec.get("status") == "pending":
                self._recover(rec, "서버가 꺼져 결과를 모름(호출로 세고 비용 미확인)")
        for s in self.store.all_current():
            if s.get("pending"):
                self._settle(s)

    def _recover(self, rec, message):
        """끝을 기록하지 못한 호출(서버 강제 종료·저장 실패) → paper_run이 남긴 stdout에서 결과·비용을 되살리고, 없으면 lost(호출로 셈)."""
        out = None
        try:
            with open(self.store.dir(rec["id"]) / "stdout.txt", "rb") as f:
                out = parse_output(f.read(4 * 1024 * 1024).decode("utf-8", "replace"))
        except OSError:
            pass                                                     # 출력이 없다: 결과를 모른다(lost)
        rec.update(self._classify(0, out, "", False, False, False, None, [rec["op"]]) if out else
                   {"status": "lost", "counted": True, "cost_unknown": True, "message": message}, ended=now_iso())
        self.store.save_call(rec)
        self.store.log_usage(rec)
        if rec["status"] == "done" and rec.get("key"):
            self.store.save_cache(rec["key"], rec)

    def status(self):
        with self.lock:
            cur = {k: v for k, v in self.current.items() if k in ("id", "citekey", "op", "started", "cancel")} if self.current else None
            if self.hold:
                self._recheck_hold()
            hold = {k: v for k, v in self.hold.items() if k != "tracked"} if self.hold else None
        return {"current": cur, "hold": hold}

    def state(self, citekey):
        with self.lock:
            s = self.store.current(catalog.normalize_citekey(citekey))[0]
            if s:
                self._catch_up(s)
            return state(self.settings, citekey, self.store) | self.status()

    # ── 요청 ──

    def _catch_up(self, s):
        """앞 호출이 끝났는데 세션에 반영되지 않았으면(저장 실패 등) 반영한다."""
        if s.get("pending") and not (self.current and self.current["id"] == s["pending"].get("call")):
            self._settle(s)

    def _session(self, ck):
        s = self.store.current(ck)[0]
        if not s:
            raise JobError("튜터를 아직 시작하지 않았습니다.", 404)
        self._catch_up(s)
        if s.get("pending"):
            raise JobError(f"{OP_LABEL.get(s['pending']['op'], '호출')} 중입니다. 끝나거나 취소한 뒤 다시 하세요.", 409)
        return s

    def _same_pdf(self, s, p):
        if _sha(p["pdf"].read_bytes()) != s["pdf_sha256"]:
            raise JobError("PDF가 이 진행을 시작할 때와 다릅니다. '다시 시작'으로 새로 시작하세요(앞 기록은 보관됩니다).", 409)

    def start(self, citekey, goal):
        """지도 만들기(진행이 없으면 세션을 만든다). 같은 입력의 지도가 있으면 다시 부르지 않는다."""
        if not isinstance(goal, str) or goal not in GOALS:
            raise JobError(f"목표는 {'·'.join(GOALS.values())} 중 하나입니다.")
        p = paper(self.settings, citekey)
        with self.lock:
            s = self.store.current(p["citekey"])[0]
            if s:
                s = self._session(p["citekey"])
                if s.get("map"):
                    raise JobError("이미 지도를 만들었습니다.", 409)
                self._same_pdf(s, p)
                s["goal"] = goal
            else:
                ids = self.store.session_ids(p["citekey"])
                pm = ModelPrefs(self.settings)                       # 세션을 시작할 때 설정 화면 값을 고정한다(바꾸면 새 세션부터)
                te, m, e, src = pm.pick("tutor")
                ve, vm, vee, vsrc = pm.pick("tutor_verify")
                pair_refusal(te, ve)                                 # 설정 파일을 손으로 고쳐 같은 엔진이 된 경우도 시작 전에 막는다
                s = {"format": FORMAT, "id": new_id(ids[0] if ids else None), "citekey": p["citekey"], "title": p["title"], "created": now_iso(), "updated": None,
                     "archived": None, "goal": goal, "engine": te, "model": m, "effort": e, "verify": {"engine": ve, "model": vm, "effort": vee},
                     "model_source": {"tutor": src, "tutor_verify": vsrc}, "pdf_sha256": _sha(p["pdf"].read_bytes()), "map": None,
                     "progress": {}, "questions": None, "answers": {}, "verifications": [], "pending": None, "last": None}
            return self._call(s, p, "map", {"op": "map"} | author(s))

    def set_goal(self, citekey, goal):
        if not isinstance(goal, str) or goal not in GOALS:
            raise JobError(f"목표는 {'·'.join(GOALS.values())} 중 하나입니다.")
        with self.lock:
            s = self._session(catalog.normalize_citekey(citekey))
            if s.get("questions") and goal != s["goal"]:
                raise JobError("질문을 만든 뒤에는 목표를 바꿀 수 없습니다('다시 시작'에서 고르세요).", 409)
            s["goal"] = goal
            self.store.save_session(s)
            return {"ok": True}

    def explain(self, citekey, cid, text):
        t = clean_input(text, self.settings.tutor_text_chars, "설명")
        n = len(sentences(t))
        if not 2 <= n <= 4:
            raise JobError(f"설명은 2~4문장으로 씁니다(지금 {n}문장). 문장 끝에 마침표를 찍고 한 칸 띄우거나 줄을 바꾸세요.")
        p = paper(self.settings, citekey)
        with self.lock:
            s = self._session(p["citekey"])
            c = concept_of(s, cid)
            if not c:
                raise JobError("개념 id가 지도에 없습니다.", 404)
            pr = s["progress"][c["id"]]
            if pr["status"] == "passed":
                raise JobError("이미 통과한 개념입니다.", 409)
            if any(a["text"] == t and a["status"] != "hidden" for a in pr["attempts"]):
                raise JobError("앞에 보낸 설명과 같아 다시 부르지 않았습니다. 힌트 쪽을 읽고 고쳐서 설명하세요.", 409)
            return self._call(s, p, "explain", {"op": "explain", "concept": c_request(c), "text": t} | author(s), c["id"], t)

    def skip(self, citekey, cid):
        with self.lock:
            s = self._session(catalog.normalize_citekey(citekey))
            c = concept_of(s, cid)
            if not c:
                raise JobError("개념 id가 지도에 없습니다.", 404)
            if s["progress"][c["id"]]["status"] not in QUEUE_STATES:
                raise JobError("이미 통과했거나 건너뛴 개념입니다.", 409)
            s["progress"][c["id"]]["status"] = "skipped"
            self.store.save_session(s)
            return {"ok": True}

    def make_questions(self, citekey):
        p = paper(self.settings, citekey)
        with self.lock:
            s = self._session(p["citekey"])
            if stage(s) != "questions" or s.get("questions"):
                raise JobError("개념을 모두 통과하거나 건너뛴 뒤, 질문이 아직 없을 때 만듭니다.", 409)
            m = s["map"]
            return self._call(s, p, "questions", {"op": "questions", **author(s), "goal": s["goal"], "target": m["targets"][s["goal"]]["step"],
                                                  "security": m["security"], "concepts": [c_request(c) for c in m["concepts"]],
                                                  "ladder": [": ".join(x for x in (st["title"], st["focus"], st["can_do"]) if x)[:200] for st in m["ladder"]]})

    def answer(self, citekey, n, text):
        t = clean_input(text, self.settings.tutor_text_chars, "답")
        p = paper(self.settings, citekey)
        with self.lock:
            s = self._session(p["citekey"])
            q = next_question(s) if stage(s) == "questions" and s.get("questions") else None
            if not q or isinstance(n, bool) or q["n"] != n:
                raise JobError("지금 물을 질문이 아닙니다(화면을 새로 고치세요).", 409)
            n = q["n"]                                               # 1.0 같은 값이 기록 이름이 되지 않게
            if any(a["text"] == t for a in s["answers"].get(str(n)) or []):
                raise JobError("앞에 낸 답과 같아 다시 채점하지 않았습니다. 고쳐서 답하세요.", 409)
            req = {"op": "grade", **author(s), "concept": c_request(concept_of(s, q["concept"])), "text": t,
                   "question": {k: q[k] for k in ("question", "answer", "rubric")} | {"page": q["evidence"]["page"]}}
            return self._call(s, p, "grade", req, n, t)

    def verify(self, citekey):
        """표본 검증: 채점된 답 최대 3건(점수 최저·중간·최고)을 튜터와 다른 엔진(기본 Codex)이 원문만 보고 따로 채점한다. 논문마다 하루 1회."""
        p = paper(self.settings, citekey)
        with self.lock:
            s = self._session(p["citekey"])
            graded = sorted((last_answer(s, q["n"])["score"], q["n"]) for q in ((s.get("questions") or {}).get("items") or []) if last_answer(s, q["n"]))
            if not graded:
                raise JobError("채점된 답이 없습니다.", 409)
            ve, vm, vee = verify_engine(self.settings, s)
            pair_refusal(author_engine(s), ve)
            if self.store.usage(s["citekey"])["verify_today"] >= 1:
                raise JobError("표본 검증은 논문마다 하루 1회입니다.", 429)
            pick = sorted({graded[0][1], graded[len(graded) // 2][1], graded[-1][1]})[:VERIFY_MAX]
            items = []
            for n in pick:
                q = next(x for x in s["questions"]["items"] if x["n"] == n)
                c = concept_of(s, q["concept"])
                items.append({"n": n, "question": q["question"], "text": last_answer(s, n)["text"],
                              "pages": sorted({*range(c["first"], c["last"] + 1), q["evidence"]["page"]})})
            req = ({"op": "verify", "model": vm} | ({"effort": vee} if vee else {}) | {"items": items}
                   | ({"engine": ve} if ve != "codex" else {}) | ({"author_engine": author_engine(s)} if author_engine(s) != "claude" else {}))
            return self._call(s, p, "verify", req, pick)

    def restart(self, citekey):
        with self.lock:
            s = self._session(catalog.normalize_citekey(citekey))
            s["archived"] = now_iso()
            self.store.save_session(s)
            return {"ok": True, "archived": s["id"]}

    def cancel(self, citekey):
        with self.lock:
            cur = self.current
            if not cur or cur["citekey"] != catalog.normalize_citekey(citekey):
                raise JobError("이 논문에서 실행 중인 호출이 없습니다.", 409)
            cur["cancel"] = True
            return {"ok": True, "op": cur["op"]}

    # ── 호출 ──

    def _key(self, p, s, request):
        """같은 입력 판단: 요청 + PDF + 지시문(공통 규칙과 그 작업 절만 — 다른 작업의 절을 고쳐도 다시 부르지 않게). 표본 검증은 다시 쓰지 않는다."""
        op = request["op"]
        if op == "verify":
            return None
        try:
            text = (self.settings.pipeline_root / "config" / "prompts" / "tutor.md").read_text("utf-8")
        except OSError:
            text = ""
        guide = [x.strip() for x in re.split(r"(?m)^## ", text) if x.startswith(("공통 규칙", f"작업 {op} "))] or text
        return _sha(json.dumps([request, s["pdf_sha256"], p["citekey"], guide], ensure_ascii=False, sort_keys=True))

    def _call(self, s, p, op, request, target=None, text=None):
        """(self.lock 안에서) 재사용 → 상한 → 예약(호출 기록·장부·세션) → 시작."""
        st, ck = self.settings, s["citekey"]
        if op != "map":
            self._same_pdf(s, p)
        key = self._key(p, s, request)
        hit = self.store.cached(key) if key else None
        if hit:
            try:
                self._apply(s, op, target, text, clean_result(op, hit.get("result")), hit.get("call"), hit.get("context"), True)
            except (ValueError, KeyError, TypeError):
                hit = None
            else:
                s["last"] = None
                self.store.save_session(s)
                return {"ok": True, "op": op, "reused": True}
        if self.stopping:
            raise JobError("서버가 꺼지는 중입니다.", 503)
        if self.hold:
            self._recheck_hold()
            if self.hold:
                raise JobError(f"다음 호출 보류: {self.hold['reason']}", 409)
        if self.current:
            raise JobError("다른 튜터 호출이 실행 중입니다(한 번에 1건). 끝나거나 취소한 뒤 다시 하세요.", 409)
        u = self.store.usage(ck)
        engine = request.get("engine") or ("codex" if op == "verify" else "claude")
        unsupported = paper_models.platform_problem({op: engine})
        if unsupported:                                              # Windows의 agy: 예약 전에 거절(짝 검사와 같은 자리)
            raise JobError(f"{unsupported}. AI 모델 설정 화면(/settings)에서 고친 뒤 '다시 시작'하세요(모델을 부르지 않았습니다).")
        if u["calls"] >= st.tutor_daily_calls:
            raise JobError(f"오늘 튜터 호출이 상한 {st.tutor_daily_calls}회에 이르렀습니다.", 429)
        # 달러 임계값은 이번에 예약할 엔진이 Claude일 때만(Codex는 비용 미확인 · 호출 수 상한만, Codex 검토 M6)
        if engine == "claude" and u["cost_usd"] >= st.tutor_daily_cost_usd:
            raise JobError(f"오늘 튜터의 확인된 비용 ${u['cost_usd']}이(가) 상한 ${st.tutor_daily_cost_usd}에 이르렀습니다. 내일 이어 하세요.", 429)
        if engine == "claude" and u["paper_cost_usd"] >= st.tutor_paper_cost_usd:
            raise JobError(f"이 논문의 확인된 튜터 비용 ${u['paper_cost_usd']}이(가) 상한 ${st.tutor_paper_cost_usd}에 이르렀습니다.", 429)
        cid = self.store.new_call_id()
        rec = {"format": CALL_FORMAT, "id": cid, "citekey": ck, "session": s["id"], "op": op, "target": target, "engine": engine,
               "model": request["model"], "effort": request.get("effort"), "key": key, "created": now_iso(), "ended": None, "status": "pending", "counted": True, "cost_usd": None,
               "cost_unknown": True, "models": [], "model_seconds": None, "wall_seconds": None, "tokens": None, "context": None, "failure": None,
               "message": "실행 중(호출 예약됨)", "processes": None, "result": None}
        reserved = False
        try:                                                         # 호출 직전 예약: 셋 다 저장한 뒤에만 시작한다
            self.store.save_call(rec)
            self.store.log_usage(rec)
            reserved = True
            s["pending"] = {"op": op, "call": cid, "at": now_iso(), "target": target, "text": text}
            s["last"] = None
            self.store.save_session(s)
            cmd = [str(st.pipeline_python), str(st.paper_run), "tutor", "--timeout", str(TIMEOUTS[op])]
            self.current = {"id": cid, "citekey": ck, "op": op, "started": now_iso(), "cancel": False, "cmd": cmd, "upload": p["upload"], "target": p["target"], "rec": rec}
            t = threading.Thread(target=self._run, args=(cid, request, [op]), name="tutor-run", daemon=True)
            self.current["thread"] = t
            t.start()
        except BaseException as e:                                   # 시작하지 못함: 호출하지 않았으므로 세지 않는다
            self.current = None
            rec.update(status="failed", counted=False, ended=now_iso(), failure={"code": "spawn_error", "detail": f"{type(e).__name__}"},
                       message="호출을 시작하지 못함(호출 안 됨)")
            s["pending"] = None
            for undo in ((lambda: self.store.save_call(rec)), *(((lambda: self.store.log_usage(rec)), (lambda: self.store.save_session(s))) if reserved else ())):
                try:
                    undo()
                except JobError as e2:                               # 되돌리지 못하면 호출로 센 채 남는다(덜 세는 쪽이 아니다)
                    print(f"주의: 튜터 예약을 되돌리지 못했습니다({cid}): {e2}", file=sys.stderr, flush=True)
            try:
                self.store.dir(cid).rmdir()                          # 기록을 하나도 못 썼으면 빈 폴더를 남기지 않는다
            except OSError:
                pass
            if isinstance(e, JobError) or not isinstance(e, Exception):
                raise
            raise JobError("튜터 호출을 시작하지 못했습니다.", 500)
        return {"ok": True, "op": op, "reused": False}

    def deadline_seconds(self, _n):
        return TIMEOUTS[self.current["op"]] + self.timeout_grace

    def command(self, cli_dir):
        c = self.current
        return c["cmd"] + ["--log-dir", str(cli_dir)] + (["--citekey", c["citekey"]] if c["upload"] else []) + ["--", c["target"]]

    def _classify(self, code, out, stderr, cancelled, timed_out, stopped, report, chosen):
        """IdeasRunner의 분류(취소·중단·시간 초과·실패·출력 없음)를 그대로 쓰고, 정상 응답(status done)만 여기서 정리한다."""
        op = chosen[0]
        res = IdeasRunner._classify(self, code, out, stderr, cancelled, timed_out, stopped, report, chosen)
        res.pop("papers_run", None)
        out = out if isinstance(out, dict) else {}
        c = out.get("context") if isinstance(out.get("context"), dict) else {}
        res["context"] = {k: _num(c.get(k)) for k in ("pages", "pages_included", "prompt_chars")} | {
            "prompt_sha256": _s(c.get("prompt_sha256"), 80), "warnings": _str_list(c.get("warnings"), 10, 300)}
        if not (cancelled or timed_out or stopped) and code == 0 and out.get("status") == "done":
            try:
                result = clean_result(op, out.get("result"))
            except (ValueError, TypeError, KeyError) as e:
                return res | {"status": "failed", "counted": True, "failure": {"code": "check_failed", "detail": "결과 형식이 다름"},
                              "message": f"결과 형식이 달라 쓰지 않음({type(e).__name__})"}
            return res | {"status": "done", "counted": True, "failure": None, "result": result, "message": "끝남",
                          "warnings": _str_list((out.get("check") or {}).get("warnings") if isinstance(out.get("check"), dict) else None, 20, 300)}
        if (res.get("failure") or {}).get("code") == "check_failed":
            res["message"] = "응답이 점검에 걸려 보여 주지 않음: " + (_s(res["failure"].get("detail"), 300) or "")
        elif (res.get("failure") or {}).get("code") == "budget_exceeded":
            res["message"] = _s(res["failure"].get("detail"), 300) or "1회 비용 상한을 넘음"
        return res

    def _finish(self, cid, outcome, report):
        with self.lock:
            rec = self.current["rec"]
            rec.update(outcome, ended=now_iso())
            if report is not None:
                rec["processes"] = {k: v for k, v in report.items() if k != "tracked_identity"}

            def settle():
                s = self.store.load_session(rec["citekey"], rec["session"])
                if s and (s.get("pending") or {}).get("call") == cid:
                    self._settle(s)
            # 결과를 호출 기록에 먼저 남긴다(세션 반영은 다시 할 수 있다). 하나가 실패해도 나머지는 하고, 실패는 서버 출력에 남긴다
            steps = [lambda: self.store.save_call(rec), lambda: self.store.log_usage(rec)]
            if rec["status"] == "done" and rec.get("key"):
                steps.append(lambda: self.store.save_cache(rec["key"], rec))
            try:
                for step in (*steps, settle):
                    try:
                        step()
                    except Exception as e:
                        print(f"주의: 튜터 기록을 고치지 못했습니다({cid}): {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            finally:
                try:
                    self._set_hold(report)
                finally:
                    self.current = None

    def _settle(self, s):
        """끝난 호출(pending)을 세션에 반영한다(같은 호출은 한 번만: 반영하면서 pending을 지운다)."""
        pend = s["pending"]
        try:
            rec = self.store.load_call(pend.get("call"))
        except JobError:
            rec = None
        rec = rec or {"status": "lost", "message": "호출 기록을 읽지 못해 결과를 모름(호출로 세고 비용 미확인)"}
        if rec["status"] == "pending":                               # 실행기 잠금을 쥔 이 서버가 돌리고 있지 않다: 결과 저장에 실패했던 호출
            self._recover(rec, "결과를 저장하지 못해 모름(호출로 세고 비용 미확인)")
        op, target, text = pend["op"], pend.get("target"), pend.get("text")
        code = (rec.get("failure") or {}).get("code")
        s["pending"] = s["last"] = None
        if rec["status"] == "done":
            try:
                self._apply(s, op, target, text, clean_result(op, rec.get("result")), rec["id"], rec.get("context"), False, rec)
            except (ValueError, KeyError, TypeError) as e:
                s["last"] = {"op": op, "at": now_iso(), "target": target, "status": "failed", "message": f"결과를 반영하지 못함({type(e).__name__})", "text": text}
        elif op == "explain" and code == "check_failed":             # U4: 점검에 걸린 응답은 보여 주지 않고 이유만 시도 기록에 남긴다
            s["progress"][target]["attempts"].append({"at": now_iso(), "text": text, "status": "hidden", "wrong": [], "missing": [], "evidence": [],
                                                      "reason": _s(rec["failure"].get("detail"), 300), "call": rec["id"], "reused": False})
            s["last"] = {"op": op, "at": now_iso(), "target": target, "status": "hidden", "message": rec.get("message"), "text": text}
        else:
            s["last"] = {"op": op, "at": now_iso(), "target": target, "status": rec["status"], "message": _s(rec.get("message"), 600), "text": text}
        self.store.save_session(s)

    def _apply(self, s, op, target, text, r, call, context, reused, rec=None):
        base = {"at": now_iso(), "call": call, "reused": reused}
        if op == "map":
            c = context if isinstance(context, dict) else {}
            s["map"] = r | base | {"pages": _num(c.get("pages")), "pages_included": _num(c.get("pages_included"))}
            s["progress"] = {x["id"]: {"status": "todo", "attempts": []} for x in r["concepts"]}
        elif op == "explain":
            p = s["progress"][target]
            p["attempts"].append(base | {"text": text, "status": "passed" if r["pass"] else "retry", "wrong": r["wrong"], "missing": r["missing"],
                                         "evidence": r["evidence"], "reason": None})
            if r["pass"]:
                p["status"] = "passed"
        elif op == "questions":
            ids = {c["id"] for c in s["map"]["concepts"]}
            _need(all(q["concept"] in ids for q in r["questions"]), "질문의 개념")
            s["questions"] = base | {"goal": s["goal"], "items": r["questions"]}
        elif op == "grade":
            q = next(x for x in s["questions"]["items"] if x["n"] == target)
            s["answers"].setdefault(str(target), []).append(base | {"text": text, "score": r["score"], "evidence": r["evidence"]})
            if r["score"] < PASS_SCORE:                              # U5: 그 개념의 설명 단계로 돌아간다(건너뛰었던 개념도)
                s["progress"][q["concept"]].update(status="reopen", reopen_by=target)
        elif op == "verify":
            items = [x | {"claude": (last_answer(s, x["n"]) or {}).get("score")} for x in r["items"]]
            s["verifications"].append(base | {"items": items, "tokens": (rec or {}).get("tokens"), "model": (rec or {}).get("model"),
                                               "engine": (rec or {}).get("engine")}
                                      | ({"assurance": AGY_ASSURANCE} if (rec or {}).get("engine") == "agy" else {}))


def c_request(c):
    return {k: c[k] for k in ("id", "name", "term", "first", "last", "points")}
