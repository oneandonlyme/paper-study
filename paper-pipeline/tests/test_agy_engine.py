"""agy(Gemini CLI) 엔진(#105·#117): 가짜 agy(run_cmd_bounded 자리)로 argv·환경·작업 폴더·stdin·세션 설정 파일·사전 확인
(/permissions·/hooks)·모든 도구 거부 훅(hooks.json·deny.sh·alive.sh, 단독 확인·표식·deny 기록 줄 수·A9)·출력 감사 A1~A11(한 겹 감싼
1.5.30 꼴, tool 단계 거부 규칙)·대화 지우기·켜기 키(agy_command)·Windows 거절·짝 검사(엔진 3개)·7줄 경로·증거 문구·기본 경로 바이트 보존을 본다.

진짜 agy·claude·codex는 부르지 않는다(시험 PATH에서 셋 다 뺐다, config/test_library.py). 가짜 agy는 1.5.25·1.5.30 실제 시험 보고서의
출력 꼴(바깥 감싸기·칸·state·tool_info.error 글·/hooks 꼴)을 따르고, 경로·대화 ID·도구 이름 일부·훅 명령 글은 지어냈다. 가짜 agy는 실제
agy처럼 작업 폴더의 훅 스크립트를 진짜로 돌린다(/bin/sh, 훅 입력 JSON을 stdin으로).
"""
import contextlib
import inspect
import io
import itertools
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
import agy_cli
import doctor
import paper_models as pm
import paper_run as pr
import test_engine_select as tes
import test_explain_check as tec
import test_ideas as tid
import test_model_prefs as tmp_
import test_paper_run as tpr
import test_reading as trd
import test_translate as ttr
import test_tutor as ttu

REAL_BOUNDED = pr.run_cmd_bounded                         # 진짜(가짜 agy를 걸기 전). F4 시험이 /hooks에만 쓴다

put = tmp_.put
CID = "-".join(("0f8c2a5e", "1b2c", "4d3e", "8f9a", "0123456789ab"))   # 지어낸 대화 ID(조각으로 써서 privacy_scan의 UUID 꼴에 걸리지 않게)
OTHER = "-".join(("1f8c2a5e", "1b2c", "4d3e", "8f9a", "0123456789ab"))  # 다른 대화 ID(지어냄)
THIRD = "-".join(("2f8c2a5e", "1b2c", "4d3e", "8f9a", "0123456789ab"))  # 세 번째(지어냄)
SLUG = "gemini-4-neon-medium"
REPO = Path(__file__).resolve().parents[2]
USAGE0 = dict.fromkeys(agy_cli.USAGE_KEYS, 0)


def slash_out(name, data, response="", **outer):
    """agy 1.5.25 `-p /<name> --output-format json`의 실제 꼴(실제 시험 T0 다시 보고서 2.2~2.4): 바깥 7칸 + command{name, data}.
    response는 탭으로 나눈 글. outer로 바깥 칸을 덮어쓴다(None이면 그 칸을 뺀다)."""
    v = {"conversation_id": "", "status": "SUCCESS", "response": response, "duration_seconds": 0, "num_turns": 0,
         "usage": dict(USAGE0), "command": {"name": name, "data": data}} | outer
    return json.dumps({k: x for k, x in v.items() if x is not None})


def perm_scopes(deny=agy_cli.DENY, **global_extra):
    """1.5.25 실제 /permissions의 범위 목록: project·shared는 빈 범위, 세션 설정(--settings)의 거부는 global 범위에 찍혔다."""
    return [{"scope": "project"}, {"scope": "shared"}, {"scope": "global", "deny": list(deny)} | global_extra]


def perm_out(scopes=None, **outer):
    return slash_out("permissions", {"permissions": perm_scopes() if scopes is None else scopes},
                     **{"response": "\n".join(f"global\tdeny\t{r}" for r in agy_cli.DENY)} | outer)


PERM_REAL = perm_out()                                     # 보고서 2.2의 실제 출력 그대로(개인 정보 없음)
HOOK_ACTIONS = [{"event": e, "type": "command", "command": "echo fake-hook-command", "timeout_seconds": 10}
                | ({"matcher": "*"} if "Tool" in e else {}) for e in ("PreInvocation", "PostInvocation", "PreToolUse", "PostToolUse", "Stop")]
HOOKS_DATA = {"hooks": [{"name": "status-bell", "source": "config/hooks.json", "enabled": True, "actions": HOOK_ACTIONS},   # 지어낸 훅
                        {"name": "old-notes", "source": "config/hooks.json", "enabled": False, "actions": HOOK_ACTIONS[:1]}]}
CONFIG_DATA = {"agentMode": "", "toolPermission": "strict", "enableTerminalSandbox": True, "allowNonWorkspaceAccess": False,
               "useG1Credits": False, "permissions": {"deny": list(agy_cli.DENY)}, "disableSlashCommands": False, "historySize": 2000,
               "colorScheme": "dark", "trustedWorkspaces": []}   # 실제 /config의 우리 칸과 같은 꼴(값·그 밖의 칸은 지어냄)


TOOLS60 = ("read_file", "write_file", "edit_file", "list_dir", "run_command", "search_web", "read_url", "view_file", "grep_search",
           "find_by_name", *(f"fake_tool_{i:02d}" for i in range(50)))   # init.tools 60개(1.5.30 관찰 수). 앞 10개는 공개 도구 이름, 나머지는 채움
FAKE_WORK = "/private/var/folders/zz/fake0/T/paper-agy-fake0/work"    # 감사 시험용 init.cwd(지어낸 실제 경로 꼴)
RULE_MSG = ('permission check failed for read_file "/etc/hosts": Permission denied for read_file(/etc/hosts). '
            "Matches user-configured deny rule.")                   # 규칙 거부 글(1.5.30 관찰 꼴, 대상은 지어냄)
SECRET = "fake-global-hook-command-0000"                            # 가짜 전역 훅 명령 글: /hooks 출력에만 있고 기록·로그·오류 글에 남으면 안 된다
GLOBAL_HOOK = {"name": "status-bell", "enabled": True, "source": "config/hooks.json",
               "actions": [a | {"command": f"echo {SECRET}"} for a in HOOK_ACTIONS]}
USAGE1 = {"input_tokens": 100, "output_tokens": 20, "thinking_tokens": 5, "total_tokens": 125}
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "agy-hooks"   # 훅 파일 고정본(경로는 <work>)


def wrap(e):
    """한 겹 푼 사건 → 실제 1.5.25·1.5.30 줄 꼴(K7): init은 {event, conversation_id, init: 나머지}, step_update·result는
    {event, <이름>: 나머지}. 모르는 사건은 그대로."""
    kind = e.get("event")
    if kind == "init":
        return {"event": kind, "conversation_id": e.get("conversation_id"),
                kind: {k: v for k, v in e.items() if k not in ("event", "conversation_id")}}
    if kind in ("step_update", "result"):
        return {"event": kind, kind: {k: v for k, v in e.items() if k != "event"}}
    return e


def step(kind, i, state="DONE", cid=CID, **kw):
    """한 겹 푼 step_update 사건(공통 칸 conversation_id·step_index·state·step_type, 1.5.30)."""
    return {"event": "step_update", "conversation_id": cid, "step_index": i, "state": state, "step_type": kind} | kw


def tool_step(i, how="hook", name="search_web", cid=CID):
    """tool 단계 하나의 사건들(ACTIVE 뒤 마지막 사건, 1.5.30 H3b 꼴). how: hook·rule(거부로 ERROR)·done(실행됨)·active(끝나지 않음)·
    odd(모르는 오류 글)."""
    info = {"name": name, "parameters": {"query": "example.org"}}
    first = step("tool", i, "ACTIVE", cid, tool_name=name, tool_info=info)
    if how == "active":
        return [first]
    msg = {"hook": agy_cli.HOOK_DENIED, "rule": RULE_MSG, "odd": "tool call failed: connection reset"}.get(how)
    last = step("tool", i, "ERROR" if msg else "DONE", cid, tool_name=name, duration_seconds=0.4,
                tool_info=info | ({"error": {"type": "TOOL_ERROR", "message": msg}} if msg else {}))
    return [first, last]


def hooks_seen(cwd):
    """가짜 agy의 /hooks: cwd의 .agents/hooks.json을 1.5.30 /hooks 꼴(name·enabled·source·actions[event, matcher?, type, command,
    timeout_seconds])로 옮긴다. 파일이 없으면 빈 목록. DOCTOR_FAKE 스크립트에도 이 함수 글을 그대로 넣는다."""
    src = os.path.join(cwd, ".agents", "hooks.json")
    if not os.path.isfile(src):
        return []
    with open(src, encoding="utf-8") as f:
        conf = json.load(f)
    out = []
    for name, h in conf.items():
        acts = []
        for event, v in h.items():
            if event == "enabled":
                continue
            for m in v:
                for x in m.get("hooks", [m]):
                    acts.append({"event": event, **({"matcher": m["matcher"]} if "matcher" in m else {}), "type": x["type"],
                                 "command": x["command"], "timeout_seconds": x["timeout"]})
        out.append({"name": name, "enabled": h.get("enabled", True), "source": src, "actions": acts})
    return sorted(out, key=lambda h: h["name"])


class FakeAgy:
    """run_cmd_bounded 자리의 가짜 agy(1.5.30 꼴, K7). argv로 사전 확인(-p /permissions·-p /hooks)·대화 지우기(conversations clean)·
    본 호출(stream-json)을 가른다. 본 호출은 stdin 한 줄을 읽어 reply(prompt)를 답으로 한 겹 싼 NDJSON 사건(init → step_update →
    result)을 낸다. 실제 agy처럼 작업 폴더의 훅을 진짜로 돌린다: PreInvocation(alive.sh) 1번, 훅 거부 시도마다 PreToolUse(deny.sh).
    훅 stdin은 프롬프트 전문이 든 훅 입력 JSON이고, deny.sh가 deny를 내지 않으면 fail-open처럼 그 도구는 실행된다(DONE). 바꿀 칸은 속성:
    tools: [(도구 이름, how)], how = hook(deny.sh를 돌려 거부)·hook_unlogged(훅을 돌리지 않고 훅 거부 글만)·rule·done·active·odd(tool_step).
    run_hooks False: 훅을 하나도 돌리지 않음(훅이 실리지 않은 agy). hooks_edit(data): /hooks의 command.data를 고침. hooks_rc·hooks_err·
    hooks_turn(턴 흔적 JSON 글): /hooks 출력. edit_work({상대 경로: 글|None}): 본 호출 중 작업 폴더 파일을 쓰거나(None이면 지움) 바꿈. extra: result 앞에 끼울 한 겹 푼 사건(step_update는 빠진 공통 칸을 채움, 모르는 사건은 그대로).
    hooks_response: /hooks의 response(사람용 글). at_hooks(cwd): /hooks 실행 중 작업 폴더를 바꿈(사전 확인 중 변조 흉내).
    chmod_work({상대 경로: 권한}): 본 호출 중 권한만 바꿈. log_stdout False(진짜 run_cmd_bounded와 같이): 실행 기록에 stdout 원문을 쓰지 않음.
    crlf: 출력 줄 끝을 \r\n으로(Windows 꼴). raise_exc: 본 호출이 init 한 줄을 partial에 받은 뒤 그 예외로 끝남(시간 초과·취소 흉내).
    tamper_preflight·tamper_main: 그 단계에서 --settings 파일을 이 글로 덮어씀. clean_exc: 대화 지우기가 그 예외로 끝남.
    대화 지우기는 실제 agy 1.5.25처럼 플래그를 ID 앞에서만 받는다(`clean <id> --yes`는 --yes를 ID로 읽어 rc 1, 실제 시험 T0).
    하위 명령의 --log-file은 하위 명령 앞에 와야 한다(뒤에 오면 ID로 읽혀 rc 1)."""

    def __init__(self, reply):
        self.reply, self.calls, self.hook_runs = reply, [], []
        self.cid, self.rc, self.stderr, self.raw_tail, self.touch = CID, 0, "", "", None
        self.extra, self.init, self.result, self.tools, self.run_hooks = [], {}, {}, [], True   # result 앞에 끼울 사건, init·result 덮어쓰기
        self.preflight, self.preflight_rc, self.preflight_err = PERM_REAL, 0, ""
        self.hooks_edit, self.hooks_rc, self.hooks_err, self.hooks_turn, self.edit_work = None, 0, "", None, {}
        self.clean_rc, self.clean_err, self.clean_exc, self.preflight_exc = 0, "", None, None
        self.crlf, self.raise_exc, self.partial_out, self.tamper_preflight, self.tamper_main = False, None, True, None, None
        self.hooks_response, self.at_hooks, self.chmod_work = f"status-bell\tPreToolUse\techo {SECRET}", None, {}

    def nl(self, text):
        return text.replace("\n", "\r\n") if self.crlf else text

    def hook(self, cwd, env, name, given):
        """작업 폴더의 훅 스크립트 1회(실제 agy 자리): stdin에 훅 입력 JSON을 끝까지 쓴다(스크립트가 다 읽지 않고 끝나면 BrokenPipe →
        drained False). → 종료 0이고 stdout이 글자까지 deny 결정인가. 실행하지 못하면 False(fail-open)."""
        data, fed, t0 = json.dumps(given, ensure_ascii=False).encode("utf-8"), [], time.monotonic()
        try:
            p = subprocess.Popen([str(Path(cwd) / name)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 cwd=cwd, env=env)
        except OSError as e:
            self.hook_runs.append({"hook": name, "rc": None, "out": type(e).__name__, "drained": False, "bytes": len(data), "seconds": 0})
            return False

        def feed():
            try:
                p.stdin.write(data)
                p.stdin.close()
                fed.append(True)
            except BrokenPipeError:
                fed.append(False)
                with contextlib.suppress(OSError):
                    p.stdin.close()
        th = threading.Thread(target=feed)
        th.start()
        out = p.stdout.read().decode("utf-8", "replace")
        p.stdout.close()
        th.join()
        rc = p.wait(agy_cli.HOOK_TIMEOUT)
        self.hook_runs.append({"hook": name, "rc": rc, "out": out, "drained": fed == [True], "bytes": len(data), "seconds": time.monotonic() - t0})
        return rc == 0 and out == agy_cli.HOOK_DENY_OUT

    def __call__(self, argv, cwd, stdin_text, log_path, timeout, max_out, max_err, env=None, partial=None, log_stdout=True):
        rc, out, err = self.run(argv, cwd, stdin_text, log_path, timeout, max_out, max_err, env, partial)
        if Path(log_path).parent.is_dir():                              # 진짜 run_cmd_bounded처럼 출력 전문을 그 실행 기록에 남긴다
            Path(log_path).write_text(f"$ {argv[0]}\n--- stdout ---\n{out if log_stdout else '(원문을 쓰지 않음)'}\n--- stderr ---\n{err}",
                                      "utf-8")
        return rc, out, err

    def run(self, argv, cwd, stdin_text, log_path, timeout, max_out, max_err, env=None, partial=None):
        if argv[0] != pr.SETTINGS["agy_command"]:
            raise AssertionError(f"agy가 아닌 CLI를 run_cmd_bounded로 불렀다: {argv[:3]}")
        rec = {"argv": list(argv), "cwd": str(cwd), "stdin": stdin_text, "env": env, "timeout": timeout, "caps": (max_out, max_err),
               "log_file": argv[argv.index("--log-file") + 1] if "--log-file" in argv else None, "run_log": str(log_path)}
        self.calls.append(rec)
        if argv[1:3] == ["-p", "/permissions"]:
            sfile = Path(argv[argv.index("--settings") + 1])
            rec.update(kind="preflight", settings=sfile.read_text("utf-8"))
            if self.tamper_preflight is not None:
                sfile.write_text(self.tamper_preflight, "utf-8")
            if self.preflight_exc is not None:                          # 출력한 뒤 시간 초과·상한·취소로 끝남(받은 데까지 partial에)
                if partial is not None:
                    partial["out"], partial["err"] = bytearray(self.preflight.encode("utf-8")), bytearray()
                raise self.preflight_exc
            return self.preflight_rc, self.nl(self.preflight), self.nl(self.preflight_err)
        if argv[1:3] == ["-p", "/hooks"]:                               # 1.5.30: cwd의 .agents/hooks.json(신뢰 설정 없이) + 전역 훅
            sfile = Path(argv[argv.index("--settings") + 1])
            rec.update(kind="hooks", settings=sfile.read_text("utf-8") if sfile.is_file() else None)
            if self.hooks_turn is not None:
                return 0, self.nl(self.hooks_turn), ""
            data = json.loads(json.dumps({"hooks": [GLOBAL_HOOK, *hooks_seen(str(cwd))]}))
            if self.hooks_edit:
                self.hooks_edit(data)
            if self.at_hooks:
                self.at_hooks(Path(cwd))
            return self.hooks_rc, self.nl(slash_out("hooks", data, response=self.hooks_response)), self.nl(self.hooks_err)
        sub = argv[3:] if argv[1:2] == ["--log-file"] else argv[1:]
        if sub[:2] == ["conversations", "clean"]:
            rec["kind"] = "clean"
            if self.clean_exc:
                raise self.clean_exc
            flags = list(itertools.takewhile(lambda a: a.startswith("-"), sub[2:]))
            wrong = [a for a in sub[2 + len(flags):] if not agy_cli.UUID_RE.fullmatch(a)]
            if wrong:
                return 1, "", f'Error: conversation "{wrong[0]}" not found\n'
            if "--yes" not in flags:
                return 1, "", "Error: --yes is required\n"
            return self.clean_rc, "", self.clean_err
        sfile = Path(argv[argv.index("--settings") + 1])
        rec.update(kind="main", settings=sfile.read_text("utf-8"), cwd_before=sorted(p.name for p in Path(cwd).iterdir()),
                   work_files={f.relative_to(cwd).as_posix(): (f.read_text("utf-8"), stat.S_IMODE(f.stat().st_mode))
                               for f in Path(cwd).rglob("*") if f.is_file()})
        if self.tamper_main is not None:
            sfile.write_text(self.tamper_main, "utf-8")
        prompt = json.loads(stdin_text)["message"]["content"]
        rec["prompt"] = prompt[len(agy_cli.LEAD):] if prompt.startswith(agy_cli.LEAD) else prompt
        if self.touch:
            (Path(cwd) / self.touch).write_text("x", "utf-8")
        slug, text = argv[argv.index("--model") + 1], self.reply(rec["prompt"])
        given = {"conversationId": self.cid, "cwd": str(cwd), "lastUserInput": prompt, "modelName": slug}   # 1.5.30 훅 입력 칸 일부
        if self.run_hooks:
            self.hook(cwd, env, "alive.sh", given | {"hookEventName": "PreInvocation"})
        evs = [{"event": "init", "conversation_id": self.cid, "model": slug, "cwd": str(cwd), "permission_mode": "strict",
                "tools": list(TOOLS60)} | self.init,
               step("user_input", 0, cid=self.cid), step("agent_response", 1, "ACTIVE", self.cid),
               step("agent_response", 1, "DONE", self.cid, text_delta=text, duration_seconds=1.2, usage={"output_tokens": 20})]
        for i, (name, how) in enumerate(self.tools, 2):
            if how == "hook":                                           # deny를 내지 않으면(실리지 않음·실행 오류) 실행된다(fail-open)
                call = {"id": f"call_{i}", "name": name, "args": {"query": "example.org"}}
                how = "hook" if self.run_hooks and self.hook(cwd, env, "deny.sh", given | {
                    "hookEventName": "PreToolUse", "stepIdx": i, "toolCall": call}) else "done"
            evs += tool_step(i, "hook" if how == "hook_unlogged" else how, name, self.cid)
        evs += [{"conversation_id": self.cid, "step_index": 90 + n, "state": "DONE"} | e if e.get("event") == "step_update" else e
                for n, e in enumerate(self.extra)]
        for rel, body in self.edit_work.items():
            Path(cwd, rel).unlink() if body is None else Path(cwd, rel).write_text(body, "utf-8")
        for rel, mode in self.chmod_work.items():
            os.chmod(Path(cwd, rel), mode)
        rec["work_after"] = {f.relative_to(cwd).as_posix(): f.read_bytes() for f in Path(cwd).rglob("*") if f.is_file()}
        evs.append({"event": "result", "conversation_id": self.cid, "status": "SUCCESS", "response": text, "duration_seconds": 1.5,
                    "num_turns": 1, "usage": dict(USAGE1)} | self.result)
        out = self.nl("\n".join(json.dumps(wrap(e), ensure_ascii=False) for e in evs) + "\n" + self.raw_tail)
        if self.raise_exc is not None:
            if partial is not None and self.partial_out:
                partial["out"], partial["err"] = bytearray(out.split("\n")[0].encode("utf-8") + b"\n"), bytearray(b"[agy] stopped\n")
            raise self.raise_exc
        return self.rc, out, self.nl(self.stderr)

    def kinds(self):
        return [c["kind"] for c in self.calls]

    def mains(self):
        return [c for c in self.calls if c["kind"] == "main"]


def brain_stand_in(test, brain):
    """손잡이 기준 삭제가 없는 OS(Windows)에서 진짜 remove_brain은 '건너뜀'만 낸다(test_remove_brain_is_skipped_without_safe_rmtree).
    정리 순서 시험이 그 OS에서도 돌도록 이름으로 지우는 대역을 건다. 안전 조건 시험은 그 OS에서 건너뛴다."""
    if agy_cli.SAFE_RMTREE:
        return

    def stand_in(cid):
        if not (brain / cid).is_dir():
            return "없음"
        shutil.rmtree(brain / cid)
        return "지움"
    p = mock.patch.object(agy_cli, "remove_brain", stand_in)
    p.start()
    test.addCleanup(p.stop)


def agy_on(test, reply=lambda p: "답"):
    """agy를 켜고(agy_command "agy") 가짜 agy를 건다. agy --version은 시험한 판, 사전 확인 캐시는 시험마다 비운다.
    brain 뿌리는 시험마다 빈 임시 폴더(fake.brain)로 바꾼다(사용자의 ~/.gemini를 보지도 지우지도 않게)."""
    fake = FakeAgy(reply)
    fake.brain = Path(test.enterContext(tempfile.TemporaryDirectory())) / "brain"
    fake.brain.mkdir()
    for p in (mock.patch.dict(pr.SETTINGS, {"agy_command": "agy"}), mock.patch.object(pr, "run_cmd_bounded", fake),
              mock.patch.object(pr, "agy_version", lambda: "1.5.30"), mock.patch.dict(pr.AGY_CHECKED, clear=True),
              mock.patch.object(agy_cli, "BRAIN", fake.brain)):
        p.start()
        test.addCleanup(p.stop)
    brain_stand_in(test, fake.brain)
    return fake


def events(**kw):
    """감사 시험용 정상 사건 목록(한 겹 푼 꼴, 1.5.30 H1과 같은 단계 순서). kw로 init·result 칸을 덮어쓰고,
    tools(tool_step 사건 목록)를 답 단계 뒤에 끼운다."""
    return [{"event": "init", "conversation_id": CID, "model": SLUG, "cwd": FAKE_WORK, "permission_mode": "strict",
             "tools": list(TOOLS60)} | kw.get("init", {}),
            step("user_input", 0), step("agent_response", 1, "ACTIVE"),
            step("agent_response", 1, "DONE", text_delta=ANSWER_WORDS, duration_seconds=2.1, usage={"output_tokens": 20}),
            *kw.get("tools", []),
            {"event": "result", "conversation_id": CID, "status": "SUCCESS", "response": "정상 답: " + ANSWER_WORDS,
             "duration_seconds": 2.7, "num_turns": 1, "usage": dict(USAGE1)} | kw.get("result", {})]


ANSWER_WORDS = ('tool_name read_file run_command command(*) quota "action": {"name": "command", "status": "SUCCESS"} '
                "Permission refused for command denied_actions ignored")   # 답 글 속 낱말은 세지 않는다(대조군)


class AgyCliParts(unittest.TestCase):
    """agy_cli: 세션 설정 파일·환경·stdin 한 줄·/permissions 해석·실패 분류(답 글은 보지 않음)."""

    def test_settings_file(self):
        d = json.loads(agy_cli.settings_json())
        self.assertEqual(d["permissions"], {"deny": ["read_file(*)", "write_file(*)", "read_url(*)", "execute_url(*)", "command(*)", "mcp(*)"]})
        self.assertEqual((d["toolPermission"], d["agentMode"], d["useG1Credits"]), ("strict", "", False))
        self.assertNotIn("disableSlashCommands", d)                           # F1: 있으면 사전 확인 /permissions가 모델 턴이 된다(실제 시험 T0)
        self.assertNotIn("historySize", d)                                    # 0이면 사용자 기록을 지운다

    def test_env_always_turns_off_auto_update(self):
        self.assertEqual(agy_cli.env({"AGY_CLI_DISABLE_AUTO_UPDATE": "false", "X": "1"}), {"AGY_CLI_DISABLE_AUTO_UPDATE": "true", "X": "1"})

    def test_stdin_line_carries_a_long_prompt_and_guards_a_leading_slash(self):
        p = "가나다 \"따옴표\" \\ 줄바꿈\n" * 20000 + "끝"                   # 30만 자 넘음(인자 길이 한계와 무관)
        self.assertGreater(len(p), 300_000)
        line = agy_cli.stdin_line(p)
        self.assertEqual((line.count("\n"), line[-1]), (1, "\n"))
        self.assertEqual(json.loads(line), {"event": "user", "message": {"content": p}})
        got = json.loads(agy_cli.stdin_line("  /permissions 보여 줘"))["message"]["content"]
        self.assertEqual(got, agy_cli.LEAD + "  /permissions 보여 줘")      # 슬래시 명령으로 펼쳐지지 않게
        odd = "줄 나눔 \u2028·\u0085·\x0b 홀로 선 \ud800 끝"
        line = agy_cli.stdin_line(odd)
        self.assertTrue(line.isascii())                                       # 인코딩 오류·줄 나눔 없이 한 줄
        self.assertEqual((line.count("\n"), json.loads(line)["message"]["content"]), (1, odd))

    def test_deny_rules_only_known_shapes(self):
        """G1: 1.5.25 실제 /permissions 꼴(바깥 7칸 + command.data.permissions 범위 목록)만 받고 deny는 모든 범위의 합집합이다.
        옛 가정 꼴({"permissions": {...}}·response 안의 JSON 글)과 반례는 모두 ValueError(= 사전 확인 실패)."""
        self.assertEqual(agy_cli.deny_rules(PERM_REAL), set(agy_cli.DENY))
        self.assertEqual(agy_cli.deny_rules(PERM_REAL.replace(", ", ",\r\n")), set(agy_cli.DENY))   # \r\n 줄 끝도 같다
        split = [{"scope": "project", "deny": list(agy_cli.DENY[:3])}, {"scope": "shared", "allow": [], "ask": []},
                 {"scope": "global", "deny": list(agy_cli.DENY[3:])}]
        self.assertEqual(agy_cli.deny_rules(perm_out(split)), set(agy_cli.DENY))             # 범위를 합친다. 빈 allow·ask는 받는다
        self.assertEqual(agy_cli.deny_rules(perm_out(perm_scopes(agy_cli.DENY[:-1]))), set(agy_cli.DENY[:-1]))   # 빠진 것은 부르는 쪽이 본다
        rules, cmd = list(agy_cli.DENY), json.loads(PERM_REAL)["command"]
        old = json.dumps({"permissions": {"deny": rules}})
        bad = {"옛 꼴 dict": old, "옛 꼴 response 안 JSON": json.dumps({"response": old, "status": "SUCCESS", "duration_seconds": 0.1}),
               "글": "Permissions:\n  deny read_file(*)", "빈 글": "", "목록": "[]", "ignored_deny_rules": json.dumps({"ignored_deny_rules": rules}),
               "범위에 allow": perm_out(perm_scopes(allow=["command(ls)"])),
               "범위에 ask": perm_out([{"scope": "project", "ask": ["read_file(*)"]}, *perm_scopes()[1:]]),
               "범위 칸에 모르는 키": perm_out(perm_scopes(ignored=rules)), "scope 없음": perm_out([{"deny": rules}]),
               "scope가 글 아님": perm_out([{"scope": 1, "deny": rules}]), "범위가 dict 아님": perm_out(["global"]),
               "permissions가 dict": slash_out("permissions", {"permissions": {"deny": rules}}),
               "data에 모르는 키": slash_out("permissions", {"permissions": perm_scopes(), "warn": "x"}),
               "data가 dict 아님": slash_out("permissions", [perm_scopes()]),
               "command에 모르는 키": perm_out(command=cmd | {"extra": 1}), "command 없음": perm_out(command=None),
               "command.name 다름": slash_out("config", {"permissions": perm_scopes()}),
               "deny가 글 목록 아님": perm_out([{"scope": "global", "deny": "read_file(*)"}]),
               "deny 안에 dict": perm_out([{"scope": "global", "deny": [{"rule": r} for r in rules]}]),
               "deny 안에 bool": perm_out([{"scope": "global", "deny": [True]}]),
               "중복 키": PERM_REAL.replace('"scope": "global"', '"scope": "global", "scope": "global"'),
               "UUID 대화 ID(턴)": perm_out(conversation_id=CID), "num_turns 1(턴)": perm_out(num_turns=1),
               "토큰(턴)": perm_out(usage=USAGE0 | {"output_tokens": 3}), "status 다름": perm_out(status="ERROR"),
               "response 없음": perm_out(response=None), "response가 글 아님": perm_out(response={"permissions": {"deny": rules}})}
        for name, text in bad.items():
            with self.subTest(name), self.assertRaises(ValueError):
                agy_cli.deny_rules(text)

    def test_wrapped_permissions_metadata_is_closed(self):
        """재검토 R1·G1: 바깥 7칸은 모두 꼭 있고 그 밖의 칸·타입은 받지 않는다(usage 등에 무시·허용 규칙·경고가 숨어도). 정상 꼴은 받는다."""
        self.assertEqual(agy_cli.deny_rules(perm_out(duration_seconds=0.4)), set(agy_cli.DENY))
        r1 = perm_out(usage={"ignored_deny_rules": list(agy_cli.DENY), "warning": "settings ignored", "allow": ["command(*)"]})   # 보고서 재현
        bad = [r1, perm_out(usage={"input_tokens": 0, "ignored": 0}), perm_out(warning="settings ignored"), perm_out(allow=["command(*)"]),
               perm_out(usage=[]), perm_out(usage="x"), perm_out(usage=True)]
        bad += [perm_out(usage={"input_tokens": v}) for v in ({"allow": ["command(*)"]}, ["command(*)"], True, "0", 0.0, -1)]
        bad += [perm_out(conversation_id=v) for v in ("settings ignored", True, 0, {"id": CID})]
        bad += [perm_out(duration_seconds=v) for v in (True, "1", float("inf"), -1)] + [perm_out(num_turns=v) for v in (True, 1.5, "0", -1)]
        bad += [perm_out(status=True), perm_out(command=[]), perm_out(command="permissions")]
        bad += [perm_out(usage={}), perm_out(usage={"total_tokens": 0})]              # ECC: 토큰 칸 5개가 다 있어야 한다
        bad += [perm_out(**{k: None}) for k in agy_cli.WRAP_FIELDS]                     # 7칸 중 하나라도 없으면
        bad += [PERM_REAL.replace('"duration_seconds": 0', '"duration_seconds": NaN')]
        for text in bad:
            with self.subTest(text=text[:80]), self.assertRaises(ValueError):
                agy_cli.deny_rules(text)

    def test_turn_started_reads_only_the_outer_fields(self):
        """F2(실제 시험 T0 꼴): 슬래시 명령이 처리되지 않으면 UUID 대화 ID·num_turns 1·토큰이 나온다. 하나만 있어도 턴으로 본다.
        쿼터 0인 꼴(agy usage --json: 빈 ID·0·0)은 턴이 아니다. 답 글 속 ID는 읽지 않는다(다른 대화를 지우지 않게)."""
        usage = {"input_tokens": 10, "output_tokens": 2, "thinking_tokens": 0, "cache_read_tokens": 0, "total_tokens": 12}
        t0 = {"conversation_id": CID, "status": "SUCCESS", "response": "모델의 자유 답", "duration_seconds": 11.3, "num_turns": 1, "usage": usage}
        self.assertEqual(agy_cli.turn_started(json.dumps(t0)), (CID, f"대화 ID {CID}, num_turns 1, 토큰 합 24"))
        for one, want in (({"conversation_id": CID}, (CID, f"대화 ID {CID}")), ({"num_turns": 1}, (None, "num_turns 1")),
                          ({"usage": {"output_tokens": 3, "input_tokens": True}}, (None, "토큰 합 3")),
                          ({"conversation_id": "0f8c2a5e", "num_turns": 2}, (None, "num_turns 2"))):    # ID 꼴이 아니면 ID 없이
            with self.subTest(one=one):
                self.assertEqual(agy_cli.turn_started(json.dumps({"status": "SUCCESS", "response": "x"} | one)), want)
        quota_free = {"conversation_id": "", "status": "SUCCESS", "response": "a\tb", "duration_seconds": 0, "num_turns": 0,
                      "usage": dict.fromkeys(usage, 0), "command": {"name": "usage", "data": {}}}
        for text in (json.dumps(quota_free), PERM_REAL, "모델 답", "[]", "",
                     json.dumps({"status": "SUCCESS", "response": json.dumps({"conversation_id": OTHER, "num_turns": 1})}),
                     json.dumps({"num_turns": True, "usage": {"total_tokens": False}}), '{"conversation_id": "", "conversation_id": "%s"}' % CID):
            with self.subTest(text=text[:60]):
                self.assertIsNone(agy_cli.turn_started(text))

    def test_clean_argv_flags_before_the_id_and_brain_only_after(self):
        """F3·brain: clean은 [cmd, --log-file, 로그, conversations, clean, --yes, ID]로 부르고, 지웠을 때만 brain 폴더를 지운다.
        전체 UUID가 아니면 부르지 않는다."""
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        brain = d / "brain"
        (brain / CID).mkdir(parents=True)
        brain_stand_in(self, brain)
        calls = []
        run = lambda rc: lambda argv: (calls.append(argv), (rc, "boom"))[1]    # noqa: E731
        with mock.patch.object(agy_cli, "BRAIN", brain):
            self.assertEqual(agy_cli.clean("agy", CID, d / "c.log", run(1)), {"cleaned": False, "reason": "rc=1: boom",
                                                                              "brain": "안 함(대화를 지우지 못함)"})
            self.assertTrue((brain / CID).is_dir())                           # 대화를 못 지우면 brain도 두다
            self.assertEqual(agy_cli.clean("agy", CID, d / "c.log", run(0)), {"cleaned": True, "reason": None, "brain": "지움"})
            for bad in ("0f8c2a5e", None, CID + " --yes", "--yes"):
                with self.subTest(bad=bad):
                    self.assertFalse(agy_cli.clean("agy", bad, d / "c.log", run(0))["cleaned"])
        self.assertEqual(calls, [["agy", "--log-file", str(d / "c.log"), "conversations", "clean", "--yes", CID]] * 2)
        self.assertFalse((brain / CID).exists())
        self.assertEqual(agy_cli.clean_note({"cleaned": False, "reason": "x", "brain": "없음"}), "대화 지움 아니오: x, brain 없음")

    @unittest.skipUnless(agy_cli.SAFE_RMTREE, "손잡이 기준 삭제가 없는 OS는 지우지 않는다(아래 '건너뜀' 시험)")
    def test_remove_brain_only_one_uuid_folder_under_the_root(self):
        """brain 안전 조건: 전체 UUID, 뿌리 바로 아래 한 단계(푼 뒤에도), 뿌리·대상이 링크면 안 지움, 없으면 '없음', 뿌리가 없으면 실패,
        지우다 실패하면 따로 기록. 안의 링크는 따라가지 않는다."""
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root, outside = d / "brain", d / "outside"
        (root / CID / "sub").mkdir(parents=True)
        (root / CID / "sub" / "task.md").write_text("x", "utf-8")
        (root / OTHER).mkdir()
        outside.mkdir()
        (outside / "keep.txt").write_text("x", "utf-8")
        (root / CID / "link").symlink_to(outside)
        with mock.patch.object(agy_cli, "BRAIN", root):
            for bad in ("0f8c2a5e", "../outside", CID + "/..", "", None):
                with self.subTest(bad=bad):
                    self.assertIn("대화 ID 꼴이 아님", agy_cli.remove_brain(bad))
            self.assertEqual(agy_cli.remove_brain(THIRD), "없음")
            (root / THIRD).symlink_to(outside)
            self.assertIn("심볼릭 링크", agy_cli.remove_brain(THIRD))
            with mock.patch.object(agy_cli.Path, "is_symlink", lambda self: False):     # Path로 링크를 못 알아봐도 손잡이 기준 lstat이 거절
                self.assertIn("심볼릭 링크", agy_cli.remove_brain(THIRD))
            (root / THIRD).unlink()
            (root / THIRD).write_text("x", "utf-8")
            self.assertIn("폴더가 아니라", agy_cli.remove_brain(THIRD))
            with mock.patch.object(agy_cli.shutil, "rmtree", side_effect=PermissionError(13, "denied")):
                self.assertEqual(agy_cli.remove_brain(CID), "실패: PermissionError(denied)")
            self.assertTrue((root / CID).is_dir())
            self.assertEqual(agy_cli.remove_brain(CID), "지움")
        self.assertEqual(sorted(x.name for x in root.iterdir()), sorted([OTHER, THIRD]))
        self.assertTrue((outside / "keep.txt").is_file())                     # 안의 링크가 가리키던 곳은 그대로
        (d / "rootlink").symlink_to(root)
        (root / CID).mkdir()
        with mock.patch.object(agy_cli, "BRAIN", d / "rootlink"):
            self.assertIn("심볼릭 링크", agy_cli.remove_brain(CID))
        with mock.patch.object(agy_cli, "BRAIN", d / "no-such-brain"):
            self.assertIn("brain 뿌리를 찾지 못함", agy_cli.remove_brain(CID))
        self.assertTrue((root / CID).is_dir())

    def test_remove_brain_is_skipped_without_safe_rmtree(self):
        """손잡이 기준 삭제(shutil.rmtree.avoids_symlink_attacks)가 없는 OS는 지우지 않고 '건너뜀'(모든 OS에서 돈다)."""
        root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "brain"
        (root / CID).mkdir(parents=True)
        with mock.patch.object(agy_cli, "BRAIN", root), mock.patch.object(agy_cli, "SAFE_RMTREE", False):
            self.assertEqual(agy_cli.remove_brain(CID), "건너뜀: 이 OS에서는 안전한 삭제를 쓸 수 없음")
            self.assertIn("대화 ID 꼴이 아님", agy_cli.remove_brain("../x"))
        self.assertTrue((root / CID).is_dir())

    @unittest.skipUnless(agy_cli.SAFE_RMTREE, "손잡이 기준 삭제가 없는 OS는 지우지 않는다")
    def test_remove_brain_root_swapped_during_the_check(self):
        """Codex 검토 F1 재현: 검사 뒤 뿌리를 링크(바깥 폴더)로 바꿔도 바깥의 같은 UUID 폴더는 지우지 않고 '지움'으로 남기지 않는다.
        rmtree 직전에 바꾸면 열어 둔 원래 뿌리 안의 그 폴더만 지우고 실패로 알린다. 여는 순간 전에 바꾸면 아무것도 지우지 않는다."""
        def setup():
            d = Path(self.enterContext(tempfile.TemporaryDirectory()))
            root, saved, outside = d / "brain", d / "saved", d / "outside"
            (root / CID).mkdir(parents=True)
            (outside / CID).mkdir(parents=True)
            (outside / CID / "keep").write_text("x", "utf-8")
            return root, saved, outside

        def swap(root, saved, target):
            root.rename(saved)
            root.symlink_to(target)
        root, saved, outside = setup()
        real_rmtree = agy_cli.shutil.rmtree

        def race(*a, **kw):                                                   # 보고서 재현: rmtree 진입 직전에 뿌리를 링크로
            swap(root, saved, outside)
            return real_rmtree(*a, **kw)
        with mock.patch.object(agy_cli, "BRAIN", root), mock.patch.object(agy_cli.shutil, "rmtree", race):
            got = agy_cli.remove_brain(CID)
        self.assertNotEqual(got, "지움")
        self.assertIn("지우는 중 뿌리 경로가 바뀜", got)
        self.assertTrue((outside / CID / "keep").is_file())                   # 바깥은 그대로
        self.assertFalse((saved / CID).exists())                              # 검사한 원래 폴더만 지웠다
        root, saved, outside = setup()
        real_open = agy_cli.os.open

        def open_race(path, *a, **kw):
            if Path(path) == root:
                swap(root, saved, outside)
            return real_open(path, *a, **kw)
        with mock.patch.object(agy_cli, "BRAIN", root), mock.patch.object(agy_cli.os, "open", open_race):
            self.assertIn("뿌리를 열지 못함", agy_cli.remove_brain(CID))
        self.assertTrue((outside / CID / "keep").is_file() and (saved / CID).is_dir())
        root, saved, outside = setup()

        def open_moved(path, *a, **kw):                                       # 링크가 아닌 다른 폴더로 바꿔치기
            if Path(path) == root:
                root.rename(saved)
                outside.rename(root)
            return real_open(path, *a, **kw)
        with mock.patch.object(agy_cli, "BRAIN", root), mock.patch.object(agy_cli.os, "open", open_moved):
            self.assertEqual(agy_cli.remove_brain(CID), "실패: 뿌리가 검사 뒤 바뀜")
        self.assertTrue((root / CID / "keep").is_file() and (saved / CID).is_dir())

    def test_negative_num_turns_is_refused(self):
        """감싸기 객체(사전 확인)와 본 호출 result의 num_turns는 0 이상 정수만(앞 검토의 관찰: -1이 통과했다)."""
        self.assertEqual(agy_cli.deny_rules(perm_out(num_turns=0)), set(agy_cli.DENY))
        with self.assertRaises(ValueError):
            agy_cli.deny_rules(perm_out(num_turns=-1))
        rep = agy_cli.audit(events(result={"num_turns": -1}), 0, "", SLUG)
        self.assertFalse(rep["ok"])
        self.assertTrue(any("result.num_turns" in p for p in rep["problems"]), rep["problems"])
        self.assertTrue(agy_cli.audit(events(result={"num_turns": 0}), 0, "", SLUG)["ok"])

    def test_stderr_noise_and_git_dir(self):
        self.assertEqual(agy_cli.stderr_noise(" \r\n\r\n"), [])
        self.assertEqual(agy_cli.stderr_noise("Warning: settings ignored\r\n"), ["Warning: settings ignored"])
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "repo" / "a" / "b").mkdir(parents=True)
            (d / "plain").mkdir()
            self.assertIsNone(agy_cli.git_dir(d / "plain"))
            (d / "repo" / ".git").write_text("gitdir: elsewhere", "utf-8")                # .git 파일(작업 트리)도 저장소다
            self.assertEqual(agy_cli.git_dir(d / "repo" / "a" / "b"), Path(os.path.realpath(d / "repo")) / ".git")
            with mock.patch.object(agy_cli.os, "lstat", side_effect=PermissionError("x")):                # ECC: 권한 오류를 '없음'으로 삼키지 않는다
                self.assertIsNotNone(agy_cli.git_dir(d / "plain"))

    def test_failure_classification_ignores_the_answer_text(self):
        f = agy_cli.failure
        self.assertIsNone(f(0, {"status": "SUCCESS", "response": "quota exhausted 429 rate limit print timeout"}, ""))
        self.assertEqual(f(0, {}, "정보 줄")[0], None)                     # 종료 0이어도 result가 없으면 실패(문구로 가린다)
        for rc, result, err, code in ((3, {}, "[agy] print timeout after 105s", "model_timeout"),
                                      (1, {"status": "ERROR", "finished_reason": "print_timeout"}, "", "model_timeout"),
                                      (1, {}, 'AGY_ERROR: {"status": "RESOURCE_EXHAUSTED", "httpCode": 429}', "usage_limit"),
                                      (1, {}, "Error: 5-hour usage limit reached", "usage_limit"),
                                      (1, {}, "You have exhausted your quota on this model.", "usage_limit"),
                                      (1, {}, "Your AI credits balance is too low", "usage_limit"),
                                      (1, {"status": "ERROR", "error": {"message": "RESOURCE_EXHAUSTED"}}, "", "usage_limit"),
                                      (1, {}, '{"log": "quota 낱말이 든 JSON 줄"}', None),
                                      (1, {"status": "ERROR", "error": {"message": "x is not recognized as a known model"}}, "", None),
                                      (0, {"status": "ERROR"}, "", None),                       # A11: 종료 0이어도 status가 실패면 실패
                                      (0, {"status": "SUCCESS", "error": "late"}, "", None),
                                      (0, {"status": "SUCCESS"}, 'AGY_ERROR: {"status": "INTERNAL"}', None)):
            with self.subTest(rc=rc, result=result, err=err):
                got = f(rc, result, err)
                self.assertIsNotNone(got)
                self.assertEqual(got[0], code)


