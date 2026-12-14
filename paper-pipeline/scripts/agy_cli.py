"""Gemini CLI(agy) 호출의 고정 부분: 세션 설정 파일, 환경, stdin 한 줄, 사전 확인(/permissions·/hooks) 해석·턴 흔적, 모든 도구를
거부하는 작업 폴더 훅(hooks.json·스크립트 2개)과 그 확인, stream-json 출력 감사, 실패 분류, 대화 지우기(argv와 brain 폴더).
paper_run.call_agy와 doctor가 함께 쓴다. 이 모듈은 하위 프로세스를 띄우지 않는다(모델을 부르지 않음. 대화 지우기는 부르는 쪽이
넘긴 실행 함수로 돈다. 훅 스크립트의 단독 확인도 부르는 쪽이 한다).

격리(겹 막기): agy에는 도구를 0개로 만드는 스위치가 없다. ① 세션 설정(--settings 파일, 저장되지 않음)으로 동작 6개 `*` 거부 +
toolPermission strict + 기본 모드(agentMode "") + AI 크레딧(유료 초과 사용) 끔. ② 호출마다 만드는 임시 작업 폴더의
`.agents/hooks.json`에 PreToolUse `matcher "*"` 훅(`deny.sh`: 늘 deny)과 PreInvocation 표식 훅(`alive.sh`)을 둔다(2026.12.13. 실제 시험:
신뢰 설정 없이 실렸고, 규칙 밖 도구 search_web도 실행 전에 막혔다). 훅은 실행 오류·시간 초과 때 fail-open이라(agy 변경 기록)
부르는 쪽이 스크립트 단독 확인·/hooks 확인(부르기 전), 표식·deny 기록 줄 수·감사(부른 뒤)로 받친다. 작업 폴더는 git 밖,
프롬프트는 stdin stream-json 한 줄이다.
감사는 stdout의 프로토콜 사건(NDJSON)과 stderr 줄만 본다. 1.5.25·1.5.30 실제 출력은 사건 내용을 사건 이름 칸 안에 한 겹 싼다
(`{"event": "init", "conversation_id": …, "init": {…}}`). events()가 닫힌 감싸기(WRAP)로 한 겹 풀고, 사건마다 닫힌 칸 목록
(FIELDS·STEP_FIELDS: 필수·허용 칸과 타입)으로 본다. 그 밖의 칸·모르는 구조·중복 키·JSON이 아닌 줄·성공 때의 stderr 줄(STDERR_OK 밖)은
모두 실패다. tool 단계는 마지막 state가 ERROR이고 오류가 훅 거부(HOOK_DENIED, 글자까지)나 규칙 거부(RULE_RE 한 줄 전체 일치 + 그 단계의
도구 이름과 관찰된 짝 RULE_PAIRS + 두 대상이 같음)일 때만 받는다(= 시도했으나 실행되지 않음). 단계 안의 도구 이름은 원문 전체로 비교한다. DONE·끝나지 않은 ACTIVE·모르는 오류 글은 실패다. 답 글(result.response·text_delta)은 타입만 보고
내용(도구 낱말·명령 예시)은 세지 않는다(#102 R1 교훈: 프로토콜 메타데이터와 답 글을 섞지 않는다).
대화 ID는 init에서 검증한 값으로 고정하고, 뒤 사건(안쪽 칸)의 ID가 하나라도 다르면 아무것도 지우지 않는다(conversation_id).
슬래시 명령(-p /permissions·/hooks·/config --output-format json)의 출력 꼴은 1.5.25·1.5.30 실제 출력으로 확인했다(바깥 7칸 +
command{name, data}, response는 사람용 글). slash_data·deny_rules·hooks_problem이 그 꼴만 받는다.
shortcut: stderr 허용 줄(STDERR_OK)은 비어 있다(실제 실행에서 stderr 0줄만 보았다). 판이 바뀌어 줄이 생기면 실패로 멈춘다.
"""
import hashlib
import json
import os
import re
import shutil
import stat
from pathlib import Path

TESTED = (1, 5, 30)                                        # 이 판에서 /permissions·/hooks·stream-json 꼴과 훅 거부를 확인했다(2026.12.13.)
ENV = {"AGY_CLI_DISABLE_AUTO_UPDATE": "true"}              # 모든 agy 실행에 덮어써 넘긴다(자식에게만)
DENY = ("read_file(*)", "write_file(*)", "read_url(*)", "execute_url(*)", "command(*)", "mcp(*)")   # unsandboxed는 개인 계정이 무시·경고
SETTINGS = {"agentMode": "", "toolPermission": "strict", "enableTerminalSandbox": True, "allowNonWorkspaceAccess": False,
            "useG1Credits": False, "permissions": {"deny": list(DENY)}}   # historySize는 넣지 않는다(0이면 기록을 지움)
