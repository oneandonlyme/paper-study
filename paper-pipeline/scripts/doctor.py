"""설치·실행 환경 점검(./paper-run doctor). 모델을 부르지 않는다.

CLI(claude 필수, codex 선택)마다 다음만 실행한다(각 20초 제한, 셸 없이, 입력 없음):
  <명령> --version                       판. 시험한 판(TESTED)보다 낮으면 경고
  claude auth status / codex login status 로그인(종료 코드 0이면 로그인됨)
  claude --help / codex exec --help       실행기가 쓰는 옵션(CLAUDE_OPTIONS·CODEX_OPTIONS)이 모두 있는지. 빠지면 그 CLI를 쓰는 기능이 실패한다
                                          --effort(설정 화면에서 강도를 고른 줄만 씀)는 없으면 경고만(CLAUDE_OPTIONAL)
그 밖에: 설정 판·위치 칸(paper_paths.summary), 설정 화면의 모델·강도 파일(고른 줄·경고, 환경변수 CLAUDE_CODE_EFFORT_LEVEL이 있으면 경고), 선택 기능(주간·수집·Notion)이 켜졌는지, <자료 폴더>/config/.env에 아는 키가 있는지(이름만, 값은 읽어 보이지 않는다).
결과: 사람이 읽는 줄(--json이면 JSON 하나). 종료 코드 0 = Claude를 쓸 수 있음, 1 = 고칠 것이 있음(Codex 문제는 경고만).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

from common import SETTINGS, config_file, paper_os
import paper_models
import paper_paths

TESTED = {"claude": (2, 1, 333), "codex": (0, 172, 0)}     # 이 판으로 시험했다(2026.12.02.)
CLAUDE_OPTIONS = ("-p", "--safe-mode", "--tools", "--strict-mcp-config", "--no-session-persistence", "--disable-slash-commands",
                  "--output-format", "--model", "--max-budget-usd")
CLAUDE_OPTIONAL = ("--effort",)                            # 강도를 고른 줄만 쓴다. 없으면 그 줄만 실패하므로 경고
EFFORT_ENV = "CLAUDE_CODE_EFFORT_LEVEL"                      # 있으면 --effort보다 먼저일 수 있다(Claude Code 문서 요약본, 미확인)
CODEX_OPTIONS = ("--ignore-user-config", "-m", "-c", "-s", "-C", "--skip-git-repo-check", "--ephemeral", "--output-schema", "-o", "--color", "--disable")
LOGIN = {"claude": ("auth", "status"), "codex": ("login", "status")}
HELP = {"claude": ("--help",), "codex": ("exec", "--help")}
OPTIONS = {"claude": CLAUDE_OPTIONS, "codex": CODEX_OPTIONS}
ENV_KEYS = ("NOTION_TOKEN", "KCI_API_KEY", "OPENALEX_API_KEY")
TIMEOUT = 20


def _run(argv):
    """→ (종료 코드, 표준 출력+오류 글). 실행하지 못하면 (None, 이유)."""
    try:
        r = subprocess.run(paper_os.command_argv(list(argv)), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=TIMEOUT)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return None, f"{type(e).__name__}: {e}"[:200]
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def has_option(help_text, opt):
    return re.search(rf"(?<![\w-]){re.escape(opt)}(?![\w-])", help_text) is not None


def check_cli(name, command):
    """CLI 하나 → {name, command, path, version, old, logged_in, missing_options, problems}. 모델을 부르지 않는다."""
    out = {"name": name, "command": command, "path": shutil.which(command), "version": None, "old": None, "logged_in": None,
           "missing_options": [], "problems": [], "warnings": []}
    if not out["path"]:
        out["problems"].append(f"{command}를 찾지 못함(설치하거나 settings.yaml의 {name}_command에 절대 경로를 적는다)")
        return out
    rc, text = _run([command, "--version"])
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    if rc != 0 or not m:
        out["problems"].append(f"{name} --version 실패({rc}): {(text or '').strip()[:120]}")
    else:
        got = tuple(int(x) for x in m.groups())
        out["version"], out["old"] = ".".join(m.groups()), got < TESTED[name]
        if out["old"]:
            out["problems"].append(f"{name} 판 {out['version']}이 시험한 판 {'.'.join(map(str, TESTED[name]))}보다 낮다(옵션이 달라 실패할 수 있다. 새 판으로 올린다)")
    rc, text = _run([command, *LOGIN[name]])
    out["logged_in"] = rc == 0 if rc is not None else None
    if not out["logged_in"]:
        out["problems"].append(f"{name}에 로그인돼 있지 않거나 확인하지 못함({rc}). 터미널에서 {name}를 실행해 로그인한다")
    rc, text = _run([command, *HELP[name]])
    if rc != 0:
        out["problems"].append(f"{name} {' '.join(HELP[name])} 실패({rc})")
    else:
        out["missing_options"] = [o for o in OPTIONS[name] if not has_option(text, o)]
        if out["missing_options"]:
            out["problems"].append(f"{name}에 실행기가 쓰는 옵션이 없다: {' '.join(out['missing_options'])} (판을 확인한다. 이 CLI를 쓰는 기능이 실패한다)")
        if name == "claude":
            out["warnings"] += [f"claude에 {o}가 없다. 설정 화면에서 Claude 강도를 고른 줄은 실패한다('기본'으로 두거나 새 판으로 올린다)"
                                for o in CLAUDE_OPTIONAL if not has_option(text, o)]
    if name == "claude" and os.environ.get(EFFORT_ENV):
        out["warnings"].append(f"환경변수 {EFFORT_ENV}가 있다. 설정 화면·--claude-effort의 강도보다 먼저 쓰일 수 있다(문서 요약본 근거, 미확인)")
    return out


def env_keys():
    """<자료 폴더>/config/.env에 값이 있는 아는 키 이름(값은 보이지 않는다). notion_sync.load_token과 같은 규칙(줄 앞 `KEY=`, 따옴표를 뗀 값이 비지 않음).
    파일이 없으면 [], 읽지 못하면 ["(읽지 못함: 이유)"]."""
    f = config_file(".env")
    try:
        lines = f.read_text(encoding="utf-8").splitlines() if f.is_file() else []
    except (OSError, ValueError) as e:
        return [f"(읽지 못함: {type(e).__name__})"]
    return [k for k in ENV_KEYS if any(ln.strip().startswith(f"{k}=") and ln.strip().split("=", 1)[1].strip().strip("\"'") for ln in lines)]


def features():
    """선택 기능이 켜졌는지(설정 파일이 있는지만 본다)."""
    cur = config_file("curriculum.yaml")
    notion = False
    if cur.is_file():
        import yaml
        try:
            notion = bool((yaml.safe_load(cur.read_text(encoding="utf-8")) or {}).get("notion"))
        except (OSError, ValueError, AttributeError, yaml.YAMLError) as e:
            notion = f"커리큘럼을 읽지 못함({type(e).__name__})"
    src = config_file("sources")
    keys = env_keys()
    if notion is True and any(k.startswith("(읽지 못함") for k in keys):
        notion = f".env를 {keys[0][1:-1]}"
    return {"weekly": cur.is_file(), "collect": src.is_dir() and any(src.glob("*.yaml")),
            "notion": notion if isinstance(notion, str) else (notion and "NOTION_TOKEN" in keys)}


def check(claude=None, codex=None):
    clis = [check_cli("claude", claude or SETTINGS["claude_command"]), check_cli("codex", codex or SETTINGS["codex_command"])]
    return {"ok": not clis[0]["problems"], "settings_version": SETTINGS["settings_version"], "notice": SETTINGS["notice"],
            "places": paper_paths.summary().split("\n")[0], "clis": clis, "features": features(), "env_keys": env_keys(),
            "model_prefs": model_prefs({c["name"]: c["path"] for c in clis})}


def model_prefs(paths=None):
    """설정 화면 파일(<web_dir>/settings/models.json): 고른 줄 이름·Codex를 고른 줄과 경고. 파일이 없으면 줄 없음(settings.yaml 값 그대로).
    paths({"claude"|"codex": 실행 파일|None}): 고른 엔진이 없으면 그 줄 이름과 함께 경고(그 줄만 cli_missing으로 멈춘다)."""
    prefs, warns = paper_models.read(paper_paths.MODEL_PREFS)
    engines = {k: paper_models.engine_of(prefs.get(k), k) for k in paper_models.FEATURES}
    why = paper_models.pair_problem(engines)
    missing = sorted(k for k, e in engines.items() if paths and not paths.get(e) and (prefs.get(k) or {}).get("engine"))
    return {"rows": sorted(k for k, v in prefs.items() if any(v.values())),
            "codex_rows": sorted(k for k, e in engines.items() if e == "codex" and (prefs.get(k) or {}).get("engine")),
            "warnings": warns + ([f"{why}: 이 파일로는 독해·튜터 검증을 부르기 전에 거절한다"] if why else [])
            + ([f"고른 엔진의 실행 파일이 없는 줄: {', '.join(missing)}(그 줄만 cli_missing으로 멈춘다)"] if missing else [])}


def show(res):
    lines = [f"설정 판 {res['settings_version']} · {res['places']}"] + ([f"주의: {res['notice']}"] if res["notice"] else [])
    for c in res["clis"]:
        head = f"{'Claude Code' if c['name'] == 'claude' else 'Codex(선택)'}: " + (f"{c['path']} 판 {c['version'] or '?'}" if c["path"] else "없음")
        lines.append(head + (f" · 로그인 {'됨' if c['logged_in'] else '안 됨'}" if c["path"] else ""))
        lines += [f"  {'문제' if c['name'] == 'claude' else '경고'}: {p}" for p in c["problems"]]
        lines += [f"  경고: {w}" for w in c.get("warnings", [])]
    f = res["features"]
    lines.append(f"선택 기능: 주간 학습 {'켜짐' if f['weekly'] else '꺼짐'} · 수집 {'켜짐' if f['collect'] else '꺼짐'} · Notion {'켜짐' if f['notion'] is True else '꺼짐'}"
                 + (f"({f['notion']})" if isinstance(f["notion"], str) else ""))
    lines.append(f".env 키: {', '.join(res['env_keys']) or '없음'}")
    mp = res.get("model_prefs") or {"rows": [], "warnings": []}
    lines.append("모델 설정 화면: " + (f"고른 줄 {', '.join(mp['rows'])}" if mp["rows"] else "고른 줄 없음(settings.yaml 값)")
                 + (f" · Codex를 고른 줄 {', '.join(mp['codex_rows'])}(비용 미확인 · 호출 수 상한만)" if mp.get("codex_rows") else ""))
    lines += [f"  경고: {w}" for w in mp["warnings"]]
    lines.append("점검 결과: " + ("Claude를 쓸 수 있다" if res["ok"] else "위 '문제'를 고친 뒤 다시 ./paper-run doctor"))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", action="store_true", help="JSON으로 출력")
    args = ap.parse_args(argv)
    res = check()
    print(json.dumps(res, ensure_ascii=False, indent=2) if args.json else show(res))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