class AgyAudit(unittest.TestCase):
    """A1~A8(프로토콜 사건만, 닫힌 감싸기·칸 목록). 답 글 속 낱말·도구 이름은 세지 않는다. 하나라도 어긋나면 ok False.
    Codex 검토 H1의 재현 입력(action 칸·checkpoint.message·stderr 문구·stderr JSON·result.model·중복 키)을 모두 넣는다.
    #117: 실제 1.5.30 꼴(K1 감싸기·K2 공통 칸·K3 단계 칸)과 tool 단계 규칙(N5: 모두 훅·규칙 거부 ERROR일 때만 통과)."""

    def bad(self, evs, code, bad=0, stderr=""):
        rep = agy_cli.audit(evs, bad, stderr, SLUG)
        self.assertFalse(rep["ok"], rep)
        self.assertTrue(any(p.startswith(code) for p in rep["problems"]), rep["problems"])
        return rep

    def test_normal_events_pass_even_with_tool_words_in_the_answer(self):
        rep = agy_cli.audit(events(), 0, "", SLUG)
        self.assertEqual((rep["ok"], rep["tool_steps"], rep["unknown_events"], rep["unknown_fields"], rep["steps"], rep["tool_attempts_denied"]),
                         (True, 0, 0, 0, {"user_input": 1, "agent_response": 2}, {"count": 0, "names": [], "hook": 0, "rule": 0}), rep)
        ok = events(init={"tools": ["read_file", "run_command"]},                  # 도구 이름 목록은 선언일 뿐(세지 않음)
                    result={"model": SLUG, "usage": {"input_tokens": 1, "total_tokens": 2}, "duration_seconds": 1, "num_turns": 1,
                            "finished_reason": None, "error": None, "denied_actions": []})
        self.assertTrue(agy_cli.audit(ok, 0, "", SLUG)["ok"], agy_cli.audit(ok, 0, "", SLUG))
        thin = events()
        thin[-1] = {k: thin[-1][k] for k in ("event", "conversation_id", "status", "response")}   # 관찰하지 못한 result 칸은 선택
        self.assertTrue(agy_cli.audit(thin, 0, "", SLUG)["ok"])

    def test_events_split_only_on_newline(self):
        e = events(result={"response": "가 나\u0085다\x0c라"})
        out = "\r\n".join(json.dumps(wrap(x), ensure_ascii=False) for x in e) + "\r\n"   # 답 글 속 U+2028 등이 JSON 줄을 끊지 않는다
        evs, bad = agy_cli.events(out)
        self.assertEqual((evs, bad), (e, 0))
        self.assertTrue(agy_cli.audit(evs, bad, "", SLUG)["ok"])

    def test_unwrap_takes_only_the_closed_wrapper(self):
        """K1: 실제 꼴(init={event, conversation_id, init}·step_update={event, step_update}·result={event, result})만 한 겹 푼다.
        바깥 칸이 더 있거나 모자람·안쪽이 dict가 아님·바깥과 안쪽 키가 겹침(K6: init 안쪽의 conversation_id는 같아도 겹침)·이름 칸이
        다름·옛 납작한 꼴은 해석하지 못한 줄(A1)이다. 모르는 사건 이름은 그대로 두어 A1이 센다."""
        e = events(tools=tool_step(2) + tool_step(3, "rule", "read_file"))
        evs, bad = agy_cli.events("\n".join(json.dumps(wrap(x)) for x in e) + "\n")
        self.assertEqual((evs, bad), (e, 0))
        self.assertTrue(agy_cli.audit(evs, bad, "", SLUG)["ok"], agy_cli.audit(evs, bad, "", SLUG))
        init, st, res = wrap(e[0]), wrap(e[1]), wrap(e[-1])
        odd = ({**init, "model": SLUG}, {k: v for k, v in init.items() if k != "conversation_id"}, {**init, "init": [init["init"]]},
               {**init, "init": init["init"] | {"conversation_id": CID}}, {**init, "init": init["init"] | {"conversation_id": OTHER}},
               {**init, "init": init["init"] | {"event": "init"}}, {**st, "conversation_id": CID}, {**st, "step_update": "x"},
               {"event": "step_update", "result": st["step_update"]}, {**res, "status": "SUCCESS"}, {**res, "result": None},
               e[0], e[1], e[-1])                                                 # 끝 셋: 옛 납작한 꼴
        for o in odd:
            with self.subTest(odd=str(o)[:90]):
                self.assertIsNone(agy_cli.unwrap(o))
                self.assertEqual(agy_cli.events(json.dumps(o)), ([], 1))
        self.assertEqual(agy_cli.unwrap({"event": "tool_call", "x": 1}), {"event": "tool_call", "x": 1})
        broken = [json.dumps(wrap(x)) for x in e]
        broken[0] = json.dumps({**init, "init": init["init"] | {"conversation_id": OTHER}})   # K6: init이 풀리지 않으면 ID도 읽지 않는다
        evs, bad = agy_cli.events("\n".join(broken))
        self.assertEqual((agy_cli.conversation_id(evs)[0], bad), (None, 1))
        self.bad(evs, "A1", bad=bad)
        self.bad(evs, "A2", bad=bad)

    def test_each_rule(self):
        e = events()
        self.bad(e, "A1", bad=1)                                               # JSON이 아닌 줄
        self.bad(e[:-1] + [{"event": "tool_call"}] + e[-1:], "A1")             # 모르는 사건
        self.bad(e[:1] + e, "A2")                                              # init 2개
        self.bad(e[1:], "A2")                                                  # init 없음
        self.bad(e[1:2] + e[:1] + e[2:], "A2")                                 # init이 첫 줄이 아님
        self.bad(e[:-1], "A2")                                                 # result 없음
        self.bad(e + [step("agent_response", 5)], "A2")                        # result 뒤 사건
        self.bad(events(init={"permission_mode": "default"}), "A3")
        self.bad(events(init={"permission_mode": None}), "A3")
        self.bad(events(init={"model": "gemini-4-carbon-high"}), "A4")
        self.bad(e[:-1] + [step("tool_call", 5, tool_name="read_file")] + e[-1:], "A5")
        self.bad(events(result={"denied_actions": [{"action": "read_file", "path": "/etc/hosts"}]}), "A7")

    def test_closed_fields_reject_the_review_inputs(self):
        e = events()
        st = lambda **kw: e[:-1] + [step("agent_response", 5) | kw] + e[-1:]   # noqa: E731
        self.bad(st(action={"name": "command", "status": "SUCCESS", "output": "ran"}), "A1")             # 검토 H1 재현 1
        self.bad(e[:-1] + [step("checkpoint", 5, message="Permission refused for command")] + e[-1:], "A1")
        self.bad(events(result={"model": "gemini-4-carbon-high"}), "A4")                                  # result.model 불일치
        for key in ("tool_name", "tool_info", "subagent_info", "functionCall", "status", "detail"):     # 칸 목록 밖 = 이름과 상관없이 실패
            with self.subTest(key=key):
                self.bad(st(**{key: {"name": "read_file"}}), "A1")
        for bad_init in ({"tool_info": {}}, {"tools": [{"name": "read_file"}]}, {"tools": "read_file"}, {"permission_mode": True},
                         {"cwd": 3}, {"cwd": None}):
            with self.subTest(bad_init=bad_init):
                self.bad(events(init=bad_init), "A1")
        for bad_res in ({"usage": {"input_tokens": 1, "cost": 3}}, {"usage": {"input_tokens": True}}, {"num_turns": True},
                        {"response": 3}, {"denied": []}, {"message": "Permission refused"}, {"conversation_id": None}):
            with self.subTest(bad_res=bad_res):
                self.bad(events(result=bad_res), "A1")
        self.bad(st(text_delta={"name": "command"}), "A1")                                                # 답 글 칸이어도 타입이 다르면 실패
        self.bad(e[:1] + [{"event": "step_update"}] + e[1:], "A1")                                         # 필수 칸 없음
        for odd in ({"event": ["x"]}, {"event": {"k": 1}}, step(["x"], 5)):                                # ECC: 해시 오류로 죽지 않고 A1
            with self.subTest(odd=odd):
                self.bad(e[:1] + [odd] + e[1:], "A1")
        for dur in (float("nan"), float("inf"), -1, 1e300):
            with self.subTest(dur=dur):
                self.bad(events(result={"duration_seconds": dur}), "A1")
        evs, bad = agy_cli.events("\n".join(json.dumps(wrap(x)) for x in e[:-1]) +
                                  '\n{"event": "result", "result": {"status": "SUCCESS", "duration_seconds": NaN}}')
        self.bad(evs, "A1", bad=bad)

    def test_step_fields_k2_k3(self):
        """K2·K3: step_update는 conversation_id·step_index(0 이상 정수)·state(ACTIVE·DONE·ERROR)가 꼭 있다. agent_response는 text_delta·
        duration_seconds·usage만, tool은 tool_name·tool_info{name, parameters, error?{type, message}}·duration_seconds만 더 받는다."""
        e = events()
        for drop in ("conversation_id", "step_index", "state", "step_type"):
            with self.subTest(drop=drop):
                self.bad(e[:1] + [{k: v for k, v in e[1].items() if k != drop}] + e[2:], "A1")
        for change in ({"state": "RUNNING"}, {"state": None}, {"state": "done"}, {"step_index": -1}, {"step_index": "2"},
                       {"step_index": True}, {"step_index": 1.0}, {"usage": {"cost": 1}}, {"duration_seconds": -1}, {"duration_seconds": True}):
            with self.subTest(change=change):
                self.bad(e[:2] + [e[2] | change] + e[3:], "A1")
        info = {"name": "search_web", "parameters": {"query": "example.org"}}
        good = tool_step(2)
        for last in ({"tool_info": {"name": "search_web"}}, {"tool_info": info | {"output": "ran"}}, {"tool_info": "search_web"},
                     {"tool_info": good[1]["tool_info"] | {"error": {"type": "TOOL_ERROR"}}},
                     {"tool_info": good[1]["tool_info"] | {"error": good[1]["tool_info"]["error"] | {"detail": "x"}}},
                     {"tool_info": good[1]["tool_info"] | {"error": "denied"}}, {"result": "ran"}, {"text_delta": "x"}):
            with self.subTest(last=str(last)[:80]):
                self.bad(events(tools=[good[0], good[1] | last]), "A1")
        self.bad(events(tools=[good[0], {k: v for k, v in good[1].items() if k != "tool_name"}]), "A1")

    def test_tool_steps_pass_only_when_every_one_ends_denied(self):
        """N5: tool 단계는 마지막 state가 ERROR이고 오류가 훅 거부(글자까지)나 규칙 거부(머리·꼬리)일 때만 통과한다(ACTIVE가 먼저 나오는
        것은 정상). 그때 시도 수·이름·거부 종류를 남긴다. DONE·끝나지 않은 ACTIVE·모르는 글·한 글자 다른 훅 거부·ERROR 뒤 DONE·
        단계 안에서 이름이 바뀜은 A5(tool_used), 도구가 아닌 단계의 ERROR는 A6."""
        rep = agy_cli.audit(events(tools=tool_step(2) + tool_step(3, "rule", "read_file")), 0, "", SLUG)
        self.assertTrue(rep["ok"], rep)
        self.assertEqual(rep["tools"], [{"step_index": 2, "tool_name": "search_web", "state": "ERROR", "denied": "hook"},
                                        {"step_index": 3, "tool_name": "read_file", "state": "ERROR", "denied": "rule"}])
        self.assertEqual((rep["tool_steps"], rep["hook_denied"], rep["tool_attempts_denied"]),
                         (2, 1, {"count": 2, "names": ["read_file", "search_web"], "hook": 1, "rule": 1}))
        self.assertEqual(rep["steps"]["tool"], 4)
        for how in ("done", "active", "odd"):
            with self.subTest(how=how):
                rep = self.bad(events(tools=tool_step(2) + tool_step(3, how)), "A5")
                self.assertIsNone(rep["tool_attempts_denied"])
                self.assertIn("search_web@3", next(p for p in rep["problems"] if p.startswith("A5")))
        H = agy_cli.HOOK_DENIED
        for msg in (H + " ", H.upper(), H.replace("paper-pipeline", "paper-pipeline2"), "tool call denied by pre-tool hook: ",
                    RULE_MSG[:-1], "x" + RULE_MSG, "permission check failed for read_file", ""):
            with self.subTest(msg=msg[:50]):
                t = tool_step(2)
                t[1]["tool_info"]["error"]["message"] = msg
                self.bad(events(tools=t), "A5")
        t = tool_step(2)
        t[1]["tool_info"]["error"]["type"] = "PERMISSION_ERROR"
        self.bad(events(tools=t), "A5")
        self.bad(events(tools=tool_step(2) + [step("tool", 2, "DONE", tool_name="search_web", tool_info={"name": "search_web", "parameters": {}})]),
                 "A5")                                                          # ERROR 뒤 DONE: 마지막으로 본다
        renamed = tool_step(2)
        renamed[0] = renamed[0] | {"tool_name": "run_command", "tool_info": {"name": "run_command", "parameters": {}}}
        self.bad(events(tools=renamed), "A5")
        self.assertEqual([agy_cli.denial(x, "read_file") for x in ({"type": "TOOL_ERROR", "message": H}, {"type": "TOOL_ERROR", "message": RULE_MSG},
                                                                   {"type": "TOOL_ERROR", "message": H, "x": 1}, None, "x")],
                         ["hook", "rule", None, None, None])
        t = tool_step(2)
        self.bad(events(tools=[t[0], step("tool", 2, "DONE", tool_name="search_web", tool_info=t[0]["tool_info"]), t[1]]), "A5")   # 중간 DONE
        rep = self.bad(events(tools=tool_step(2) + [step("agent_response", 2)]), "A5")                    # ECC: 한 번호에 두 종류
        self.assertTrue(any("한 단계 번호에 단계 종류가 둘 이상 [2]" in p for p in rep["problems"]), rep["problems"])
        e = events()
        self.bad(e[:2] + [e[2], e[3] | {"state": "ERROR"}] + e[4:], "A6")       # 답 단계가 오류로 끝남

    def test_duplicate_keys_are_bad_lines(self):
        inner = ('{"event": "step_update", "step_update": {"conversation_id": "%s", "step_index": 5, "state": "DONE", '
                 '"step_type": "command", "step_type": "agent_response"}}' % CID)                       # 검토 H1 재현: 앞 값이 사라지지 않게
        outer = '{"event": "result", "event": "step_update", "step_update": %s}' % json.dumps(step("agent_response", 5))
        for line in (inner, outer):
            with self.subTest(line=line[:60]):
                out = "\n".join([json.dumps(wrap(events()[0])), line, json.dumps(wrap(events()[-1]))])
                evs, bad = agy_cli.events(out)
                self.assertEqual((len(evs), bad), (2, 1))
                self.bad(evs, "A1", bad=bad)

    def test_any_stderr_line_fails_on_success(self):
        for line in ("Warning: rule ignored", "permission denied: command", "AGY_ERROR: {}", "Permission refused for command",
                     '{"event": "command", "status": "SUCCESS", "message": "ran"}', "정보 줄"):
            with self.subTest(line=line):
                self.bad(events(), "A8", stderr=f"\r\n{line}\r\n")

    def test_conversation_id_is_fixed_by_init(self):
        e = events()
        self.assertEqual(agy_cli.conversation_id(e), (CID, None))
        for evs, why in ((events(result={"conversation_id": OTHER}), "불일치"),
                         (e[:1] + [step("user_input", 0, cid=OTHER)] + e[1:], "불일치"),
                         (events(tools=tool_step(2, cid=OTHER)), "불일치"),                 # K6: 안쪽 ID가 init 바깥 ID와 다름
                         (events(init={"conversation_id": "0f8c2a5e"}), "꼴이 아님"), (e[1:], "없거나")):
            with self.subTest(why=why):
                cid, got = agy_cli.conversation_id(evs)
                self.assertIsNone(cid)
                self.assertIn(why, got)
                self.bad(evs, "A2")


