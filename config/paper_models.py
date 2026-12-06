"""AI 모델·추론 강도 설정 화면의 허용 목록과 저장 파일(<web_dir>/settings/models.json) 읽기. 웹 서버와 paper_run이 함께 쓴다.

- 파일이 없으면 아무것도 바꾸지 않는다(settings.yaml·코드 기본값 그대로 = 지금 동작).
- 파일 전체를 읽을 수 없으면(링크·일반 파일 아님·64 KiB 초과·JSON 아님·형식 다름) 모든 줄이, 한 줄이 목록 밖이면 그 칸만 기본값을 쓰고 경고를 돌려준다.
- 엔진은 고를 수 없다. 줄마다 엔진이 정해져 있고(작성 = Claude, 검증 = Codex) 그 안의 모델·강도만 고른다.
- 값은 목록의 글자와 정확히 같을 때만 받는다. 넘길 때도 목록의 항목을 넘긴다(받은 글자를 그대로 CLI에 넘기지 않음).
"""
import json
import os
import stat

import paper_os

FORMAT = "paper-model-settings/1"
MAX_BYTES = 64 * 1024
CLAUDE = ("opus", "sonnet", "haiku")
EFFORTS = ("low", "medium", "high", "xhigh")               # paper_settings.EFFORTS와 같다(Codex는 여기까지)
CODEX = ("gpt-6.1-sol", "gpt-6.2-sol", "gpt-6.2-astra", "gpt-6-luna")
COSTLY = ("fable", "max")                                  # 비용 상한이 없거나 큰 줄(해설·번역·독해 작성)에만 있다
_BIG = {"engine": "claude", "models": CLAUDE + ("fable",), "efforts": EFFORTS + ("max",)}
_SMALL = {"engine": "claude", "models": CLAUDE, "efforts": EFFORTS[:3]}
_CODEX = {"engine": "codex", "models": CODEX, "efforts": EFFORTS}
FEATURES = {"explain": _BIG, "translate": _BIG, "tutor": _SMALL, "tutor_verify": _CODEX,
            "ideas": _SMALL, "read": _BIG, "read_check": _CODEX}


class Broken(Exception):
    """파일 전체를 쓸 수 없음(이유가 메시지)."""


def load(path):
    """→ (prefs {기능: {"model": 글자|None, "effort": 글자|None}}, 줄 경고 목록). 파일이 없으면 ({}, []).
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
    if not isinstance(d, dict) or d.get("format") != FORMAT or not isinstance(d.get("features"), dict):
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
        got = {}
        for field, allowed in (("model", spec["models"]), ("effort", spec["efforts"])):
            v = row.get(field)
            if v is None:
                got[field] = None
            elif v in allowed:
                got[field] = allowed[allowed.index(v)]        # 받은 글자가 아니라 목록의 항목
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
    """저장 요청 검사(엄격): {기능: {"model": 글자|None, "effort": 글자|None}} → 같은 꼴(목록의 항목만). 틀리면 ValueError."""
    if not isinstance(features, dict):
        raise ValueError("features는 객체입니다.")
    out = {}
    for key, row in features.items():
        spec = FEATURES.get(key)
        if spec is None:
            raise ValueError(f"모르는 줄입니다: {str(key)[:40]}")
        if not isinstance(row, dict) or set(row) - {"model", "effort"}:
            raise ValueError(f"{key}: model·effort만 받습니다.")
        got = {}
        for field, allowed in (("model", spec["models"]), ("effort", spec["efforts"])):
            v = row.get(field)
            if v is not None and v not in allowed:
                raise ValueError(f"{key}.{field}: 고를 수 없는 값입니다.")
            got[field] = None if v is None else allowed[allowed.index(v)]
        if got["model"] or got["effort"]:
            out[key] = got
    return out


def pick(prefs, feature, model, effort):
    """→ (모델, 강도, source). 화면에서 고른 칸은 그 값(source "page"), 아니면 받은 기본값(source "default")."""
    row = prefs.get(feature) or {}
    m, e = row.get("model"), row.get("effort")
    return m or model, e or effort, {"model": "page" if m else "default", "effort": "page" if e else "default"}
