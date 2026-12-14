"""사용자 설정(자료 폴더의 config/settings.yaml)을 읽고 검사한다. 틀린 값은 기본값으로 바꾸지 않고 멈춘다(paper_paths가 부른다).

판 번호 규칙: 새 판에서 더한 칸의 기본값(비었을 때)은 이전 판의 동작과 같아야 한다. 그래서 이전 판의 설정 파일을 그대로 두어도
같은 자리·같은 동작이다(빠진 새 칸은 기본값을 쓰고 notice로 한 번 알린다. 파일은 고치지 않는다).
이전 동작과 같게 할 수 없는 칸은 REQUIRED_SINCE에 적는다. 그 판 이상의 파일에 그 칸이 없으면 멈추고 넣을 줄을 보인다.
  판 1(배포본 2026.12.02.): notes_dir, claude_command·claude_model, codex_command·codex_model·codex_effort
  판 2: settings_version, 위치 칸 papers_dir·records_dir·results_dir·web_dir(비우면 자료 폴더 안 papers·records·results·web = 판 1의 고정 자리)
  판 3: agy_command(Gemini CLI agy를 켜는 칸. 비우면 꺼짐 = 판 2의 동작. 학습 사용을 끈 뒤 명령 이름이나 절대 경로를 적는다)
비용·호출 상한은 여기에 두지 않는다(코드에서만 바꾼다)."""
import re
from pathlib import Path

import yaml

import paper_os

VERSION = 3
ADDED = {2: ("settings_version", "papers_dir", "records_dir", "results_dir", "web_dir"), 3: ("agy_command",)}   # 판 → 그 판에서 더한 칸
REQUIRED_SINCE = {}                                         # 칸 → 이 판부터는 반드시 적는다(판 2에는 없다)
DEFAULTS = {"settings_version": 1, "papers_dir": "", "records_dir": "", "results_dir": "", "web_dir": "", "notes_dir": "",
            "claude_command": "claude", "claude_model": "opus", "codex_command": "codex", "codex_model": "gpt-6.1-sol", "codex_effort": "high",
            "agy_command": ""}                              # agy: 비면 꺼짐(고를 수 없고 부르지 않음)
PLACES = {"papers_dir": "papers", "records_dir": "records", "results_dir": "results", "web_dir": "web", "notes_dir": "notes"}   # 칸 → 비었을 때 자료 폴더 안 이름
WRITES = ("records_dir", "results_dir", "web_dir")          # 이 셋은 같거나 서로 안에 들어가면 안 된다(기록이 섞인다)
IN_REPO = ("library", "paper-pipeline/cache", "paper-workspace/data")   # 설치 폴더 안에 둘 수 있는 자리(.gitignore가 빼는 이름만)
EFFORTS = ("low", "medium", "high", "xhigh")
MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/\[\]-]{0,63}")
COMMAND_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def repo_place_ok(path, repo):
    """path(실제 경로)가 설치 폴더 밖이거나, 안이면 git이 빼는 자리인가(기록·자료가 커밋되지 않게)."""
    return not path.is_relative_to(repo) or any(path.is_relative_to(repo / name) for name in IN_REPO)


