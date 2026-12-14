"""AI 모델·추론 강도 설정 화면(/settings): 저장(web/settings/models.json)·화면 자료·웹 기능이 넘길 값.

- 허용 목록과 파일 읽기 규칙은 config/paper_models.py 한 곳(paper_run도 같은 파일을 같은 규칙으로 읽는다).
  우선순위는 명시한 CLI 인자 > 이 파일 > settings.yaml. 파일이 없으면 지금과 같다.
- 줄마다 엔진(claude·codex·agy) → 모델 → 강도를 고른다. 모델·강도 목록은 고른 엔진의 것이다. '기본값 따름'이면 그 줄의 기본 엔진
  (작성 = Claude, 검증 = Codex)이고 요청·argv는 이 기능 전과 같다(엔진 칸은 기본 엔진과 다를 때만 넘긴다).
- 작성자·검증자 짝(튜터 ↔ 튜터 표본 검증, 독해 작성 ↔ 독해 검증)이 '기본값 따름'을 푼 뒤 같은 엔진이면 저장을 400으로 거절한다
  (paper_models.check). paper_run도 실행 때 다시 거절한다. 실행 파일이 없는 엔진을 고른 저장도 400.
- Codex는 달러를 알려 주지 않는다: 달러 상한이 있는 줄(튜터·아이디어·번역)에서 Codex를 고르면 지금의 호출 수 상한만 걸린다(카드에 보임).
- agy(Gemini CLI)도 달러를 알려 주지 않는다(Codex와 같은 호출 수 상한만). settings.yaml의 agy_command가 비어 있으면(기본) 꺼짐:
  목록에 '꺼짐'으로 보이고 그 엔진을 고른 저장은 400이다(paper_run도 실행 전에 거절한다).
- 저장은 readmarks와 같은 꼴: 폴더 0700·파일 0600, 링크 거절, 새 임시 파일 → fsync → 원자적 바꾸기, 같은 서버는 잠금·다른 서버는 flock.
  파일 전체가 깨졌으면 저장을 409로 거절하고 덮어쓰지 않는다(읽을 때는 그 파일을 쓰지 않고 기본값 + 경고).
- settings.yaml·assistants.yaml은 고치지 않는다(조교는 읽기 전용으로 보인다).
"""
import os
import shutil
import threading
from pathlib import Path

import paper_models

from .assistant import load_assistants, now_iso
from .config import SETTINGS
from .jobs import JobError, _why
from .readmarks import flock_dir, write_json

WHAT = "모델 설정"
BROKEN = "모델 설정 파일(web/settings/models.json)을 읽을 수 없어 저장하지 않았습니다({}). 파일은 덮어쓰지 않았습니다. 고치거나 다른 곳으로 옮기면 다시 됩니다."
EFFORT_ENV = "CLAUDE_CODE_EFFORT_LEVEL"
CODEX_EFFORT_INTERACTIVE = "medium"     # Codex를 고른 대화형 줄(튜터·아이디어)의 '기본값 따름' 강도: 작업 시간 상한(paper_run) 안에 끝나게
VERIFY_CLAUDE_BUDGET = 1.0              # paper_run TUTOR_OPS["verify"]["budget_usd"]와 같은 값(화면 글만. 상한은 paper_run이 건다)
NO_COST = "비용 미확인 · 호출 수 상한만"
AGY_CHECK = "도구 거부 규칙 + 출력 감사, 답한 모델 미확인"   # agy 검증 줄: 도구를 끄지 못한다(paper_run call_agy)
AGY_INPUT = f"입력 상한 {paper_models.AGY_LIMIT_NOTE}, 넘으면 호출 전에 거절"   # agy를 고를 수 있는 모든 줄(paper_run과 같은 값)
AGY_OFF = "agy(Gemini)가 꺼져 있어 고를 수 없습니다(settings.yaml의 agy_command가 비어 있음). 학습 사용을 끈 뒤 README 'agy(Gemini)'대로 켜고 ./paper-run doctor로 확인하세요."
_lock = threading.Lock()


