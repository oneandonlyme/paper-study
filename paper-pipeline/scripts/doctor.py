"""설치·실행 환경 점검(./paper-run doctor). 모델을 부르지 않는 명령만 쓴다(agy 슬래시 명령이 턴이 되면 그 대화를 지우고 문제로 알린다).

CLI(claude 필수, codex 선택)마다 다음만 실행한다(각 20초 제한, 셸 없이, 입력 없음):
  <명령> --version                       판. 시험한 판(TESTED)보다 낮으면 경고
  claude auth status / codex login status 로그인(종료 코드 0이면 로그인됨)
  claude --help / codex exec --help       실행기가 쓰는 옵션(CLAUDE_OPTIONS·CODEX_OPTIONS)이 모두 있는지. 빠지면 그 CLI를 쓰는 기능이 실패한다
                                          --effort(설정 화면에서 강도를 고른 줄만 씀)는 없으면 경고만(CLAUDE_OPTIONAL)
agy(Gemini CLI, 선택·기본 꺼짐): settings.yaml의 agy_command가 비면 실행하지 않고 "꺼짐"만 보인다. 켜져 있으면 모두 자동 업데이트를 끄고
  (AGY_CLI_DISABLE_AUTO_UPDATE=true) 로그를 임시 폴더로 보내(--log-file, 하위 명령 앞) 빈 임시 폴더에서 쿼터를 쓰지 않게 만든 명령만 실행한다:
  --version(시험한 판과 다르면 경고), --help(실행기 옵션), models(로그인·Gemini 4 slug 9개), -p /permissions(우리 세션 설정의 거부 규칙 6개가
  유효한지), -p /hooks(임시 작업 폴더에 실행기와 같은 모든 도구 거부 훅을 써 두고, 그 두 훅이 쓴 그대로 실리는지 — 안 실리면 경고.
  그 밖의 켜진 훅 묶음 수·이름·동작 수, 명령 글은 보이지 않음), -p /config(크레딧 끔·strict·기본 모드·거부 규칙).
  Windows에서는 agy 엔진을 쓸 수 없어(훅 스크립트가 POSIX sh) 아무것도 실행하지 않고 문제(agy_unsupported_platform)로 보인다.
  세 출력 모두 1.5.25·1.5.30에서 확인한 꼴(agy_cli.slash_data: 바깥 7칸 + command{name, data}, 턴 흔적 없음)만 읽는다. 슬래시 명령 셋 다 우리 세션 설정(--settings)을 준다(턴이 되더라도 거부
  규칙이 걸리도록 했다. 실제 agy에서는 미확인. 훅은 hooks.json에서만 읽혀 세션 설정과 무관하다고 문서에 적혀 있다). 슬래시 명령이 모델 턴이 되면(판·설정이 바뀌는 등, agy_cli.turn_started)
  그 대화를 ID로 지우고(brain 폴더 포함) 문제로 남기며 나머지 슬래시 명령은 하지 않는다(턴은 많아야 1회).
  학습 사용(Interactions)은 계정 설정이라 확인할 수 없다(README).
그 밖에: 설정 판·위치 칸(paper_paths.summary), 설정 화면의 모델·강도 파일(고른 줄·경고, 환경변수 CLAUDE_CODE_EFFORT_LEVEL이 있으면 경고), 선택 기능(주간·수집·Notion)이 켜졌는지, <자료 폴더>/config/.env에 아는 키가 있는지(이름만, 값은 읽어 보이지 않는다).
결과: 사람이 읽는 줄(--json이면 JSON 하나). 종료 코드 0 = Claude를 쓸 수 있음, 1 = 고칠 것이 있음(Codex 문제는 경고만).
"""
import argparse
import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from common import SETTINGS, config_file, paper_os
import agy_cli
import paper_models
import paper_paths

TESTED = {"claude": (2, 1, 333), "codex": (0, 172, 0), "agy": agy_cli.TESTED}     # 이 판으로 시험했다(2026.12.02., agy 12.07. 문서 기준)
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


def _text(f):
    """임시 파일(또는 메모리 버퍼 bytearray)로 받은 출력 → 글(전의 text=True와 같게 utf-8·replace, 줄바꿈은 \n)."""
    if isinstance(f, bytearray):
        return bytes(f).decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")
    f.seek(0)
    return f.read().decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")


MEMORY_CAP = 1_048_576                                      # memory 수신 상한(실행기 /hooks의 받는 상한과 같다)