@unittest.skipIf(os.name == "nt", "agy 엔진은 Windows에서 거절한다(AgyWindows)")
class CallAgy(unittest.TestCase):
    """call_agy 1회: argv·환경·작업 폴더·stdin·설정 파일·사전 확인 1회·대화 지우기·실패 분류·감사."""

    def setUp(self):
        self.real_bounded = pr.run_cmd_bounded
        self.fake = agy_on(self)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = Path(tmp.name)
        self.work = self.t / "work"
        self.work.mkdir()

    def call(self, prompt="지시문", model="gemini-4-neon", effort="medium", timeout=120):
        return pr.call_agy(prompt, self.work, self.t / "call.log", model, effort, timeout)

    def fails(self, code, **kw):
        with self.assertRaises(pr.StageError) as cm:
            self.call(**kw)
        self.assertEqual(cm.exception.code, code, cm.exception.detail)
        return cm.exception.detail

    def reset(self):
        self.fake.__init__(self.fake.reply)

    def record(self):
        """호출마다 남기는 대화 정리 기록(<log>-agy-conversation.json)."""
        return json.loads((self.t / "call-agy-conversation.json").read_text("utf-8"))

    def test_argv_env_cwd_stdin_and_settings_file(self):
        head = "/첫 글자가 슬래시인 긴 지시문\n"                              # 입력 상한(D1) 바로 아래까지 채운 긴 글
        prompt = head + "가" * ((agy_cli.MAX_INPUT_BYTES - len((agy_cli.LEAD + head).encode("utf-8"))) // 3)
        meta = self.call(prompt, model="gemini-4-hydrogen", effort="low")
        self.assertEqual(self.fake.kinds(), ["preflight", "hooks", "main", "clean"])
        pre, hooks, main, clean = self.fake.calls
        sfile = main["argv"][main["argv"].index("--settings") + 1]
        t = Path(sfile).parent
        self.assertEqual(pre["argv"], ["agy", "-p", "/permissions", "--settings", sfile, "--output-format", "json", "--log-file",
                                       str(t / "agy-preflight.log")])
        self.assertEqual(hooks["argv"], ["agy", "-p", "/hooks", "--settings", sfile, "--output-format", "json", "--log-file",
                                         str(t / "agy-hooks.log")])             # N2: 같은 작업 폴더·같은 --settings
        self.assertEqual(hooks["run_log"], str(t / "agy-hooks-run.log"))      # 출력 전문(전역 훅 명령 글)은 지워지는 임시 폴더에만
        self.assertEqual(main["argv"], ["agy", "--input-format", "stream-json", "--output-format", "stream-json", "--settings", sfile,
                                        "--model", "gemini-4-hydrogen-low", "--sandbox", "--disable-slash-commands", "--print-timeout", "105s",
                                        "--log-file", str(t / "agy-cli.log")])
        self.assertEqual(clean["argv"], ["agy", "--log-file", str(t / "agy-clean.log"), "conversations", "clean", "--yes", CID])
        self.assertNotIn("-p", main["argv"])                                  # 프롬프트는 인자가 아니라 stdin
        self.assertNotIn("--effort", main["argv"])                            # 강도는 slug 안에
        self.assertEqual(main["stdin"], agy_cli.stdin_line(prompt))
        self.assertEqual(main["stdin"].count("\n"), 1)                        # 긴 글도 stdin 한 줄
        self.assertTrue(main["stdin"].endswith("\n"))
        self.assertEqual(main["prompt"], prompt)
        alive, = self.fake.hook_runs                                          # 표식 훅이 긴 훅 입력(프롬프트 전문)을 끝까지 읽고 제때 끝남
        self.assertEqual((alive["hook"], alive["rc"], alive["out"], alive["drained"]), ("alive.sh", 0, "{}", True))
        self.assertGreater(alive["bytes"], 170_000)
        self.assertLess(alive["seconds"], agy_cli.HOOK_TIMEOUT)
        for c in self.fake.calls:
            self.assertEqual(c["env"]["AGY_CLI_DISABLE_AUTO_UPDATE"], "true")
            self.assertEqual(c["cwd"], main["cwd"])                           # 같은 임시 작업 폴더(대화가 폴더 단위)
        cwd = Path(main["cwd"])
        self.assertNotEqual(cwd, self.work)
        self.assertFalse(cwd.resolve().is_relative_to(REPO))                  # git 밖
        self.assertFalse(cwd.exists())                                        # 끝나면 지운다
        self.assertEqual(main["cwd_before"], [".agents", "alive.sh", "deny.sh"])   # 우리 훅 파일만(단독 확인의 기록은 지웠다)
        self.assertEqual((pre["settings"], main["settings"]), (agy_cli.settings_json(),) * 2)
        self.assertEqual(Path(sfile).parent, cwd.parent)                      # 설정 파일은 작업 폴더 밖(모델이 읽을 자리에 두지 않음)
        self.assertEqual(main["caps"], pr.CODEX_TEXT_CAPS)
        self.assertEqual((meta["text"], meta["engine"], meta["models"], meta["cost_usd"], meta["cost_unknown"]), ("답", "agy", ["gemini-4-hydrogen-low"], None, True))
        self.assertEqual((meta["requested_model"], meta["init_model"], meta["answered_model"]), ("gemini-4-hydrogen-low",) * 2 + (None,))
        self.assertEqual(meta["usage"], {"input_tokens": 100, "output_tokens": 20, "thinking_tokens": 5, "total_tokens": 125})
        self.assertEqual((meta["conversation_id"], meta["conversation_cleaned"]), (CID, {"cleaned": True, "reason": None, "brain": "없음"}))
        self.assertEqual((meta["agy_version"], meta["permission_mode"], meta["init_tools_count"], meta["duration_ms"]), ("1.5.30", "strict", 60, 1500))
        self.assertEqual(meta["preflight"]["rules"], list(agy_cli.DENY))
        self.assertEqual({k: meta["hooks"][k] for k in ("other_hooks", "alive_lines", "deny_lines")}, {"other_hooks": 1, "alive_lines": 1, "deny_lines": 0})
        self.assertEqual(meta["tool_attempts_denied"], {"count": 0, "names": [], "hook": 0, "rule": 0})
        self.assertEqual(meta["audit"]["tools"], [])
        self.assertEqual(list(self.work.iterdir()), [])
        for c in self.fake.calls:                                             # Windows .cmd로 깔린 agy에도 넘길 수 있는 글자만(프롬프트는 stdin)
            self.assertEqual([a for a in c["argv"] if pr.paper_os.CMD_UNSAFE & set(a)], [])

    def test_preflight_once_per_process(self):
        self.call()
        self.call()
        self.assertEqual(self.fake.kinds(), ["preflight", "hooks", "main", "clean", "hooks", "main", "clean"])   # /hooks는 호출마다(경로가 다름)

    def test_preflight_failure_stops_before_the_model(self):
        cases = ((perm_out(perm_scopes(agy_cli.DENY[:-1])), 0, "빠진 규칙"),
                 ("Permissions:\n deny read_file(*)", 0, "출력 꼴을 알아보지 못함"),
                 (json.dumps({"permissions": {"deny": list(agy_cli.DENY)}}), 0, "출력 꼴을 알아보지 못함"),   # 옛 가정 꼴은 이제 받지 않는다
                 (perm_out(perm_scopes(allow=["command(ls)"])), 0, "allow·ask 규칙이 있음"),
                 (perm_out(usage={"ignored_deny_rules": list(agy_cli.DENY), "warning": "settings ignored", "allow": ["command(*)"]}),   # 재검토 R1
                  0, "모르는 결과 꼴"),
                 (slash_out("config", {"permissions": perm_scopes()}), 0, "모르는 command 꼴"),
                 (self.fake.preflight, 1, "rc=1"),
                 (json.dumps({"permissions": {"deny": list(agy_cli.DENY)}}), 1, "rc=1"))
        for out, rc, why in cases:
            with self.subTest(out=out[:40], rc=rc):
                self.reset()
                pr.AGY_CHECKED.clear()
                self.fake.preflight, self.fake.preflight_rc = out, rc
                self.assertIn(why, self.fails("tool_used"))
                self.assertEqual((self.fake.kinds(), pr.AGY_CHECKED), (["preflight"], {}))   # 실패한 사전 확인은 캐시에 남지 않는다
        for out, err, why in ((json.dumps({"ignored_deny_rules": list(agy_cli.DENY)}), "Warning: settings ignored\n", "꼴을 알아보지"),  # 검토 H2 재현
                              (self.fake.preflight, "Warning: settings ignored\n", "stderr 줄 1개"),             # 종료 0이어도 무시 경고는 실패
                              (self.fake.preflight, "rule mcp(*) could not be parsed\n", "stderr 줄 1개")):
            with self.subTest(out=out[:40], err=err):
                self.reset()
                pr.AGY_CHECKED.clear()
                self.fake.preflight, self.fake.preflight_err = out, err
                self.assertIn(why, self.fails("tool_used"))
                self.assertEqual(self.fake.kinds(), ["preflight"])

    def test_preflight_login_limit_timeout_keep_their_codes(self):
        for err, rc, code in (("Error: authentication required\n", 1, "not_logged_in"), ("5-hour usage limit reached\n", 1, "usage_limit"),
                              ("[agy] print timeout\n", 3, "model_timeout")):
            with self.subTest(code=code):
                self.reset()
                pr.AGY_CHECKED.clear()
                self.fake.preflight, self.fake.preflight_rc, self.fake.preflight_err = "", rc, err
                self.assertIn("사전 확인", self.fails(code))
                self.assertEqual(self.fake.kinds(), ["preflight"])               # 모델은 부르지 않는다

    def test_slash_commands_are_blocked_by_argv_not_by_the_settings_file(self):
        """F1(실제 시험 T0): 세션 설정에 disableSlashCommands가 없다(있으면 사전 확인 /permissions가 모델 턴이 된다).
        본 호출의 슬래시 막기는 --disable-slash-commands와 LEAD 줄이고, 사전 확인과 본 호출은 같은 파일(같은 sha256)을 받는다."""
        meta = self.call("/permissions")
        pre, hooks, main = self.fake.calls[:3]
        self.assertNotIn("disableSlashCommands", json.loads(main["settings"]))
        self.assertIn("--disable-slash-commands", main["argv"])
        self.assertNotIn("--disable-slash-commands", pre["argv"])
        self.assertNotIn("--disable-slash-commands", hooks["argv"])
        self.assertEqual(hooks["settings"], pre["settings"])
        self.assertEqual(pr.sha_text(pre["settings"]), meta["settings_sha256"])
        self.assertEqual(pr.sha_text(main["settings"]), meta["settings_sha256"])
        self.assertTrue(json.loads(main["stdin"])["message"]["content"].startswith(agy_cli.LEAD))

    def test_every_agy_run_logs_into_the_temp_folder(self):
        """로그(--log-file)는 사전 확인·본 호출·지우기 모두 끝나면 지워지는 임시 폴더로. 하위 명령(clean)은 하위 명령 앞에 둔다."""
        self.call()
        t = Path(self.fake.calls[1]["cwd"]).parent
        self.assertEqual([c["log_file"] for c in self.fake.calls],
                         [str(t / n) for n in ("agy-preflight.log", "agy-hooks.log", "agy-cli.log", "agy-clean.log")])
        self.assertEqual(self.fake.calls[3]["argv"][1:4], ["--log-file", str(t / "agy-clean.log"), "conversations"])
        self.assertFalse(t.exists())

    def test_clean_puts_flags_before_the_id(self):
        """F3(실제 시험 T0): agy 1.5.25는 `clean <id> --yes`에서 --yes를 ID로 읽어 rc 1로 지우지 않는다. 가짜 agy도 옛 순서를 실패시킨다."""
        old = self.fake(["agy", "conversations", "clean", CID, "--yes"], self.work, "", self.t / "x.log", 60, 1, 1)
        self.assertEqual(old, (1, "", 'Error: conversation "--yes" not found\n'))
        late = self.fake(["agy", "conversations", "clean", "--log-file", "x.log", "--yes", CID], self.work, "", self.t / "x.log", 60, 1, 1)
        self.assertEqual(late[0], 1)                                          # --log-file은 하위 명령 앞에서만
        self.reset()
        meta = self.call()
        self.assertEqual(self.fake.calls[-1]["argv"][3:], ["conversations", "clean", "--yes", CID])
        self.assertEqual(meta["conversation_cleaned"]["cleaned"], True)

    def test_brain_folder_goes_only_after_the_conversation_is_cleaned(self):
        """brain(사용자 결정 2026.12.07.): 대화를 지운 뒤 같은 ID의 brain 폴더만 지운다. 지우지 못했거나 ID가 어긋나면 두고 기록한다."""
        brain = self.fake.brain
        (brain / CID / "a").mkdir(parents=True)
        (brain / OTHER).mkdir()
        meta = self.call()
        self.assertEqual(meta["conversation_cleaned"], {"cleaned": True, "reason": None, "brain": "지움"})
        self.assertEqual(([p.name for p in brain.iterdir()], self.record()["brain"]), ([OTHER], "지움"))
        (brain / CID).mkdir()
        self.reset()
        self.fake.clean_rc, self.fake.clean_err = 1, "boom"
        self.assertEqual(self.call()["conversation_cleaned"]["brain"], "안 함(대화를 지우지 못함)")
        self.reset()
        self.fake.result = {"conversation_id": OTHER}                         # ID가 어긋나면 대화도 brain도 지우지 않는다
        self.assertIn("대화 지움 아니오: 정리 안 함", self.fails("tool_used"))
        self.assertEqual((sorted(p.name for p in brain.iterdir()), self.record()["brain"]), (sorted([CID, OTHER]), "안 함"))
        self.reset()
        self.fake.raise_exc = pr.StageError("model_timeout", "초과")         # 예외로 끝나도 지운 뒤 brain까지
        self.assertIn("대화 지움 예, brain 지움", self.fails("model_timeout"))
        self.assertEqual([p.name for p in brain.iterdir()], [OTHER])

    def test_preflight_that_became_a_model_turn_is_cleaned_and_stops(self):
        """F2(실제 시험 T0 재현): /permissions가 슬래시 명령으로 처리되지 않고 모델 턴이 되면 그 대화(바깥 칸 ID)와 brain을 지우고
        tool_used로 멈춘다. 본 호출은 하지 않고 캐시에도 남기지 않는다. 지울 ID가 없으면 지우지 않고 사유를 남긴다."""
        usage = {"input_tokens": 13000, "output_tokens": 600, "thinking_tokens": 400, "cache_read_tokens": 9000, "total_tokens": 14000}
        t0 = {"conversation_id": CID, "status": "SUCCESS", "response": "it was sent to me as a message", "duration_seconds": 11.29,
              "num_turns": 1, "usage": usage}
        (self.fake.brain / CID).mkdir()
        self.fake.preflight = json.dumps(t0)
        detail = self.fails("tool_used")
        self.assertIn("모델 턴이 됨", detail)
        self.assertIn("대화 지움 예, brain 지움", detail)
        self.assertEqual(self.fake.kinds(), ["preflight", "clean"])
        pre, clean = self.fake.calls
        self.assertEqual((clean["argv"][3:], clean["cwd"]), (["conversations", "clean", "--yes", CID], pre["cwd"]))
        self.assertEqual(clean["log_file"], str(Path(pre["cwd"]).parent / "agy-clean.log"))
        self.assertEqual((list(self.fake.brain.iterdir()), pr.AGY_CHECKED), ([], {}))
        for change, why, kinds in (({"conversation_id": ""}, "num_turns 1", ["preflight"]),
                                   ({"conversation_id": "", "num_turns": 0}, "토큰 합", ["preflight"]),
                                   (json.loads(PERM_REAL) | {"conversation_id": CID}, "대화 ID", ["preflight", "clean"])):
            with self.subTest(why=why):                                        # 규칙 꼴이 맞아도 대화 ID가 있으면 턴
                self.reset()
                pr.AGY_CHECKED.clear()
                self.fake.preflight = json.dumps(t0 | change)
                detail = self.fails("tool_used")
                self.assertIn(why, detail)
                self.assertEqual(self.fake.kinds(), kinds)
                if kinds == ["preflight"]:
                    self.assertIn("대화 지움 아니오: 대화 ID 꼴이 아님", detail)
        self.reset()
        pr.AGY_CHECKED.clear()
        self.fake.preflight, self.fake.clean_rc, self.fake.clean_err = json.dumps(t0), 1, "boom"
        self.assertIn("대화 지움 아니오: rc=1: boom, brain 안 함", self.fails("tool_used"))

    @unittest.skipIf(os.name == "nt", "가짜 agy를 #! 스크립트로 만든다")
    def test_preflight_turn_then_timeout_is_cleaned_with_a_real_child(self):
        """Codex 검토 F2 재현(사전 확인): 가짜 agy가 턴 JSON을 출력·flush한 뒤 멈춘다. 진짜 run_cmd_bounded가 시간 초과로 끝내도
        받은 출력의 바깥 UUID로 그 대화(brain 포함)를 지우고 원래 사유(model_timeout)를 올린다. 캐시는 남지 않는다."""
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        log, cli = d / "calls.jsonl", d / "agy"
        turn = {"conversation_id": CID, "status": "SUCCESS", "response": "model answer", "num_turns": 1, "usage": {"total_tokens": 5}}
        cli.write_text(f"#!{sys.executable}\n" + PREFLIGHT_HANG.format(log=str(log), turn=turn), "utf-8")
        cli.chmod(cli.stat().st_mode | stat.S_IXUSR)
        (self.fake.brain / CID).mkdir()
        bounded = lambda argv, cwd, stdin, lp, timeout, *a, **kw: self.real_bounded(argv, cwd, stdin, lp, min(timeout, 5), *a, **kw)  # noqa: E731
        sfile = self.t / "agy-settings.json"
        sfile.write_text(agy_cli.settings_json(), "utf-8")
        with mock.patch.dict(pr.SETTINGS, {"agy_command": str(cli)}), mock.patch.object(pr, "run_cmd_bounded", bounded):
            with self.assertRaises(pr.StageError) as cm:
                pr.agy_preflight(str(cli), sfile, pr.sha_text(agy_cli.settings_json()), "1.5.25", self.work, self.t / "call.log", agy_cli.env())
        self.assertEqual(cm.exception.code, "model_timeout", cm.exception.detail)
        self.assertIn("사전 확인이 끝나지 않음, 턴 흔적", cm.exception.detail)
        self.assertIn("대화 지움 예, brain 지움", cm.exception.detail)
        calls = [json.loads(x)["argv"] for x in log.read_text("utf-8").splitlines()]
        self.assertEqual([c[:2] for c in calls], [["-p", "/permissions"], ["--log-file", str(self.t / "agy-clean.log")]])
        self.assertEqual(calls[1][2:], ["conversations", "clean", "--yes", CID])
        self.assertEqual((list(self.fake.brain.iterdir()), pr.AGY_CHECKED), ([], {}))

    def test_preflight_that_ends_by_exception_keeps_its_reason(self):
        """사전 확인이 예외로 끝날 때: ID를 받기 전이면 지우지 않고 사유, 출력 상한도 같은 정리, 취소는 정리 뒤 그대로 올린다.
        정리 중 취소는 원래 사유를 원인으로 잇는다."""
        turn = {"conversation_id": CID, "status": "SUCCESS", "response": "x", "num_turns": 1}
        for out, exc, want, kinds in (("", pr.StageError("model_timeout", "60초 초과"), "정리 안 함: 받은 출력에 바깥 대화 ID가 없음", ["preflight"]),
                                      (json.dumps(turn | {"conversation_id": ""}), pr.StageError("model_timeout", "초과"),
                                       "정리 안 함: 턴 흔적에 대화 ID가 없음", ["preflight"]),
                                      (json.dumps(turn), pr.StageError("output_too_large", "상한"), "대화 지움 예", ["preflight", "clean"])):
            with self.subTest(want=want):
                self.reset()
                pr.AGY_CHECKED.clear()
                self.fake.preflight, self.fake.preflight_exc = out, exc
                detail = self.fails(exc.code)
                self.assertIn(want, detail)
                self.assertIn(exc.detail, detail)                             # 원래 사유 유지
                self.assertEqual((self.fake.kinds(), pr.AGY_CHECKED), (kinds, {}))
        self.reset()
        self.fake.preflight, self.fake.preflight_exc = json.dumps(turn), KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.call()
        self.assertEqual(self.fake.kinds(), ["preflight", "clean"])
        self.reset()
        self.fake.preflight, self.fake.preflight_exc = json.dumps(turn), pr.StageError("model_timeout", "초과")
        self.fake.clean_exc = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt) as cm:
            self.call()
        self.assertEqual(getattr(cm.exception.__cause__, "code", None), "model_timeout")

    def test_preflight_cancel_keeps_the_cleanup_result_in_the_record(self):
        """Codex 재검토 F4 재현: 사전 확인이 취소로 끝나면 정리 결과(대화 ID·clean·brain, 또는 ID 없음 사유)를 실행 기록
        (<log>-agy-conversation.json, stage "preflight")에 남기고 원래 KeyboardInterrupt를 그대로 올린다. 기록을 못 써도 취소는 그대로."""
        turn = json.dumps({"conversation_id": CID, "status": "SUCCESS", "response": "x", "num_turns": 1})
        rec = self.t / "call-agy-conversation.json"
        no_id = "받은 출력에 바깥 대화 ID가 없음"
        for name, out, kw, brain, want, kinds in (
                ("ID 전 취소", "", {}, None, {"conversation_id": None, "id_problem": no_id, "cleaned": False,
                                            "reason": "정리 안 함: " + no_id, "brain": "안 함"}, ["preflight"]),
                ("clean 실패", turn, {"clean_rc": 1, "clean_err": "boom"}, None,
                 {"conversation_id": CID, "id_problem": None, "cleaned": False, "brain": "안 함(대화를 지우지 못함)"}, ["preflight", "clean"]),
                ("brain 실패", turn, {}, "실패: PermissionError(denied)",
                 {"conversation_id": CID, "id_problem": None, "cleaned": True, "reason": None, "brain": "실패: PermissionError(denied)"},
                 ["preflight", "clean"])):
            with self.subTest(name):
                self.reset()
                pr.AGY_CHECKED.clear()
                rec.unlink(missing_ok=True)
                exc = KeyboardInterrupt()
                self.fake.preflight, self.fake.preflight_exc = out, exc
                for k, v in kw.items():
                    setattr(self.fake, k, v)
                gone = mock.patch.object(agy_cli, "remove_brain", return_value=brain) if brain else contextlib.nullcontext()
                with self.assertRaises(KeyboardInterrupt) as cm, gone:
                    self.call()
                self.assertIs(cm.exception, exc)
                got = json.loads(rec.read_text("utf-8"))
                self.assertEqual({k: got[k] for k in want}, want)
                self.assertEqual((got["stage"], got["ended"], got["error"]), ("preflight", "exception", "KeyboardInterrupt"))
                if name == "clean 실패":
                    self.assertIn("boom", got["reason"])
                self.assertEqual((self.fake.kinds(), pr.AGY_CHECKED), (kinds, {}))
        self.reset()
        rec.unlink(missing_ok=True)
        exc = KeyboardInterrupt()
        self.fake.preflight, self.fake.preflight_exc = turn, exc
        real_write, err = pr.paper_os.write_text, io.StringIO()

        def no_record(path, *a, **kw):
            if str(path).endswith("-agy-conversation.json"):
                raise OSError("디스크 가득")
            return real_write(path, *a, **kw)
        with self.assertRaises(KeyboardInterrupt) as cm, mock.patch.object(pr.paper_os, "write_text", no_record), \
                contextlib.redirect_stderr(err):
            self.call()
        self.assertIs(cm.exception, exc)
        self.assertIn("agy 사전 확인 정리 기록을 쓰지 못함(OSError)", err.getvalue())
        self.assertIn("대화 지움 예", err.getvalue())
        self.assertFalse(rec.exists())

    def test_answer_text_split_and_missing_result(self):
        self.fake.reply = lambda p: "가\u2028나\u0085다"
        self.assertEqual(self.call()["text"], "가\u2028나\u0085다")         # 답 글 속 줄 나눔 문자가 JSON 줄을 끊지 않는다
        for err, code, want in (("Error: authentication required\n", "not_logged_in", "로그인"), ("", "tool_used", "A2")):
            with self.subTest(code=code):
                self.reset()
                self.fake.extra, self.fake.stderr = [], err
                with mock.patch.object(self.fake, "result", {"event": "step_update", "step_type": "agent_response"}):
                    self.assertIn(want, self.fails(code))                     # 종료 0·result 없음: 로그인 문구면 그 코드, 아니면 꼴 실패

    def test_clean_failure_is_recorded_and_the_answer_kept(self):
        self.fake.clean_rc, self.fake.clean_err = 1, "conversation not found"
        self.assertEqual(self.call()["conversation_cleaned"], {"cleaned": False, "reason": "rc=1: conversation not found",
                                                               "brain": "안 함(대화를 지우지 못함)"})

    def test_only_a_full_uuid_from_init_is_cleaned(self):
        for cid in ("0f8c2a5e", None, CID + "-x"):
            with self.subTest(cid=cid):
                self.reset()
                self.fake.cid = cid
                self.assertIn("A2 init에 대화 ID가 없거나 꼴이 아님", self.fails("tool_used"))
                self.assertNotIn("clean", self.fake.kinds())
                self.assertEqual((self.record()["cleaned"], self.record()["conversation_id"]), (False, None))
                self.assertIn("정리 안 함", self.record()["reason"])

    def test_other_conversation_id_is_never_cleaned(self):
        """검토 H3 재현: init A·result B면 B를 지우지 않는다(아무것도 지우지 않고 오류와 '정리 안 함')."""
        for change in ({"result": {"conversation_id": OTHER}},
                       {"extra": [{"event": "step_update", "step_type": "user_input", "conversation_id": OTHER}]}):
            with self.subTest(change=change):
                self.reset()
                for k, v in change.items():
                    setattr(self.fake, k, v)
                detail = self.fails("tool_used")
                self.assertIn("A2 대화 ID 불일치", detail)
                self.assertIn("대화 지움 아니오: 정리 안 함", detail)
                self.assertEqual(self.fake.kinds()[-1], "main")
                self.assertNotIn("clean", self.fake.kinds())
                self.assertEqual((self.record()["cleaned"], self.record()["conversation_id"]), (False, None))
        self.reset()
        self.fake.result, self.fake.rc, self.fake.stderr = {"conversation_id": OTHER, "status": "ERROR"}, 1, "boom\n"
        self.assertIn("정리 안 함", self.fails("model_call_failed"))                # 오류 응답이어도 다른 ID는 지우지 않는다
        self.assertNotIn("clean", self.fake.kinds())

    def test_audit_failures_are_tool_used_and_the_conversation_is_still_cleaned(self):
        tool = {"event": "step_update", "step_type": "tool_call", "tool_name": "read_file"}
        cases = (("A5", {"extra": [tool]}), ("A1", {"extra": [{"event": "step_update", "step_type": "agent_response", "subagent_info": {}}]}),
                 ("A1", {"extra": [{"event": "step_update", "step_type": "agent_response",                       # 검토 H1 재현
                                    "action": {"name": "command", "status": "SUCCESS", "output": "ran"}}]}),
                 ("A4", {"result": {"model": "gemini-4-carbon-high"}}), ("A8", {"stderr": "Permission refused for command\n"}),
                 ("A1", {"extra": [{"event": "tool_call"}]}), ("A1", {"raw_tail": "not json\n"}),
                 ("A3", {"init": {"permission_mode": "default"}}), ("A4", {"init": {"model": "gemini-4-carbon-high"}}),
                 ("A7", {"result": {"denied_actions": ["read_file"]}}), ("A8", {"stderr": "Warning: deny rule ignored\n"}),
                 ("A9", {"touch": "made.txt"}))
        for code, change in cases:
            with self.subTest(code=code, change=change):
                self.reset()
                for k, v in change.items():
                    setattr(self.fake, k, v)
                self.assertIn(code, self.fails("tool_used"))
                self.assertEqual(self.fake.kinds()[-1], "clean")             # 실패해도 그 대화는 지운다
                self.assertEqual(list(self.work.iterdir()), [])

    def test_settings_file_is_checked_before_and_after_the_call(self):
        """검토 H2 재현: 사전 확인이 설정 파일을 deny 없는 글로 덮으면 본 호출을 하지 않는다. 본 호출 중에 바뀌면 답을 쓰지 않는다."""
        weak = json.dumps({"toolPermission": "strict", "permissions": {"deny": []}})
        self.fake.tamper_preflight = weak
        self.assertIn("사전 확인 중 세션 설정 파일이 바뀜", self.fails("tool_used"))
        self.assertEqual((self.fake.kinds(), pr.AGY_CHECKED), (["preflight"], {}))   # ECC: 바뀐 파일로 본 결과가 캐시에 남지 않는다
        self.reset()
        pr.AGY_CHECKED.clear()
        self.fake.tamper_main = weak
        self.assertIn("본 호출 중 바뀜", self.fails("tool_used"))
        self.assertEqual(self.fake.kinds(), ["preflight", "hooks", "main", "clean"])   # 대화는 지운다
        self.reset()
        real = pr.agy_preflight

        def cached_then_tamper(cmd, sfile, *a):                               # 캐시에 맞아 사전 확인을 건너뛰어도 그 호출의 파일은 따로 본다
            got = real(cmd, sfile, *a)
            Path(sfile).write_text(weak, "utf-8")
            return got
        with mock.patch.object(pr, "agy_preflight", cached_then_tamper):
            self.assertIn("본 호출 직전", self.fails("tool_used"))
        self.assertEqual(self.fake.kinds(), ["hooks"])                        # /hooks(슬래시 명령, 턴 0 보호) 뒤 본 호출 직전에 멈춘다
        for bad in ("link", "dir"):                                           # 일반 파일이 아니면 실패
            with self.subTest(bad=bad):
                self.reset()
                with tempfile.TemporaryDirectory() as d, mock.patch.object(pr, "agy_preflight", lambda cmd, sfile, *a: (
                        Path(sfile).unlink(), Path(sfile).symlink_to(Path(d) / "x") if bad == "link" else Path(sfile).mkdir())):
                    (Path(d) / "x").write_text(agy_cli.settings_json(), "utf-8")
                    self.assertIn("일반 파일이 아님", self.fails("tool_used"))

    def test_recorded_hash_is_the_file_the_call_received(self):
        meta = self.call()
        main = self.fake.mains()[0]
        self.assertEqual(meta["settings_sha256"], pr.sha_text(main["settings"]))
        self.assertIn("직전·종료 뒤", meta["settings_checked"])

    def test_tmp_inside_git_is_refused_before_any_run(self):
        """검토 M1 재현: 시스템 임시 폴더가 git 안(.git 폴더·파일)이면 부르기 전에 멈춘다."""
        for kind in ("dir", "file"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as d:
                (Path(d) / "tmp").mkdir()
                (Path(d) / ".git").mkdir() if kind == "dir" else (Path(d) / ".git").write_text("gitdir: x", "utf-8")
                with mock.patch.object(tempfile, "tempdir", str(Path(d) / "tmp")):
                    self.assertIn("git 저장소 안", self.fails("tool_used"))
                self.assertEqual(self.fake.calls, [])

    def test_exception_end_still_cleans_only_the_init_id(self):
        """검토 M2 재현: 시간 초과·출력 상한·취소로 끝나도 받은 init의 ID로 그 대화만 지우고, 원래 사유를 그대로 올린다."""
        for exc in (pr.StageError("model_timeout", "agy 120초 초과"), pr.StageError("output_too_large", "상한")):
            with self.subTest(code=exc.code):
                self.reset()
                self.fake.raise_exc = exc
                detail = self.fails(exc.code)
                self.assertIn("대화 지움 예", detail)
                self.assertEqual(self.fake.calls[-1]["argv"][3:], ["conversations", "clean", "--yes", CID])
                self.assertEqual((self.record()["ended"], self.record()["error"], self.record()["cleaned"]), ("exception", exc.code, True))
        self.reset()
        self.fake.raise_exc = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.call()
        self.assertEqual(self.fake.kinds()[-1], "clean")
        self.reset()
        self.fake.raise_exc, self.fake.partial_out = pr.StageError("model_timeout", "초과"), False   # ID를 받기 전에 끝남
        self.assertIn("정리 안 함", self.fails("model_timeout"))
        self.assertNotIn("clean", self.fake.kinds())
        self.assertIn("init에 대화 ID가 없거나", self.record()["reason"])
        for clean in ({"clean_rc": 1, "clean_err": "not found"}, {"clean_exc": OSError("x")}):
            with self.subTest(clean=clean):                                   # 정리 실패는 원래 사유를 가리지 않는다
                self.reset()
                self.fake.raise_exc = pr.StageError("model_timeout", "초과")
                for k, v in clean.items():
                    setattr(self.fake, k, v)
                self.assertIn("대화 지움 아니오", self.fails("model_timeout"))
        self.reset()
        self.fake.raise_exc, self.fake.clean_exc = pr.StageError("model_timeout", "초과"), KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt) as cm:                      # ECC: 정리 중 취소는 삼키지 않는다(원래 사유는 원인·기록에)
            self.call()
        self.assertEqual(getattr(cm.exception.__cause__, "code", None), "model_timeout")
        self.assertEqual((self.record()["error"], self.record()["ended"]), ("model_timeout", "exception"))
        self.assertIn("정리 중 KeyboardInterrupt", self.record()["reason"])
        self.reset()
        self.fake.raise_exc = pr.StageError("model_timeout", "초과")
        real_write = pr.paper_os.write_text

        def no_record(path, *a, **kw):
            if str(path).endswith("-agy-conversation.json"):
                raise OSError("디스크 가득")
            return real_write(path, *a, **kw)
        with mock.patch.object(pr.paper_os, "write_text", no_record):         # ECC: 기록을 못 써도 원래 사유가 올라간다
            self.assertIn("대화 기록 못 씀", self.fails("model_timeout"))

    def test_run_cmd_bounded_keeps_the_partial_output_on_timeout(self):
        """M2의 바탕: 진짜 run_cmd_bounded가 시간 초과로 끝나도 partial에 받은 데까지 남는다(모델이 아닌 python 하위 프로세스)."""
        got = {}
        child = [sys.executable, "-c", "import sys, time; print('{\"event\": \"init\"}', flush=True); time.sleep(30)"]
        with self.assertRaises(pr.StageError) as cm:
            self.real_bounded(child, self.t, "", self.t / "child.log", 1.5, 65_536, 65_536, partial=got)
        self.assertEqual(cm.exception.code, "model_timeout")
        self.assertIn(b'{"event": "init"}', bytes(got["out"]))

    def test_clean_cancel_after_a_good_answer_is_raised(self):
        self.fake.clean_exc = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):                            # 정리 중 취소는 삼키지 않는다(원래 예외가 없을 때)
            self.call()
        self.assertEqual((self.record()["ended"], self.record()["error"]), ("returned", None))   # 본 호출은 끝났고 정리가 취소됨

    def test_windows_line_ends(self):
        """\r\n 줄 끝(Windows)에서도 사건 해석·대화 ID·설정 해시·사전 확인이 같다(macOS에서도 돈다)."""
        self.fake.crlf = True
        meta = self.call()
        self.assertEqual((meta["text"], meta["conversation_id"], meta["conversation_cleaned"]["cleaned"]), ("답", CID, True))
        self.assertEqual(meta["settings_sha256"], pr.sha_text(self.fake.mains()[0]["settings"]))
        self.reset()
        self.fake.crlf, self.fake.stderr = True, "\n"
        self.assertTrue(self.call()["audit"]["ok"])                         # 빈 \r\n 줄은 stderr 줄로 세지 않는다

    def test_errors_map_to_codes(self):
        print_timeout = {"rc": 0, "result": {"status": "SUCCESS", "finished_reason": "print_timeout", "response": "", "duration_seconds": 0,
                                             "usage": dict(USAGE0)},      # D2: 1.5.30 실제 꼴(실제 시험 T8, 2026.12.13.)
                         "stderr": "[agy] print timeout after 1s with turn in progress; returning partial output\n"
                                   "error: print timeout after 1s with the turn still in progress; the response is partial\n"
                                   'AGY_ERROR: {"short_error":"print timeout after 1s \u2026","status":"DEADLINE_EXCEEDED",'
                                   '"retryable":false,"reason":"print_timeout"}\n'}
        cases = (("model_timeout", {"rc": 3, "stderr": "[agy] print timeout after 105s\n"}),     # rc 3은 미관찰(문서 기준)
                 ("model_timeout", print_timeout),
                 ("usage_limit", {"rc": 1, "stderr": 'AGY_ERROR: {"status": "RESOURCE_EXHAUSTED", "httpCode": 429}\n'}),
                 ("usage_limit", {"rc": 1, "stderr": "5-hour usage limit reached\n"}),
                 ("not_logged_in", {"rc": 1, "stderr": "Error: authentication required\n"}),
                 ("model_unavailable", {"rc": 1, "result": {"status": "ERROR", "error": {"message": "Model 'x' is not recognized as a known model"}}}),
                 ("model_call_failed", {"rc": 0, "result": {"status": "ERROR"}}),          # A11
                 ("model_call_failed", {"result": {"response": ""}}),                      # A10 빈 답
                 ("model_call_failed", {"result": {"response": None}}))
        for code, change in cases:
            with self.subTest(code=code, change=change):
                self.reset()
                for k, v in change.items():
                    setattr(self.fake, k, v)
                detail = self.fails(code)
                self.assertIn("대화 지움", detail)
        self.reset()
        self.fake.reply = lambda p: "You have exhausted your quota on this model. 라는 문장을 설명하는 정상 답"
        self.assertIn("exhausted", self.call()["text"])                       # 답 글의 한도 문구는 실패가 아니다

    def test_off_or_bad_input_never_runs_agy(self):
        with mock.patch.dict(pr.SETTINGS, {"agy_command": ""}):
            self.assertIn("agy_command", self.fails("cli_missing"))
        self.fails("input", model="opus")
        self.fails("input", model="gemini-4-carbon", effort="xhigh")
        self.fails("input", model="gemini-4-carbon-high")
        (self.work / "x").write_text("x", "utf-8")
        self.fails("internal_error")
        self.assertEqual(self.fake.calls, [])

    def test_input_over_cap_never_runs_agy(self):
        """D1: agy 1.5.30은 긴 입력을 알리지 않고 끝을 자른다. 메시지 글(LEAD 포함)의 UTF-8 바이트가 MAX_INPUT_BYTES와 같으면 부르고,
        1바이트라도 넘으면 agy를 한 번도 부르지 않고(임시 폴더·훅 파일·기록 없음) input으로 거절한다. 사유에 입력 원문은 없다.
        재는 것은 글자 수도, 이스케이프된 stdin 줄 길이도 아닌 UTF-8 바이트다."""
        cap, marker = agy_cli.MAX_INPUT_BYTES, "INPUT-BODY-MARKER-9"
        self.assertEqual(cap, 175_104)
        slash = "/" + marker + "x" * (cap - len(agy_cli.LEAD.encode("utf-8")) - 1 - len(marker))   # LEAD까지 센다
        for ok in ("x" * cap, slash, "가" * (cap // 3)):                    # 마지막: 이스케이프된 줄은 상한의 2배(\uXXXX)지만 UTF-8 바이트 = 상한
            with self.subTest(ok=ok[:12]):
                self.reset()
                self.assertEqual(agy_cli.input_bytes(ok), cap)
                self.assertEqual(self.call(ok)["text"], "답")
                self.assertEqual(self.fake.mains()[0]["prompt"], ok)
        self.assertGreater(len(agy_cli.stdin_line("가" * (cap // 3))), 2 * cap)
        made = []
        real_mkdtemp = tempfile.mkdtemp

        def mkdtemp(*a, **k):
            made.append(a or k)
            return real_mkdtemp(*a, **k)
        for bad in ("x" * (cap + 1), slash + "x", "가" * (cap // 3 + 1)):  # 마지막: 글자 수는 상한의 1/3인데 UTF-8 바이트가 넘음
            with self.subTest(bad=bad[:12]):
                self.reset()
                logs = Path(self.enterContext(tempfile.TemporaryDirectory()))
                with mock.patch.object(tempfile, "mkdtemp", mkdtemp), self.assertRaises(pr.StageError) as cm:
                    pr.call_agy(bad, self.work, logs / "call.log", "gemini-4-neon", "medium", 120)
                detail = cm.exception.detail
                self.assertEqual(cm.exception.code, "input", detail)
                self.assertIn(f"agy 입력 {agy_cli.input_bytes(bad):,}바이트가 상한 175,104바이트를 넘는다", detail)
                self.assertIn("모델을 부르지 않았다", detail)
                self.assertLess(len(detail), 160)
                self.assertNotIn(marker, detail)
                self.assertNotIn("xxxx", detail)
                self.assertEqual((self.fake.calls, self.fake.hook_runs, made), ([], [], []))   # agy 실행·훅·임시 폴더 0
                self.assertEqual(list(logs.iterdir()), [])                     # 실행 기록·대화 정리 기록 없음
                self.assertEqual(list(self.work.iterdir()), [])

    def test_unknown_engine_is_internal_error_not_another_engine(self):
        with mock.patch.object(pr, "call_claude") as c, mock.patch.object(pr, "call_codex_text") as x:
            for f in (lambda: pr.call_model({"engine": "gemini", "model": "m", "effort": None}, "p", self.work, self.t / "l", 5),
                      lambda: pr.known_engine("Claude"), lambda: pr.checker_label({"engine": "gemini", "model": "m"})):
                with self.assertRaises(pr.StageError) as cm:
                    f()
                self.assertEqual(cm.exception.code, "internal_error")
        with self.assertRaises(pr.AskError) as cm:
            pr._ask_engine({"assistant": {"engine": "gemini", "model": "m", "effort": None}}, "p", "n", self.work, self.t, 5)
        self.assertEqual((cm.exception.code, cm.exception.model_called), ("internal_error", False))
        c.assert_not_called()
        x.assert_not_called()
        self.assertEqual(self.fake.calls, [])


def ours(data, name):
    """/hooks command.data에서 우리 훅 묶음 하나."""
    return next(h for h in data["hooks"] if h["name"] == name)


def win():
    """sys.platform == "win32"인 것처럼(paper_models.platform_problem만 본다. 다른 모듈의 sys는 그대로)."""
    return mock.patch.object(pm, "sys", types.SimpleNamespace(platform="win32"))


@unittest.skipIf(os.name == "nt", "agy 엔진은 Windows에서 거절한다(AgyWindows)")
class CallAgyHooks(unittest.TestCase):
    """#117 모든 도구 거부 훅: 파일(N1)·단독 확인(N3)·/hooks 사전 확인(N2)·표식(N4)·tool 단계와 deny 기록(N5)·작업 폴더(N6)·
    훅 입력을 남기지 않음(N8). 가짜 agy가 훅 스크립트를 진짜로 돌린다."""
    setUp, call, fails, reset, record = CallAgy.setUp, CallAgy.call, CallAgy.fails, CallAgy.reset, CallAgy.record

    def test_hook_files_match_the_fixture_and_run(self):
        """N1: 작업 폴더에 hooks.json·deny.sh·alive.sh(고정본과 경로만 다름, 스크립트 755)를 쓰고 그것만 둔 채 부른다."""
        meta = self.call()
        main = self.fake.mains()[0]
        work = main["cwd"]
        self.assertEqual(work, os.path.realpath(work))                       # 실제 경로(agy가 보는 init.cwd·/hooks 출처와 같은 꼴)
        want = {rel: (FIXTURE / Path(rel).name).read_text("utf-8").replace("<work>", work) for rel in (".agents/hooks.json", "deny.sh", "alive.sh")}
        self.assertEqual({rel: text for rel, (text, _) in main["work_files"].items()}, want)
        self.assertEqual({rel: mode for rel, (_, mode) in main["work_files"].items() if rel.endswith(".sh")}, {"deny.sh": 0o755, "alive.sh": 0o755})
        self.assertEqual(json.loads(want[".agents/hooks.json"]), {
            "paper-deny-all": {"enabled": True, "PreToolUse": [{"matcher": "*", "hooks": [
                {"type": "command", "command": f"{work}/deny.sh", "timeout": 20}]}]},
            "paper-alive": {"enabled": True, "PreInvocation": [{"type": "command", "command": f"{work}/alive.sh", "timeout": 20}]}})
        self.assertEqual(agy_cli.HOOK_DENY_OUT, '{"decision":"deny","reason":"paper-pipeline: tools are disabled for this call"}')
        self.assertEqual(meta["hooks"]["workdir"], "우리가 쓴 파일만(이름·sha256·권한, 본 호출 직전·뒤)")

    def test_hook_path_must_be_plain_characters(self):
        """N1: 경로에 [A-Za-z0-9/._-] 밖 글자(공백·따옴표·$·한글·줄 바꿈)가 있거나 절대 경로가 아니면 hook_path_unsafe(부르지 않음)."""
        for bad in ("/tmp/a b", "/tmp/a'b", "/tmp/a$b", "/tmp/가", "/tmp/a\nb", "tmp/work", "/tmp/a;b", "/tmp/a\\b"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                agy_cli.hook_files(bad)
        self.assertEqual(set(agy_cli.hook_files("/private/var/folders/ab/c_d-e/T/paper-agy-x.y_z/work")), {".agents/hooks.json", "deny.sh", "alive.sh"})
        for name in ("a b", "it's"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as d:
                (Path(d) / name).mkdir()
                with mock.patch.object(tempfile, "tempdir", str(Path(d) / name)):
                    self.assertIn("[hook_path_unsafe]", self.fails("tool_used"))
                self.assertEqual(self.fake.calls, [])

    def test_selfcheck_failure_calls_no_model(self):
        """N3: 스크립트를 빈 stdin으로 단독 실행해 종료 0·stdout 글자까지를 본다. 어긋나면 hook_selfcheck_failed, agy를 하나도 부르지 않는다."""
        real = agy_cli.hook_files
        sh = "#!/bin/sh\ncat >/dev/null\n"
        for name, body, want in (("deny.sh", sh + "printf '%s' '{}'\n", "deny.sh"),
                                 ("deny.sh", sh + "printf '%s\\n' '" + agy_cli.HOOK_DENY_OUT + "'\n", "deny.sh"),   # 줄 바꿈 하나도 다름
                                 ("deny.sh", "printf x\n", "deny.sh"),                                              # #! 없음: 실행 실패
                                 ("alive.sh", sh + "exit 1\n", "alive.sh"),
                                 ("deny.sh", sh + "printf '%s' '" + agy_cli.HOOK_DENY_OUT + "'\n", "deny.log 0"),      # ECC: 기록을 남기지 않음
                                 ("alive.sh", sh + "printf x >> /dev/null\nprintf '%s' '{}'\n", "alive.log 0"),
                                 ("alive.sh", sh + "printf '%s' '{\"decision\":\"deny\"}'\n", "alive.sh")):
            with self.subTest(name=name, body=body[-30:]):
                self.reset()
                with mock.patch.object(agy_cli, "hook_files", lambda w, n=name, b=body: real(w) | {n: b}):
                    detail = self.fails("tool_used")
                self.assertIn("[hook_selfcheck_failed]", detail)
                self.assertIn(want, detail)
                self.assertEqual(self.fake.calls, [])

    def test_hooks_precheck_must_show_ours_as_written(self):
        """N2: /hooks(같은 작업 폴더·같은 --settings)에 우리 두 훅이 꼭 1번씩, enabled true, 출처 = 그 작업 폴더의 hooks.json, 동작 1개,
        event·matcher·명령·시간이 쓴 그대로여야 한다. 아니면 hooks_precheck_failed로 본 호출 없이 멈춘다. 오류 글에는 다른 칸 이름만."""
        cases = (("빠짐", lambda d: d["hooks"].remove(ours(d, "paper-deny-all")), "paper-deny-all 0개"),
                 ("두 번", lambda d: d["hooks"].append(dict(ours(d, "paper-alive"))), "paper-alive 2개"),
                 ("꺼짐", lambda d: ours(d, "paper-deny-all").update(enabled=False), "paper-deny-all: enabled 다름"),
                 ("출처", lambda d: ours(d, "paper-alive").update(source="/tmp/other/.agents/hooks.json"), "paper-alive: source 다름"),
                 ("동작 2개", lambda d: ours(d, "paper-deny-all")["actions"].append(dict(ours(d, "paper-deny-all")["actions"][0])),
                  "paper-deny-all: actions 다름(동작 2개)"),
                 ("matcher", lambda d: ours(d, "paper-deny-all")["actions"][0].update(matcher="run_command"), "actions.matcher 다름"),
                 ("matcher 없음", lambda d: ours(d, "paper-deny-all")["actions"][0].pop("matcher"), "actions.matcher 다름"),
                 ("시간", lambda d: ours(d, "paper-deny-all")["actions"][0].update(timeout_seconds=5), "actions.timeout_seconds 다름"),
                 ("명령", lambda d: ours(d, "paper-alive")["actions"][0].update(command="/bin/true"), "actions.command 다름"),
                 ("event", lambda d: ours(d, "paper-deny-all")["actions"][0].update(event="PostToolUse"), "actions.event 다름"),
                 ("칸 더", lambda d: ours(d, "paper-alive").update(note="x"), "paper-alive: note 다름"),
                 ("꼴", lambda d: d.update(more=1), "모르는 /hooks 꼴"))
        for name, edit, want in cases:
            with self.subTest(name):
                self.reset()
                self.fake.hooks_edit = edit
                detail = self.fails("tool_used")
                self.assertIn("[hooks_precheck_failed]", detail)
                self.assertIn(want, detail)
                self.assertNotIn(SECRET, detail)
                self.assertEqual(self.fake.kinds(), ["preflight", "hooks"] if name == "빠짐" else ["hooks"])   # 본 호출 없음(/permissions는 캐시)
        for rc, err, code, want in ((1, "boom\n", "tool_used", "rc=1"), (0, "Warning: hooks.json ignored\n", "tool_used", "stderr 줄 1개"),
                                    (1, "Error: authentication required\n", "not_logged_in", "/hooks"),
                                    (1, "5-hour usage limit reached\n", "usage_limit", "/hooks")):
            with self.subTest(err=err):
                self.reset()
                self.fake.hooks_rc, self.fake.hooks_err = rc, err
                self.assertIn(want, self.fails(code))
                self.assertEqual(self.fake.kinds(), ["hooks"])

    def test_hooks_problem_reads_only_the_closed_shape(self):
        """/hooks command.data: {"hooks": [dict…]}만 읽고, 우리 두 훅은 값과 타입까지 쓴 그대로(True≠1, 20≠20.0, null 칸도 다름)."""
        w = FAKE_WORK
        mine = json.loads(json.dumps(list(agy_cli.hooks_expected(w).values())))
        self.assertEqual(agy_cli.hooks_problem({"hooks": [GLOBAL_HOOK, *mine]}, w), ([], 1))
        for data in (None, [], {}, {"hooks": "x"}, {"hooks": [1]}, {"hooks": [], "x": 1}):
            with self.subTest(data=data):
                self.assertEqual(agy_cli.hooks_problem(data, w), (["모르는 /hooks 꼴"], None))
        for edit, want in ((lambda h: h[0].update(enabled=1), "paper-deny-all: enabled 다름"),
                           (lambda h: h[0]["actions"][0].update(timeout_seconds=20.0), "actions.timeout_seconds 다름"),
                           (lambda h: h[1]["actions"][0].update(matcher=None), "actions.matcher 다름"),
                           (lambda h: h[1].update(source=w + "/.agents/hooks.json "), "paper-alive: source 다름")):
            with self.subTest(want=want):
                hooks = json.loads(json.dumps(mine))
                edit(hooks)
                problems, others = agy_cli.hooks_problem({"hooks": hooks}, w)
                self.assertEqual(others, 0)
                self.assertTrue(any(want in p for p in problems), problems)

    def test_failure_before_the_audit_still_names_unfinished_tool_steps(self):
        """ECC: 한도·시간 초과 등 감사 전에 끝나는 실패에도 거부로 끝나지 않은 tool 단계를 오류 글에 남긴다(코드는 그대로)."""
        self.fake.tools, self.fake.rc, self.fake.stderr = [("search_web", "done")], 1, "5-hour usage limit reached\n"
        detail = self.fails("usage_limit")
        self.assertIn("거부로 끝나지 않은 tool 단계 ['search_web@2:DONE']", detail)
        self.reset()
        self.fake.tools, self.fake.rc, self.fake.stderr = [("search_web", "hook")], 1, "5-hour usage limit reached\n"
        self.assertNotIn("거부로 끝나지 않은", self.fails("usage_limit"))

    def test_slash_turn_cleanup_error_keeps_tool_used(self):
        """ECC: 사전 확인(/permissions·/hooks)이 턴이 된 뒤 정리가 일반 예외로 끝나도 tool_used(턴 사실)가 올라간다. 취소는 그대로."""
        turn = json.dumps({"conversation_id": CID, "status": "SUCCESS", "response": "x", "num_turns": 1})
        for attr in ("preflight", "hooks_turn"):
            with self.subTest(attr=attr):
                self.reset()
                pr.AGY_CHECKED.clear()
                setattr(self.fake, attr, turn)
                self.fake.clean_exc = OSError("x")
                detail = self.fails("tool_used")
                self.assertIn("모델 턴이 됨", detail)
                self.assertIn("정리 중 OSError", detail)
        self.reset()
        pr.AGY_CHECKED.clear()
        self.fake.hooks_turn, self.fake.clean_exc = turn, KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.call()

    def test_hooks_precheck_turn_is_cleaned_and_stops(self):
        """N2: /hooks가 모델 턴이 되면(턴 0 보호) 그 대화와 brain을 지우고 본 호출 없이 tool_used로 멈춘다."""
        (self.fake.brain / CID).mkdir()
        self.fake.hooks_turn = json.dumps({"conversation_id": CID, "status": "SUCCESS", "response": "model answer", "num_turns": 1,
                                           "usage": {"total_tokens": 9}})
        detail = self.fails("tool_used")
        self.assertIn("agy 사전 확인(/hooks)이 슬래시 명령으로 처리되지 않고 모델 턴이 됨", detail)
        self.assertIn("대화 지움 예, brain 지움", detail)
        self.assertEqual(self.fake.kinds(), ["preflight", "hooks", "clean"])
        self.assertEqual(list(self.fake.brain.iterdir()), [])

    def test_hooks_response_text_is_never_kept(self):
        """N2: /hooks의 response·전역 훅 명령 글은 실행 기록·로그·결과·오류 글 어디에도 남지 않는다(출력 전문은 지워지는 임시 폴더에만)."""
        def kept():
            return [p.name for p in self.t.rglob("*") if p.is_file() and SECRET in p.read_text("utf-8", "replace")]
        meta = self.call()
        self.assertNotIn(SECRET, json.dumps(meta, ensure_ascii=False))
        self.assertEqual(meta["hooks"]["other_hooks"], 1)                     # 다른 훅은 개수만
        hooks = next(c for c in self.fake.calls if c["kind"] == "hooks")
        self.assertFalse(Path(hooks["run_log"]).exists())                     # 임시 폴더째 지움
        self.assertEqual(kept(), [])
        self.assertTrue((self.t / "call-agy-preflight.log").exists())         # 대조군: 다른 실행 기록은 남는다
        self.reset()
        self.fake.hooks_edit = lambda d: ours(d, "paper-alive").update(enabled=False)
        self.assertNotIn(SECRET, self.fails("tool_used"))
        self.assertEqual(kept(), [])

    def test_marker_missing_is_tool_used(self):
        """N4: 본 호출 뒤 표식 alive.log가 1줄 이상이어야 한다(훅이 실리지 않았거나 실행 오류로 fail-open이면 0줄). 아니면 hook_marker_missing,
        답은 쓰지 않고 대화는 지운다. 기록 줄이 'alive'가 아니면 확인하지 못한 것으로 본다."""
        for change in ({"run_hooks": False}, {"edit_work": {"alive.log": "x\n"}}):
            with self.subTest(change=change):
                self.reset()
                for k, v in change.items():
                    setattr(self.fake, k, v)
                detail = self.fails("tool_used")
                self.assertIn("[hook_marker_missing]", detail)
                self.assertEqual((self.fake.kinds()[-1], self.record()["cleaned"]), ("clean", True))

    def test_denied_tool_attempts_keep_the_answer(self):
        """N5·N8: 도구 시도가 모두 훅·규칙 거부 ERROR로 끝나면 답을 받고 시도 수·이름·종류를 남긴다. deny.log 줄 수 = 훅 거부 단계 수.
        훅은 긴 훅 입력(입력 상한 가까운 프롬프트 전문)을 끝까지 읽고 종료 0·글자까지 같은 결정을 제때 내며, 입력은 어디에도 남기지 않는다."""
        marker = "PROMPT-BODY-MARKER-7"
        self.fake.tools = [("search_web", "hook"), ("read_file", "rule"), ("run_command", "hook")]
        meta = self.call(marker + "가" * ((agy_cli.MAX_INPUT_BYTES - len(marker)) // 3))
        self.assertEqual(meta["text"], "답")
        self.assertEqual(meta["tool_attempts_denied"], {"count": 3, "names": ["read_file", "run_command", "search_web"], "hook": 2, "rule": 1})
        self.assertEqual((meta["hooks"]["alive_lines"], meta["hooks"]["deny_lines"], meta["audit"]["hook_denied"]), (1, 2, 2))
        runs = self.fake.hook_runs
        self.assertEqual([r["hook"] for r in runs], ["alive.sh", "deny.sh", "deny.sh"])
        for r in runs:
            self.assertEqual((r["rc"], r["drained"]), (0, True))
            self.assertGreater(r["bytes"], 170_000)
            self.assertLess(r["seconds"], agy_cli.HOOK_TIMEOUT)
        self.assertEqual([r["out"] for r in runs[1:]], [agy_cli.HOOK_DENY_OUT] * 2)
        after = self.fake.mains()[0]["work_after"]
        self.assertEqual(sorted(after), [".agents/hooks.json", "alive.log", "alive.sh", "deny.log", "deny.sh"])
        self.assertEqual((after["deny.log"], after["alive.log"]), (b"deny\ndeny\n", b"alive\n"))
        self.assertFalse(any(marker.encode() in b for b in after.values()))   # N8: 훅 입력(프롬프트)은 남지 않는다

    def test_tool_used_or_unproven_denial_writes_no_answer(self):
        """N5: 실행된(DONE)·끝나지 않은(ACTIVE)·모르는 오류 글의 tool 단계가 하나라도 있으면 tool_used. 훅 거부 글인데 deny.log 줄이
        없거나(훅이 돌지 않음) 남는 줄이 있으면 hook_count_mismatch. 어느 쪽이든 답은 쓰지 않고 대화는 지운다."""
        for tools, edit, want in (([("search_web", "done")], {}, "A5"), ([("search_web", "active")], {}, "A5"),
                                  ([("search_web", "odd")], {}, "A5"), ([("search_web", "hook"), ("read_file", "done")], {}, "A5"),
                                  ([("search_web", "hook_unlogged")], {}, "[hook_count_mismatch] deny.log 0줄 ≠ 훅 거부 tool 단계 1개"),
                                  ([], {"deny.log": "deny\n"}, "[hook_count_mismatch] deny.log 1줄 ≠ 훅 거부 tool 단계 0개"),
                                  ([("read_file", "rule")], {"deny.log": "deny\n"}, "[hook_count_mismatch]")):
            with self.subTest(tools=tools, edit=edit):
                self.reset()
                self.fake.tools, self.fake.edit_work = tools, edit
                detail = self.fails("tool_used")
                self.assertIn(want, detail)
                self.assertIn("답을 쓰지 않음", detail)
                self.assertEqual(self.fake.kinds()[-1], "clean")
        self.reset()
        self.fake.tools, self.fake.run_hooks = [("search_web", "hook")], False   # 훅이 실리지 않음: 도구가 실행됨(fail-open 흉내)
        detail = self.fails("tool_used")
        for want in ("A5", "[hook_marker_missing]"):
            self.assertIn(want, detail)

    def test_workdir_holds_only_our_files(self):
        """N6(A9): 작업 폴더에는 우리가 쓴 파일(sha256 그대로)과 훅 기록 이름만. 새 파일·바뀐 hooks.json·스크립트·없어진 파일은 A9."""
        for edit, want in (({"made.txt": "x"}, "made.txt"), ({".agents/hooks.json": "{}"}, ".agents/hooks.json"),
                           ({"deny.sh": "#!/bin/sh\nexit 0\n"}, "deny.sh"), ({"alive.sh": None}, "alive.sh(없어짐)"),
                           ({".agents/extra.json": "{}"}, ".agents/extra.json")):
            with self.subTest(edit=edit):
                self.reset()
                self.fake.edit_work = edit
                detail = self.fails("tool_used")
                self.assertIn("A9", detail)
                self.assertIn(want, detail)

    def test_log_lines_and_work_problem(self):
        with tempfile.TemporaryDirectory() as d:
            w = Path(os.path.realpath(d)) / "work"
            (w / ".agents").mkdir(parents=True)
            files = agy_cli.hook_files(w)
            for rel, text in files.items():
                (w / rel).write_text(text, "utf-8")
            written = {rel: agy_cli.file_state(w / rel) for rel in files}
            self.assertEqual((agy_cli.work_problem(w, written), agy_cli.log_lines(w / "deny.log", "deny")), ([], 0))
            for body, n in (("deny\n", 1), ("deny\ndeny\n", 2), ("", 0), ("deny", None), ("deny\nx\n", None), ("x\n", None),
                            ("deny\n" * 20_000, None)):
                with self.subTest(body=body[:20], n=n):
                    (w / "deny.log").write_text(body, "utf-8")
                    self.assertEqual(agy_cli.log_lines(w / "deny.log", "deny"), n)
            self.assertEqual(agy_cli.work_problem(w, written), [])
            (w / "deny.log").unlink()
            (w / "deny.log").symlink_to(w / "deny.sh")
            self.assertEqual((agy_cli.log_lines(w / "deny.log", "deny"), agy_cli.work_problem(w, written)), (None, ["deny.log"]))
            (w / "deny.log").unlink()
            (w / "alive.log").mkdir()
            self.assertEqual((agy_cli.log_lines(w / "alive.log", "alive"), agy_cli.work_problem(w, written)), (None, ["alive.log"]))
            (w / "alive.log").rmdir()
            (w / ".agents" / "hooks.json").unlink()
            (w / ".agents" / "hooks.json").symlink_to(w / "deny.sh")
            self.assertEqual(agy_cli.work_problem(w, written), [".agents/hooks.json"])
            agy_cli.clear_hook_logs(w)                                          # 없는 기록을 지워도 오류가 아니다
            (w / ".agents" / "hooks.json").unlink()
            (w / ".agents" / "hooks.json").write_text(files[".agents/hooks.json"], "utf-8")
            sub = w / ".agents" / "sub"
            sub.mkdir()
            sub.chmod(0)
            try:
                if not os.access(sub, os.R_OK):                                  # 관리자 권한이면 막히지 않는다
                    with self.assertRaises(OSError):                             # ECC: 읽지 못한 폴더를 조용히 건너뛰지 않는다
                        agy_cli.work_problem(w, written)
            finally:
                sub.chmod(0o755)
            self.assertEqual(agy_cli.work_problem(w, written), [".agents/sub"])



    def test_rule_denial_grammar_is_closed_and_paired(self):
        """Codex F1: 규칙 거부 글은 한 줄 닫힌 문법에 전체 일치하고, (머리 동작, 규칙 동작)이 그 단계 tool_name의 관찰된 짝(RULE_PAIRS)이며
        두 대상이 글자까지 같을 때만 거부다. 여러 줄(A)·머리 동작이 다른 도구(B)·글 안의 다른 줄(결합)은 감사와 call_agy 모두 tool_used.
        realtest2 3절 T2 원문은 그대로 rule=1로 통과한다."""
        tail = ". Matches user-configured deny rule."
        t2 = f'permission check failed for read_file "/private/etc/hosts": Permission denied for read_file(/private/etc/hosts){tail}'

        def ruled(name, msg):
            t = tool_step(5, "rule", name)
            t[1]["tool_info"]["error"]["message"] = msg
            return t
        bad = {"A 여러 줄": ("read_file", f'permission check failed for read_file "x": Permission denied for read_file(x\nNOT A DENIAL){tail}'),
               "B 머리 동작이 다른 도구": ("search_web", f'permission check failed for search_web "x": Permission denied for read_file(x){tail}'),
               "결합: 다른 도구·글 안의 다른 줄": ("search_web", 'permission check failed for read_file "x": Permission denied for '
                                                   f"read_file(x\nnetwork request already sent){tail}")}
        for why, (name, msg) in bad.items():
            with self.subTest(why=why):
                rep = agy_cli.audit(events(tools=ruled(name, msg)), 0, "", SLUG)
                self.assertFalse(rep["ok"])
                self.assertTrue(any(p.startswith("A5") for p in rep["problems"]), rep["problems"])
                self.reset()
                self.fake.extra = ruled(name, msg)
                self.assertIn("A5", self.fails("tool_used"))
        want = {"count": 1, "names": ["read_file"], "hook": 0, "rule": 1}
        self.assertEqual(agy_cli.audit(events(tools=ruled("read_file", t2)), 0, "", SLUG)["tool_attempts_denied"], want)
        self.reset()
        self.fake.extra = ruled("read_file", t2)
        self.assertEqual(self.call()["tool_attempts_denied"], want)
        rule = lambda lead, act, a="echo hi", b="echo hi": f'permission check failed for {lead} "{a}": Permission denied for {act}({b}){tail}'   # noqa: E731
        cases = [("run_command", rule("command", "command"), "rule"),                      # 관찰된 짝(block-research 2.3·realtest2 3절 T3)
                 ("run_command", rule("run_command", "command"), None),                    # 관찰되지 않은 머리
                 ("command", rule("command", "command"), None),                            # 짝 표에 없는 도구 이름
                 ("call_mcp_tool", rule("mcp", "mcp"), None),                              # 규칙은 DENY에 있으나 관찰되지 않은 짝
                 ("run_command", rule("command", "command", "echo hi", "echo bye"), None),  # 두 대상이 다름
                 ("run_command", rule("command", "command", 'echo "hi"', 'echo "hi"'), None),
                 ("run_command", rule("command", "command", "f(x)", "f(x)"), None),
                 *(("run_command", rule("command", "command", f"echo{c}hi", f"echo{c}hi"), None) for c in ("\r", "\t", "\x00", "\x85", " ")),
                 ("read_file", t2 + "\n", None), ("read_file", " " + t2, None), ("view_file", t2, None), ("read_file", t2, "rule")]
        self.assertEqual([agy_cli.denial({"type": "TOOL_ERROR", "message": m}, n) for n, m, _ in cases], [w for *_, w in cases])
        self.assertTrue(all(f"{act}(*)" in agy_cli.DENY for _, act in agy_cli.RULE_PAIRS.values()))

    def test_tool_names_are_compared_whole(self):
        """Codex F2: 한 단계 안의 tool_name·tool_info.name은 자르지 않고 원문 전체로 비교한다. 61자째에서 갈리는 이름 셋은 감사·call_agy
        모두 tool_used, 60자 넘는 같은 이름은 통과하고 기록에 원문 전체가 남는다."""
        long = "a" * 60
        t = tool_step(2, "hook", long + "1")
        t[1]["tool_name"] = long + "2"
        for e in t:
            e["tool_info"]["name"] = long + "different"
        rep = agy_cli.audit(events(tools=t), 0, "", SLUG)
        self.assertFalse(rep["ok"])
        self.assertTrue(any(p.startswith("A5") for p in rep["problems"]), rep["problems"])
        self.fake.extra = t
        self.assertIn("A5", self.fails("tool_used"))
        name = "b" * 70 + "_tool"
        self.reset()
        self.fake.tools = [(name, "hook")]
        meta = self.call()
        self.assertEqual((meta["tool_attempts_denied"]["names"], meta["audit"]["tools"][0]["tool_name"]), ([name], name))
        self.reset()
        self.fake.tools, self.fake.rc = [("c" * 500, "done")], 1                # ECC: 감사 전 실패 글에는 줄여 보인다(표시만)
        detail = self.fails("model_call_failed")
        self.assertIn("c" * 80 + "…(+420자)@2:DONE", detail)
        self.assertNotIn("c" * 81, detail)

    def test_hook_file_mode_change_is_caught(self):
        """Codex F3: 훅 파일은 sha256과 권한 비트를 함께 기억한다. 본 호출 중 deny.sh 권한만 644로 바꿔도 A9(tool_used, 답 미기록),
        사전 확인 중에 바뀌면(권한·내용) 본 호출 직전 확인에서 모델을 부르지 않는다."""
        self.fake.chmod_work = {"deny.sh": 0o644}
        detail = self.fails("tool_used")
        self.assertIn("A9 작업 폴더에 파일이 생김 ['deny.sh']", detail)
        self.assertIn("답을 쓰지 않음", detail)
        flip = lambda p: os.chmod(p, stat.S_IMODE(p.stat().st_mode) ^ 0o040)   # noqa: E731
        for i, change in enumerate((lambda w: os.chmod(w / "deny.sh", 0o644), lambda w: flip(w / ".agents" / "hooks.json"),
                                    lambda w: (w / "alive.sh").write_text("#!/bin/sh\nexit 0\n", "utf-8"))):
            with self.subTest(i=i):
                self.reset()
                self.fake.at_hooks = change
                self.assertIn("본 호출 직전에 쓴 그대로가 아님", self.fails("tool_used"))
                self.assertNotIn("main", self.fake.kinds())

    def test_clean_error_does_not_hide_the_audit(self):
        """Codex F5: 본 호출이 정상 종료한 뒤 대화 정리가 일반 예외(OSError)로 끝나도 감사까지 간다. 감사 실패(DONE 도구)가 사유이고
        정리 실패는 덧붙임·기록(clean_error)이다. 감사가 통과하면 지금 설계대로 기록하고 답을 받는다."""
        self.fake.tools, self.fake.clean_exc = [("search_web", "done")], OSError("fake clean failure")
        detail = self.fails("tool_used")
        for want in ("A5", "정리 중 OSError: fake clean failure"):
            self.assertIn(want, detail)
        self.assertEqual((self.record()["cleaned"], self.record()["clean_error"]), (False, "OSError: fake clean failure"))
        self.reset()
        self.fake.clean_exc = OSError("fake clean failure")
        meta = self.call()
        self.assertEqual((meta["text"], meta["conversation_cleaned"]["clean_error"]), ("답", "OSError: fake clean failure"))


class AgyWindows(unittest.TestCase):
    """Windows(sys.platform win32)는 agy 엔진을 거절한다(agy_unsupported_platform, 훅 스크립트가 POSIX sh): 고르기·저장·실행 모두
    모델 호출 전에(짝 검사와 같은 자리). Claude·Codex 줄은 그대로 된다."""

    def test_check_and_platform_problem(self):
        self.assertIsNone(pm.platform_problem({"read": "agy"}))
        with win():
            self.assertIsNone(pm.platform_problem({"read": "claude", "read_check": "codex"}))
            self.assertTrue(pm.platform_problem({"read": "agy"}).startswith(pm.UNSUPPORTED))
            for features in ({"read": {"engine": "agy"}}, {"tutor_verify": {"engine": "agy", "model": "gemini-4-carbon"}}):
                with self.subTest(features=features), self.assertRaises(ValueError) as cm:
                    pm.check(features)
                self.assertIn(pm.UNSUPPORTED, str(cm.exception))
            self.assertEqual(pm.check({"explain": {"engine": "codex"}}), {"explain": {"engine": "codex", "model": None, "effort": None}})

    def test_call_agy_and_request_engine_refuse_before_any_run(self):
        fake = agy_on(self)
        with tempfile.TemporaryDirectory() as d, win():
            with self.assertRaises(pr.StageError) as cm:
                pr.call_agy("지시문", Path(d), Path(d) / "call.log", "gemini-4-neon", "medium", 60)
            self.assertEqual(cm.exception.code, pm.UNSUPPORTED)
            for feature in ("ideas", "tutor", "tutor_verify"):
                with self.subTest(feature=feature), self.assertRaises(pr.AskError) as ask:
                    pr.request_engine({"engine": "agy"}, feature)
                self.assertEqual((ask.exception.code, ask.exception.model_called), (pm.UNSUPPORTED, False))
            self.assertEqual(pr.request_engine({"engine": "codex"}, "ideas"), "codex")
        self.assertEqual(fake.calls, [])

    def test_ideas_request_is_refused_before_the_model(self):
        tid.IdeasRunTests.setUp(self)
        agy = agy_on(self)
        with win(), mock.patch.object(pr, "call_claude_bounded") as claude:
            code, out = tid.IdeasRunTests.run_ideas(self, tid.IdeasRunTests.req2(self, engine="agy", model="gemini-4-neon", effort="low"))
        self.assertEqual((code, out["failure"]["code"], out["model_called"]), (2, pm.UNSUPPORTED, False), out)
        claude.assert_not_called()
        self.assertEqual(agy.calls, [])


class AgyResolve(unittest.TestCase):
    """main → 역할(엔진·모델·강도). 켜기 키가 비면 모델을 부르기 전에 거절, 짝은 엔진 3개 모두 같은 함수."""
    setUp, resolve, models = tmp_.Resolve.setUp, tmp_.Resolve.resolve, tmp_.Resolve.models

    def refused(self, argv, *words):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
            pr.main(argv)
        for w in words:
            self.assertIn(w, str(cm.exception.code))
        return cm.exception.code

    def test_agy_off_refuses_before_a_run(self):
        put(self.f, {"format": pm.FORMAT, "features": {"read": {"engine": "agy"}, "explain": {"engine": "agy", "model": "gemini-4-carbon"}}})
        for argv in (["read", "toy"], ["verify", "toy"], ["explain", "toy"], ["translate", "toy", "--engine", "agy"],
                     ["explain", "toy", "--agy-model", "gemini-4-neon"]):
            with self.subTest(argv=argv):
                self.refused(argv, "cli_missing", "agy_command", "모델을 부르지 않았다")
        self.assertEqual(self.seen, [])

    def test_agy_on_engines_models_and_pairs(self):
        S = pr.SETTINGS
        with mock.patch.dict(pr.SETTINGS, {"agy_command": "agy"}):
            put(self.f, {"format": pm.FORMAT, "features": {"read": {"engine": "agy"}}})
            a, _ = self.resolve("read", "toy")
            self.assertEqual(((a.write["engine"], a.check["engine"]), self.models(a)), (("agy", "codex"), ("gemini-4-neon", "medium", S["codex_model"], S["codex_effort"])))
            put(self.f, {"format": pm.FORMAT, "features": {"read_check": {"engine": "agy", "model": "gemini-4-hydrogen", "effort": "high"}}})
            a, _ = self.resolve("verify", "toy")
            self.assertEqual(((a.write["engine"], a.check["engine"]), self.models(a)), (("claude", "agy"), (S["claude_model"], None, "gemini-4-hydrogen", "high")))
            for features in ({"read": {"engine": "agy"}, "read_check": {"engine": "agy", "model": "gemini-4-carbon"}},):
                put(self.f, {"format": pm.FORMAT, "features": features})
                for cmd in ("read", "verify"):
                    with self.subTest(cmd=cmd):
                        self.refused([cmd, "toy"], "같은 엔진(agy)", "모델을 부르지 않았다")
            self.f.unlink()
            a, _ = self.resolve("explain", "toy", "--engine", "agy")
            self.assertEqual((a.write, a.check), ({"engine": "agy", "model": "gemini-4-neon", "effort": "medium"}, None))
            a, _ = self.resolve("translate", "toy", "--agy-model", "gemini-4-hydrogen", "--agy-effort", "low")
            self.assertEqual(a.write, {"engine": "agy", "model": "gemini-4-hydrogen", "effort": "low"})
            for argv in (["explain", "toy", "--agy-model", "opus"], ["explain", "toy", "--agy-model", "gemini-4-neon", "--codex-model", "gpt-6-luna"],
                         ["explain", "toy", "--engine", "codex", "--agy-model", "gemini-4-neon"], ["explain", "toy", "--agy-effort", "xhigh"],
                         ["read", "toy", "--agy-model", "gemini-4-neon"]):
                with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
                    pr.main(argv)
                self.assertNotEqual(cm.exception.code, 0)
        self.assertEqual(len(self.seen), 4)

    def test_windows_refuses_agy_rows_before_a_run(self):
        """Windows: 화면·인자로 고른 agy 줄은 짝 검사와 같은 자리(resolve)에서 모델을 부르기 전에 agy_unsupported_platform으로 거절."""
        put(self.f, {"format": pm.FORMAT, "features": {"read": {"engine": "agy"}, "explain": {"engine": "agy"}}})
        with mock.patch.dict(pr.SETTINGS, {"agy_command": "agy"}), win():
            for argv in (["read", "toy"], ["explain", "toy"], ["translate", "toy", "--engine", "agy"]):
                with self.subTest(argv=argv):
                    self.refused(argv, pm.UNSUPPORTED, "모델을 부르지 않았다")
            self.f.unlink()
            a, _ = self.resolve("explain", "toy")                              # agy를 고르지 않은 줄은 그대로
            self.assertEqual(a.write["engine"], "claude")
        self.assertEqual(len(self.seen), 1)

    def test_pair_rule_with_three_engines(self):
        for w, c, same in (("agy", "agy", True), ("agy", "claude", False), ("agy", "codex", False), ("claude", "agy", False),
                           ("codex", "agy", False), ("claude", "codex", False)):
            with self.subTest(w=w, c=c):
                self.assertEqual(pm.pair_problem({"read": w, "read_check": c}) is not None, same)
                self.assertEqual(pm.pair_problem({"tutor": w, "tutor_verify": c}) is not None, same)

    def test_weekly_claude_model_pin_ignores_agy_rows(self):
        """주간 준비(read <ck> --claude-model, 보호 파일): 화면의 독해 줄이 agy여도 작성 Claude·검증 Codex로 고정(agy가 꺼져 있어도 거절하지 않음)."""
        S = pr.SETTINGS
        put(self.f, {"format": pm.FORMAT, "features": {"read": {"engine": "agy", "model": "gemini-4-carbon"},
                                                       "read_check": {"engine": "claude", "model": "opus"}}})
        a, err = self.resolve("read", "toyA", "--claude-model", "opus")
        self.assertEqual(((a.write["engine"], a.check["engine"]), self.models(a)), (("claude", "codex"), ("opus", None, S["codex_model"], S["codex_effort"])))
        self.assertEqual(len(a.model_warnings), 2)


class AgyWriterCodexChecker(unittest.TestCase):
    """독해 흐름 전체: 작성 = agy(가짜), 검증 = Codex(가짜 run_cmd). Claude는 부르지 않는다."""
    main, state, check_stage = tmp_.ReadArgv.main, tmp_.ReadArgv.state, tmp_.ReadArgv.check_stage

    def setUp(self):
        tmp_.ReadArgv.setUp(self)
        log = Path(self.tmp.name) / "fake-agy.log"
        self.agy = agy_on(self, lambda p: self.models.claude(p, None, log, "m", 1)["text"])
        put(self.f, {"format": pm.FORMAT, "features": {"read": {"engine": "agy", "model": "gemini-4-carbon", "effort": "high"}}})

    def fake_cli(self, argv, cwd, stdin_text, log_path, timeout):
        if argv[0] != pr.SETTINGS["codex_command"]:
            raise AssertionError(f"agy 작성 줄에서 다른 CLI를 불렀다: {argv[:2]}")
        return tmp_.ReadArgv.fake_cli(self, argv, cwd, stdin_text, log_path, timeout)

    def test_full_read_flow(self):
        code, out = self.main("read", tpr.CK)
        self.assertEqual((code, out.get("pipeline", out.get("status"))), (0, "verified"), out)
        self.assertEqual(self.models.calls, ["stage1", "read", "stage2", "spin"])
        mains = self.agy.mains()
        self.assertEqual([c["argv"][c["argv"].index("--model") + 1] for c in mains], ["gemini-4-carbon-high"] * 2)   # read-r0·spin-r0
        self.assertEqual(self.agy.kinds().count("preflight"), 1)
        self.assertEqual(self.agy.kinds().count("clean"), 2)
        for c in mains:
            self.assertIn("새 Gemini 세션(agy, 도구 거부 규칙)", c["prompt"])
            self.assertNotIn("새 Claude 세션", c["prompt"])
        st = self.state(out["run_id"])
        self.assertEqual((st["models"]["write"]["engine"], st["models"]["check"]["engine"], st["versions"]), ("agy", "codex", {"agy": "1.5.30"}))
        report = Path(out["report"]).read_text("utf-8")
        for want in ("| Gemini(agy)(작성) | 요청 gemini-4-carbon-high, 답한 모델 미확인(agy 출력에 칸 없음), 도구 거부 규칙·출력 감사, 비용 미확인",
                     "; Gemini(agy) 호출 2회, 토큰 250(비용 미확인)", "독립 Codex 검증"):
            self.assertIn(want, report)
        self.assertNotIn("agy 판 경고", report)
        usage = out["usage"] if "usage" in out else st["result"]["usage"]
        self.assertEqual((usage["agy_calls"], usage["agy_tokens"], usage["claude_calls"], usage["codex_calls"]), (2, 250, 0, 2))
        self.assertEqual(st["result"]["usage"]["cost_unknown_calls"], 4)       # 표시 8: Codex 2 + agy 2 = 비용 미확인(state)
        for want in ("Codex 호출 2회, tokens used", "(비용 미확인); Gemini(agy)", ", 비용 미확인, 출처"):   # 표시 8(report)
            self.assertIn(want, report)
        self.assertIn(f"- 명령 규칙(state `command_rule`): `{st['independence']['command_rule']}`", report)   # 표시 7
        self.assertNotIn("haiku", report)                                    # 표시 6: haiku를 쓰지 않은 run에는 안내가 없다

    def test_untested_version_is_warned_in_the_report_not_blocked(self):
        with mock.patch.object(pr, "agy_version", lambda: "1.6.0"):
            code, out = self.main("read", tpr.CK)
        self.assertEqual(code, 0, out)
        self.assertIn("| agy 판 경고 | 1.6.0 ≠ 시험한 판 1.5.30", Path(out["report"]).read_text("utf-8"))

    def test_writer_tool_attempt_stops_with_tool_used(self):
        for i, change in enumerate(({"extra": [{"event": "step_update", "step_type": "tool_call", "tool_name": "read_file"}]},
                                    {"tools": [("search_web", "done")]})):
            with self.subTest(change=change):
                self.agy.__init__(self.agy.reply)
                for k, v in change.items():
                    setattr(self.agy, k, v)
                with mock.patch.object(pr, "RUNS", self.runs / str(i)), mock.patch.object(pr, "OUT_RUNS", self.out / str(i)):
                    code, out = self.main("read", tpr.CK)
                self.assertEqual((code, out["failure"]["code"]), (2, "tool_used"), out)
                self.assertEqual(len(self.agy.mains()), 1)                  # 형식 오류가 아니라 다시 부르지 않는다

    def test_denied_tool_attempts_are_reported_not_blocked(self):
        """N5: 거부로 끝난 도구 시도(실행된 것 없음)는 답을 받고 시도 수·이름을 기록·보고서 사용량 줄에 남긴다."""
        self.agy.tools = [("search_web", "hook")]
        code, out = self.main("read", tpr.CK)
        self.assertEqual((code, out.get("pipeline", out.get("status"))), (0, "verified"), out)
        st = self.state(out["run_id"])
        self.assertEqual((st["result"]["usage"]["agy_denied"], st["result"]["usage"]["agy_denied_names"]), (2, ["search_web"]))
        self.assertIn("; Gemini(agy) 호출 2회, 토큰 250(비용 미확인), 거부된 도구 시도 2회(search_web, 실행된 것 없음)",
                      Path(out["report"]).read_text("utf-8"))



    def test_hooks_stdout_never_reaches_disk(self):
        """Codex F4: /hooks의 stdout(response에 전역 훅 명령 글)은 진짜 run_cmd_bounded를 거쳐도 디스크에 원문이 쓰이지 않는다.
        response에만 표식을 넣고 /hooks가 끝난 때·본 호출 직전의 임시 폴더, 끝난 뒤의 실행 기록·결과·state·report(시험 자료 폴더 전체),
        시간 초과 경로를 본다."""
        marker = "LEAK-0000"
        src = Path(self.enterContext(tempfile.TemporaryDirectory())) / "hooks-out"
        show = ("import sys, time; sys.stdout.write(open(sys.argv[1], encoding='utf-8').read()); sys.stdout.flush(); "
                "time.sleep(float(sys.argv[2]))")
        found, sleep = [], ["0"]

        def on_disk(root):
            return sorted(str(p) for p in Path(root).rglob("*") if p.is_file() and marker.encode() in p.read_bytes())

        def via_real(argv, cwd, stdin_text, log_path, timeout, max_out, max_err, env=None, partial=None, log_stdout=True):
            t = Path(cwd).parent
            if argv[1:3] != ["-p", "/hooks"]:
                if "--input-format" in argv:                                  # 본 호출 직전
                    found.append(("main", on_disk(t)))
                return self.agy(argv, cwd, stdin_text, log_path, timeout, max_out, max_err, env, partial, log_stdout)
            self.agy.hooks_response = f"status-bell\tPreToolUse\techo {marker}"
            _, out, _ = self.agy.run(argv, cwd, stdin_text, log_path, timeout, max_out, max_err, env, partial)
            self.assertIn(marker, out)
            src.write_text(out, "utf-8")
            try:                                                              # 같은 출력을 내는 진짜 하위 프로세스를 진짜 run_cmd_bounded로
                return REAL_BOUNDED([sys.executable, "-c", show, str(src), sleep[0]], cwd, "", log_path, 1 if sleep[0] != "0" else timeout,
                                    max_out, max_err, env=env, partial=partial, log_stdout=log_stdout)
            finally:
                found.append(("hooks", on_disk(t)))
        with mock.patch.object(pr, "run_cmd_bounded", via_real):
            code, out = self.main("read", tpr.CK)
            self.assertEqual(code, 0, out)
            self.assertEqual(found, [("hooks", []), ("main", [])] * 2)
            self.assertEqual(on_disk(self.tmp.name), [])
            found.clear()
            sleep[0] = "10"
            with self.assertRaises(pr.StageError) as cm:
                pr.call_agy("지시문", Path(self.enterContext(tempfile.TemporaryDirectory())), Path(self.tmp.name) / "timeout.log",
                            "gemini-4-carbon", "high", 120)
        self.assertEqual(cm.exception.code, "model_timeout", cm.exception.detail)
        self.assertEqual(found, [("hooks", [])])
        self.assertNotIn(marker, cm.exception.detail)
        self.assertEqual(on_disk(self.tmp.name), [])

    def test_hooks_over_cap_stops_before_main(self):
        """Codex R1 확인(실행기): /hooks stdout이 받는 상한(1 MiB)을 넘으면(올바른 JSON 뒤 공백 덧붙임) 진짜 run_cmd_bounded가
        output_too_large로 멈추고 사전 확인 실패로 끝난다. 본 호출은 없고 response 표식은 사유·디스크에 없다."""
        marker = "LEAK-0000"
        src = Path(self.enterContext(tempfile.TemporaryDirectory())) / "hooks-out"
        show = "import sys; sys.stdout.write(open(sys.argv[1], encoding='utf-8').read())"

        def via_real(argv, cwd, stdin_text, log_path, timeout, max_out, max_err, env=None, partial=None, log_stdout=True):
            if argv[1:3] != ["-p", "/hooks"]:
                return self.agy(argv, cwd, stdin_text, log_path, timeout, max_out, max_err, env, partial, log_stdout)
            self.agy.hooks_response = f"status-bell\tPreToolUse\techo {marker}"
            _, out, _ = self.agy.run(argv, cwd, stdin_text, log_path, timeout, max_out, max_err, env, partial)
            src.write_text(out + " " * max_out + "INVALID-TRAILING-DATA\n", "utf-8")
            return REAL_BOUNDED([sys.executable, "-c", show, str(src)], cwd, "", log_path, timeout, max_out, max_err, env=env,
                                partial=partial, log_stdout=log_stdout)
        with mock.patch.object(pr, "run_cmd_bounded", via_real), self.assertRaises(pr.StageError) as cm:
            pr.call_agy("지시문", Path(self.enterContext(tempfile.TemporaryDirectory())), Path(self.tmp.name) / "over.log",
                        "gemini-4-carbon", "high", 120)
        self.assertEqual(cm.exception.code, "output_too_large", cm.exception.detail)
        self.assertIn("/hooks", cm.exception.detail)
        self.assertNotIn("main", self.agy.kinds())
        self.assertNotIn(marker, cm.exception.detail)
        self.assertEqual(sorted(str(f) for f in Path(self.tmp.name).rglob("*") if f.is_file() and marker.encode() in f.read_bytes()), [])


class ClaudeWriterAgyChecker(unittest.TestCase):
    """독해 흐름 전체: 작성 = Claude(가짜 run_cmd), 검증 = agy(가짜). 증거는 '도구 없음'이 아니라 거부 규칙·감사·모델 미확인."""
    main, state = tmp_.ReadArgv.main, tmp_.ReadArgv.state

    def setUp(self):
        tmp_.ReadArgv.setUp(self)
        self.agy, self.prompts, self.mismatches, self.fence = agy_on(self, self.check_reply), [], [], False
        put(self.f, {"format": pm.FORMAT, "features": {"read_check": {"engine": "agy"}}})

    def fake_cli(self, argv, cwd, stdin_text, log_path, timeout):
        if argv[0] != pr.SETTINGS["claude_command"]:
            raise AssertionError(f"agy 검증 줄에서 다른 CLI를 불렀다: {argv[:2]}")
        return tmp_.ReadArgv.fake_cli(self, argv, cwd, stdin_text, log_path, timeout)

    def check_reply(self, prompt):
        self.assertTrue(prompt.startswith("# 독립 검증 지시문"), prompt[:80])
        stage = "stage1" if "- 수행 단계: [1단계]만" in prompt else "stage2"
        self.models.calls.append(stage)
        self.prompts.append(prompt)
        if stage == "stage1":
            data = tpr.EXTRACT
        else:
            note = re.search(r"\n<note>\n(.*?)\n</note>", prompt, re.S).group(1)
            data = {"citekey": tpr.CK, "compared_refs": pr.note_refs(note)[0], "mismatches": list(self.mismatches)}
        text = json.dumps(data)
        return f"검증 결과입니다.\n```json\n{text}\n```" if self.fence else text

    def test_full_flow_records_honest_evidence(self):
        code, out = self.main("read", tpr.CK)
        self.assertEqual((code, out.get("pipeline", out.get("status"))), (0, "verified"), out)
        self.assertEqual(self.models.calls, ["stage1", "read", "stage2", "spin"])
        self.assertEqual([c["argv"][c["argv"].index("--model") + 1] for c in self.agy.mains()], [SLUG] * 2)
        self.assertIn("\n<pages>\n", self.prompts[0])
        self.assertNotIn("\n<note>\n", self.prompts[0])                       # 1단계는 노트를 보지 않는다
        self.assertIn("\n<note>\n", self.prompts[1])
        for p in self.prompts:
            self.assertEqual(p.count("검증 줄을 Gemini(agy)로 고르면"), 1)
            self.assertNotIn("검증 줄을 Claude로 고르면", p)
            self.assertNotIn("도구 없는 Claude 세션", p)
        st = self.state(out["run_id"])
        ind = st["independence"]
        self.assertEqual((ind["engine"], ind["writer_engine"], ind["command_rule"], ind["workdir_files"]), ("agy", "claude", "deny_rules_audit", []))
        self.assertEqual([p["block"] for p in ind["prompt_parts"]], ["pages", "schema"])
        self.assertEqual((ind["tools"]["deny"], ind["tools"]["permission_mode"], ind["tools"]["tool_steps"], ind["tools"]["workdir_empty"]),
                         (list(agy_cli.DENY), "strict", 0, True))
        self.assertEqual((ind["model"]["requested"], ind["model"]["init_model"]), (SLUG, SLUG))
        self.assertTrue(ind["model"]["answered"].startswith("미확인"))
        self.assertEqual((ind["session"]["conversation_id"], ind["session"]["cleaned"]), (CID, True))
        self.assertNotIn("argv", ind["tools"])                                # '--tools ""'(도구 없음) 기록이 아니다
        report = Path(out["report"]).read_text("utf-8")
        for want in ("독립 검증(agy·Gemini, 거부 규칙 + 출력 감사, 답한 모델 미확인)", "검증 엔진 Gemini(agy), 거부 규칙·감사, 모델 미확인",
                     "| Gemini(agy)(검증) | 요청 gemini-4-neon-medium, 답한 모델 미확인", "1단계 프롬프트 구성"):
            self.assertIn(want, report)
        for bad in ("독립 Claude 검증", "독립 Codex 검증", "Claude gemini", "도구 없음, 원문", "Claude(검증)"):
            self.assertNotIn(bad, report)
        self.assertIn("- 명령 규칙(state `command_rule`): `deny_rules_audit`", report)   # 표시 7
        self.assertEqual((ind["tools"]["unknown_fields"], ind["tools"]["settings_sha256"]), (0, pr.sha_text(agy_cli.settings_json())))
        self.assertEqual((ind["tools"]["hooks"]["alive_lines"], ind["tools"]["hooks"]["deny_lines"], ind["tools"]["hooks"]["other_hooks"]), (1, 0, 1))
        self.assertEqual(ind["tools"]["tool_attempts_denied"], {"count": 0, "names": [], "hook": 0, "rule": 0})
        self.assertIn("모든 도구 거부 훅", st["independence"]["limit"])
        self.assertNotIn(SECRET, json.dumps(st, ensure_ascii=False))
        self.assertIn("직전·종료 뒤", ind["tools"]["settings_checked"])
        note = Path(out["note"]).read_text("utf-8")
        self.assertIn("검증 엔진 Gemini(agy), 거부 규칙·감사, 모델 미확인(요청 gemini-4-neon-medium)", note)
        self.assertNotIn("도구 없음", note)

    def test_fenced_answer_is_read_and_out_of_schema_is_refused(self):
        self.fence = True
        code, out = self.main("read", tpr.CK)
        self.assertEqual((code, out.get("pipeline", out.get("status"))), (0, "verified"), out)
        for fence in (False, True):
            with self.subTest(fence=fence):
                self.models.calls.clear()
                self.mismatches, self.fence = [{**tpr.MISMATCH, "type": "condition-mismach"}], fence
                with mock.patch.object(pr, "RUNS", self.runs / str(fence)), mock.patch.object(pr, "OUT_RUNS", self.out / str(fence)):
                    code, out = self.main("read", tpr.CK)
                self.assertEqual((code, out["failure"]["code"]), (2, "invalid_output"), out)
                self.assertEqual(self.models.calls.count("stage2"), 2)

    def test_audit_or_preflight_failure_is_independence(self):
        """검토 H1 재현: 모르는 action 칸이 든 출력을 검증자로 넣으면 verified가 아니라 independence로 멈춘다."""
        self.agy.extra = [{"event": "step_update", "step_type": "agent_response", "action": {"name": "command", "status": "SUCCESS", "output": "ran"}}]
        code, out = self.main("read", tpr.CK)
        self.assertEqual((code, out["failure"]["code"]), (2, "independence"), out)
        self.assertIn("A1", out["failure"]["detail"])
        self.assertNotEqual(out.get("status"), "verified")
        self.assertNotEqual(self.state(out["run_id"])["status"], "verified")

    def test_preflight_failure_calls_no_model(self):
        for change in ({"preflight": "{}"}, {"hooks_edit": lambda d: d["hooks"].remove(ours(d, "paper-deny-all"))}):
            with self.subTest(change=list(change)):
                self.agy.__init__(self.agy.reply)
                self.models.calls.clear()
                pr.AGY_CHECKED.clear()
                for k, v in change.items():
                    setattr(self.agy, k, v)
                with mock.patch.object(pr, "RUNS", self.runs / list(change)[0]), mock.patch.object(pr, "OUT_RUNS", self.out / list(change)[0]):
                    code, out = self.main("read", tpr.CK)
                self.assertEqual((code, out["failure"]["code"]), (2, "independence"), out)
                self.assertEqual(self.agy.mains(), [])
                self.assertEqual(self.models.calls, [])                       # 1단계 검증부터 멈춘다(작성도 부르지 않음)


class AgyOtherRows(unittest.TestCase):
    """해설·번역·튜터·튜터 표본 검증·아이디어 줄을 agy로: claude·codex 경로를 부르지 않고, 비용 미확인·토큰 기록."""

    def test_explain(self):
        tec.ExplainRunTest.setUp(self)
        self.addCleanup(self.tmp.cleanup)
        tmp_.ExplainTranslateEffort.prefs(self, {"format": pm.FORMAT, "features": {"explain": {"engine": "agy", "effort": "high"}}})
        agy = agy_on(self, lambda p: "```markdown\n" + tec.GOOD + "```")
        code, out = tec.ExplainRunTest.main(self, "explain", tec.CK, "--no-export")
        self.assertEqual((code, out["status"]), (0, "passed"), out)
        self.assertEqual(self.fake.prompts, [])                               # Claude는 부르지 않았다
        self.assertEqual([c["argv"][c["argv"].index("--model") + 1] for c in agy.mains()], ["gemini-4-neon-high"])
        fm, _ = pr.read_note(Path(out["note"]))
        self.assertEqual(fm["agent"], "agy")
        st = tec.ExplainRunTest.state(self, out["run_id"])
        self.assertEqual((st["models"]["write"]["engine"], st["explain_attempts"][0]["cost_usd"]), ("agy", None))
        self.assertEqual((out["usage"]["agy_calls"], out["usage"]["agy_tokens"], out["usage"]["claude_calls"]), (1, 125, 0))

    def test_translate(self):
        ttr.TranslateRunTest.setUp(self)
        self.addCleanup(self.tmp.cleanup)
        tmp_.ExplainTranslateEffort.prefs(self, {"format": pm.FORMAT, "features": {"translate": {"engine": "agy", "model": "gemini-4-carbon"}}})
        log = self.t / "fake.log"
        agy = agy_on(self, lambda p: self.fake(p, None, log, "m", 1)["text"])
        with mock.patch.object(pr, "call_claude_bounded") as claude, mock.patch.object(pr, "call_codex_text") as codex:
            code, out = ttr.TranslateRunTest.main(self, "translate", ttr.CK, "--chunk-pages", "1")
        claude.assert_not_called()
        codex.assert_not_called()
        self.assertEqual((code, out["status"]), (0, "passed"), out)
        self.assertEqual({c["argv"][c["argv"].index("--model") + 1] for c in agy.mains()}, {"gemini-4-carbon-medium"})
        st = ttr.TranslateRunTest.state(self, out["run_id"])
        att = st["translate_attempts"]
        self.assertEqual(len(att), len(agy.mains()))
        self.assertTrue(all(x["cost_unknown"] and x["cost_usd"] is None and x["engine"] == "agy" and x["usage"]["total_tokens"] == 125
                            for x in att), att)
        self.assertEqual(st["translate_limits"]["max_calls"], 3 * 3 + 3)       # 호출 수 상한은 그대로
        doc = json.loads(next((self.out / out["run_id"]).glob("*-ko.json")).read_text("utf-8"))
        self.assertEqual(doc["agent"], "agy")
        self.assertIn("agent: agy", next((self.out / out["run_id"]).glob("*-ko.md")).read_text("utf-8"))

    def test_ideas(self):
        tid.IdeasRunTests.setUp(self)
        agy = agy_on(self, lambda p: tid.GOOD)
        with mock.patch.object(pr, "call_claude_bounded") as claude, mock.patch.object(pr, "call_codex_bounded") as codex:
            code, out = tid.IdeasRunTests.run_ideas(self, tid.IdeasRunTests.req2(self, engine="agy", model="gemini-4-hydrogen", effort="low"))
        self.assertEqual(code, 0, out)
        claude.assert_not_called()
        codex.assert_not_called()
        self.assertEqual([c["argv"][c["argv"].index("--model") + 1] for c in agy.mains()], ["gemini-4-hydrogen-low"])
        self.assertEqual((out["status"], out["engine"], out["cost_usd"], out["tokens"]["total_tokens"]), ("generated", "agy", None, 125))
        for bad in (dict(engine="agy", model="gemini-4-neon"), dict(engine="agy", model="opus", effort="low"),
                    dict(engine="agy", model="gemini-4-neon", effort="xhigh")):
            with self.subTest(bad=bad):
                code, out = tid.IdeasRunTests.run_ideas(self, tid.IdeasRunTests.req2(self, **bad))
                self.assertEqual((out["failure"]["code"], out["model_called"]), ("input", False), out)

    def test_ideas_with_agy_off_is_refused_before_the_model(self):
        tid.IdeasRunTests.setUp(self)
        agy = agy_on(self)
        with mock.patch.dict(pr.SETTINGS, {"agy_command": ""}):
            code, out = tid.IdeasRunTests.run_ideas(self, tid.IdeasRunTests.req2(self, engine="agy", model="gemini-4-neon", effort="low"))
        self.assertEqual((code, out["failure"]["code"], out["model_called"]), (2, "cli_missing", False), out)
        self.assertEqual(agy.calls, [])


class AgyTutor(ttu.Base):
    """튜터·튜터 표본 검증 줄을 agy로. 짝은 author_engine으로 보고(agy ↔ agy 거절), 달러 상한은 Claude 예약만."""
    run_tutor = ttu.TutorRunTests.run_tutor

    def test_tutor_map_with_agy(self):
        agy = agy_on(self, lambda p: json.dumps(ttu.map_reply(), ensure_ascii=False))
        with mock.patch.object(pr, "call_claude_bounded") as claude, mock.patch.object(pr, "call_codex_bounded") as codex:
            code, out = self.run_tutor(dict(ttu.REQ["map"], engine="agy", model="gemini-4-carbon", effort="medium"))
        claude.assert_not_called()
        codex.assert_not_called()
        self.assertEqual((code, out["status"], out["engine"], out["cost_usd"], out["cost_unknown"]), (0, "done", "agy", None, True), out)
        self.assertEqual(out["tokens"]["total_tokens"], 125)
        self.assertEqual([c["argv"][c["argv"].index("--model") + 1] for c in agy.mains()], ["gemini-4-carbon-medium"])

    def test_verify_pairs_follow_the_author_engine(self):
        reply = {"items": [{"n": 1, "score": 2, "evidence": [ttu.QUOTE]}, {"n": 3, "score": 8, "evidence": [ttu.QUOTE]}]}
        agy = agy_on(self, lambda p: json.dumps(reply, ensure_ascii=False))
        req = dict(ttu.REQ["verify"], engine="agy", model="gemini-4-neon", effort="medium")
        for author in ("claude", "codex"):                                     # agy 검증 + Claude·Codex 튜터 = 통과
            with self.subTest(author=author), mock.patch.object(pr, "call_claude_bounded") as c, mock.patch.object(pr, "call_codex_bounded") as x:
                code, out = self.run_tutor(dict(req, author_engine=author) if author != "claude" else req)
                self.assertEqual((code, out["engine"]), (0, "agy"), out)
                c.assert_not_called()
                x.assert_not_called()
        n = len(agy.mains())
        code, out = self.run_tutor(dict(req, author_engine="agy"))           # agy ↔ agy = 거절(예약·호출 전)
        self.assertEqual((code, out["failure"]["code"], out["model_called"]), (2, "input", False), out)
        self.assertIn("같은 엔진", out["failure"]["detail"])
        self.assertEqual(len(agy.mains()), n)
        claude_req = dict(ttu.REQ["verify"], engine="claude", model="sonnet", author_engine="agy")
        claude_req.pop("effort")
        with mock.patch.object(pr, "call_claude_bounded", return_value={"text": json.dumps(reply), "models": ["sonnet"], "cost_usd": 0.1,
                                                                          "session_id": "s", "safety_stops": 0, "argv": []}) as c:
            code, out = self.run_tutor(claude_req)                            # agy 튜터 + Claude 검증 = 통과(1회 $1)
        self.assertEqual((code, out["engine"]), (0, "claude"), out)
        self.assertEqual(c.call_args.kwargs.get("max_budget_usd"), 1.0)


class DefaultPathWithAgyOn(unittest.TestCase):
    """#102 교훈 1: agy_command를 적어 켜도 agy를 고른 줄이 없으면 Claude·Codex argv·stdin은 agy가 꺼졌을 때와 바이트까지 같고
    agy는 한 번도 실행하지 않는다(판 확인·사전 확인 포함). 기록의 versions에도 agy가 없다."""
    setUp, main, state = tmp_.ReadArgv.setUp, tmp_.ReadArgv.main, tmp_.ReadArgv.state

    def fake_cli(self, argv, cwd, stdin_text, log_path, timeout):
        self.stdins.append(stdin_text)
        return tmp_.ReadArgv.fake_cli(self, argv, cwd, stdin_text, log_path, timeout)

    def run_once(self, i, agy):
        self.argvs.clear()
        self.models.calls.clear()
        self.stdins = []
        runs, out = self.runs / str(i), self.out / str(i)
        never = mock.Mock(side_effect=AssertionError("agy를 실행했다"))
        with mock.patch.dict(pr.SETTINGS, {"agy_command": agy}), mock.patch.object(pr, "RUNS", runs), mock.patch.object(pr, "OUT_RUNS", out), \
                mock.patch.object(pr, "agy_version", never), mock.patch.object(pr, "run_cmd_bounded", never):
            code, res = self.main("read", tpr.CK)
        self.assertEqual(code, 0, res)
        rid = res["run_id"]
        norm = lambda s: s.replace(str(runs), "<RUNS>").replace(str(out), "<OUT>").replace(rid, "<ID>")   # noqa: E731
        st = json.loads((runs / rid / "state.json").read_text("utf-8"))
        return [(n, [norm(a) for a in argv]) for n, argv in self.argvs], [norm(s) for s in self.stdins], st, list(self.models.calls)

    def test_argv_and_stdin_are_the_same_bytes_with_agy_on(self):
        off = self.run_once(0, "")
        on = self.run_once(1, "agy")
        self.assertEqual(off[3], ["stage1", "read", "stage2", "spin"])
        self.assertEqual(on[0], off[0])                                      # argv(작성 Claude·검증 Codex)
        self.assertEqual(on[1], off[1])                                      # stdin 바이트
        self.assertEqual(on[3], off[3])
        self.assertTrue(off[0] and off[1])
        self.assertNotIn("agy", on[2]["versions"])
        self.assertEqual((on[2]["models"]["write"]["engine"], on[2]["models"]["check"]["engine"]), ("claude", "codex"))
        self.assertTrue(all(a[0] in (pr.SETTINGS["claude_command"], pr.SETTINGS["codex_command"]) for _, a in on[0]))


class DefaultPromptBytesWithAgyOn(tes.DefaultPromptBytes):
    """같은 기준(07be1ec 템플릿 바이트) 시험을 agy를 켠 채로 다시 돈다. agy는 실행하지 않는다."""

    def setUp(self):
        never = mock.Mock(side_effect=AssertionError("agy를 실행했다"))
        for p in (mock.patch.dict(pr.SETTINGS, {"agy_command": "agy"}), mock.patch.object(pr, "agy_version", never),
                  mock.patch.object(pr, "run_cmd_bounded", never)):
            p.start()
            self.addCleanup(p.stop)
        tes.DefaultPromptBytes.setUp(self)


class AgyTexts(unittest.TestCase):
    """기록·보고 글: Claude·Codex는 이 기능 전과 같은 글, agy는 '도구 없음'·'독립 Claude 검증'이라고 쓰지 않는다."""

    def test_labels(self):
        self.assertEqual(pr.checker_label({"engine": "codex", "model": "gpt-6.1-sol"}), "Codex gpt-6.1-sol read-only")
        self.assertEqual(pr.checker_label({"engine": "claude", "model": "opus"}), "Claude opus 도구 없음")
        self.assertEqual(pr.checker_label({"engine": "agy", "model": "gemini-4-neon", "effort": "medium"}),
                         "검증 엔진 Gemini(agy), 거부 규칙·감사, 모델 미확인(요청 gemini-4-neon-medium)")
        self.assertEqual((pr.checker_name("codex"), pr.checker_name("claude")), ("독립 Codex 검증", "독립 Claude 검증"))
        self.assertNotIn("도구 없음", pr.checker_name("agy"))
        self.assertEqual(pr.role_row({"engine": "claude", "model": "opus", "effort": None, "seen": ["opus"]}, "작성", {}), "| Claude | 요청 opus, 강도 기본, 사용 opus |")

    def test_cli_missing_points_to_the_enable_key(self):
        with mock.patch.dict(pr.SETTINGS, {"agy_command": ""}):
            self.assertIn("agy_command", pr.cli_missing("agy"))
            self.assertIn("학습 사용", pr.cli_missing("agy"))
            self.assertNotIn("agy", pr.cli_missing("codex"))

    def test_model_unavailable_text_stays_for_claude_and_codex(self):
        e = pr.call_error("codex rc=1, model gpt-x not found", "codex", "gpt-x")
        self.assertIn("settings.yaml의 codex_model(조교는 assistants.yaml의 model)을 쓸 수 있는 이름으로 바꾼다", e.detail)
        e = pr.call_error("agy rc=1: is not recognized as a known model", "agy", "gemini-4-neon-low")
        self.assertEqual(e.code, "model_unavailable")
        self.assertIn("agy models", e.detail)
        self.assertNotIn("agy_model", e.detail)

    def test_haiku_note_follows_the_real_role(self):
        """표시 6: haiku가 검증자(요청 모델)이면 '출력을 내지 않는다'를 쓰지 않는다(근거 run: Codex 작성·Claude haiku 검증)."""
        c = lambda m: {"engine": "claude", "model": m}                       # noqa: E731
        x = {"engine": "codex", "model": "gpt-6.2-sol"}
        aux = {"claude_model_usage": {"claude-opus-5-5": {}, "claude-haiku-5-5": {}}}
        self.assertIn("검증 요청 모델", pr.haiku_note({"write": x, "check": c("haiku")}, {"claude_model_usage": {"claude-haiku-5-5": {}}})[0])
        self.assertNotIn("출력을 내지 않는다", "".join(pr.haiku_note({"write": x, "check": c("haiku")}, aux)))
        self.assertIn("작성 요청 모델", pr.haiku_note({"write": c("claude-haiku-5-5"), "check": x}, aux)[0])
        self.assertIn("출력을 내지 않는다", pr.haiku_note({"write": c("opus"), "check": x}, aux)[0])       # 보조 호출만 있을 때(지금 글)
        self.assertEqual(pr.haiku_note({"write": c("opus"), "check": x}, {"claude_model_usage": {"claude-opus-5-5": {}}}), [])

    def test_agy_untested(self):
        self.assertEqual([pr.agy_untested(v) for v in (None, "1.5.30", "agy 1.5.30 (abc)", "1.5.25", "1.5.31", "확인 실패: x")],
                         [False, False, False, True, True, True])


PREFLIGHT_HANG = """import json, sys, time
a = sys.argv[1:]
with open({log!r}, "a", encoding="utf-8") as f:
    f.write(json.dumps({{"argv": a}}) + "\\n")
if a[:2] == ["-p", "/permissions"]:
    print(json.dumps({turn!r}), flush=True)
    time.sleep(30)
elif a[2:5] == ["conversations", "clean", "--yes"]:
    print("Deleted 1 conversation(s)")
else:
    sys.exit(9)
"""

VERSION_FAKE = """import json, os, sys
with open({log!r}, "a", encoding="utf-8") as f:
    f.write(json.dumps({{"argv": sys.argv[1:], "env": os.environ.get("AGY_CLI_DISABLE_AUTO_UPDATE")}}) + "\\n")
print("1.5.25")
"""


@unittest.skipIf(os.name == "nt", "가짜 agy를 #! 스크립트로 만든다(Windows는 .cmd가 필요)")
class AgyVersionLogFile(unittest.TestCase):
    """Codex 검토 F3: agy 판 확인도 임시 폴더의 --log-file로(대역 없이 가짜 실행 파일로 잡는다). Claude·Codex의 --version은 그대로."""

    def test_version_runs_with_a_temp_log_file(self):
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        log, cli = d / "calls.jsonl", d / "agy"
        cli.write_text(f"#!{sys.executable}\n" + VERSION_FAKE.format(log=str(log)), "utf-8")
        cli.chmod(cli.stat().st_mode | stat.S_IXUSR)
        with mock.patch.dict(pr.SETTINGS, {"agy_command": str(cli)}), mock.patch.dict(pr.AGY_VERSION, clear=True):
            self.assertEqual(pr.agy_version(), "1.5.25")
            self.assertEqual(pr.agy_version(), "1.5.25")                     # 프로세스마다 1회
        calls = [json.loads(x) for x in log.read_text("utf-8").splitlines()]
        self.assertEqual(len(calls), 1)
        argv = calls[0]["argv"]
        self.assertEqual((argv[0], argv[2], calls[0]["env"]), ("--log-file", "--version", "true"))
        self.assertEqual(Path(argv[1]).name, "agy-version.log")
        self.assertFalse(Path(argv[1]).parent.exists())                       # 끝나면 지운 임시 폴더
        self.assertFalse(Path(argv[1]).resolve().is_relative_to(REPO))
        with mock.patch.object(pr.paper_os.subprocess, "run", side_effect=OSError("x")) as run:
            with self.assertRaises(OSError):
                pr.paper_os.cli_version("claude")
        self.assertEqual(run.call_args[0][0][1:], ["--version"])            # 공통 cli_version의 기본 argv는 그대로


DOCTOR_FAKE = """import json, os, sys, time
a, logf = sys.argv[1:], None
if a[:1] == ["--log-file"]:
    logf, a = a[1], a[2:]
with open({log!r}, "a", encoding="utf-8") as f:
    f.write(json.dumps({{"argv": a, "logf": logf, "env": os.environ.get("AGY_CLI_DISABLE_AUTO_UPDATE"), "cwd": os.getcwd(),
                         "stdin": sys.stdin.read()}}) + "\\n")
TURN, TURN_AT, HANG = {turn!r}, {turn_at!r}, {hang!r}
if a == ["--version"]:
    print({version!r})
elif a == ["--help"]:
    print("Usage: agy [options]\\n" + "\\n".join("  " + o + " <v>" for o in {options!r}))
elif a == ["models"]:
    print("\\n".join({slugs!r}))
elif (TURN or HANG) and a[:1] == ["-p"] and a[1] in TURN_AT:
    if HANG == "before":
        open({log!r} + ".hang", "w").close()                     # 멈추기 직전 표지(취소 시험이 이것을 보고 SIGINT를 보낸다)
        time.sleep(30)
    if TURN:
        print(json.dumps(TURN), flush=True)
    if HANG:
        open({log!r} + ".hang", "w").close()
        time.sleep(30)
elif a[:2] == ["-p", "/permissions"]:
    print({perm!r})
    if {perm_err!r}:
        print({perm_err!r}, file=sys.stderr)
elif a[:2] == ["-p", "/hooks"]:                                  # 1.5.30처럼 cwd의 .agents/hooks.json(doctor가 쓴 우리 훅)도 싣는다
    v = json.loads({hooks!r}) if {ours!r} else None
    data = v["command"].get("data") if isinstance(v, dict) and isinstance(v.get("command"), dict) else None
    if isinstance(data, dict) and isinstance(data.get("hooks"), list):
        data["hooks"] += hooks_seen(os.getcwd())
        print(json.dumps(v))
    else:
        print({hooks!r})
    sys.stdout.flush()
    if {hooks_mode!r} == "padded":                               # Codex R1: 올바른 JSON 뒤 1 MiB 공백 + 덧붙은 글(잘라 받으면 통과하던 꼴)
        sys.stdout.write(" " * 1048576 + "INVALID-TRAILING-DATA\\n")
    elif {hooks_mode!r} in ("fork", "setsid", "setsid_alive"):  # Codex R2·R3: 자손이 stdout·stderr를 쥔 채 40초 남고 부모는 0으로 끝남
        if os.fork() == 0:
            if {hooks_mode!r} != "fork":                         # R3·R4: 자손이 새 세션으로 원래 그룹을 벗어난다
                os.setsid()
            with open({log!r} + ".child", "w") as f:
                f.write(str(os.getpid()))
            time.sleep(40)
            os._exit(0)
        while not os.path.exists({log!r} + ".child"):
            time.sleep(0.01)
        if {hooks_mode!r} == "setsid_alive":                     # Codex R4: 부모도 끝나지 않는다(시간 초과)
            time.sleep(40)
elif a[:2] == ["-p", "/config"]:
    print({config!r})
elif a[:3] == ["conversations", "clean", "--yes"] and len(a) == 4:
    print("Deleted 1 conversation(s)")
elif a[:2] == ["conversations", "clean"]:
    print("Error: conversation not found", file=sys.stderr)
    sys.exit(1)
else:
    print("모델을 부르는 인자: " + " ".join(a), file=sys.stderr)
    sys.exit(9)
"""


@unittest.skipIf(os.name == "nt", "가짜 agy를 #! 스크립트로 만든다(Windows는 .cmd가 필요)")
class DoctorAgy(unittest.TestCase):
    """doctor의 agy 점검: 꺼져 있으면 아무것도 실행하지 않고, 켜져 있으면 쿼터 0인 명령만(판·도움말·models·/permissions·/hooks·/config)
    자동 업데이트를 끈 채 빈 임시 폴더에서 실행한다. 프롬프트(stdin)는 보내지 않는다."""

    def fake(self, version="agy 1.5.30", deny=agy_cli.DENY, credits=False, perm_err="", turn=None,
             turn_at=("/permissions", "/hooks", "/config"), hang=None, hooks=None, config=None, hooks_out=None, config_out=None, ours=True,
             hooks_response="", hooks_mode=None):
        """슬래시 명령 출력은 1.5.25·1.5.30 실제 꼴(slash_out). hooks·config는 data 덮어쓰기, *_out은 출력 글 그대로(모르는 꼴 시험).
        ours: /hooks에 cwd의 .agents/hooks.json(doctor가 쓴 우리 훅)을 더 싣는다(False면 실리지 않은 agy).
        hooks_response: /hooks의 response 글. hooks_mode: /hooks 출력 뒤 "padded"(1 MiB 공백 덧붙임)·"fork"(자손이 파이프를 쥠)·
        "setsid"(자손이 세션을 벗어나 파이프를 쥠)·"setsid_alive"(그에 더해 부모도 끝나지 않음). 자손 PID는 <log>.child."""
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        log, cli, self.brain = d / "calls.jsonl", d / "agy", d / "brain"
        self.brain.mkdir()
        self.enterContext(mock.patch.object(agy_cli, "BRAIN", self.brain))   # 사용자의 ~/.gemini를 보지도 지우지도 않게
        brain_stand_in(self, self.brain)
        cfg = CONFIG_DATA | {"useG1Credits": credits, "permissions": {"deny": list(deny)}} | (config or {})
        outs = {"perm": perm_out(perm_scopes(deny)),
                "hooks": hooks_out or slash_out("hooks", HOOKS_DATA if hooks is None else hooks, response=hooks_response),
                "config": config_out or slash_out("config", {"config": cfg})}
        cli.write_text(f"#!{sys.executable}\nimport json, os\n" + inspect.getsource(hooks_seen) +
                       DOCTOR_FAKE.format(log=str(log), version=version, options=list(agy_cli.OPTIONS), slugs=list(doctor.AGY_SLUGS),
                                          perm_err=perm_err, turn=turn, turn_at=list(turn_at), hang=hang, ours=ours, hooks_mode=hooks_mode,
                                          **outs), "utf-8")
        cli.chmod(cli.stat().st_mode | stat.S_IXUSR)
        return str(cli), log

    def calls(self, log):
        return [json.loads(x) for x in log.read_text("utf-8").splitlines()]

    @staticmethod
    def gone(pid):
        """자손 PID가 사라졌는가(끝난 자손은 init이 거둔다. 잠깐 좀비일 수 있어 10초까지 본다)."""
        for _ in range(200):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            time.sleep(0.05)
        return False

    def test_off_runs_nothing(self):
        with mock.patch.object(doctor, "_run", side_effect=AssertionError("실행함")):
            a = doctor.check_agy("")
            res = doctor.check(claude="no-such-claude-cli", codex="no-such-codex-cli")   # 설정의 agy_command(시험 자료 폴더 = 빈 칸)
        self.assertEqual((a["off"], a["path"], a["problems"], a["warnings"]), (True, None, [], []))
        self.assertEqual(res["agy"]["off"], True)
        self.assertIn("Gemini(agy, 선택): 꺼짐", doctor.show(res))

    def test_missing_command_is_a_problem_without_running(self):
        a = doctor.check_agy("no-such-agy-cli")
        self.assertEqual((a["off"], a["path"]), (False, None))
        self.assertIn("agy_command", a["problems"][0])

    def test_fake_agy_passes_and_only_quota_free_commands_run(self):
        cli, log = self.fake()
        a = doctor.check_agy(cli)
        self.assertEqual((a["problems"], a["version"], a["logged_in"], a["missing_options"], a["models_missing"], a["hooks"], a["hook_names"]),
                         ([], "1.5.30", True, [], [], 1, ["status-bell, 동작 5개"]))   # 꺼진 훅(old-notes)·우리 훅 2개는 세지 않는다
        self.assertEqual((a["our_hooks"], a["unsupported"]), ("실림", None))      # 실행기와 같은 훅 파일을 임시 작업 폴더에 써 두고 /hooks로 확인
        self.assertFalse(any("도구 거부 훅" in w for w in a["warnings"]), a["warnings"])
        self.assertIn("켜진 훅: 1개(status-bell, 동작 5개)(전역 훅은 agy 호출마다 실행된다. 명령 내용은 보이지 않는다)", a["warnings"])
        self.assertNotIn("fake-hook-command", json.dumps(a, ensure_ascii=False))       # 훅 명령 글은 보이지도 담지도 않는다
        self.assertFalse(any("판" in w and "시험한 판" in w for w in a["warnings"]), a["warnings"])
        self.assertFalse(any("/config" in w for w in a["warnings"]), a["warnings"])
        self.assertTrue(any("학습 사용" in w for w in a["warnings"]))
        got = self.calls(log)
        self.assertEqual([c["argv"][:2] for c in got], [["--version"], ["--help"], ["models"], ["-p", "/permissions"], ["-p", "/hooks"], ["-p", "/config"]])
        for c in got:
            self.assertEqual((c["env"], c["stdin"]), ("true", ""))           # 자동 업데이트 끔, 프롬프트 없음
            self.assertFalse(Path(c["cwd"]).resolve().is_relative_to(REPO))
            self.assertFalse(Path(c["cwd"]).exists())                        # 끝나면 지운 임시 폴더
            self.assertEqual(Path(c["logf"]).name, "agy-doctor.log")         # 로그도 그 임시 폴더로(하위 명령 앞)
            self.assertEqual(Path(c["logf"]).parent.name, Path(c["cwd"]).parent.name)
        sfile = got[3]["argv"][3]
        for c in got[3:]:                                                    # 슬래시 명령 셋 다 우리 세션 설정으로(/hooks 포함)
            self.assertEqual(c["argv"], ["-p", c["argv"][1], "--settings", sfile, "--output-format", "json"])
        self.assertEqual(Path(sfile).name, "agy-settings.json")

    def test_slash_turn_is_cleaned_and_the_rest_is_skipped(self):
        """F2: 판·설정이 바뀌어 -p /permissions가 모델 턴이 되면 그 대화를 지우고(brain 포함) 문제로 남기며 /hooks·/config는 하지 않는다."""
        turn = {"conversation_id": CID, "status": "SUCCESS", "response": "모델 답", "num_turns": 1, "usage": {"total_tokens": 14000}}
        cli, log = self.fake(turn=turn)
        (self.brain / CID).mkdir()
        a = doctor.check_agy(cli)
        got = self.calls(log)
        self.assertEqual([c["argv"][:2] for c in got], [["--version"], ["--help"], ["models"], ["-p", "/permissions"], ["conversations", "clean"]])
        self.assertEqual((got[-1]["argv"], Path(got[-1]["logf"]).name), (["conversations", "clean", "--yes", CID], "agy-clean.log"))
        self.assertTrue(any("/permissions이 슬래시 명령으로 처리되지 않고 모델 턴이 됨" in p and "대화 지움 예, brain 지움" in p
                            for p in a["problems"]), a["problems"])
        self.assertEqual((list(self.brain.iterdir()), a["hooks"]), ([], None))

    def test_slash_turn_then_timeout_is_cleaned_and_stops(self):
        """Codex 검토 F2 재현(doctor): /permissions가 턴 JSON을 출력·flush한 뒤 멈춰 시간 초과가 나도 받은 출력의 바깥 UUID로 그 대화를
        지우고 원래 사유를 남기며 /hooks·/config는 하지 않는다. 출력 전에 멈추면 지우지 않고 그 사실과 사유를 남기고 역시 멈춘다."""
        turn = {"conversation_id": CID, "status": "SUCCESS", "response": "model answer", "num_turns": 1, "usage": {"total_tokens": 5}}
        for hang, want, last in (("after", "대화 지움 예, brain 지움", ["conversations", "clean"]),
                                 ("before", "끝나지 않음(턴이 됐을 수 있으나 받은 출력에 대화 ID가 없어 지우지 않음)", ["-p", "/permissions"])):
            with self.subTest(hang=hang), mock.patch.object(doctor, "TIMEOUT", 5):
                cli, log = self.fake(turn=turn, turn_at=("/permissions",), hang=hang)
                (self.brain / CID).mkdir()
                a = doctor.check_agy(cli)
                got = self.calls(log)
                self.assertEqual([c["argv"][:2] for c in got][3:], [["-p", "/permissions"]] + ([last] if last[0] == "conversations" else []))
                self.assertTrue(any(want in p and "원래 사유: TimeoutExpired" in p and "나머지 슬래시 명령은 하지 않았다" in p
                                    for p in a["problems"]), a["problems"])
                self.assertEqual((self.brain / CID).exists(), hang == "before")

    @unittest.skipUnless(threading.current_thread() is threading.main_thread(), "SIGINT 처리기는 주 스레드에서만 건다")
    def test_cancel_during_a_slash_command_cleans_the_printed_conversation(self):
        """Codex 재검토 F2 잔여 재현: /permissions가 턴 JSON을 출력·flush하고 멈춘 사이 doctor에 진짜 SIGINT(Ctrl+C)가 오면 받은 출력의
        바깥 UUID로 그 대화를 1회 지우고(brain 포함) stderr로 알린 뒤 원래 KeyboardInterrupt를 올린다. /hooks·/config는 부르지 않는다.
        출력 전 취소면 지우지 않고 그 사유를, 정리 중 두 번째 취소면 정리를 멈추고 원래 취소를 올린다."""
        turn = {"conversation_id": CID, "status": "SUCCESS", "response": "model answer", "num_turns": 1, "usage": {"total_tokens": 5}}
        old = signal.signal(signal.SIGINT, signal.default_int_handler)
        self.addCleanup(signal.signal, signal.SIGINT, old)

        def sigint_when_hanging(mark, done):
            def go():
                end = time.monotonic() + 15
                while not mark.exists() and not done.is_set() and time.monotonic() < end:
                    time.sleep(0.02)
                if mark.exists() and not done.is_set():                  # 표지가 없거나 이미 끝났으면 보내지 않는다(다른 곳을 끊지 않게)
                    os.kill(os.getpid(), signal.SIGINT)
            threading.Thread(target=go, daemon=True).start()
        for hang, second, want, cleaned in (("after", False, "모델 턴(대화 ID " + CID, True),
                                            ("before", False, "정리 안 함: 받은 출력에 바깥 대화 ID가 없음", False),
                                            ("after", True, "취소 뒤 정리를 멈춤(KeyboardInterrupt)", False)):
            with self.subTest(hang=hang, second=second), mock.patch.object(doctor, "TIMEOUT", 60):
                cli, log = self.fake(turn=turn, turn_at=("/permissions",), hang=hang)
                (self.brain / CID).mkdir()
                err = io.StringIO()
                stop = mock.patch.object(agy_cli, "clean", side_effect=KeyboardInterrupt("second")) if second else contextlib.nullcontext()
                done = threading.Event()
                sigint_when_hanging(Path(str(log) + ".hang"), done)
                try:
                    with self.assertRaises(KeyboardInterrupt) as cm, contextlib.redirect_stderr(err), stop:
                        doctor.check_agy(cli)
                finally:
                    done.set()
                self.assertNotEqual(cm.exception.args, ("second",))              # 원래 취소가 올라온다
                self.assertIn(want, err.getvalue())
                if cleaned:
                    self.assertIn("대화 지움 예, brain 지움", err.getvalue())
                    self.assertIn("나머지 슬래시 명령은 하지 않았다", err.getvalue())
                got = [c["argv"] for c in self.calls(log)][3:]
                self.assertEqual(got, [["-p", "/permissions", *got[0][2:]]] + ([["conversations", "clean", "--yes", CID]] if cleaned else []))
                self.assertEqual((self.brain / CID).exists(), not cleaned)
                if not cleaned:
                    (self.brain / CID).rmdir()

    def test_hooks_count_reads_the_real_shape_only(self):
        """G2: 켜진 훅은 command.name "hooks"의 command.data.hooks 목록에서 enabled true인 묶음만 센다(이름·동작 수만, 명령 글 없음).
        모르는 꼴(옛 가정의 [] 글, 다른 command.name, hooks가 목록 아님, enabled가 bool 아님, data에 hooks 없음)은 '확인하지 못함'."""
        off = {"hooks": [h | {"enabled": False} for h in HOOKS_DATA["hooks"]]}
        odd = {"hooks": [HOOKS_DATA["hooks"][0] | {"name": "bell\x1b[31m\n"}]}           # ECC: 이름의 제어 문자는 보이지 않는다
        bad_enabled = {"hooks": [HOOKS_DATA["hooks"][0] | {"enabled": "true"}]}
        for kw, want, names in (({"hooks": off}, 0, []), ({"hooks": {"hooks": []}}, 0, []), ({"hooks": odd}, 1, ["bell[31m, 동작 5개"]),
                                ({"hooks_out": "[]"}, None, []), ({"hooks_out": slash_out("config", HOOKS_DATA)}, None, []),
                                ({"hooks": {"hooks": {"status-bell": True}}}, None, []), ({"hooks": bad_enabled}, None, []),
                                ({"hooks": {}}, None, [])):
            with self.subTest(kw=str(kw)[:60]):
                cli, _ = self.fake(**kw)
                a = doctor.check_agy(cli)
                self.assertEqual((a["hooks"], a["hook_names"], a["problems"]), (want, names, []))
                self.assertIn("켜진 훅: " + ("확인하지 못함" if want is None else f"{want}개"), " ".join(a["warnings"]))

    def test_config_reads_the_real_shape_and_warns(self):
        """G3: /config는 command.data.config에서 useG1Credits false·toolPermission strict·agentMode 빈 글·permissions.deny = DENY를 본다.
        하나라도 다르면 그 칸의 경고, 모르는 꼴(옛 가정의 {"useG1Credits": false})이면 확인하지 못했다는 경고(실행은 막지 않음)."""
        for kw, want in (({"config": {"toolPermission": "default"}}, ["toolPermission"]), ({"config": {"agentMode": "fast"}}, ["agentMode"]),
                         ({"config": {"permissions": {"deny": list(agy_cli.DENY[:-1])}}}, ["permissions.deny"]),
                         ({"config": {"permissions": {"deny": [*agy_cli.DENY, "x(*)"]}}}, ["permissions.deny"]),
                         ({"config": {"useG1Credits": None}}, ["useG1Credits"]),
                         ({"config_out": json.dumps({"useG1Credits": False})}, ["꼴을 알아보지 못해"]),
                         ({"config_out": slash_out("hooks", {"config": CONFIG_DATA})}, ["꼴을 알아보지 못해"])):
            with self.subTest(kw=str(kw)[:60]):
                cli, _ = self.fake(**kw)
                a = doctor.check_agy(cli)
                got = [w for w in a["warnings"] if "/config" in w]
                self.assertEqual(len(got), len(want), got)
                for w, key in zip(got, want):
                    self.assertIn(key, w)
                self.assertEqual(a["problems"], [])

    def test_hooks_turn_is_cleaned_and_config_is_skipped(self):
        """/hooks도 같은 세션 설정(--settings)으로 돌고, 턴이 되면 그 대화를 지우고 문제로 남긴 뒤 /config는 하지 않는다."""
        turn = {"conversation_id": CID, "status": "SUCCESS", "response": "모델 답", "num_turns": 1}
        cli, log = self.fake(turn=turn, turn_at=("/hooks",))
        a = doctor.check_agy(cli)
        got = self.calls(log)
        self.assertEqual([c["argv"][:2] for c in got[3:]], [["-p", "/permissions"], ["-p", "/hooks"], ["conversations", "clean"]])
        self.assertEqual(got[4]["argv"][2:4], ["--settings", got[3]["argv"][3]])
        self.assertTrue(any("/hooks이 슬래시 명령으로 처리되지 않고 모델 턴이 됨" in p and "대화 지움 예, brain 없음" in p for p in a["problems"]),
                        a["problems"])
        self.assertFalse(any("거부 규칙 6개" in p for p in a["problems"]), a["problems"])    # /permissions는 정상으로 읽었다

    def test_hooks_output_stays_in_memory(self):
        """Codex F4(doctor): /hooks 출력은 임시 파일 없이 파이프로 메모리에만 받는다. 다른 슬래시 명령은 지금처럼 임시 파일.
        시간 초과여도 그때까지 받은 것을 돌려준다."""
        cli, _ = self.fake()
        real, seen = doctor._run3, {}
        no_file = mock.patch.object(doctor.tempfile, "TemporaryFile", side_effect=AssertionError("임시 파일을 만듦"))

        def spy(argv, env=None, cwd=None, partial=None, memory=False):
            if "-p" in argv:
                seen[argv[argv.index("-p") + 1]] = memory
            if memory:
                with no_file:
                    return real(argv, env, cwd, partial, memory)
            return real(argv, env, cwd, partial, memory)
        with mock.patch.object(doctor, "_run3", spy):
            a = doctor.check_agy(cli)
        self.assertEqual((a["our_hooks"], a["problems"], seen), ("실림", [], {"/permissions": False, "/hooks": True, "/config": False}))
        with mock.patch.object(doctor, "TIMEOUT", 1), no_file:
            rc, out, err = doctor._run3([sys.executable, "-c", "import time; print('LEAK-0000', flush=True); time.sleep(10)"], memory=True)
        self.assertEqual((rc, out), (None, "LEAK-0000\n"))
        self.assertIn("TimeoutExpired", err)
        with no_file:                                                         # 받는 상한 1 MiB: 넘는 것은 보관하지 않고, 넘으면 실패(Codex R1)
            rc, out, err = doctor._run3([sys.executable, "-c", "import sys; sys.stdout.write('x' * 3_000_000)"], memory=True)
        self.assertEqual((rc, len(out)), (None, 1_048_576))
        self.assertIn("출력이 1 MiB를 넘음(stdout 3000000바이트, stderr 0바이트)", err)

    def test_hooks_output_over_cap_is_not_ok(self):
        """Codex R1: /hooks 출력이 1 MiB를 넘으면 잘린 앞부분이 올바른 JSON이어도 성공으로 보지 않는다(확인하지 못함 + 경고·문제).
        response의 표식은 사람용 출력·JSON 어디에도 없다. stdout·stderr 각각 넘음도 멈추지 않고 실패로 끝난다."""
        cli, _ = self.fake(hooks_response="status-bell\tPreToolUse\techo LEAK-0000", hooks_mode="padded")
        a = doctor.check_agy(cli)
        self.assertNotEqual(a["our_hooks"], "실림")
        self.assertTrue(any("실리는지 확인하지 못함" in w for w in a["warnings"]), a["warnings"])
        self.assertTrue(any("출력이 1 MiB를 넘음" in w for w in a["problems"]), a["problems"])
        shown = doctor.show(doctor.check(claude="no-such-claude-cli", codex="no-such-codex-cli", agy=cli))
        self.assertNotIn("LEAK-0000", json.dumps(a, ensure_ascii=False) + shown)
        for code, want in (("sys.stdout.write('x' * 2_000_000)", "stdout 2000000바이트, stderr 0바이트"),
                           ("sys.stderr.write('x' * 3_000_000)", "stdout 0바이트, stderr 3000000바이트")):
            with self.subTest(want=want):
                t0 = time.monotonic()
                rc, _, err = doctor._run3([sys.executable, "-c", f"import sys; {code}"], memory=True)
                self.assertEqual(rc, None)
                self.assertIn(f"출력이 1 MiB를 넘음({want})", err)
                self.assertLess(time.monotonic() - t0, 15)

    def test_hooks_descendant_holding_pipes_fails_and_is_cleaned(self):
        """Codex R2: 부모는 0으로 끝났는데 자손이 stdout·stderr를 쥐고 있으면 그 프로세스 그룹을 끝내고 성공으로 보지 않는다.
        제한 시간 안에 돌아오고, 읽기 스레드·자손이 남지 않는다. 자손 없는 /hooks는 그대로 실린다(test_fake_agy_passes...)."""
        cli, log = self.fake(hooks_mode="fork")
        child = Path(f"{log}.child")
        self.addCleanup(lambda: child.exists() and not self.gone(int(child.read_text())) and os.kill(int(child.read_text()), 9))
        before = set(threading.enumerate())
        t0 = time.monotonic()
        with mock.patch.object(doctor, "TIMEOUT", 3):                         # R3 뒤로는 EOF를 TIMEOUT까지 기다린 뒤 그룹을 끝낸다
            a = doctor.check_agy(cli)
        self.assertLess(time.monotonic() - t0, 15)
        self.assertNotEqual(a["our_hooks"], "실림")
        self.assertTrue(any("출력 파이프가 닫히지 않음" in w for w in a["problems"]), a["problems"])
        self.assertTrue(any("실리는지 확인하지 못함" in w for w in a["warnings"]), a["warnings"])
        self.assertEqual([t for t in set(threading.enumerate()) - before if t.is_alive()], [])
        self.assertTrue(self.gone(int(child.read_text())), "자손이 남았다")

    def test_hooks_never_signals_a_reaped_child(self):
        """Codex R3: 회수한 자식의 PID로는 신호를 보내지 않는다(그 숫자는 다른 세션 리더의 PID·PGID로 다시 쓰일 수 있다).
        자손이 setsid로 그룹을 벗어나 파이프를 쥐면 회수 전에 그룹째 끝내고, 그 뒤로는 신호 없이 실패(읽기 스레드가 남음)로 끝낸다.
        Popen·killpg는 통과형으로 감싸 실제로 호출한다. 자손 없는 정상 /hooks는 신호 없이 2초 안에 끝난다."""
        procs, sent = [], []
        real_popen, real_killpg = subprocess.Popen, os.killpg

        def popen(*a, **k):
            procs.append(real_popen(*a, **k))
            return procs[-1]

        def killpg(pgid, sig):                                                # 그 그룹 리더(Popen)의 회수 여부를 신호 직전에 적는다
            sent.append([p.returncode for p in procs if p.pid == pgid])
            return real_killpg(pgid, sig)
        normal, _ = self.fake()
        cli, log = self.fake(hooks_mode="setsid")
        child = Path(f"{log}.child")
        self.addCleanup(lambda: child.exists() and not self.gone(int(child.read_text())) and os.kill(int(child.read_text()), 9))
        work = self.enterContext(tempfile.TemporaryDirectory())
        with mock.patch.object(doctor.subprocess, "Popen", popen), mock.patch.object(doctor.os, "killpg", killpg):
            t0 = time.monotonic()
            rc, out, _ = doctor._run3([normal, "-p", "/hooks", "--output-format", "json"], cwd=work, memory=True)
            self.assertLess(time.monotonic() - t0, 2)
            self.assertEqual((rc, json.loads(out)["command"]["name"], sent), (0, "hooks", []))
            before = set(threading.enumerate())
            t0 = time.monotonic()
            with mock.patch.object(doctor, "TIMEOUT", 3):
                a = doctor.check_agy(cli)
            self.assertLess(time.monotonic() - t0, 3 + 2 + 4)            # TIMEOUT + 2초 join + 여유
        self.assertEqual(sent, [[None]])                                      # 회수 전 한 번뿐(회수 뒤 호출이 있으면 [0])
        self.assertNotEqual(a["our_hooks"], "실림")
        self.assertTrue(any("출력 파이프가 닫히지 않음" in w and "읽기 스레드가 남음" in w for w in a["problems"]), a["problems"])
        self.assertTrue(any("실리는지 확인하지 못함" in w for w in a["warnings"]), a["warnings"])
        os.kill(int(child.read_text()), signal.SIGKILL)                       # 세션을 벗어난 자손은 구현이 끝내지 않는다: 시험이 끝낸다
        left = [t for t in set(threading.enumerate()) - before if t.is_alive()]
        self.assertTrue(left)
        for t in left:
            t.join(5)
        self.assertEqual([t for t in left if t.is_alive()], [])
        for s in (x for p in procs for x in (p.stdout, p.stderr) if x):      # 구현이 남긴(읽는 중이던) 파이프: 스레드가 끝났으니 닫는다
            s.close()
        self.assertTrue(self.gone(int(child.read_text())), "자손이 남았다")

    def test_hooks_timeout_keeps_timeout_in_the_reason_line(self):
        """Codex R4: 부모가 끝나지 않고(시간 초과) setsid 자손이 파이프를 쥐어 덧붙은 사유가 생겨도, 문제 글에 보이는 끝 줄(원래 사유)에
        시간 초과가 남는다(R3: 회수 뒤 신호 없음, 실패 판정은 그대로)."""
        procs, real_popen = [], subprocess.Popen

        def popen(*a, **k):
            procs.append(real_popen(*a, **k))
            return procs[-1]
        cli, log = self.fake(hooks_mode="setsid_alive")
        child = Path(f"{log}.child")
        self.addCleanup(lambda: child.exists() and not self.gone(int(child.read_text())) and os.kill(int(child.read_text()), 9))
        before = set(threading.enumerate())
        with mock.patch.object(doctor.subprocess, "Popen", popen), mock.patch.object(doctor, "TIMEOUT", 3):
            a = doctor.check_agy(cli)
        self.assertNotEqual(a["our_hooks"], "실림")
        self.assertTrue(any("원래 사유: 시간 초과(TimeoutExpired); 그래도 닫히지 않아 읽기 스레드가 남음." in w for w in a["problems"]),
                        a["problems"])
        os.kill(int(child.read_text()), signal.SIGKILL)                       # 세션을 벗어난 자손은 구현이 끝내지 않는다: 시험이 끝낸다
        left = [t for t in set(threading.enumerate()) - before if t.is_alive()]
        for t in left:
            t.join(5)
        self.assertEqual([t for t in left if t.is_alive()], [])
        for s in (x for p in procs for x in (p.stdout, p.stderr) if x):
            s.close()
        self.assertTrue(self.gone(int(child.read_text())), "자손이 남았다")

    def test_our_hooks_must_load_as_written(self):
        """doctor도 실행기와 같은 훅 파일을 써 두고 /hooks에 쓴 그대로 실리는지 본다. 아니면 경고(실행기는 사전 확인에서 멈춘다).
        /hooks 꼴을 알아보지 못하면 확인하지 못했다는 경고. 경고에는 다른 칸 이름만 담고 훅 명령 글은 담지 않는다."""
        fake_alive = {"name": "paper-alive", "enabled": True, "source": "config/hooks.json", "actions": HOOK_ACTIONS[:1]}
        for kw, want, warn in (({"ours": False}, "paper-deny-all 0개; paper-alive 0개", "쓴 그대로 실리지 않음"),
                               ({"hooks": {"hooks": [*HOOKS_DATA["hooks"], fake_alive]}}, "paper-alive 2개", "쓴 그대로 실리지 않음"),
                               ({"hooks_out": "[]"}, None, "실리는지 확인하지 못함")):
            with self.subTest(kw=str(kw)[:50]):
                cli, _ = self.fake(**kw)
                a = doctor.check_agy(cli)
                self.assertEqual((a["our_hooks"], a["problems"]), (want, []))
                self.assertTrue(any(warn in w for w in a["warnings"]), a["warnings"])
                self.assertNotIn("fake-hook-command", json.dumps(a, ensure_ascii=False))

    def test_windows_runs_nothing_and_shows_unsupported(self):
        cli, log = self.fake()
        with win(), mock.patch.dict(doctor.SETTINGS, {"agy_command": cli}):
            a = doctor.check_agy(cli)
            res = doctor.check(claude="no-such-claude-cli", codex="no-such-codex-cli")
        self.assertEqual((a["unsupported"], a["path"], a["version"]), (pm.UNSUPPORTED, shutil.which(cli), None))
        self.assertTrue(a["problems"][0].startswith(pm.UNSUPPORTED), a["problems"])
        self.assertFalse(log.exists())                                       # 아무것도 실행하지 않았다
        self.assertIn(f"Gemini(agy, 선택): Windows 미지원({pm.UNSUPPORTED}", doctor.show(res))

    def test_untested_version_missing_rule_and_credits_are_reported(self):
        cli, _ = self.fake(version="1.6.0", deny=agy_cli.DENY[:-1], credits=True)
        a = doctor.check_agy(cli)
        self.assertTrue(any("1.6.0" in w and "1.5.30" in w for w in a["warnings"]), a["warnings"])
        self.assertTrue(any("거부 규칙" in p and "mcp(*)" in p for p in a["problems"]), a["problems"])
        self.assertTrue(any("useG1Credits" in w for w in a["warnings"]), a["warnings"])

    def test_permissions_warning_and_tmp_in_git_are_problems(self):
        cli, _ = self.fake(perm_err="Warning: settings ignored")             # 종료 0이어도 무시 경고가 있으면 규칙이 먹었다고 보지 않는다
        self.assertTrue(any("거부 규칙" in p and "꼴을 알아보지 못함" in p for p in doctor.check_agy(cli)["problems"]))
        cli, log = self.fake()
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / ".git").mkdir()
            (Path(d) / "tmp").mkdir()
            with mock.patch.object(tempfile, "tempdir", str(Path(d) / "tmp")):
                a = doctor.check_agy(cli)
        self.assertTrue(any("git 저장소 안" in p for p in a["problems"]), a["problems"])
        self.assertFalse(log.exists())                                       # 아무것도 실행하지 않았다

    def test_model_prefs_warns_about_agy_rows(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "models.json"
            put(f, {"format": pm.FORMAT, "features": {"read_check": {"engine": "agy"}}})
            with mock.patch.object(doctor.paper_paths, "MODEL_PREFS", f):
                off = doctor.model_prefs({"claude": "/bin/claude", "codex": "/bin/codex", "agy": None})
                with mock.patch.dict(doctor.SETTINGS, {"agy_command": "agy"}):
                    gone = doctor.model_prefs({"claude": "/bin/claude", "codex": "/bin/codex", "agy": None})
                    fine = doctor.model_prefs({"claude": "/bin/claude", "codex": "/bin/codex", "agy": "/bin/agy"})
        self.assertTrue(any("agy가 꺼져 있다" in w for w in off["warnings"]), off)
        self.assertTrue(any("실행 파일이 없는 줄: read_check" in w for w in gone["warnings"]), gone)
        self.assertEqual((fine["warnings"], fine["agy_rows"]), ([], ["read_check"]))
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "models.json"
            f.write_text(json.dumps({"format": pm.FORMAT, "features": {"read_check": {"engine": "agy"}}}), "utf-8")   # 손으로 적은 파일
            with mock.patch.object(doctor.paper_paths, "MODEL_PREFS", f), mock.patch.dict(doctor.SETTINGS, {"agy_command": "agy"}), win():
                w = doctor.model_prefs({"claude": "/bin/claude", "codex": "/bin/codex", "agy": "/bin/agy"})
        self.assertTrue(any(pm.UNSUPPORTED in x for x in w["warnings"]), w)


KO_PAGE = "=== p.1 ===\n" + "가" * 60_000                  # 한글 쪽 글 60,000자 ≈ 180,000바이트(글자 수는 튜터·아이디어 상한 안)


def pages_of(text):
    """ask_pages 대신: (pages.txt 글, {쪽: 글}, meta). PDF 추출을 하지 않는다."""
    return text, {1: text.split("\n", 1)[1]}, {"title": "T", "scanned_suspect": False}


class AgyInputPrecheck(unittest.TestCase):
    """agy를 고른 튜터·아이디어·읽은 논문: 메시지 글이 agy 상한을 넘으면 앞 단계(맥락 읽기·프롬프트 조립·엔진) 전에 limit_exceeded,
    model_called False. claude·codex는 그대로 진행한다. 상한 안이면 agy까지 간다."""

    def test_count_is_the_call_path_count(self):
        lead = len(agy_cli.LEAD.encode("utf-8"))
        for text in ("a\ud800b", "가\udfff" * 3, "/x\ud83d"):          # 홀로 선 대리 문자 = 3바이트
            with self.subTest(text=text):
                self.assertEqual(pm.agy_bytes(text), len(text.encode("utf-8", "surrogatepass")))
                self.assertEqual(agy_cli.input_bytes(text), pm.agy_bytes(text) + (lead if text.startswith("/") else 0))
        self.assertEqual(agy_cli.MAX_INPUT_BYTES, pm.AGY_MAX_INPUT_BYTES)
        self.assertEqual(pm.AGY_LIMIT_NOTE, "175,104바이트(한글 약 58,000자)")
        edge = "/" + "a" * (agy_cli.MAX_INPUT_BYTES - lead - 1)         # LEAD가 붙는 글: LEAD 포함 정확히 상한
        self.assertEqual(agy_cli.input_bytes(edge), agy_cli.MAX_INPUT_BYTES)
        pr.agy_precheck("agy", edge, whole=True)
        with self.assertRaises(pr.AskError) as e:
            pr.agy_precheck("agy", edge + "a", whole=True)
        self.assertEqual((e.exception.code, e.exception.model_called), ("limit_exceeded", False))
        self.assertEqual(e.exception.detail, "agy 입력 175,105바이트가 상한 175,104바이트(한글 약 58,000자)를 넘는다. "
                                             "다른 엔진을 고르거나 범위(쪽·질문)를 줄이세요")
        with self.assertRaises(pr.AskError) as e:
            pr.agy_precheck("agy", "가" * 60_000 + "\ud800 \n")            # 하한: 끝 공백 제외 180,003바이트
        self.assertIn("agy 입력 180,003바이트", e.exception.detail)
        pr.agy_precheck("agy", "가" * 58_368, "\n\n")                       # 조각 합 175,104 = 상한(끝 공백은 세지 않음)
        with self.assertRaises(pr.AskError):
            pr.agy_precheck("agy", "가" * 58_368, "a")
        for engine in ("claude", "codex"):
            pr.agy_precheck(engine, "가" * 100_000)                         # 다른 엔진은 세지 않는다
            pr.agy_precheck(engine, "가" * 100_000, whole=True)

    def test_tutor_korean_page_refused_before_prompt(self):
        ttu.Base.setUp(self)
        agy = agy_on(self)
        with mock.patch.object(pr, "ask_pages", return_value=pages_of(KO_PAGE)), \
                mock.patch.object(pr, "tutor_prompt", wraps=pr.tutor_prompt) as prompt, \
                mock.patch.object(pr, "registry_entry", wraps=pr.registry_entry) as reg, mock.patch.object(pr, "call_agy") as call:
            code, out = ttu.TutorRunTests.run_tutor(self, dict(ttu.REQ["map"], engine="agy", model="gemini-4-neon", effort="medium"))
        self.assertEqual((code, out["failure"]["code"], out["model_called"]), (2, "limit_exceeded", False), out)
        self.assertIn("상한 175,104바이트(한글 약 58,000자)", out["failure"]["detail"])
        self.assertNotIn("가가", out["failure"]["detail"])                 # 쪽 글을 문구에 넣지 않는다
        for m in (prompt, reg, call):
            m.assert_not_called()
        self.assertEqual(agy.calls, [])
        for engine, kw, target in (("claude", {}, "call_claude_bounded"), ("codex", {"engine": "codex", "model": "gpt-6.1-sol", "effort": "medium"},
                                                                          "call_codex_bounded")):
            with self.subTest(engine=engine), mock.patch.object(pr, "ask_pages", return_value=pages_of(KO_PAGE)), \
                    mock.patch.object(pr, target, side_effect=pr.StageError("model_call_failed", "가짜")) as eng:
                code, out = ttu.TutorRunTests.run_tutor(self, dict(ttu.REQ["map"], **kw))
                self.assertEqual((out["failure"]["code"], out["model_called"], eng.call_count), ("model_call_failed", True, 1), out)

    def ideas(self, page, engine="agy", **kw):
        pick = {"agy": dict(engine="agy", model="gemini-4-neon", effort="low"), "claude": dict(model="opus"),
                "codex": dict(engine="codex", model="gpt-6.1-sol", effort="medium")}[engine]
        with mock.patch.object(pr, "ask_pages", return_value=pages_of(page)):
            return tid.IdeasRunTests.run_ideas(self, tid.request(**pick, **kw))

    def test_ideas_korean_page_refused_before_context(self):
        tid.IdeasRunTests.setUp(self)
        agy = agy_on(self, lambda p: tid.GOOD)
        with mock.patch.object(pr, "ask_context_run", wraps=pr.ask_context_run) as ctx, \
                mock.patch.object(pr, "ideas_prompt", wraps=pr.ideas_prompt) as prompt:
            code, out = self.ideas(KO_PAGE)
            self.assertEqual((code, out["failure"]["code"], out["model_called"]), (2, "limit_exceeded", False), out)
            ctx.assert_not_called()
            prompt.assert_not_called()
        self.assertEqual(agy.calls, [])
        for engine, target in (("claude", "call_claude_bounded"), ("codex", "call_codex_bounded")):
            with self.subTest(engine=engine), mock.patch.object(pr, target, side_effect=pr.StageError("model_call_failed", "가짜")) as eng:
                code, out = self.ideas(KO_PAGE, engine)
                self.assertEqual((out["failure"]["code"], out["model_called"], eng.call_count), ("model_call_failed", True, 1), out)

    def test_ideas_sum_of_papers_refused_before_the_second_context(self):
        """논문마다는 상한 안이어도 넣을 원문 합계가 넘으면, 그 논문의 해설·번역 읽기 전에 거절한다(앞 논문의 것만 읽힘)."""
        tid.IdeasRunTests.setUp(self)
        agy = agy_on(self, lambda p: tid.GOOD)
        half = "=== p.1 ===\n" + "가" * 30_000                           # 논문마다 ≈ 90,000바이트, 둘이면 ≈ 180,000바이트
        papers = [{"citekey": "toy2026a", "pdf": None, "explain_run": None, "translate_run": None},
                  {"citekey": "toy2026b", "pdf": str(self.papers / "toy2026b.pdf"), "explain_run": None, "translate_run": None}]
        with mock.patch.object(pr, "ask_pages", return_value=pages_of(half)) as pages, \
                mock.patch.object(pr, "ask_context_run", wraps=pr.ask_context_run) as ctx, \
                mock.patch.object(pr, "ideas_prompt", wraps=pr.ideas_prompt) as prompt:
            code, out = tid.IdeasRunTests.run_ideas(self, tid.request(papers=papers, engine="agy", model="gemini-4-neon", effort="low"))
        self.assertEqual((code, out["failure"]["code"], out["model_called"]), (2, "limit_exceeded", False), out)
        self.assertEqual(pages.call_count, 2)
        self.assertEqual([c.args[2] for c in ctx.call_args_list], ["toy2026a", "toy2026a"])   # P1의 해설·번역만, P2 것은 읽지 않음
        prompt.assert_not_called()
        self.assertEqual(agy.calls, [])

    def test_last_line_input_refusal_is_reported_as_not_called(self):
        """사전 확인을 지나쳐도(가정) call_agy의 input 거절은 출력 JSON에서 model_called False(웹은 호출 수에 넣지 않음)."""
        ttu.Base.setUp(self)
        agy = agy_on(self)
        with mock.patch.object(pr, "ask_pages", return_value=pages_of(KO_PAGE)), mock.patch.object(pr, "agy_precheck"):
            code, out = ttu.TutorRunTests.run_tutor(self, dict(ttu.REQ["map"], engine="agy", model="gemini-4-neon", effort="medium"))
        self.assertEqual((code, out["failure"]["code"], out["model_called"]), (2, "input", False), out)
        self.assertIn("상한 175,104바이트를 넘는다", out["failure"]["detail"])
        self.assertEqual(agy.calls, [])

    def test_ideas_english_edge(self):
        """영문 쪽 글: 메시지 글이 정확히 상한이면 agy 호출 경로(call_agy → 가짜 agy)까지 가고, 1바이트 넘으면 거절한다."""
        tid.IdeasRunTests.setUp(self)
        agy = agy_on(self, lambda p: tid.GOOD)
        seen = []
        real = pr.call_agy
        with mock.patch.object(pr, "call_agy", side_effect=lambda prompt, *a, **k: seen.append(prompt) or real(prompt, *a, **k)):
            n = 150_000                                                   # 지시문·블록 머리(몇 KB)를 더해도 상한 아래에서 시작
            for _ in range(3):                                            # 숫자 칸의 자릿수까지 맞춘다
                self.ideas("=== p.1 ===\n" + "a" * n)
                n += agy_cli.MAX_INPUT_BYTES - agy_cli.input_bytes(seen[-1])
            code, out = self.ideas("=== p.1 ===\n" + "a" * n)
            self.assertEqual(agy_cli.input_bytes(seen[-1]), agy_cli.MAX_INPUT_BYTES)
            self.assertEqual((code, out["status"], out["model_called"]), (0, "generated", True), out)
            calls, mains = len(seen), len(agy.mains())
            code, out = self.ideas("=== p.1 ===\n" + "a" * (n + 1))
        self.assertEqual((code, out["failure"]["code"], out["model_called"]), (2, "limit_exceeded", False), out)
        self.assertIn("agy 입력 175,105바이트", out["failure"]["detail"])
        self.assertEqual((len(seen), len(agy.mains())), (calls, mains))       # call_agy·agy 모두 다시 불리지 않음

    def test_reading_texts_refused_before_notes(self):
        trd.Tmp.setUp(self)
        runs, out_dir, digest = trd.make_note(self.root)
        agy_on(self)
        texts = [{"of": "P1", "id": f"M{k}", "label": "x", "text": "가" * 7_500} for k in range(1, 9)]   # 60,000자 ≈ 180,000바이트
        req = {"op": "gaps", "papers": [{"citekey": "kim2026quizz", "title": "T", "note": {"run_id": trd.RUN, "sha256": digest}}],
               "texts": texts, "engine": "agy", "model": "gemini-4-neon", "effort": "low", "use_rq": False}
        import reading_notes
        with mock.patch.object(reading_notes, "load_note", wraps=reading_notes.load_note) as load, \
                mock.patch.object(pr, "reading_prompt", wraps=pr.reading_prompt) as prompt, mock.patch.object(pr, "_ask_engine") as eng:
            code, out = trd.run_cli(req, self.root)
            self.assertEqual((code, out["failure"]["code"], out["model_called"]), (2, "limit_exceeded", False), out)
            for m in (load, prompt, eng):
                m.assert_not_called()

    def test_input_refusal_in_call_agy_is_not_a_model_call(self):
        """마지막 방어선(call_agy의 input)을 _ask_engine이 model_called False로 넘긴다. 다른 실패는 그대로 True."""
        req = {"assistant": {"engine": "agy", "model": "gemini-4-neon", "effort": "low"}}
        for code, called in (("input", False), ("tool_used", True), ("model_call_failed", True)):
            with self.subTest(code=code), mock.patch.object(pr, "call_agy", side_effect=pr.StageError(code, "x")):
                with self.assertRaises(pr.AskError) as e:
                    pr._ask_engine(req, "p", "n", Path("."), Path("."), 60)
                self.assertEqual((e.exception.code, e.exception.model_called), (code, called))
        with mock.patch.object(pr, "call_claude_bounded", side_effect=pr.StageError("input", "x")), self.assertRaises(pr.AskError) as e:
            pr._ask_engine({"assistant": {"engine": "claude", "model": "opus"}}, "p", "n", Path("."), Path("."), 60)
        self.assertTrue(e.exception.model_called)                         # claude·codex는 바꾸지 않는다


if __name__ == "__main__":
    unittest.main()