# disableSlashCommands는 넣지 않는다: 사전 확인(-p /permissions)이 같은 파일을 쓰는데 이 키가 있으면 슬래시 명령이 모델 턴이 된다(실제 시험 T0).
# 본 호출의 슬래시 막기는 argv의 --disable-slash-commands와 LEAD 줄이 맡는다.
BRAIN = Path.home() / ".gemini" / "antigravity-cli" / "brain"   # 대화마다 brain/<대화 ID> 폴더. macOS 1.5.25에서 이름으로 확인.
# Windows(%USERPROFILE%\.gemini\antigravity-cli\brain)는 커뮤니티 글로만, Linux는 미확인: 뿌리가 없으면 지우지 않고 '실패'로 남긴다
SAFE_RMTREE = shutil.rmtree.avoids_symlink_attacks         # 손잡이(fd) 기준 삭제가 되는 OS만 brain을 지운다(Windows 등은 '건너뜀')
_NONE = type(None)
FIELDS = {                                                 # 사건별 칸(한 겹 푼 뒤) → (허용 타입, 꼭 있음). 그 밖의 칸·타입·bool 값은 실패(닫힌 목록)
    "init": {"event": (str, True), "conversation_id": (str, True), "model": (str, True), "cwd": (str, True), "permission_mode": (str, True),
             "tools": (list, True)},                       # tools는 도구 이름 글 목록(선언일 뿐 실행이 아님. 1.5.30에서 60개)
    "step_update": {"event": (str, True), "conversation_id": (str, True), "step_index": (int, True), "state": (str, True),
                    "step_type": (str, True)},
    "result": {"event": (str, True), "status": (str, True), "conversation_id": (str, True), "response": ((str, _NONE), False),
               "usage": (dict, False), "duration_seconds": ((int, float), False), "num_turns": (int, False),
               "finished_reason": ((str, _NONE), False), "error": ((str, dict, _NONE), False), "denied_actions": (list, False),
               "model": (str, False)},                     # finished_reason은 실제로 봄(str, 1.5.30 print timeout). error·denied_actions·model은 실제 출력에서 보지 못했다(문서 기준, 선택)
}
WRAP = {"init": ("event", "conversation_id", "init"), "step_update": ("event", "step_update"), "result": ("event", "result")}
# 실제 출력의 바깥 칸(닫힌 목록). 내용은 사건 이름 칸(dict) 안에 있다. events()가 이 꼴만 풀고 그 밖은 해석하지 못한 줄로 센다(A1)
EVENTS = tuple(FIELDS)
STEP_FIELDS = {"user_input": {}, "checkpoint": {},           # 단계별로 더 받는 칸(답 글은 text_delta만). checkpoint는 문서 예(관찰 못 함)
               "agent_response": {"text_delta": (str, False), "duration_seconds": ((int, float), False), "usage": (dict, False)},
               "tool": {"tool_name": (str, True), "tool_info": (dict, True), "duration_seconds": ((int, float), False)}}
STEP_TYPES = tuple(STEP_FIELDS)                            # 모르는 단계는 실패(A5)
STATES = ("ACTIVE", "DONE", "ERROR")
TOOL_INFO = {"name": (str, True), "parameters": (dict, True), "error": (dict, False)}   # tool 단계의 tool_info(ERROR 때 error)
TOOL_ERROR = {"type": (str, True), "message": (str, True)}
HOOK_REASON = "paper-pipeline: tools are disabled for this call"
HOOK_DENY_OUT = '{"decision":"deny","reason":"' + HOOK_REASON + '"}'   # deny.sh의 stdout(글자까지, 단독 확인이 비교한다)
HOOK_DENIED = "tool call denied by pre-tool hook: " + HOOK_REASON      # 훅 거부의 tool_info.error.message(1.5.30 H2·H3·H3b, 글자까지)
_TARGET = r'[^"()\x00-\x1f\x7f-\x9f\u2028\u2029]+'      # 규칙 거부 글의 대상: 따옴표·괄호·제어 문자·줄 나눔 없음
RULE_RE = re.compile(rf'permission check failed for (?P<lead>[a-z_]+) "(?P<t1>{_TARGET})": Permission denied for '
                     rf'(?P<act>[a-z_]+)\((?P<t2>{_TARGET})\)\. Matches user-configured deny rule\.')   # 한 줄 닫힌 문법(re.S 없음, fullmatch)
RULE_PAIRS = {"read_file": ("read_file", "read_file"),     # tool_name → (글 머리 동작, 규칙 동작). 관찰된 짝만, 그 밖은 거부가 아니다(안전 쪽 실패)
              "run_command": ("command", "command")}
# read_file: reviews/20261208-agy-realtest2-report.md 3절 T2 원문(`for read_file "/private/etc/hosts": … read_file(/private/etc/hosts)`).
# run_command: 같은 보고서 3절 T3·T4①("같은 꼴, command(echo hi)")과 20261208-agy-block-research.md 2.3절 표(`for command "…"`, 발췌).
HOOK_TIMEOUT = 20                                          # 훅 시간 상한(초). 실제 0.1~0.8초, 문서 기본 30. 시간 초과도 fail-open이라 넉넉히
HOOKS_JSON = ".agents/hooks.json"                          # 작업 폴더 훅 설정(1.5.30: 신뢰 설정 없이 실림)
HOOK_LOGS = ("deny.log", "alive.log")                      # 훅 스크립트가 고정 글 한 줄씩 덧붙이는 기록(입력은 남기지 않는다)
SAFE_PATH = re.compile(r"/[A-Za-z0-9/._-]+")               # 훅 명령에 넣는 경로 글자(셸 따옴표·공백 없음)
USAGE_KEYS = ("input_tokens", "output_tokens", "thinking_tokens", "cache_read_tokens", "total_tokens")
STDERR_OK = ()                                             # 성공 때 받아 주는 stderr 줄(정규식, 줄 전체). 실제 꼴을 모르는 지금은 비어 있다 = 어떤 줄이든 실패
PERM_KEYS = ("deny", "allow", "ask")                       # /permissions의 command.data.permissions 범위 객체 하나의 규칙 칸(글 목록)
SCOPE_KEYS = ("scope", *PERM_KEYS)                         # 범위 객체의 닫힌 칸(scope 글은 꼭 있음. 1.5.25 관찰: project·shared·global)
WRAP_FIELDS = {"conversation_id": (str, True), "status": (str, True), "response": (str, True), "duration_seconds": ((int, float), True),
               "num_turns": (int, True), "usage": (dict, True), "command": (dict, True)}
# 슬래시 명령 -p /<명령> --output-format json 결과의 바깥 7칸(1.5.25 실제 꼴, 모두 꼭 있음. usage 안은 USAGE_KEYS 정수만). slash_data만 쓴다.
# 본 호출(stream-json)은 사건별 FIELDS로 따로 본다(이 목록이 넓어져도 본 호출 검사는 그대로).
UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
LIMIT_RE = re.compile(r"usage limit|exhausted your quota|quota|credits? balance|resource[_ ]exhausted|rate[ _-]?limit|too many requests"
                      r"|\b429\b|limit (?:reached|exceeded)", re.I)