def _drain(stream, buf, seen):
    """파이프를 끝까지 읽어 buf(bytearray)에 MEMORY_CAP바이트까지만 덧붙이고, 받은 총 바이트 수를 seen[0]에 센다(_run3 memory 갈래의
    읽기 스레드). 넘는 것은 읽어 버리되 보관하지 않는다. 넘었는지는 부르는 쪽이 seen으로 보고 실패로 끝낸다."""
    with contextlib.suppress(OSError, ValueError):
        for b in iter(lambda: stream.read1(65536), b""):     # read1: 받은 만큼 곧바로(끝내기 전까지 받은 것을 남긴다)
            seen[0] += len(b)
            buf += b[:max(0, MEMORY_CAP - len(buf))]


def _run3(argv, env=None, cwd=None, partial=None, memory=False):
    """→ (종료 코드, 표준 출력, 표준 오류). 실행하지 못하거나 시간 초과면 종료 코드 None, 표준 오류 끝 줄이 이유다.
    출력은 임시 파일로 받아 시간 초과여도 그때까지 받은 것을 버리지 않는다(agy 슬래시 명령이 턴을 출력한 뒤 멈춰도 그 대화를 지우게).
    partial(dict, agy 슬래시만)을 주면 취소(KeyboardInterrupt 등)로 끝날 때도 하위 프로세스를 끝내고 기다린 뒤 받은 데까지를 out·err에
    담고 원래 예외를 다시 올린다(끝난 뒤라 이어서 부르는 agy 정리와 겹치지 않는다). env·cwd는 agy만 준다.
    임시 파일을 만들거나 읽지 못해도(디스크·권한·열린 파일 수) 실행하지 못한 것과 같이 (None, "", 이유)다. 취소는 그대로 올린다.
    memory(agy /hooks만): 출력을 임시 파일 없이 파이프로 메모리에만 받는다(전역 훅 명령 글이 디스크에 남지 않게). 자식은 자기 세션
    (프로세스 그룹)으로 띄운다. 순서: 읽기 스레드가 EOF에 닿기를 TIMEOUT까지 기다린 뒤 남은 시간 안에 자식을 회수한다. EOF에 닿지
    않았거나 회수가 시간 초과·취소면 회수하기 전에 그룹째 끝내고 회수한 뒤 읽기를 2초 더 기다린다(신호는 회수 전에만 — 회수한 뒤의
    PID·PGID는 다른 프로세스 것일 수 있다, Codex R3. 그래도 남으면(세션을 벗어난 자손) 더 신호를 보내지 않고 그 사실을 적는다).
    다음은 성공으로 보지 않는다(종료 코드 None, 표준 오류 끝 줄이 이유, 받은 데까지의 출력은 메모리에서 그대로 돌려줘 턴 정리에 쓴다):
    stdout·stderr 어느 쪽이든 MEMORY_CAP을 넘음, 자식이 끝난 뒤에도 자손이 파이프를 쥠, 시간 초과."""
    with contextlib.ExitStack() as files:                     # 두 번째 파일이 실패해도 첫 파일은 닫힌다
        try:
            fo, fe = (subprocess.PIPE, subprocess.PIPE) if memory else \
                (files.enter_context(tempfile.TemporaryFile()), files.enter_context(tempfile.TemporaryFile()))
            group = memory and os.name != "nt"               # 자손까지 그룹째 끝낼 수 있게(agy는 Windows에서 부르지 않는다)
            p = subprocess.Popen(paper_os.command_argv(list(argv)), stdin=subprocess.DEVNULL, stdout=fo, stderr=fe, env=env, cwd=cwd,
                                 start_new_session=group)
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            return None, "", f"{type(e).__name__}: {e}"[:200]

        def stop():
            """회수 전에만 끝낸다: memory면 그룹째(자손 포함), 아니면 자식만. → 끝내지 못한 이유 글(빈 글 = 보냄·이미 없음)."""
            if group and p.returncode is not None:            # 회수한 뒤의 숫자 ID는 소유를 보장할 수 없다(Codex R3. p.kill은 Popen이 먼저 poll한다)
                return ", 회수 뒤라 그룹에 신호를 보내지 않음"
            try:
                if group:
                    os.killpg(p.pid, signal.SIGKILL)
                else:
                    p.kill()
            except ProcessLookupError:                        # 이미 아무도 없다
                pass
            except OSError as e:
                p.kill()
                return f", 그룹을 끝내지 못함({type(e).__name__})"
            return ""

        def joined(sec):
            """memory: 읽기 스레드 둘이 sec초 안에 EOF에 닿았는가(Ctrl+C로 끊긴다)."""
            end = time.monotonic() + sec
            for r in readers:
                r.join(max(0.0, end - time.monotonic()))
            return not any(r.is_alive() for r in readers)
        if memory:                                            # 아래는 받은 버퍼를 임시 파일 자리처럼 읽는다(_text)
            fo, fe, seen = bytearray(), bytearray(), ([0], [0])
            readers = [threading.Thread(target=_drain, args=(s, b, n), daemon=True) for s, b, n in ((p.stdout, fo, seen[0]), (p.stderr, fe, seen[1]))]
            for r in readers:
                r.start()
            files.callback(lambda: [s.close() for r, s in zip(readers, (p.stdout, p.stderr)) if not r.is_alive()])   # 다 읽은 파이프만 닫는다
        try:
            if not memory:
                rc = p.wait(timeout=TIMEOUT)
            else:                                             # EOF 먼저, 회수는 그다음(EOF는 보통 자식 종료와 함께 온다)
                end = time.monotonic() + TIMEOUT
                if not joined(TIMEOUT):
                    raise subprocess.TimeoutExpired(p.args, TIMEOUT)
                rc = p.wait(timeout=max(0.0, end - time.monotonic()))
        except BaseException as e:                            # 시간 초과·취소: 회수 전에 끝내고 회수한 뒤 받은 데까지 읽는다
            note, code = "", None
            try:
                note = stop()
                code = p.wait()
            finally:                                          # 끝내는 중 다시 취소돼도 받은 출력은 남긴다
                try:
                    if memory and not joined(2):              # 회수 뒤라 더는 신호를 보내지 않는다(실패로 남긴다)
                        note += ", 그래도 닫히지 않아 읽기 스레드가 남음"
                finally:
                    if partial is not None:
                        with contextlib.suppress(OSError):    # 읽기 실패가 취소를 덮지 않게(받은 출력 없음으로 정리)
                            partial["out"], partial["err"] = _text(fo), _text(fe)
            if not isinstance(e, subprocess.TimeoutExpired):
                raise
            if memory and code != -signal.SIGKILL:            # 신호 전에 스스로 끝났는데 자손이 파이프를 쥐고 있었다
                why = f"\n출력 파이프가 닫히지 않음(자식이 끝난 뒤에도 자손이 쥐고 있어 그 프로세스 그룹을 끝냄{note})"
            else:                                             # 덧붙은 사유는 끝 줄로(slash()가 끝 줄 160자만 보인다)
                why = "\n" + f"{type(e).__name__}: {e}"[:200] + (f"\n시간 초과({type(e).__name__}); {note[2:]}" if note else "")
            rc = None
        else:
            why = ""
        if memory and (seen[0][0] > MEMORY_CAP or seen[1][0] > MEMORY_CAP):   # 성공으로 보지 않는다(받은 데까지는 메모리에서 그대로)
            rc, why = None, f"{why}\n출력이 1 MiB를 넘음(stdout {seen[0][0]}바이트, stderr {seen[1][0]}바이트)"
        try:
            return rc, _text(fo), _text(fe) + why
        except OSError as e:                                  # 받은 출력을 읽지 못함
            return None, "", f"{type(e).__name__}: {e}"[:200]


