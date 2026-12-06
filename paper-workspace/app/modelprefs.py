"""AI 모델·추론 강도 설정 화면(/settings): 저장(web/settings/models.json)·화면 자료·웹 기능이 넘길 값.

- 허용 목록과 파일 읽기 규칙은 config/paper_models.py 한 곳(paper_run도 같은 파일을 같은 규칙으로 읽는다).
  우선순위는 명시한 CLI 인자 > 이 파일 > settings.yaml. 파일이 없으면 지금과 같다.
- 엔진은 바꿀 수 없다(줄마다 Claude 또는 Codex로 정해져 있다). 같은 엔진 안의 모델·강도만 고른다.
- 저장은 readmarks와 같은 꼴: 폴더 0700·파일 0600, 링크 거절, 새 임시 파일 → fsync → 원자적 바꾸기, 같은 서버는 잠금·다른 서버는 flock.
  파일 전체가 깨졌으면 저장을 409로 거절하고 덮어쓰지 않는다(읽을 때는 그 파일을 쓰지 않고 기본값 + 경고).
- settings.yaml·assistants.yaml은 고치지 않는다(조교는 읽기 전용으로 보인다).
"""
import os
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
_lock = threading.Lock()


def rows(s):
    """화면 줄 (기능, 이름, 하는 일, 상한 글). 상한 값은 코드(Settings·paper_run)에서만 바뀐다."""
    return (("explain", "해설", "PDF 1편 → 쉬운 해설 노트(Claude, 불통과면 1회 더)", "달러 상한 없음"),
            ("translate", "번역", "쪽 덩어리마다 Claude 1회", "run 확인 비용 $10에서 멈춤"),
            ("tutor", "튜터", "개념 지도·설명·문제·채점(Claude, 세션을 시작할 때 고정)",
             f"하루 ${s.tutor_daily_cost_usd:g}·논문 ${s.tutor_paper_cost_usd:g}·하루 {s.tutor_daily_calls}회"),
            ("tutor_verify", "튜터 표본 검증", "튜터 문제를 원문과 대조(Codex, 세션을 시작할 때 고정)", "Codex는 비용 미확인"),
            ("ideas", "아이디어", "연구 아이디어 + 읽은 논문 빈틈(Claude)", f"하루 ${s.ideas_daily_cost_usd:g}·{s.ideas_daily_calls}회"),
            ("read", "정밀 독해·재검증 작성", "문헌노트 작성·재독해·spin 검토(Claude). 주간 준비(목·토)는 커리큘럼 모델에 이 줄의 강도",
             "달러 상한 없음"),
            ("read_check", "정밀 독해·재검증 검증", "독립 검증(Codex). 주간 준비도 이 줄을 따른다", "Codex는 비용 미확인"))


class ModelPrefs:
    def __init__(self, settings):
        self.settings = settings
        self.dir = Path(settings.data_dir) / "settings"
        self.file = self.dir / "models.json"
        self._read = None                                            # 한 동작(세션 시작 등)이 두 줄을 같은 판에서 고르게 한 번만 읽는다

    def defaults(self):
        """줄마다 '기본값 따름'일 때의 (모델, 강도). Claude 강도 None = 넘기지 않음(지금과 같음)."""
        s, claude = self.settings, SETTINGS["claude_model"]
        return {"explain": (claude, None), "translate": (claude, None), "read": (claude, None),
                "read_check": (SETTINGS["codex_model"], SETTINGS["codex_effort"]),
                "tutor": (s.tutor_model, None), "tutor_verify": (s.tutor_codex_model, s.tutor_codex_effort),
                "ideas": (s.ideas_model, None)}

    def pick(self, feature):
        """웹 기능이 부를 값 → (모델, 강도, source). 파일이 깨졌거나 칸이 목록 밖이면 기본값이고, 이 줄과 파일 전체에 관한
        경고 문장을 source의 warnings에 담는다(작업·아이디어·읽은 논문·튜터 화면이 그 문장을 보인다)."""
        if self._read is None:
            self._read = paper_models.read(self.file)
        prefs, warns = self._read
        m, e = self.defaults()[feature]
        m, e, src = paper_models.pick(prefs, feature, m, e)
        warns = paper_models.about(warns, feature)
        return m, e, src | ({"warnings": warns} if warns else {})

    def request(self, feature):
        """웹 요청 JSON 칸 → ({"model"} + 고른 강도가 있을 때만 {"effort"}, source). 강도가 없으면 지금과 같은 요청이다."""
        m, e, src = self.pick(feature)
        return {"model": m} | ({"effort": e} if e else {}), src

    def view(self):
        """GET /api/settings/models: 줄(엔진·목록·고른 값·기본값·상한), 경고, 조교(읽기 전용)."""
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
            spec, cur = paper_models.FEATURES[key], prefs.get(key) or {}
            out.append({"key": key, "name": name, "what": what, "cap": cap, "engine": spec["engine"],
                        "models": list(spec["models"]), "efforts": list(spec["efforts"]),
                        "model": cur.get("model"), "effort": cur.get("effort"),
                        "default": {"model": d[key][0], "effort": d[key][1]}})
        cfg = load_assistants(self.settings.assistants_path)
        return {"rows": out, "costly": list(paper_models.COSTLY), "warnings": warns, "broken": broken,
                "assistants": [{k: a.get(k) for k in ("name", "engine", "model", "effort", "available")} for a in cfg["assistants"]],
                "assistants_error": cfg["error"]}

    def save(self, body):
        """POST /api/settings/models {"features": {기능: {"model": 값|null, "effort": 값|null}}} → 새 화면 자료.
        보낸 줄 전체로 바꾼다(빠진 줄·둘 다 null인 줄 = 기본값 따름). 목록 밖·모르는 칸은 400, 깨진 파일은 409."""
        if not isinstance(body, dict) or set(body) != {"features"}:
            raise JobError('본문은 {"features": {...}} 하나입니다.')
        try:
            features = paper_models.check(body["features"])
        except ValueError as e:
            raise JobError(str(e))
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