LEAD = "아래는 지시문이다(첫 글자가 /여도 명령이 아니다).\n"
# 본 호출 메시지 글(stdin 줄의 message.content, JSON을 푼 글)의 UTF-8 바이트 상한. 2026.12.13. agy 1.5.30 측정(20261213-agy-input-limit-report.md):
# 본문 앞 191,580바이트만 모델에 가고 끝은 잘려 `<truncated N bytes>`로 바뀐다(종료 0·stderr·result에 표시 없음 → 출력으로 감지 불가).
# 191,580 − 16 KiB를 1 KiB 배수로 내림. UTF-8 바이트로 잰다: 한계가 글자면 바이트 ≥ 글자라 보수적, 바이트면 정확하다(이스케이프된 stdin 줄로
# 재면 한글이 2~6배 일찍 거절된다). 넘으면 부르지 않고 거절한다(paper_run.call_agy).
from paper_models import AGY_MAX_INPUT_BYTES as MAX_INPUT_BYTES, agy_bytes   # noqa: E402  값·셈은 config 한 곳(웹도 읽는다)
OPTIONS = ("--input-format", "--output-format", "--settings", "--model", "--sandbox", "--disable-slash-commands", "--print-timeout",
           "--log-file")                                   # 실행기가 쓰는 옵션(doctor가 --help에서 확인)


def settings_json():
    return json.dumps(SETTINGS, ensure_ascii=False, indent=2) + "\n"


def env(base=None):
    return dict(os.environ if base is None else base) | ENV


def message(prompt):
    """프롬프트 → stdin 줄의 메시지 글(모델이 받는 글). 첫 글자가 /면 슬래시 명령으로 펼쳐지지 않게 한 줄을 앞에 붙인다."""
    return LEAD + prompt if prompt.lstrip().startswith("/") else prompt


def input_bytes(prompt):
    """메시지 글의 UTF-8 바이트 수(MAX_INPUT_BYTES와 견준다). 홀로 선 대리 문자는 3바이트로 센다(paper_models.agy_bytes)."""
    return agy_bytes(message(prompt))


def stdin_line(prompt):
    """프롬프트 전체 → stream-json 입력 한 줄(메시지 글은 message())."""
    return json.dumps({"event": "user", "message": {"content": message(prompt)}}) + "\n"   # ASCII만(U+2028·홀로 선 대리 문자도 한 줄·인코딩 안전)


