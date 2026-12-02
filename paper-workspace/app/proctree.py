"""하위 프로세스 트리 찾기·끝내기(실행 중 작업 취소). macOS·Linux의 ps(Windows는 config/paper_os.py의 Job Object).

- paper_run은 새 세션(start_new_session=True)으로 띄워 프로세스 그룹 ID = paper_run PID다. 그 아래 Claude CLI 등은 같은 그룹이다.
- 프로세스 신원 = (PID, 시작 시각 lstart, 명령). ps는 LC_ALL=C로 불러 시작 시각 형식을 고정한다("Wed Nov 25 20:16:00 2026").
- 시작할 때 paper_run(그룹 리더)의 신원을, 취소할 때 자손의 신원을 기억해 둔다. 끝낼 대상은
    ① 기억한 자손 가운데 PID·시작 시각·명령이 모두 같은 것(그룹을 벗어난 setsid 자식 포함)
    ② 그룹 pgid의 구성원 — 단, 지금 PID = pgid인 프로세스가 있고 그 신원이 기억한 리더와 다르면(그룹 번호가 재사용됨) 넣지 않는다
  PID가 같아도 시작 시각·명령이 다르면 다른 프로세스다. 죽이지 않고 mismatched("남은 프로세스", 신원 불일치)로 보고한다.
- ps가 실패하면 snapshot()은 None이고, 결과의 ps_ok=False로 "남은 것 없음"과 구별한다(부르는 쪽이 다음 작업을 보류).
- 서버 자신(os.getpid())과 서버의 프로세스 그룹은 어떤 경우에도 대상에서 뺀다. 좀비(Z)는 살아 있는 것으로 세지 않는다.
- 신원 조회는 lookup()이 존재(present)·부재(absent)·조회 실패(unknown) 셋으로 돌려준다. kill_group은
  기록한 리더 신원이 없거나 조회 실패(unknown)거나 지금 리더 신원이 다르면 그룹에 신호를 보내지 않는다(부재면 남은 구성원은 같은
  그룹이므로 보낸다). 신원 불일치는 같은 시작 시각·다른 명령(exec, 같은 생애일 수 있음)과 다른 시작 시각(PID 재사용)으로 나눠
  보고하며 어느 쪽도 죽이지 않는다.
- 알려진 한계: lstart는 초 단위라 같은 초 안의 PID 재사용은 명령까지 같으면 구별하지 못한다. 조회와 신호 사이의 짧은 경합은
  남는다(macOS 표준 라이브러리에 프로세스 핸들 방식이 없음).
"""
import os
import signal
import subprocess
import time

from .config import paper_os


def snapshot():
    """→ {pid: (ppid, pgid, lstart, command)} (좀비 제외). ps를 못 쓰면 None."""
    if paper_os.IS_WINDOWS:                                  # ps가 없다. 자손은 Job Object가 안다(survey)
        return None
    env = dict(os.environ, LC_ALL="C", LANG="C")
    try:
        p = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,pgid=,stat=,lstart=,command="], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=10, env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode != 0:
        return None
    procs = {}
    for line in p.stdout.splitlines():
        parts = line.split(None, 9)
        if len(parts) < 9:
            continue
        try:
            pid, ppid, pgid = int(parts[0]), int(parts[1]), int(parts[2])
        except ValueError:
            continue
        if parts[3].startswith("Z"):
            continue
        procs[pid] = (ppid, pgid, " ".join(parts[4:9]), parts[9] if len(parts) > 9 else "")
    return procs or None


def lookup(pid, procs=None):
    """pid → ("present", (시작 시각, 명령)) | ("absent", None) | ("unknown", None: ps 실패)."""
    procs = snapshot() if procs is None else procs
    if not procs:
        return "unknown", None
    if pid not in procs:
        return "absent", None
    return "present", (procs[pid][2], procs[pid][3])


def identity(pid, procs=None):
    """pid → (시작 시각, 명령). 없거나 ps 실패면 None(셋을 구별하려면 lookup)."""
    return lookup(pid, procs)[1]


def descendants(pid, procs=None):
    """pid의 자손(자식·손자 …) → {pid: (시작 시각, 명령)}. ps 실패면 {}."""
    procs = snapshot() if procs is None else procs
    if not procs:
        return {}
    kids = {}
    for p, (pp, _, _, _) in procs.items():
        kids.setdefault(pp, []).append(p)
    out, stack = {}, [pid]
    while stack:
        for c in kids.get(stack.pop(), []):
            if c not in out and c != pid:
                out[c] = (procs[c][2], procs[c][3])
                stack.append(c)
    return out