def _run(argv, env=None, cwd=None, out_only=False):
    """→ (종료 코드, 표준 출력+오류 글 — out_only면 표준 출력만). 실행하지 못하거나 시간 초과면 (None, 이유)."""
    rc, out, err = _run3(argv, env, cwd)
    return (rc, err.rsplit("\n", 1)[-1]) if rc is None else (rc, out + ("" if out_only else err))


AGY_SLUGS = tuple(f"{m}-{e}" for m in paper_models.AGY for e in paper_models.lists("explain", "agy")["efforts"])


def check_agy(command):
    """agy(선택, 기본 꺼짐) → {name, command, off, path, version, logged_in, missing_options, models_missing, hooks, hook_names, problems,
    warnings}. hooks는 켜진(enabled true) 훅 묶음 수(모르는 꼴이면 None), hook_names는 그 이름과 동작 수(명령 글은 담지 않는다).
    꺼져 있으면 아무것도 실행하지 않는다. 모델을 부르지 않게 만들었다(쿼터 0인 명령만, 계획서 11.2). 그래도 슬래시 명령이 모델 턴이
    되면 그 대화를 지우고 문제로 남긴 뒤 나머지 슬래시 명령은 하지 않는다. 슬래시 명령 중 취소(Ctrl+C)면 받은 출력의 바깥 UUID만
    지우고(없으면 그 사유) stderr로 알린 뒤 원래 취소를 다시 올린다. 정리 중 다시 취소하면 정리를 멈추고 원래 취소를 올린다."""
    out = {"name": "agy", "command": command, "off": not command, "path": shutil.which(command) if command else None, "version": None,
           "logged_in": None, "missing_options": [], "models_missing": [], "hooks": None, "hook_names": [], "our_hooks": None,
           "unsupported": None, "problems": [], "warnings": []}
    if out["off"]:
        return out
    unsupported = paper_models.platform_problem({"agy": "agy"})
    if unsupported:                                           # 실행기도 모델을 부르기 전에 거절한다. 아무것도 실행하지 않는다
        out["unsupported"] = paper_models.UNSUPPORTED
        out["problems"].append(f"{unsupported}(agy 줄은 모델을 부르기 전에 거절한다. 끄려면 settings.yaml의 agy_command를 비운다)")
        return out
    if not out["path"]:
        out["problems"].append(f"{command}를 찾지 못함(설치하거나 settings.yaml의 agy_command에 절대 경로를 적는다. 끄려면 비운다)")
        return out
    env = agy_cli.env()
    with tempfile.TemporaryDirectory(prefix="paper-agy-doctor-") as t:
        paper_os.trust(t)
        t = os.path.realpath(t)                               # 실행기(call_agy)와 같이 실제 경로로(훅 명령·/hooks 출처 비교)
        inside = agy_cli.git_dir(t)
        if inside:                                            # 실행기도 이 상태면 부르기 전에 멈춘다(call_agy와 같은 검사)
            out["problems"].append(f"시스템 임시 폴더가 git 저장소 안이다({inside}). TMPDIR·TEMP를 git 밖으로 바꾼다(agy 줄은 모델을 부르기 전에 멈춘다)")
            return out
        work, sfile = Path(t) / "work", Path(t) / "agy-settings.json"
        work.mkdir()
        paper_os.write_text(sfile, agy_cli.settings_json())
        try:                                                  # 실행기와 같은 훅 파일(모든 도구 거부·표식). 모델을 부르지 않으니 돌지는 않는다
            hook_files = agy_cli.hook_files(work)
        except ValueError as e:
            hook_files = None
            out["warnings"].append(f"[hook_path_unsafe] 임시 폴더 경로에 훅 명령에 넣을 수 없는 글자가 있다({str(e)[:120]}). TMPDIR을 바꾼다"
                                   "(agy 줄은 모델을 부르기 전에 멈춘다)")
        for rel, body in (hook_files or {}).items():
            (work / rel).parent.mkdir(exist_ok=True)
            paper_os.write_text(work / rel, body)
            if rel.endswith(".sh"):
                os.chmod(work / rel, 0o755)
        lf, turned = Path(t) / "agy-doctor.log", []
        run = lambda *a: _run([command, "--log-file", str(lf), *a], env, work)        # noqa: E731

        def slash(name, *extra):
            """-p /<name> 1회 → (종료 코드, 표준 출력, 표준 오류). 모델 턴이 됐거나 끝나지 않았거나(시간 초과·실행 실패) 앞 명령이
            그랬으면 (None, "", ""): 턴이면 받은 출력(시간 초과 전까지 포함)의 바깥 UUID로 그 대화를 지우고 문제로 남긴다."""
            if turned:
                return None, "", ""
            got = {}
            try:
                rc, so, se = _run3([command, "--log-file", str(lf), "-p", f"/{name}", *extra, "--output-format", "json"], env, work, got,
                                   memory=name == "hooks")    # /hooks의 response에는 전역 훅 명령 글이 있다(임시 파일에도 쓰지 않는다)
            except BaseException as first:                    # 취소: 받은 데까지 보고 턴이면 그 대화만 지운 뒤 원래 취소를 다시 올린다
                turned.append(name)
                try:
                    turn = agy_cli.turn_started(got.get("out", ""))
                    if turn and turn[0]:
                        c = agy_cli.clean(command, turn[0], Path(t) / "agy-clean.log", lambda argv: _run(argv, env, work))
                        what = f"모델 턴({turn[1]}) — {agy_cli.clean_note(c)}"
                    else:
                        what = f"정리 안 함: {'턴 흔적에 대화 ID가 없음' if turn else '받은 출력에 바깥 대화 ID가 없음'}"
                    print(f"agy doctor: -p /{name} 중 취소({type(first).__name__}). {what}. 나머지 슬래시 명령은 하지 않았다", file=sys.stderr)
                except BaseException as e:                    # 정리 중 두 번째 취소·실패: 정리를 멈추고 원래 취소를 올린다
                    print(f"agy doctor: -p /{name} 중 취소 뒤 정리를 멈춤({type(e).__name__}). 대화가 남았을 수 있다", file=sys.stderr)
                raise
            turn = agy_cli.turn_started(so)
            if not turn and rc is not None:
                return rc, so, se
            turned.append(name)
            why = f" 원래 사유: {se.strip().rsplit(chr(10), 1)[-1][:160]}." if rc is None else ""
            if turn:
                c = agy_cli.clean(command, turn[0], Path(t) / "agy-clean.log", lambda argv: _run(argv, env, work))
                head = f"agy -p /{name}이 슬래시 명령으로 처리되지 않고 모델 턴이 됨({turn[1]}) — {agy_cli.clean_note(c)}."
            else:
                head = f"agy -p /{name}이 정상으로 끝나지 않음(턴이 됐을 수 있으나 받은 출력에 대화 ID가 없어 지우지 않음)."
            out["problems"].append(f"{head}{why} 나머지 슬래시 명령은 하지 않았다(agy 판·설정을 확인한다. 이 상태면 agy 줄은 사전 확인에서 멈춘다)")
            return None, "", ""
        rc, text = run("--version")
        m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
        if rc != 0 or not m:
            out["problems"].append(f"agy --version 실패({rc}): {(text or '').strip()[:120]}")
        else:
            out["version"] = ".".join(m.groups())
            if tuple(int(x) for x in m.groups()) != TESTED["agy"]:
                out["warnings"].append(f"agy 판 {out['version']}이 시험한 판 {'.'.join(map(str, TESTED['agy']))}과 다르다(출력 꼴이 바뀌면 "
                                       "감사가 실패로 멈춘다. 실행은 막지 않는다)")
        rc, text = run("--help")
        out["missing_options"] = [o for o in agy_cli.OPTIONS if not has_option(text or "", o)] if rc == 0 else list(agy_cli.OPTIONS)
        if out["missing_options"]:
            out["problems"].append(f"agy에 실행기가 쓰는 옵션이 없다({rc}): {' '.join(out['missing_options'])}")
        rc, text = run("models")
        out["logged_in"] = rc == 0
        if rc != 0:
            out["problems"].append(f"agy models 실패({rc}): 로그인돼 있지 않거나 확인하지 못함. 터미널에서 agy를 한 번 실행해 로그인한다")
        else:
            out["models_missing"] = [x for x in AGY_SLUGS if x not in (text or "")]
            if out["models_missing"]:
                out["warnings"].append(f"이 계정의 agy models에 없는 모델: {', '.join(out['models_missing'])}(그 모델을 고른 줄은 "
                                       "model_unavailable로 멈춘다. 설정 화면에서 다른 모델로)")
        rc, so, se = slash("permissions", "--settings", str(sfile))
        text = so + se                                         # stderr도 붙여 읽는다: 무시·경고 줄이 있으면 JSON이 아니어서 실패
        try:
            found, why = (agy_cli.deny_rules(text), "") if rc == 0 else (None, "")
        except (ValueError, RecursionError) as e:
            found, why = None, f": {str(e)[:120]}" if str(e) else ""
        miss = [r for r in agy_cli.DENY if found is None or r not in found]
        if miss:
            out["problems"].append(f"agy /permissions로 거부 규칙 6개가 유효한지 확인하지 못함({rc}, {'꼴을 알아보지 못함' + why if found is None else miss})."
                                   " 이 상태면 agy 줄은 모델을 부르기 전에 멈춘다")
        rc, text, _ = slash("hooks", "--settings", str(sfile))   # 사용자 설정이 슬래시 명령을 꺼도 거부 규칙 없이 턴이 되지 않게
        hooks = _slash_part(rc, text, "hooks", "hooks", list)
        if hook_files is not None and hooks is not None:
            mine, _ = agy_cli.hooks_problem({"hooks": hooks}, work)
            out["our_hooks"] = "실림" if not mine else "; ".join(mine)[:300]
            if mine:
                out["warnings"].append(f"모든 도구 거부 훅이 /hooks에 쓴 그대로 실리지 않음({out['our_hooks']}). 이 상태면 agy 줄은 사전 확인에서 "
                                       "멈춘다(agy 판·사용자 설정·신뢰 설정을 확인한다)")
        elif hook_files is not None:
            out["warnings"].append("모든 도구 거부 훅이 /hooks에 실리는지 확인하지 못함(/hooks 꼴을 알아보지 못했거나 앞 명령이 멈춤)")
        ours = tuple(agy_cli.hooks_expected(work))
        hooks = None if hooks is None else [h for h in hooks if not (isinstance(h, dict) and any(h.get("name") == n for n in ours))]
        if hooks is not None and all(isinstance(h, dict) and isinstance(h.get("enabled"), bool) for h in hooks):
            on = [h for h in hooks if h["enabled"] is True]
            out["hooks"] = len(on)
            out["hook_names"] = [f"{''.join(c for c in h['name'] if c.isprintable())[:40] if isinstance(h.get('name'), str) else '이름 없음'}, 동작 "
                                 f"{len(h['actions']) if isinstance(h.get('actions'), list) else '?'}개" for h in on]
        out["warnings"].append("켜진 훅: " + ("확인하지 못함" if out["hooks"] is None else
                                              f"{out['hooks']}개" + (f"({'; '.join(out['hook_names'])})" if out["hook_names"] else ""))
                               + "(전역 훅은 agy 호출마다 실행된다. 명령 내용은 보이지 않는다)")
        rc, text, _ = slash("config", "--settings", str(sfile))
        cfg = _slash_part(rc, text, "config", "config", dict)
        if cfg is None:
            out["warnings"].append(f"agy /config 꼴을 알아보지 못해 세션 설정(useG1Credits false·strict·기본 모드·거부 규칙)을 확인하지 못함({rc})")
        else:
            perms = cfg.get("permissions")
            deny = perms.get("deny") if isinstance(perms, dict) else None
            for key, ok, want in (("useG1Credits", cfg.get("useG1Credits") is False, "false(AI 크레딧 끔)"),
                                  ("toolPermission", cfg.get("toolPermission") == "strict", '"strict"'),
                                  ("agentMode", cfg.get("agentMode") == "", '""(기본 모드)'),
                                  ("permissions.deny", isinstance(deny, list) and all(isinstance(r, str) for r in deny)
                                   and sorted(deny) == sorted(agy_cli.DENY), "우리 거부 규칙 6개")):
                if not ok:
                    out["warnings"].append(f"agy /config의 {key}가 {want}이 아니다(세션 설정이 유효 설정에 실리지 않았을 수 있다)")
    out["warnings"].append("학습 사용(Interactions)은 계정 설정이라 프로그램이 확인할 수 없다(README 'agy(Gemini)')")
    return out