def _no_dup(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError(f"중복 키 {k!r}")
        d[k] = v
    return d


def loads(text):
    """JSON 글 → 값. 한 객체에 같은 키가 두 번 나오면 ValueError(앞 값이 조용히 사라지지 않게)."""
    return json.loads(text, object_pairs_hook=_no_dup)


def slash_data(text, name):
    """`agy -p /<name> --output-format json` 출력 → command.data(dict). 1.5.25에서 확인한 꼴만 받고 그 밖은 ValueError(= 실패):
    바깥은 WRAP_FIELDS 7칸(닫힌 목록, 중복 키 거절, usage는 USAGE_KEYS 5칸 모두), 턴 흔적 없음(conversation_id 빈 글·num_turns 0·usage 합 0), status SUCCESS,
    command는 {"name", "data"}뿐이고 name이 그 명령, data는 dict. response(탭으로 나눈 글)는 타입만 보고 해석하지 않는다."""
    v = loads(text)
    if not isinstance(v, dict):
        raise ValueError("JSON 객체가 아님")
    bad = sorted(str(k)[:40] for k in fields_bad(v, WRAP_FIELDS))   # 바깥 칸에 규칙·경고가 숨지 않게
    if not bad and set(v["usage"]) != set(USAGE_KEYS):              # 실제 꼴은 토큰 칸 5개가 다 있다(빈 usage로 턴 흔적을 숨기지 않게)
        bad = ["usage{}"]
    if bad:
        raise ValueError(f"모르는 결과 꼴 {bad[:5]}")
    if v["conversation_id"] or v["num_turns"] or sum(v["usage"].values()):
        raise ValueError(f"모델 턴의 흔적(대화 ID {v['conversation_id'][:40]!r}, num_turns {v['num_turns']}, 토큰 {sum(v['usage'].values())})")
    if v["status"] != "SUCCESS":
        raise ValueError(f"status {v['status'][:40]!r}")
    c = v["command"]
    if set(c) != {"name", "data"} or c["name"] != name or not isinstance(c["data"], dict):
        raise ValueError(f"모르는 command 꼴(칸 {sorted(str(k)[:20] for k in c)[:5]}, name {str(c.get('name'))[:40]!r})")
    return c["data"]


def deny_rules(text):
    """`agy -p /permissions --output-format json` 출력 → 유효 deny 규칙 집합(모든 범위의 합집합). 아는 꼴만 받고 그 밖은 ValueError:
    slash_data(.., "permissions")의 data가 {"permissions": [범위 객체…]}뿐이고, 범위 객체는 SCOPE_KEYS 안의 칸만(scope 글은 꼭 있음,
    deny·allow·ask는 글 목록). 키 이름에 deny가 들어 있다고 모으지 않는다(모르는 칸·타입·중복 키는 받지 않음).
    어느 범위든 allow·ask에 규칙이 하나라도 있으면 받지 않는다(거부가 그보다 먼저인지 확인되지 않았다. 우리 설정은 allow·ask를 넣지 않는다).
    합집합은 거부만 더하므로 안전한 쪽이다. 6개가 다 있는지는 부르는 쪽이 DENY와 비교한다."""
    data = slash_data(text, "permissions")
    scopes = data["permissions"] if set(data) == {"permissions"} else None
    if not isinstance(scopes, list) or not all(
            isinstance(s, dict) and set(s) <= set(SCOPE_KEYS) and isinstance(s.get("scope"), str)
            and all(isinstance(s[k], list) and all(isinstance(r, str) for r in s[k]) for k in PERM_KEYS if k in s) for s in scopes):
        raise ValueError("모르는 /permissions 꼴")
    extra = {f"{s['scope'][:20]}.{k}": s[k][:3] for s in scopes for k in ("allow", "ask") if s.get(k)}
    if extra:
        raise ValueError(f"allow·ask 규칙이 있음 {str(extra)[:120]}")
    return {r.strip() for s in scopes for r in s.get("deny", ())}


def turn_started(text):
    """`agy -p /<명령> --output-format json` 출력 → 모델 턴이 시작된 흔적이면 (대화 ID|None, 사유), 아니면 None.
    흔적은 바깥 칸 conversation_id가 전체 UUID, num_turns ≥ 1, usage 토큰 합 > 0 중 하나다(실제 시험 T0: 슬래시 명령이 처리되지 않으면
    셋 다 나왔다. 쿼터 0인 agy usage --json은 빈 ID·0·0). 대화 ID는 바깥 칸에서만 읽는다(답 글 속 ID로 다른 대화를 지우지 않게).
    JSON 객체가 아니면 None이다(꼴을 모르는 출력은 부르는 쪽이 실패로 본다)."""
    try:
        v = loads(text or "")
    except (ValueError, RecursionError):
        return None
    if not isinstance(v, dict):
        return None
    cid, turns, u = v.get("conversation_id"), v.get("num_turns"), v.get("usage")
    cid = cid if isinstance(cid, str) and UUID_RE.fullmatch(cid) else None
    tokens = sum(x for x in u.values() if isinstance(x, int) and not isinstance(x, bool) and x > 0) if isinstance(u, dict) else 0
    why = [w for w, hit in ((f"대화 ID {cid}", cid), (f"num_turns {turns}", isinstance(turns, int) and not isinstance(turns, bool) and turns >= 1),
                            (f"토큰 합 {tokens}", tokens > 0)) if hit]
    return (cid, ", ".join(why)) if why else None


def clean(cmd, cid, log, run):
    """그 대화만 ID로 지운다: run(argv) → (종료 코드, 출력 글). argv = [cmd, "--log-file", log, "conversations", "clean", "--yes", cid].
    agy 1.5.25는 하위 명령의 플래그를 ID 앞에서만 받고(`clean <id> --yes`는 --yes를 ID로 읽어 rc 1, 실제 시험 T0),
    --log-file은 하위 명령 앞에서만 받는다(뒤에 두면 rc 1). 전체 UUID가 아니면 부르지 않는다.
    대화를 지웠을 때만 같은 ID의 brain 폴더를 지운다(remove_brain). → {"cleaned", "reason", "brain"}."""
    if not isinstance(cid, str) or not UUID_RE.fullmatch(cid):        # 접두사 일치로 다른 대화를 지우지 않게 전체 UUID만
        return {"cleaned": False, "reason": f"대화 ID 꼴이 아님({str(cid)[:40]!r})", "brain": "안 함"}
    rc, text = run([cmd, "--log-file", str(log), "conversations", "clean", "--yes", cid])
    if rc != 0:
        return {"cleaned": False, "reason": f"rc={rc}: {(text or '').strip()[-200:]}", "brain": "안 함(대화를 지우지 못함)"}
    return {"cleaned": True, "reason": None, "brain": remove_brain(cid)}


def clean_note(c):
    """clean() 결과 → 오류·기록 글 한 줄(대화 지움 예|아니오: 이유, brain 지움|없음|실패|안 함)."""
    return f"대화 지움 {'예' if c['cleaned'] else '아니오: ' + str(c['reason'])}, brain {c.get('brain', '안 함')}"


def remove_brain(cid):
    """`agy conversations clean`이 남기는 brain/<대화 ID> 폴더를 지운다(실제 시험 T0: clean 뒤에도 남음) → "지움"|"없음"|"건너뜀: …"|"실패: …".
    전체 UUID만 받는다. BRAIN을 링크를 따르지 않고 열어(O_NOFOLLOW) 검사한 그 폴더인지(st_dev·st_ino) 확인하고, 그 손잡이 기준으로 한 단계
    이름만 본다(대상이 링크·폴더 아님이면 안 지움). 지우기도 손잡이 기준(rmtree dir_fd)이라 검사 뒤 뿌리 경로가 링크로 바뀌어도 바깥을
    지우지 않는다. 지우는 중 뿌리 경로가 바뀌면 '지움'이 아니라 실패로 알린다. 손잡이 기준 삭제가 없는 OS(SAFE_RMTREE 거짓)는 지우지 않고
    '건너뜀', BRAIN이 없으면(다른 OS·판에서 자리가 다를 수 있음) 지우지 않고 '실패'로 남긴다(조용히 넘어가지 않게)."""
    if not isinstance(cid, str) or not UUID_RE.fullmatch(cid):
        return f"실패: 대화 ID 꼴이 아님({str(cid)[:40]!r})"
    if not SAFE_RMTREE:
        return "건너뜀: 이 OS에서는 안전한 삭제를 쓸 수 없음"
    try:
        st = os.lstat(BRAIN)
    except FileNotFoundError:
        return "실패: brain 뿌리를 찾지 못함(이 OS·판에서 자리가 다를 수 있음)"
    except OSError as e:
        return f"실패: {type(e).__name__}({e.strerror or ''})"
    if stat.S_ISLNK(st.st_mode):
        return "실패: 심볼릭 링크라 지우지 않음"
    if not stat.S_ISDIR(st.st_mode):
        return "실패: brain 뿌리를 찾지 못함(폴더가 아님)"
    try:
        fd = os.open(BRAIN, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)   # shortcut: 마지막 이름만 링크를 막는다(윗 폴더는 같은 사용자 권한 범위로 둠)
    except OSError as e:
        return f"실패: 뿌리를 열지 못함(검사 뒤 바뀌었을 수 있음, {type(e).__name__})"
    try:
        if not os.path.samestat(st, os.fstat(fd)):
            return "실패: 뿌리가 검사 뒤 바뀜"
        try:
            t = os.stat(cid, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return "없음"
        if stat.S_ISLNK(t.st_mode):
            return "실패: 심볼릭 링크라 지우지 않음"
        if not stat.S_ISDIR(t.st_mode):
            return "실패: 폴더가 아니라 지우지 않음"
        shutil.rmtree(cid, dir_fd=fd)
        try:
            same = os.path.samestat(os.fstat(fd), os.lstat(BRAIN))
        except OSError:
            same = False
        if not same:
            return "실패: 지우는 중 뿌리 경로가 바뀜(열어 둔 원래 뿌리 안의 그 폴더만 지웠고 바뀐 경로는 건드리지 않음)"
    except OSError as e:
        return f"실패: {type(e).__name__}({e.strerror or ''})"
    finally:
        os.close(fd)
    return "지움"


def stderr_noise(stderr):
    """stderr에서 받아 주지 않는 줄(STDERR_OK 밖의 빈 줄 아닌 줄) 목록. \r\n 줄 끝도 같게 본다."""
    lines = (l.strip() for l in (stderr or "").split("\n"))
    return [l for l in lines if l and not any(p.fullmatch(l) for p in STDERR_OK)]


def git_dir(path):
    """path(실제 경로로 푼 뒤)와 그 모든 상위에서 .git(폴더·파일·링크)을 찾는다 → 찾은 .git 경로 또는 None."""
    p = Path(os.path.realpath(path))
    return next((q / ".git" for q in (p, *p.parents) if _there(q / ".git")), None)


def _there(p):
    """있으면 True. 권한 등으로 확인하지 못해도 True(lexists처럼 False로 삼키지 않는다: 모르면 git 안으로 본다)."""
    try:
        os.lstat(p)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True
    return True


def events(stdout):
    """stdout NDJSON → (한 겹 푼 사건 dict 목록, 해석하지 못한 줄 수: JSON 아님·중복 키·객체 아님·감싸기 꼴 아님). 빈 줄은 건너뛴다."""
    out, bad = [], 0
    for line in stdout.split("\n"):                       # splitlines는 답 글 속 U+2028·U+0085에서도 줄을 끊는다(JSON 한 줄이 깨짐)
        if not line.strip():
            continue
        try:
            e = loads(line)
        except (ValueError, RecursionError):
            bad += 1
            continue
        e = unwrap(e) if isinstance(e, dict) else None
        if e is None:
            bad += 1
        else:
            out.append(e)
    return out, bad


def unwrap(e):
    """사건 1줄(dict) → 한 겹 푼 dict({"event", 바깥 나머지, **안쪽}) 또는 None(아는 사건인데 감싸기 꼴이 아님: 바깥 칸이 WRAP과
    다름·안쪽이 dict 아님·바깥과 안쪽 키가 겹침. 옛 납작한 꼴도 여기서 걸린다). 모르는 사건 이름은 그대로 둔다(A1이 센다).
    감싸기 꼴이 아닌 init은 대화 ID도 읽지 않는다(모르는 꼴의 ID로 지우지 않게)."""
    kind = e.get("event")
    if not isinstance(kind, str) or kind not in WRAP:
        return e
    inner = e.get(kind)
    outer = {k: v for k, v in e.items() if k != kind}
    if set(e) != set(WRAP[kind]) or not isinstance(inner, dict) or set(inner) & set(outer):
        return None
    return outer | inner


def shape(e):
    """사건 1개를 닫힌 칸 목록으로 본다 → 어긋난 칸 이름 목록(빈 목록 = 맞음). 모르는 사건은 A1이 따로 센다.
    답 글(response·text_delta)은 타입만 보고 내용은 보지 않는다."""
    kind, step = e.get("event"), e.get("step_type")
    if not isinstance(kind, str) or kind not in FIELDS:            # 글이 아닌 event(목록 등)는 A1 모르는 사건(해시 오류로 죽지 않게)
        return []
    allowed = FIELDS[kind] | (STEP_FIELDS.get(step, {}) if kind == "step_update" and isinstance(step, str) else {})
    bad = fields_bad(e, allowed)
    if kind == "init" and isinstance(e.get("tools"), list) and not all(isinstance(x, str) for x in e["tools"]):
        bad.add("tools[]")
    if kind == "step_update":
        if isinstance(e.get("state"), str) and e["state"] not in STATES:
            bad.add("state")
        if isinstance(e.get("step_index"), int) and e["step_index"] < 0:
            bad.add("step_index")
        info = e.get("tool_info") if step == "tool" else None
        if isinstance(info, dict):                                  # tool_info{name, parameters, error?}·error{type, message}도 닫힌 목록
            bad |= {f"tool_info.{k}" for k in fields_bad(info, TOOL_INFO)}
            if isinstance(info.get("error"), dict):
                bad |= {f"tool_info.error.{k}" for k in fields_bad(info["error"], TOOL_ERROR)}
    return sorted(str(k)[:40] for k in bad)


def fields_bad(obj, allowed):
    """dict 1개를 닫힌 칸 목록 allowed({칸: (타입, 필수)})로 본다 → 어긋난 칸 이름 집합. bool은 수·글로 받지 않는다.
    usage는 USAGE_KEYS의 0 이상 정수만, num_turns는 0 이상, duration_seconds는 0 이상 1e7 미만(NaN·Infinity·1e999·음수는 round에서 죽지 않게)."""
    bad = {k for k in obj if k not in allowed}
    bad |= {k for k, (t, need) in allowed.items()
            if (need and k not in obj) or (k in obj and (isinstance(obj[k], bool) or not isinstance(obj[k], t)))}
    u = obj.get("usage") if "usage" in allowed else None
    if isinstance(u, dict) and any(k not in USAGE_KEYS or isinstance(v, bool) or not isinstance(v, int) or v < 0 for k, v in u.items()):
        bad.add("usage{}")
    n = obj.get("num_turns") if "num_turns" in allowed else None
    if isinstance(n, int) and not isinstance(n, bool) and n < 0:
        bad.add("num_turns")
    d = obj.get("duration_seconds") if "duration_seconds" in allowed else None
    if isinstance(d, (int, float)) and not isinstance(d, bool) and not 0 <= d < 1e7:
        bad.add("duration_seconds")
    return bad


def conversation_id(evs):
    """init(첫 사건)에서 검증한 대화 ID → (ID, None). 없거나 UUID 꼴이 아니거나 뒤 사건의 ID가 하나라도 다르면 (None, 사유):
    그때는 아무것도 지우지 않는다(다른 대화를 지우지 않게)."""
    init = evs[0] if evs and evs[0].get("event") == "init" else {}
    cid = init.get("conversation_id")
    if not isinstance(cid, str) or not UUID_RE.fullmatch(cid):
        return None, f"init에 대화 ID가 없거나 꼴이 아님({str(cid)[:40]!r})"
    other = sorted({str(e["conversation_id"])[:40] for e in evs[1:] if "conversation_id" in e and e["conversation_id"] != cid})
    return (None, f"대화 ID 불일치(init {cid} ≠ {other})") if other else (cid, None)


def parts(evs):
    """→ (init 사건, result 사건). 없으면 빈 dict."""
    init = next((e for e in evs if e.get("event") == "init"), {})
    result = next((e for e in reversed(evs) if e.get("event") == "result"), {})
    return init, result


def failure(rc, result, stderr):
    """호출 실패 판정 → (코드|None, 사유) 또는 None(실패 아님). 판정은 종료 코드·stderr의 JSON 아닌 줄·AGY_ERROR·
    result의 status·error·finished_reason만 본다(답 글은 보지 않는다). 코드가 None이면 부르는 쪽이 로그인·모델 문구로 가린다."""
    lines = [l for l in stderr.split("\n") if l.strip()]
    agy_err = [l.split("AGY_ERROR:", 1)[1].strip() for l in lines if "AGY_ERROR:" in l]
    plain = [l for l in lines if "AGY_ERROR:" not in l and not _is_json(l)]
    status, reason, error = result.get("status"), result.get("finished_reason"), result.get("error")
    if rc == 0 and not agy_err and result and status == "SUCCESS" and not reason and not error:   # result가 없으면 실패(부르는 쪽이 문구로 가린다)
        return None
    text = "\n".join(plain + agy_err + ([json.dumps(error, ensure_ascii=False)] if error else []))
    detail = f"agy rc={rc}, status={status}, finished_reason={reason}: {text.strip()[-300:]}"
    if rc == 3 or reason == "print_timeout" or "print timeout" in text.lower():   # 실제(1.5.30): rc 0·SUCCESS·finished_reason. rc 3은 미관찰(문서 기준)
        return "model_timeout", detail
    if any(re.search(r"RESOURCE_EXHAUSTED|\b429\b", a) for a in agy_err) or LIMIT_RE.search(text):
        return "usage_limit", detail
    return None, detail


def _is_json(line):
    try:
        return isinstance(loads(line), (dict, list))
    except (ValueError, RecursionError):
        return False


def denial(err, tool):
    """tool 단계의 tool_info.error와 그 단계의 tool_name → "hook"(우리 훅이 거부, 글자까지 같음) | "rule"(거부 규칙 글이 한 줄 닫힌 문법에
    전체 일치하고, (머리 동작, 규칙 동작)이 그 도구의 관찰된 짝 RULE_PAIRS이며 그 규칙이 DENY에 있고, 두 대상이 글자까지 같음) | None."""
    if not isinstance(err, dict) or set(err) != {"type", "message"} or err["type"] != "TOOL_ERROR" or not isinstance(err["message"], str):
        return None
    m = err["message"]
    if m == HOOK_DENIED:
        return "hook"
    r = RULE_RE.fullmatch(m)
    pair = RULE_PAIRS.get(tool) if isinstance(tool, str) else None
    ok = r and pair == (r["lead"], r["act"]) and f"{r['act']}(*)" in DENY and r["t1"] == r["t2"]
    return "rule" if ok else None


def tool_steps(evs):
    """tool 단계(같은 step_index의 사건 묶음, 나온 차례) → [{"step_index", "tool_name", "state", "denied"}]. state는 마지막 사건의 것,
    denied는 마지막이 ERROR이고 거부 증거(denial)가 맞을 때만 "hook"|"rule", 아니면 None(실행됐거나 끝나지 않았거나 모르는 꼴).
    한 단계 안에서 도구 이름(tool_name·tool_info.name)이 원문 전체로 둘 이상이거나 DONE이 한 번이라도 있으면 None이다. ACTIVE가 먼저
    나오는 것은 정상이다(1.5.30). tool_name은 자르지 않고 남긴다(출력 상한이 길이를 막는다)."""
    groups = {}
    for e in evs:
        if e.get("event") == "step_update" and e.get("step_type") == "tool":
            i = e.get("step_index")
            groups.setdefault(i if isinstance(i, int) and not isinstance(i, bool) else repr(i)[:40], []).append(e)
    out = []
    for i, g in groups.items():
        last = g[-1]
        names = {json.dumps(x.get("tool_name")) for x in g} | {json.dumps(x["tool_info"].get("name")) for x in g
                                                                if isinstance(x.get("tool_info"), dict)}   # 원문 전체(타입까지)로 비교
        name = last.get("tool_name")
        info = last.get("tool_info") if isinstance(last.get("tool_info"), dict) else {}
        done = any(x.get("state") == "DONE" for x in g)
        denied = denial(info.get("error"), name) if last.get("state") == "ERROR" and len(names) == 1 and not done else None
        out.append({"step_index": i, "tool_name": name if isinstance(name, str) else repr(name), "state": str(last.get("state"))[:20],
                    "denied": denied})
    return out


def audit(evs, bad, stderr, slug):
    """A1~A8 감사(프로토콜 사건만, 닫힌 칸 목록) → {"ok", "problems", 개수들, "tools", "hook_denied", "tool_attempts_denied"}.
    tool 단계는 모두 거부로 끝났을 때만 통과한다(A5). 그때 tool_attempts_denied = {"count", "names", "hook", "rule"}(시도했으나
    실행되지 않음 = 답은 보낸 원문만으로 쓴 것). 하나라도 실행·미완료·모르는 꼴이면 A5(부르는 쪽이 tool_used). 도구가 아닌 단계가
    ERROR면 A6. A9 작업 폴더·A10 빈 답·A11 종료 코드·세션 설정 파일·훅 표식·deny 기록 줄 수는 부르는 쪽이 본다."""
    kinds = [e.get("event") for e in evs]
    init, result = parts(evs)
    problems = []
    unknown = [k for k in kinds if k not in EVENTS]
    if bad or unknown:
        problems.append(f"A1 JSON이 아닌 줄 {bad}개·모르는 사건 {sorted({str(k)[:40] for k in unknown})}")
    if kinds.count("init") != 1 or kinds[:1] != ["init"]:
        problems.append(f"A2 init이 첫 줄에 1개가 아님({kinds.count('init')}개)")
    if kinds.count("result") != 1 or kinds[-1:] != ["result"]:
        problems.append(f"A2 result가 끝에 1개가 아님({kinds.count('result')}개)")
    if init.get("permission_mode") != "strict":
        problems.append(f"A3 permission_mode {str(init.get('permission_mode'))[:40]!r}(설정이 먹지 않았을 수 있음)")
    if init.get("model") != slug:
        problems.append(f"A4 init.model {str(init.get('model'))[:60]!r} ≠ 요청 {slug}")
    if "model" in result and result["model"] != slug:
        problems.append(f"A4 result.model {str(result['model'])[:60]!r} ≠ 요청 {slug}")
    fields = {f"{e.get('event')}.{k}" for e in evs for k in shape(e)}
    if fields:
        problems.append(f"A1 칸 목록 밖의 칸·타입 {sorted(fields)[:8]}")
    _, why = conversation_id(evs)
    if why:
        problems.append(f"A2 {why}")
    steps = [e.get("step_type") for e in evs if e.get("event") == "step_update"]
    odd = sorted({str(s)[:40] for s in steps if s not in STEP_TYPES})
    if odd:
        problems.append(f"A5 모르는 단계 {odd}")
    at = {}
    for e in evs:                                                 # 한 단계 번호는 한 종류(실제 출력은 번호마다 단계 하나)
        i = e.get("step_index") if e.get("event") == "step_update" else None
        if isinstance(i, int) and not isinstance(i, bool):
            at.setdefault(i, set()).add(str(e.get("step_type"))[:40])
    mixed = sorted(i for i, t in at.items() if len(t) > 1)
    if mixed:
        problems.append(f"A5 한 단계 번호에 단계 종류가 둘 이상 {mixed[:5]}")
    tools = tool_steps(evs)
    used = [f"{t['tool_name']}@{t['step_index']}:{t['state']}" for t in tools if not t["denied"]]
    if used:
        problems.append(f"A5 도구 단계가 거부로 끝나지 않음(실행됐거나 끝나지 않았거나 모르는 오류 글) {used[:5]}")
    erred = sorted({f"{str(e.get('step_type'))[:20]}@{str(e.get('step_index'))[:10]}" for e in evs
                    if e.get("event") == "step_update" and e.get("step_type") != "tool" and e.get("state") == "ERROR"})
    if erred:
        problems.append(f"A6 도구가 아닌 단계가 오류로 끝남 {erred[:5]}")
    denied = result.get("denied_actions")
    if denied:
        problems.append(f"A7 거부된 동작 {str(denied)[:200]}")
    warn = stderr_noise(stderr)
    if warn:
        problems.append(f"A8 stderr 줄 {len(warn)}개(받아 주는 줄 밖): {warn[0][:160]}")
    counts = {}
    for s in steps:
        counts[str(s)] = counts.get(str(s), 0) + 1
    how = [t["denied"] for t in tools]
    return {"ok": not problems, "problems": problems, "events": len(evs), "unknown_events": len(unknown) + bad, "steps": counts,
            "unknown_fields": len(fields), "tool_steps": len(tools), "denied_actions": denied or [], "stderr_warnings": len(warn),
            "tools": tools, "hook_denied": how.count("hook"),
            "tool_attempts_denied": None if used else {"count": len(tools), "names": sorted({t["tool_name"] for t in tools}),
                                                       "hook": how.count("hook"), "rule": how.count("rule")}}


def hook_files(work):
    """임시 작업 폴더(실제 경로, 절대) → {상대 경로: 내용}: 훅 설정(HOOKS_JSON)과 스크립트 2개. 명령은 절대 경로다.
    경로에 [A-Za-z0-9/._-] 밖 글자가 있으면 ValueError(셸 글자가 명령에 섞이지 않게, 부르는 쪽이 hook_path_unsafe로 멈춘다).
    deny.sh: stdin(훅 입력 JSON, 프롬프트 전문이 든다)을 끝까지 읽어 버리고(긴 입력에도 파이프가 막히지 않게, 내용은 남기지 않음),
    deny.log에 'deny' 한 줄, stdout에 HOOK_DENY_OUT, 종료 0. alive.sh: 같은 꼴로 alive.log에 'alive', stdout {}."""
    w = str(work)
    if not SAFE_PATH.fullmatch(w):
        raise ValueError(f"작업 폴더 경로에 쓸 수 없는 글자가 있다({w[:80]!r})")
    conf = {"paper-deny-all": {"enabled": True, "PreToolUse": [{"matcher": "*", "hooks": [
                {"type": "command", "command": f"{w}/deny.sh", "timeout": HOOK_TIMEOUT}]}]},
            "paper-alive": {"enabled": True, "PreInvocation": [{"type": "command", "command": f"{w}/alive.sh", "timeout": HOOK_TIMEOUT}]}}
    script = lambda word, out: ("#!/bin/sh\n# paper-pipeline agy hook: read and drop the hook input, log one fixed word, print the decision\n"   # noqa: E731
                                f"cat >/dev/null\nprintf '%s\\n' '{word}' >> '{w}/{word}.log'\nprintf '%s' '{out}'\nexit 0\n")
    return {HOOKS_JSON: json.dumps(conf, indent=2) + "\n", "deny.sh": script("deny", HOOK_DENY_OUT), "alive.sh": script("alive", "{}")}


def hooks_expected(work):
    """/hooks의 command.data.hooks에 보여야 할 우리 훅 묶음(1.5.30 꼴: name·enabled·source·actions, 파일의 timeout은 timeout_seconds)."""
    w = str(work)
    act = lambda event, name, **m: {"event": event, **m, "type": "command", "command": f"{w}/{name}", "timeout_seconds": HOOK_TIMEOUT}   # noqa: E731
    return {"paper-deny-all": {"name": "paper-deny-all", "enabled": True, "source": f"{w}/{HOOKS_JSON}",
                               "actions": [act("PreToolUse", "deny.sh", matcher="*")]},
            "paper-alive": {"name": "paper-alive", "enabled": True, "source": f"{w}/{HOOKS_JSON}", "actions": [act("PreInvocation", "alive.sh")]}}


def hooks_problem(data, work):
    """/hooks 출력의 command.data → (문제 글 목록, 우리 것 밖 훅 묶음 수|None). 우리 두 훅이 꼭 1번씩, 우리가 쓴 그대로여야 한다
    (닫힌 꼴: 그 밖의 칸·enabled false·출처 다름·동작이 1개가 아님·event·matcher·명령·시간이 다르면 문제). 다른(전역) 훅은 개수만
    센다(이름·명령 글은 담지 않는다). 문제 글에는 다른 칸의 이름만 넣고 값은 넣지 않는다."""
    hooks = data.get("hooks") if isinstance(data, dict) and set(data) == {"hooks"} else None
    if not isinstance(hooks, list) or not all(isinstance(h, dict) for h in hooks):
        return ["모르는 /hooks 꼴"], None
    want, problems = hooks_expected(work), []
    same = lambda a, b, k: k in a and k in b and json.dumps(a[k], sort_keys=True) == json.dumps(b[k], sort_keys=True)   # noqa: E731  타입까지(True≠1, 20≠20.0)
    for name, w in want.items():
        got = [h for h in hooks if h.get("name") == name]
        if len(got) != 1:
            problems.append(f"{name} {len(got)}개")
            continue
        h = got[0]
        diff = sorted(str(k)[:20] for k in set(h) | set(w) if not same(h, w, k))
        acts = h.get("actions")
        if "actions" in diff and isinstance(acts, list) and len(acts) == 1 and isinstance(acts[0], dict):
            a, b = acts[0], w["actions"][0]
            diff[diff.index("actions")] = "actions." + "·".join(sorted(str(k)[:20] for k in set(a) | set(b) if not same(a, b, k)))
        if diff:
            problems.append(f"{name}: {'·'.join(diff)} 다름(동작 {len(acts) if isinstance(acts, list) else '?'}개)")
    return problems, sum(1 for h in hooks if not any(h.get("name") == n for n in want))


def log_lines(path, word):
    """훅 기록 파일 → 줄 수(없으면 0). 링크·일반 파일 아님·64 KiB 초과·word가 아닌 줄이 있으면 None(= 확인하지 못함)."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return 0
    if not stat.S_ISREG(st.st_mode) or st.st_size > 65_536:
        return None
    lines = Path(path).read_bytes().split(b"\n")
    if lines[-1] != b"" or any(x != word.encode() for x in lines[:-1]):
        return None
    return len(lines) - 1


def clear_hook_logs(work):
    """훅 기록(HOOK_LOGS)을 지운다(단독 확인·사전 확인으로 생긴 줄이 본 호출 표식으로 세지 않게)."""
    for n in HOOK_LOGS:
        Path(work, n).unlink(missing_ok=True)


def file_sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def file_state(path):
    """훅 파일 → (sha256, 권한 비트). 쓴 직후 기억해 본 호출 직전·뒤에 비교한다(A9: 내용과 권한. 스크립트는 755)."""
    return file_sha(path), stat.S_IMODE(os.lstat(path).st_mode)


def _raise(e):
    raise e


def work_problem(work, written):
    """호출 뒤 작업 폴더 → 우리가 쓴 것 밖의 것·바뀐 것 목록(빈 목록 = 맞음, A9). written: {상대 경로: file_state}(훅 설정·스크립트,
    일반 파일·같은 sha256·같은 권한 비트여야 함, 없어져도 문제). 훅 기록(HOOK_LOGS)은 이름만(일반 파일), .agents는 폴더만 받는다. 링크는 따라가지 않는다."""
    bad = [f"{rel}(없어짐)" for rel in written if not os.path.lexists(Path(work, rel))]
    for root, dirs, files in os.walk(work, onerror=_raise):      # followlinks 거짓: 폴더 링크는 목록에만 나오고 들어가지 않는다. 읽지 못한 폴더는 OSError
        for n in dirs + files:
            p = Path(root, n)
            rel, st = p.relative_to(work).as_posix(), os.lstat(p)
            ok = (stat.S_ISDIR(st.st_mode) if rel == ".agents" else
                  stat.S_ISREG(st.st_mode) and file_state(p) == written[rel] if rel in written else
                  stat.S_ISREG(st.st_mode) and rel in HOOK_LOGS)
            if not ok:
                bad.append(rel)
    return sorted(bad)