def rows(s):
    """화면 줄 (기능, 이름, 하는 일, {엔진: 상한 글}). 상한 값은 코드(Settings·paper_run)에서만 바뀐다."""
    tutor_n, ideas_n = s.tutor_daily_calls, s.ideas_daily_calls
    explain, translate = f"{NO_COST}(run당 2회)", f"{NO_COST}(run당 덩어리 × 3 + 3회)"
    tutor, verify, ideas, read = f"{NO_COST}(하루 {tutor_n}회)", f"{NO_COST}(논문마다 하루 1회)", f"{NO_COST}(하루 {ideas_n}회)", f"{NO_COST}(재독해 최대 2회)"
    return (("explain", "해설", "PDF 1편 → 쉬운 해설 노트(불통과면 1회 더)", {"claude": "달러 상한 없음", "codex": explain, "agy": explain}),
            ("translate", "번역", "쪽 덩어리마다 1회", {"claude": "run 확인 비용 $10에서 멈춤", "codex": translate, "agy": translate}),
            ("tutor", "튜터", "개념 지도·설명·문제·채점(세션을 시작할 때 고정)",
             {"claude": f"하루 ${s.tutor_daily_cost_usd:g}·논문 ${s.tutor_paper_cost_usd:g}·하루 {tutor_n}회", "codex": tutor, "agy": tutor}),
            ("tutor_verify", "튜터 표본 검증", "튜터 문제를 원문과 대조(세션을 시작할 때 고정, 튜터와 다른 엔진)",
             {"claude": f"1회 ${VERIFY_CLAUDE_BUDGET:g}·논문마다 하루 1회", "codex": verify, "agy": f"{verify}, {AGY_CHECK}"}),
            ("ideas", "아이디어", "연구 아이디어 + 읽은 논문 빈틈", {"claude": f"하루 ${s.ideas_daily_cost_usd:g}·{ideas_n}회", "codex": ideas, "agy": ideas}),
            ("read", "정밀 독해·재검증 작성", "문헌노트 작성·재독해·spin 검토. 주간 준비(목·토)는 엔진을 따르지 않는다(커리큘럼의 Claude 모델에 이 줄의 Claude 강도)",
             {"claude": "달러 상한 없음", "codex": read, "agy": read}),
            ("read_check", "정밀 독해·재검증 검증", "독립 검증(작성과 다른 엔진). 주간 준비는 Codex로 고정하고 이 줄의 Codex 값을 따른다",
             {"claude": "달러 상한 없음(도구 없음, 원문은 프롬프트에)", "codex": "비용 미확인", "agy": f"비용 미확인({AGY_CHECK}, 원문은 프롬프트에)"}))