def _slash_part(rc, text, name, key, kind):
    """슬래시 명령 출력(agy_cli.slash_data 꼴) → command.data[key](kind 타입) 또는 None(rc가 0이 아니거나 모르는 꼴·턴 흔적)."""
    try:
        part = agy_cli.slash_data(text, name).get(key) if rc == 0 else None
    except (ValueError, RecursionError):
        return None
    return part if isinstance(part, kind) else None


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


def check(claude=None, codex=None, agy=None):
    clis = [check_cli("claude", claude or SETTINGS["claude_command"]), check_cli("codex", codex or SETTINGS["codex_command"])]
    a = check_agy(SETTINGS["agy_command"] if agy is None else agy)
    return {"ok": not clis[0]["problems"], "settings_version": SETTINGS["settings_version"], "notice": SETTINGS["notice"],
            "places": paper_paths.summary().split("\n")[0], "clis": clis, "agy": a, "features": features(), "env_keys": env_keys(),
            "model_prefs": model_prefs({c["name"]: c["path"] for c in clis} | {"agy": a["path"]})}


def model_prefs(paths=None):
    """설정 화면 파일(<web_dir>/settings/models.json): 고른 줄 이름·Codex를 고른 줄과 경고. 파일이 없으면 줄 없음(settings.yaml 값 그대로).
    paths({"claude"|"codex": 실행 파일|None}): 고른 엔진이 없으면 그 줄 이름과 함께 경고(그 줄만 cli_missing으로 멈춘다)."""
    prefs, warns = paper_models.read(paper_paths.MODEL_PREFS)
    engines = {k: paper_models.engine_of(prefs.get(k), k) for k in paper_models.FEATURES}
    why = paper_models.pair_problem(engines)
    missing = sorted(k for k, e in engines.items() if paths and not paths.get(e) and (prefs.get(k) or {}).get("engine") and e != "agy")
    agy_off = sorted(k for k, e in engines.items() if e == "agy" and not SETTINGS["agy_command"])
    agy_gone = sorted(k for k, e in engines.items() if e == "agy" and SETTINGS["agy_command"] and paths and not paths.get("agy"))
    unsupported = paper_models.platform_problem(engines)
    return {"rows": sorted(k for k, v in prefs.items() if any(v.values())),
            "codex_rows": sorted(k for k, e in engines.items() if e == "codex" and (prefs.get(k) or {}).get("engine")),
            "warnings": warns + ([f"{why}: 이 파일로는 독해·튜터 검증을 부르기 전에 거절한다"] if why else [])
            + ([f"고른 엔진의 실행 파일이 없는 줄: {', '.join(missing + agy_gone)}(그 줄만 cli_missing으로 멈춘다)"] if missing or agy_gone else [])
            + ([f"agy를 고른 줄 {', '.join(agy_off)}이 있으나 agy가 꺼져 있다(settings.yaml agy_command). 그 줄은 모델을 부르기 전에 거절한다"]
               if agy_off else [])
            + ([f"{unsupported}: 이 파일의 agy 줄은 모델을 부르기 전에 거절한다"] if unsupported else []),
            **({"agy_rows": sorted(k for k, e in engines.items() if e == "agy")} if any(e == "agy" for e in engines.values()) else {})}


