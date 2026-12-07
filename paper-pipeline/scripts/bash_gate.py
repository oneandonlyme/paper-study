"""Claude Code PreToolUse 훅(Bash 도구) — 무인 실행 게이트.

Orca 자동화는 권한 확인 생략 모드(permission_mode = bypassPermissions)로 Claude를 실행하므로 settings.json의 허용 목록이
적용되지 않고 차단 목록만 적용된다. 차단 목록으로는 "지정 명령 1개만"을 보장할 수 없어, 이 훅이 그 모드에서는 허용 목록(ALLOWED)에
맞는 명령만 통과시키고 나머지는 종료 코드 2로 막는다(stderr가 모델에 전달된다). 권한 확인이 있는 대화 세션(다른 permission_mode)은
막지 않는다. 판정은 cache/weekly/logs/gate.jsonl에 기록한다(명령은 300자까지).
허용하는 Python은 설치 폴더의 .venv/bin/python 하나다(글자 그대로. 경로에 공백·따옴표·한글 등이 있으면 shlex.quote 꼴로 친 것만).
같은 파일이라도 다른 경로(`..`·링크·상대 경로·옛 가상환경)로 친 명령은 막는다. Windows는 주간 학습이 멈추므로 받지 않는다.

설정: .claude/settings.json → hooks.PreToolUse[matcher "Bash"] → 이 스크립트. 입력은 stdin JSON(tool_input.command, permission_mode …).
"""
import datetime
import json
import re
import shlex
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = ROOT.parent / ".venv" / "bin" / "python"
_R = re.escape(shlex.quote(str(ROOT)))                  # 따옴표 없이 친 공백 경로는 셸이 나눠 다른 파일을 실행하므로 받지 않는다
_P = re.escape(shlex.quote(str(PY)))
ALLOWED = [
    re.compile(rf"^(?:cd {_R}/? && )?{_P} (?:{_R}/)?scripts/weekly_paper\.py (?:guide|prepare|status|precheck (?:guide|prepare))"
               rf"(?: --today \d{{4}}-\d{{2}}-\d{{2}})?$"),
    re.compile(r"^(?:ls(?: [A-Za-z0-9._/-]+)*|date(?: \+%Y-%m-%d)?)$"),   # 받는 글자만: zsh 글롭 한정자 *(e:…:) 등은 ls 전에 명령을 실행한다
]
ENFORCED_MODES = {"bypassPermissions"}


def decide(data):
    cmd = str(((data.get("tool_input") or {}).get("command") or "")).strip()
    mode = data.get("permission_mode")
    if mode not in ENFORCED_MODES:
        return "allow", "mode-not-enforced", cmd, mode
    if any(r.match(cmd) for r in ALLOWED):
        return "allow", "allowed-command", cmd, mode
    return "block", "not-in-allowlist", cmd, mode


def main():
    try:
        data = json.load(sys.stdin)
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}
    verdict, why, cmd, mode = decide(data)
    try:
        log = ROOT / "cache" / "weekly" / "logs" / "gate.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": datetime.datetime.now().isoformat(timespec="seconds"), "verdict": verdict, "why": why,
                                "permission_mode": mode, "command": cmd[:300], "keys": sorted(data.keys())}, ensure_ascii=False) + "\n")
    except OSError:
        pass
    if verdict == "block":
        print(f"bash_gate: 무인 실행(permission_mode={mode})에서는 지정 명령만 실행할 수 있다. 막힌 명령: {cmd[:200]}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