class ModelPrefs:
    def __init__(self, settings):
        self.settings = settings
        self.dir = Path(settings.data_dir) / "settings"
        self.file = self.dir / "models.json"
        self._read = None                                            # 한 동작(세션 시작 등)이 두 줄을 같은 판에서 고르게 한 번만 읽는다

    def defaults(self):
        """줄마다 엔진별 '기본값 따름' (모델, 강도). Claude 강도 None = 넘기지 않음(지금과 같음). Codex 강도는 늘 있다(-c 인자).
        agy는 모든 줄이 paper_models.AGY_DEFAULT(모델 slug가 강도를 포함해 강도도 늘 있다. paper_run도 같은 값)."""
        s, claude, codex, agy = self.settings, SETTINGS["claude_model"], (SETTINGS["codex_model"], SETTINGS["codex_effort"]), paper_models.AGY_DEFAULT
        batch = {"claude": (claude, None), "codex": codex, "agy": agy}
        return {"explain": batch, "translate": batch, "read": batch, "read_check": batch,
                "tutor": {"claude": (s.tutor_model, None), "codex": (s.tutor_codex_model, CODEX_EFFORT_INTERACTIVE), "agy": agy},
                "tutor_verify": {"claude": (s.tutor_model, None), "codex": (s.tutor_codex_model, s.tutor_codex_effort), "agy": agy},
                "ideas": {"claude": (s.ideas_model, None), "codex": (SETTINGS["codex_model"], CODEX_EFFORT_INTERACTIVE), "agy": agy}}

    def pick(self, feature):
        """웹 기능이 부를 값 → (엔진, 모델, 강도, source). 파일이 깨졌거나 칸이 목록 밖이면 기본값이고, 이 줄과 파일 전체에 관한
        경고 문장을 source의 warnings에 담는다(작업·아이디어·읽은 논문·튜터 화면이 그 문장을 보인다)."""
        if self._read is None:
            self._read = paper_models.read(self.file)
        prefs, warns = self._read
        e, m, eff, src = paper_models.pick(prefs, feature, self.defaults()[feature])
        warns = paper_models.about(warns, feature)
        return e, m, eff, src | ({"warnings": warns} if warns else {})

    def request(self, feature):
        """웹 요청 JSON 칸 → ({"model"} + 기본 엔진과 다를 때만 {"engine"} + 강도가 있을 때만 {"effort"}, source).
        엔진·강도를 고르지 않았으면 지금과 같은 요청이다."""
        e, m, eff, src = self.pick(feature)
        return (({"engine": e} if e != paper_models.FEATURES[feature]["engine"] else {}) | {"model": m}
                | ({"effort": eff} if eff else {})), src

    def view(self):
        """GET /api/settings/models: 줄(고른 엔진·모델·강도, 엔진별 목록·기본값·상한 글), 짝, 설치된 엔진, 경고, 조교(읽기 전용)."""
        try:
            prefs, warns = paper_models.load(self.file)
            broken = None
        except paper_models.Broken as e:
            prefs, warns, broken = {}, [], str(e)
            warns = [f"설정 파일을 쓰지 않고 모든 줄을 기본값으로 부릅니다: {e}. 저장하려면 파일을 고치거나 옮기세요."]
        if os.environ.get(EFFORT_ENV):
            warns = warns + [f"환경변수 {EFFORT_ENV}가 있어 이 화면의 Claude 강도보다 먼저 쓰일 수 있습니다(Claude Code 문서 요약본 근거, 미확인)."]
        d = self.defaults()
        out = []
        for key, name, what, cap in rows(self.settings):
            cur = prefs.get(key) or {}
            out.append({"key": key, "name": name, "what": what, "cap": cap | {"agy": f"{cap['agy']}, {AGY_INPUT}"}, "default_engine": paper_models.FEATURES[key]["engine"],
                        "engine": cur.get("engine"), "model": cur.get("model"), "effort": cur.get("effort"),
                        "engines": {e: {"models": list(paper_models.lists(key, e)["models"]), "efforts": list(paper_models.lists(key, e)["efforts"]),
                                        "default": {"model": d[key][e][0], "effort": d[key][e][1]}} for e in paper_models.ENGINES}})
        cfg = load_assistants(self.settings.assistants_path)
        return {"rows": out, "costly": list(paper_models.COSTLY), "warnings": warns, "broken": broken, "installed": installed(),
                "off": [] if SETTINGS["agy_command"] else ["agy"],     # 켜기 칸이 빈 엔진(화면이 '꺼짐'으로 보이고 저장 단추를 막는다)
                "pairs": [list(p) for p in paper_models.PAIRS],
                "assistants": [{k: a.get(k) for k in ("name", "engine", "model", "effort", "available")} for a in cfg["assistants"]],
                "assistants_error": cfg["error"]}

    def save(self, body):
        """POST /api/settings/models {"features": {기능: {"engine": 값|null, "model": 값|null, "effort": 값|null}}} → 새 화면 자료.
        보낸 줄 전체로 바꾼다(빠진 줄·모두 null인 줄 = 기본값 따름). 목록 밖·모르는 칸·같은 엔진 짝·꺼진 agy·실행 파일이 없는 엔진은 400,
        깨진 파일은 409."""
        if not isinstance(body, dict) or set(body) != {"features"}:
            raise JobError('본문은 {"features": {...}} 하나입니다.')
        try:
            features = paper_models.check(body["features"])
        except ValueError as e:
            raise JobError(str(e))
        if not SETTINGS["agy_command"] and any(r.get("engine") == "agy" for r in features.values()):
            raise JobError(AGY_OFF)
        have = installed()
        gone = sorted({r["engine"] for r in features.values() if r.get("engine") and not have[r["engine"]]})
        if gone:
            raise JobError(f"{'·'.join(gone)} 실행 파일을 찾지 못해 그 엔진을 고를 수 없습니다(설치한 뒤 ./paper-run doctor로 확인하세요).")
        with _lock:
            fd = flock_dir(self.dir, self.settings.data_dir, WHAT)
            try:
                try:
                    paper_models.load(self.file)                     # 깨진 파일은 덮어쓰지 않는다
                except paper_models.Broken as e:
                    raise JobError(BROKEN.format(e), 409)
                write_json(self.file, {"format": paper_models.FORMAT, "updated": now_iso(), "features": features})
                self._read = None
            except OSError as e:
                raise JobError(f"모델 설정을 쓰지 못했습니다({_why(e)}).", 500)
            finally:
                os.close(fd)                                         # 잠금도 함께 풀린다
        return self.view()


def installed():
    """엔진 → 실행 파일이 PATH에 있는가(settings.yaml의 claude_command·codex_command·agy_command). CLI를 실행하지 않는다(로그인은 doctor).
    agy_command가 비면(꺼짐) 찾지 않고 False."""
    return {e: bool(SETTINGS[f"{e}_command"] and shutil.which(SETTINGS[f"{e}_command"])) for e in paper_models.ENGINES}
