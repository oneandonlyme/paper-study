"""AI 모델·추론 강도 설정 화면의 허용 목록과 저장 파일(<web_dir>/settings/models.json) 읽기. 웹 서버와 paper_run이 함께 쓴다.

- 파일이 없으면 아무것도 바꾸지 않는다(settings.yaml·코드 기본값 그대로 = 지금 동작).
- 파일 전체를 읽을 수 없으면(링크·일반 파일 아님·64 KiB 초과·JSON 아님·형식 다름) 모든 줄이, 한 줄이 목록 밖이면 그 칸만 기본값을 쓰고 경고를 돌려준다.
- 줄마다 엔진(claude·codex·agy) → 모델 → 강도를 고른다. 모델·강도 목록은 고른 엔진(고르지 않았으면 그 줄의 기본 엔진)의 것이다.
  판 1 파일(엔진 칸 없음)은 모든 줄이 기본 엔진이다.
- agy(Gemini CLI)는 Gemini 계열 3개 × 강도 low~high만 둔다(agy가 주는 Claude·GPT·오케스트레이터는 뺀다, 2026.12.07. 사용자 결정).
  settings.yaml의 agy_command가 비어 있으면(기본) 꺼짐이다: 화면 저장은 400, paper_run은 모델을 부르기 전에 거절한다.
- 작성자·검증자 짝(PAIRS)은 '기본값 따름'을 푼 뒤의 엔진이 같으면 안 된다(모델이 달라도 같은 엔진이면 독립 검증이 아니다).
  저장(check)과 paper_run 실행 둘 다 pair_problem으로 거절한다.
- agy는 Windows에서 고를 수도 돌릴 수도 없다(platform_problem, 사유 코드 agy_unsupported_platform): 도구를 막는 작업 폴더 훅 스크립트가
  POSIX sh다(2026.12.13. #117). 짝 검사와 같은 자리(저장·paper_run·웹 튜터·ask·call_agy)에서 모델 호출·예약보다 먼저 거절한다.
- 값은 목록의 글자와 정확히 같을 때만 받는다. 넘길 때도 목록의 항목을 넘긴다(받은 글자를 그대로 CLI에 넘기지 않음).
"""
import json
import os
import stat
import sys

import paper_os

FORMAT = "paper-model-settings/2"
FORMATS = ("paper-model-settings/1", FORMAT)              # 판 1(엔진 칸 없음)도 읽는다
MAX_BYTES = 64 * 1024
ENGINES = ("claude", "codex", "agy")
CLAUDE = ("opus", "sonnet", "haiku")
EFFORTS = ("low", "medium", "high", "xhigh")               # paper_settings.EFFORTS와 같다(Codex는 여기까지)
CODEX = ("gpt-6.1-sol", "gpt-6.2-sol", "gpt-6.2-astra", "gpt-6-luna")
AGY = ("gemini-4-neon", "gemini-4-carbon", "gemini-4-hydrogen")   # agy models의 Gemini 4 계열(slug = 계열-강도). Carbon에 xhigh가 없어 low~high만
AGY_DEFAULT = ("gemini-4-neon", "medium")                  # agy의 '기본값 따름'(모든 줄. medium은 agy 기본 사고 수준)
AGY_MAX_INPUT_BYTES = 175_104                              # agy 메시지 글의 UTF-8 바이트 상한(측정 근거는 scripts/agy_cli.py). 실행기·웹 화면이 같이 쓴다
AGY_LIMIT_NOTE = f"{AGY_MAX_INPUT_BYTES:,}바이트(한글 약 {AGY_MAX_INPUT_BYTES // 3 // 1000 * 1000:,}자)"   # 거절 문구·설정 화면
COSTLY = ("fable", "max")                                  # 비용 상한이 없거나 큰 줄(해설·번역·독해 작성)의 Claude에만 있다
_BIG = {"models": CLAUDE + ("fable",), "efforts": EFFORTS + ("max",)}
_CHECK = {"models": CLAUDE, "efforts": EFFORTS}             # 독해 검증 줄의 Claude(fable·max 없음, Codex 검토 M2)
_SMALL = {"models": CLAUDE, "efforts": EFFORTS[:3]}        # 1회 달러 상한이 있는 줄(튜터·튜터 검증·아이디어)의 Claude
_CODEX = {"models": CODEX, "efforts": EFFORTS}
_AGY = {"models": AGY, "efforts": EFFORTS[:3]}