def load(path, library, repo):
    """설정 파일 → 칸 dict. 위치 칸은 실제 경로(Path), settings_version은 파일의 판, notice는 알릴 글(없으면 ""),
    written은 적은 위치 값(~만 푼 절대 경로, 독립 검증 격리 목록이 실제 경로와 함께 쓴다).
    library·repo는 실제 경로. 비운 위치 칸은 library 안 기본 자리(그 폴더가 있는지는 paper_paths가 본다)."""
    path = Path(path)

    def bad(why):
        return RuntimeError(f"설정 파일 {path}: {why}")

    try:
        given = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise bad("파일이 없다. install을 다시 실행한다(없는 것만 만든다)") from None
    except (OSError, ValueError, yaml.YAMLError) as e:
        raise bad(f"읽지 못했다({type(e).__name__}: {e})") from None
    given = {} if given is None else given
    if not isinstance(given, dict):
        raise bad("'이름: 값' 형식이 아니다")
    extra = [str(k) for k in given if k not in DEFAULTS]
    if extra:
        raise bad(f"모르는 칸: {', '.join(extra)}(쓸 수 있는 칸: {', '.join(DEFAULTS)})")
    version = 1 if given.get("settings_version") is None else given["settings_version"]
    if type(version) is not int or version < 1:
        raise bad(f"settings_version은 1 이상의 숫자여야 한다(따옴표 없이): {version!r}")
    if version > VERSION:
        raise bad(f"설정이 이 코드보다 새 판이다(설정 판 {version}, 코드 판 {VERSION}). 코드를 새로 받는다")
    need = [k for k, since in REQUIRED_SINCE.items() if version >= since and given.get(k) in (None, "")]
    if need:
        raise bad(f"판 {version}부터 반드시 적는 칸이 비었다: {', '.join(need)}. 예: {need[0]}: \"<값>\"")
    out = DEFAULTS | {k: v for k, v in given.items() if v is not None} | {"settings_version": version}
    wrong = [k for k, v in out.items() if k != "settings_version" and not isinstance(v, str)]
    if wrong:
        raise bad(f"글자여야 하는 칸: {', '.join(wrong)}(값을 따옴표로 감싼다)")
    for k in ("claude_model", "codex_model"):
        if not MODEL_RE.fullmatch(out[k]):
            raise bad(f"{k}가 모델 이름이 아니다: {out[k]!r}")
    for k in ("claude_command", "codex_command", "agy_command"):
        if k == "agy_command" and not out[k]:              # 빈 글 = 꺼짐(Path("")는 "."이 되므로 건너뛴다)
            continue
        cmd = Path(out[k]).expanduser()
        if not (COMMAND_RE.fullmatch(out[k]) or cmd.is_absolute()):
            raise bad(f"{k}는 명령 이름이나 절대 경로여야 한다: {out[k]!r}")
        out[k] = str(cmd)
    if out["codex_effort"] not in EFFORTS:
        raise bad(f"codex_effort는 {' | '.join(EFFORTS)} 중 하나여야 한다: {out['codex_effort']!r}")
    written = []
    for k, name in PLACES.items():
        text = out[k].strip()
        if not text:
            out[k] = library / name
            continue
        p = Path(text).expanduser()
        if not p.is_absolute() or not p.is_dir():
            raise bad(f"{k}는 이미 있는 폴더의 절대 경로여야 한다(~ 허용): {out[k]!r}. 폴더를 먼저 만들거나, 비워 두면({k}: \"\") {library / name}")
        if paper_os.is_link(p):
            raise bad(f"{k}가 링크(바로 가기 폴더·정션)라 쓰지 않는다: {out[k]!r}. 링크가 가리키는 진짜 폴더의 경로를 적는다")
        if k == "results_dir" and not (p / "runs").is_dir():                 # 결과 노트는 <results_dir>/runs/에 쌓인다
            raise bad(f"results_dir 안에 runs 폴더가 없다: {p / 'runs'}. 결과 노트 폴더가 맞으면 그 안에 runs 폴더를 만든다")
        written.append(str(p))
        out[k] = p.resolve()
    out["written"] = tuple(written)
    for k in PLACES:
        if not repo_place_ok(out[k], repo):
            raise bad(f"{k}가 설치 폴더 안의 일반 폴더다: {out[k]}. 기록이 git에 들어가지 않게 설치 폴더 밖이나 "
                      f"{' · '.join(str(repo / n) for n in IN_REPO)} 안으로 정한다")
    for i, a in enumerate(WRITES):
        for b in WRITES[i + 1:]:
            if out[a].is_relative_to(out[b]) or out[b].is_relative_to(out[a]):
                raise bad(f"{a}와 {b}가 같거나 한쪽이 다른 쪽 안에 있다({out[a]}, {out[b]}). 기록이 섞이지 않게 서로 다른 폴더로 정한다")
    unset = [k for v in range(version + 1, VERSION + 1) for k in ADDED[v] if k != "settings_version" and k not in given]
    places, others = [k for k in unset if k in PLACES], [k for k in unset if k not in PLACES]
    out["notice"] = (f"설정 판 {version}(코드 판 {VERSION}): " + (f"새 칸 {'·'.join(places)}는 비어 있어 기본 자리를 쓴다. " if places else "")
                     + (f"새 칸 {'·'.join(others)}는 비어 있어 기본값(꺼짐)을 쓴다. " if others else "")
                     + f"맞으면 settings.yaml 맨 위에 settings_version: {VERSION} 을 더한다") if version < VERSION else ""
    return out