def show(res):
    lines = [f"설정 판 {res['settings_version']} · {res['places']}"] + ([f"주의: {res['notice']}"] if res["notice"] else [])
    for c in res["clis"]:
        head = f"{'Claude Code' if c['name'] == 'claude' else 'Codex(선택)'}: " + (f"{c['path']} 판 {c['version'] or '?'}" if c["path"] else "없음")
        lines.append(head + (f" · 로그인 {'됨' if c['logged_in'] else '안 됨'}" if c["path"] else ""))
        lines += [f"  {'문제' if c['name'] == 'claude' else '경고'}: {p}" for p in c["problems"]]
        lines += [f"  경고: {w}" for w in c.get("warnings", [])]
    a = res.get("agy") or {"off": True}
    if a["off"]:
        lines.append("Gemini(agy, 선택): 꺼짐(settings.yaml agy_command 비어 있음. 학습 사용을 끈 뒤 켠다)")
    elif a.get("unsupported"):
        lines.append(f"Gemini(agy, 선택): Windows 미지원({a['unsupported']}, 도구를 막는 훅 스크립트가 POSIX sh)")
        lines += [f"  경고: {p}" for p in a["problems"]]
    else:
        lines.append(f"Gemini(agy, 선택): " + (f"{a['path']} 판 {a['version'] or '?'} · 로그인 {'됨' if a['logged_in'] else '안 됨'}" if a["path"] else "없음"))
        lines += [f"  경고: {p}" for p in a["problems"] + a["warnings"]]
    f = res["features"]
    lines.append(f"선택 기능: 주간 학습 {'켜짐' if f['weekly'] else '꺼짐'} · 수집 {'켜짐' if f['collect'] else '꺼짐'} · Notion {'켜짐' if f['notion'] is True else '꺼짐'}"
                 + (f"({f['notion']})" if isinstance(f["notion"], str) else ""))
    lines.append(f".env 키: {', '.join(res['env_keys']) or '없음'}")
    mp = res.get("model_prefs") or {"rows": [], "warnings": []}
    lines.append("모델 설정 화면: " + (f"고른 줄 {', '.join(mp['rows'])}" if mp["rows"] else "고른 줄 없음(settings.yaml 값)")
                 + (f" · Codex를 고른 줄 {', '.join(mp['codex_rows'])}(비용 미확인 · 호출 수 상한만)" if mp.get("codex_rows") else "")
                 + (f" · agy를 고른 줄 {', '.join(mp['agy_rows'])}(비용 미확인 · 호출 수 상한만, 거부 규칙·감사)" if mp.get("agy_rows") else ""))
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