def _row(engine, claude):
    return {"engine": engine, "engines": {"claude": claude, "codex": _CODEX, "agy": _AGY}}


# 줄 → 기본 엔진과 엔진별 목록. 기본 엔진은 이 기능 전과 같다(작성 = Claude, 검증 = Codex)
FEATURES = {"explain": _row("claude", _BIG), "translate": _row("claude", _BIG), "tutor": _row("claude", _SMALL),
            "tutor_verify": _row("codex", _SMALL), "ideas": _row("claude", _SMALL), "read": _row("claude", _BIG),
            "read_check": _row("codex", _CHECK)}
PAIRS = (("tutor", "tutor_verify"), ("read", "read_check"))          # (작성, 검증)
NAMES = {"tutor": "튜터", "tutor_verify": "튜터 표본 검증", "read": "독해 작성", "read_check": "독해 검증"}


def agy_bytes(text):
    """글의 UTF-8 바이트 수(agy 입력 상한과 견주는 셈. 홀로 선 대리 문자는 3바이트). agy_cli.input_bytes·사전 확인·웹이 같이 쓴다."""
    return len(text.encode("utf-8", "surrogatepass"))


def agy_too_long(size):
    """agy 메시지 글 바이트 수 → 상한을 넘으면 거절 문구(실행기·웹이 같은 글), 아니면 None. 사용자 글은 넣지 않는다."""
    if size > AGY_MAX_INPUT_BYTES:
        return f"agy 입력 {size:,}바이트가 상한 {AGY_LIMIT_NOTE}를 넘는다. 다른 엔진을 고르거나 범위(쪽·질문)를 줄이세요"
    return None


class Broken(Exception):
    """파일 전체를 쓸 수 없음(이유가 메시지)."""


def lists(feature, engine):
    """그 줄·그 엔진의 {"models", "efforts"}."""
    return FEATURES[feature]["engines"][engine]


def engine_of(row, feature):
    """저장된 줄 → 쓸 엔진(고르지 않았으면 그 줄의 기본 엔진)."""
    return (row or {}).get("engine") or FEATURES[feature]["engine"]


def pair_problem(engines):
    """{줄: 엔진}(기본값을 푼 값) → 짝이 같은 엔진이면 이유 글, 아니면 None. 짝 한쪽만 있으면 보지 않는다."""
    for w, c in PAIRS:
        if w in engines and c in engines and engines[w] == engines[c]:
            return (f"{NAMES[w]}·{NAMES[c]}이(가) 같은 엔진({engines[w]})이다. 작성자와 검증자는 다른 엔진이어야 한다"
                    "(모델이 달라도 같은 엔진이면 독립 검증이 아니다)")
    return None


UNSUPPORTED = "agy_unsupported_platform"


def platform_problem(engines):
    """{줄: 엔진} → agy를 고른 줄이 있고 이 컴퓨터가 Windows면 이유 글(사유 코드로 시작), 아니면 None."""
    if sys.platform == "win32" and "agy" in engines.values():
        return (f"{UNSUPPORTED}: Gemini(agy) 엔진은 Windows에서 쓸 수 없다(도구를 막는 훅 스크립트가 POSIX sh다). "
                "그 줄을 Claude·Codex로 바꾼다")
    return None