def _protected():
    return os.getpid(), os.getpgrp()


def survey(pgid, tracked, leader=None, procs=None):
    """→ {"ps_ok", "kill": [pid…](신원이 맞는 남은 것), "mismatched": [{pid, reason}…](죽이지 않음)}"""
    if paper_os.IS_WINDOWS:                                  # 끝내지 못한 Job을 쥐고 있다가 커널에 다시 묻는다
        job = paper_os.HELD.get(pgid)
        left = job.pids() if job else None
        if left == []:
            paper_os.HELD.pop(pgid).close()
        return {"ps_ok": left is not None, "kill": left or [], "mismatched": []}
    procs = snapshot() if procs is None else procs
    if procs is None:
        return {"ps_ok": False, "kill": [], "mismatched": []}
    me, my_group = _protected()
    kill, mismatched = set(), []
    for pid, ident in (tracked or {}).items():
        if pid not in procs:
            continue
        if (procs[pid][2], procs[pid][3]) == tuple(ident):
            kill.add(pid)
        elif procs[pid][2] == tuple(ident)[0]:
            mismatched.append({"pid": pid, "kind": "exec",
                               "reason": "같은 시작 시각·다른 명령(exec 의심, 같은 생애일 수 있음, 죽이지 않음)"})
        else:
            mismatched.append({"pid": pid, "kind": "reused",
                               "reason": "PID 재사용 의심: 시작 시각이 기록과 다름(죽이지 않음)"})
    group_ok, why = True, ""
    if leader is None:                                       # 리더 신원을 기록하지 못함: 그룹 구성원이 우리 것인지 모른다
        group_ok, why = False, "리더 신원을 기록하지 못해 그룹 구성원을 확인할 수 없음(죽이지 않음)"
    elif pgid and pgid in procs and (procs[pgid][2], procs[pgid][3]) != tuple(leader):
        group_ok, why = False, "그룹 번호 재사용 의심: 리더 신원이 기록과 다름(죽이지 않음)"
    for pid, (_, g, _, _) in procs.items():
        if not pgid or g != pgid or pid in kill or pid in (m["pid"] for m in mismatched):
            continue
        if group_ok:
            kill.add(pid)
        else:
            mismatched.append({"pid": pid, "kind": "group", "reason": why})
    kill = sorted(p for p in kill if p != me and procs[p][1] != my_group)
    return {"ps_ok": True, "kill": kill, "mismatched": mismatched}


def _signal(pids, sig):
    for p in pids:
        try:
            os.kill(p, sig)
        except (ProcessLookupError, PermissionError):
            pass


def reap(pgid, tracked, leader=None, grace=3.0):
    """신원이 맞는 남은 프로세스를 SIGTERM → (grace초) → SIGKILL로 끝낸다.
    → {"ps_ok", "found": [...](처음에 남아 있던 것), "remaining": [...](끝나지 않은 것 + 신원 불일치), "mismatched": [...]}"""
    first = survey(pgid, tracked, leader)
    if not first["ps_ok"]:
        return {"ps_ok": False, "found": [], "remaining": [], "mismatched": []}
    found = first["kill"]
    if found:
        _signal(found, signal.SIGTERM)
        end = time.monotonic() + grace
        while time.monotonic() < end and survey(pgid, tracked, leader)["kill"]:
            time.sleep(0.1)
        left = survey(pgid, tracked, leader)["kill"]
        if left:
            _signal(left, signal.SIGKILL)
            end = time.monotonic() + 3
            while time.monotonic() < end and survey(pgid, tracked, leader)["kill"]:
                time.sleep(0.1)
    last = survey(pgid, tracked, leader)
    mismatched = {m["pid"]: m for m in first["mismatched"] + last["mismatched"]}
    return {"ps_ok": last["ps_ok"], "found": found, "remaining": sorted(set(last["kill"]) | set(mismatched)),
            "mismatched": list(mismatched.values())}


def kill_group(pgid, sig=getattr(signal, "SIGKILL", None), leader=None):
    """프로세스 그룹 전체에 신호. 서버 자신의 그룹, 기록한 리더 신원 없음, 조회 실패(unknown), 지금 리더 신원이 기록과 다름이면
    보내지 않는다(False). 리더가 부재면 남은 구성원은 같은 그룹이므로 보낸다(그룹이 살아 있는 동안 그 번호는 재사용되지 않는다)."""
    if not pgid or pgid == os.getpgrp() or leader is None:
        return False
    state, now = lookup(pgid)
    if state == "unknown" or (state == "present" and now != tuple(leader)):
        return False
    try:
        os.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError):
        return False
    return True