def load(path):
    """→ (prefs {기능: {"engine", "model", "effort": 글자|None}}, 줄 경고 목록). 파일이 없으면 ({}, []).
    파일 전체를 쓸 수 없으면 Broken. 목록 밖 칸은 None(기본값 따름)으로 바꾸고 경고에 적는다."""
    try:
        if paper_os.is_link(path.parent):
            raise Broken("폴더가 링크임")
        fd = paper_os.open_nofollow(path, os.O_RDONLY | paper_os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise Broken("일반 파일이 아님")
            raw = f.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return {}, []
    except OSError as e:
        raise Broken(f"읽지 못함({e.strerror or type(e).__name__})") from e
    if len(raw) > MAX_BYTES:
        raise Broken(f"{MAX_BYTES // 1024} KiB보다 큼")
    try:
        d = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError) as e:              # UTF-8 아님·빈 파일·깨진 JSON·너무 깊은 JSON
        raise Broken("JSON으로 읽을 수 없음") from e
    if not isinstance(d, dict) or d.get("format") not in FORMATS or not isinstance(d.get("features"), dict):
        raise Broken("형식이 다름")
    prefs, warns = {}, []
    for key, row in d["features"].items():
        spec = FEATURES.get(key)
        if spec is None:
            warns.append(f"모르는 줄 {str(key)[:40]!r}은(는) 쓰지 않음")
            continue
        if not isinstance(row, dict):
            warns.append(f"{key}: 형식이 달라 기본값을 씀")
            continue
        got = {"engine": None}
        e = row.get("engine") if d["format"] == FORMAT else None
        if e is not None:
            if e in ENGINES:                               # 튜플 비교라 목록·숫자 같은 값도 예외 없이 '목록 밖'이 된다
                got["engine"] = ENGINES[ENGINES.index(e)]
            else:
                warns.append(f"{key}.engine: 목록 밖 값이라 기본값을 씀")
        allowed = lists(key, engine_of(got, key))
        for field in ("model", "effort"):
            v = row.get(field)
            if v is None:
                got[field] = None
            elif v in allowed[field + "s"]:
                got[field] = allowed[field + "s"][allowed[field + "s"].index(v)]   # 받은 글자가 아니라 목록의 항목
            else:
                got[field] = None
                warns.append(f"{key}.{field}: 목록 밖 값이라 기본값을 씀")
        prefs[key] = got
    return prefs, warns


def read(path):
    """paper_run·화면용: → (prefs, 경고 목록). 파일이 깨졌으면 ({}, [이유]) = 모든 줄 기본값."""
    try:
        return load(path)
    except Broken as e:
        return {}, [f"모델 설정 파일({path.name})을 쓰지 않고 기본값을 씀: {e}"]


def about(warns, *features):
    """경고 중 이 줄(들)과 파일 전체에 관한 것만(다른 줄의 '목록 밖' 경고는 그 기능의 결과에 보이지 않게 뺀다)."""
    other = tuple(f"{k}{c}" for k in FEATURES if k not in features for c in ".:")
    return [w for w in warns if not w.startswith(other)]


def check(features):
    """저장 요청 검사(엄격): {기능: {"engine", "model", "effort": 글자|None}} → 같은 꼴(목록의 항목만).
    틀리면, 또는 작성자·검증자 짝이 같은 엔진이면 ValueError."""
    if not isinstance(features, dict):
        raise ValueError("features는 객체입니다.")
    out = {}
    for key, row in features.items():
        spec = FEATURES.get(key)
        if spec is None:
            raise ValueError(f"모르는 줄입니다: {str(key)[:40]}")
        if not isinstance(row, dict) or set(row) - {"engine", "model", "effort"}:
            raise ValueError(f"{key}: engine·model·effort만 받습니다.")
        e = row.get("engine")
        if e is not None and e not in ENGINES:
            raise ValueError(f"{key}.engine: 고를 수 없는 값입니다.")
        got = {"engine": None if e is None else ENGINES[ENGINES.index(e)]}
        allowed = lists(key, engine_of(got, key))
        for field in ("model", "effort"):
            v = row.get(field)
            if v is not None and v not in allowed[field + "s"]:
                raise ValueError(f"{key}.{field}: 이 엔진에서 고를 수 없는 값입니다.")
            got[field] = None if v is None else allowed[field + "s"][allowed[field + "s"].index(v)]
        if any(got.values()):
            out[key] = got
    engines = {k: engine_of(out.get(k), k) for k in FEATURES}
    why = pair_problem(engines) or platform_problem(engines)
    if why:
        raise ValueError(why)
    return out


def pick(prefs, feature, defaults):
    """→ (엔진, 모델, 강도, source). defaults: {엔진: (모델, 강도)} = 그 엔진의 '기본값 따름'.
    화면에서 고른 칸은 그 값(source "page"), 아니면 기본값(source "default")."""
    row = prefs.get(feature) or {}
    engine = engine_of(row, feature)
    dm, de = defaults[engine]
    m, e = row.get("model"), row.get("effort")
    return engine, m or dm, e or de, {k: "page" if row.get(k) else "default" for k in ("engine", "model", "effort")}
