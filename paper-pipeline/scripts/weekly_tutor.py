"""주간 학습의 7일 튜터 계획(선택 기능 안의 선택: <자료 폴더>/config/weekly-tutor.yaml이 있을 때만 켜짐). weekly_paper.py가 부른다.
모델 호출·네트워크·쓰기 없음. import할 때 파일을 읽지 않는다(이 모듈이 깨지면 주간 명령 전부가 멈추므로 표준 라이브러리·yaml·paper_os만).

  plan_lines(conf, entry, pdf_ok)                월요일 안내의 "이번 주 7일 계획 (튜터)" 절(0절 뒤). 설정 파일이 없으면 [] → 안내 글이 지금과 같다
  status_field(conf, entry, today, web, records) status 주차 행에 더할 {"tutor": …}. 설정 파일이 없으면 {} → 출력이 지금과 같다
  켜는 자리를 커리큘럼 칸이 아닌 별도 파일로 둔 이유: 커리큘럼의 모르는 칸은 주간 실행을 멈추므로(weekly_paper.load_curriculum),
  코드를 되돌리면 옛 코드가 멈춘다. 이 파일은 옛 코드가 모른 채 지나간다.

설정 파일(YAML): links: {이름: 주소}(1~3개). 비우면 {"이 컴퓨터": "http://127.0.0.1:8765"}. 주소는 웹 서버의 Host 검사가 받는 꼴만:
  http://<127.0.0.1|localhost|사설 IPv4(10/8·172.16/12·192.168/16)|Tailscale 100.64.0.0/10>:<포트>(이름 주소·https·경로·IPv6 거절, 서버가 403).
  틀리면 안내에는 링크 없이 계획과 오류 한 줄, status에는 state config_error(멈추지 않는다 — 월요일 안내가 빠지지 않게. 조용히 끄지도 않는다).
링크: <바탕 주소>/paper/<citekey 퍼센트 인코딩>?tab=tutor(paper-workspace 화면이 ?tab=으로 탭을 고른다. 서버가 꺼져 있으면 열리지 않는다).

읽는 것(status만, 읽기만): <웹 상태 폴더>/tutor/sessions/<citekey>/<세션 id>/session.json(paper-workspace app/tutor.py, format paper-tutor/1.
  가장 최근 세션 하나, archived면 진행 없음 — TutorStore.current와 같은 규칙)과 <기록 폴더>/exports/tutor-export.jsonl(paper_run tutor-export의
  기록, 끝에서 LOG_TAIL_BYTES까지, 그 상태는 export_log: none·ok·truncated·damaged(깨진 줄이 있음)·unreadable). 링크·FIFO·큰 파일·형식이
  다른 기록, days_done이 읽는 중첩 칸의 모양이 다른 기록은 열거나 따라가지 않고 state unreadable과 이유를 보인다(그때 done_through·behind는
  모름 = None. 지도를 아직 만들지 않은 map=None은 정상). exports 폴더·기록 파일이 링크면 읽지 않는다(검사와 열기 사이 교체까지 막지는 않는다).
  설정 오류에는 항목 순서와 오류 종류만 적고 적힌 이름·주소는 다시 쓰지 않는다. guide는 튜터 기록을 읽지 않는다.
  출력에는 개수·점수 수준만 넣고 사용자 글(설명·답)은 넣지 않는다. 예상 못 한 예외도 state error로 바꿔 status를 끝까지 낸다.
끝낸 날(달력이 아니라 튜터 진행 기준, n = 지도의 개념 수):
  1 지도 있음 · 2~4 통과·건너뛴 개념 수 ≥ round(n·k/3)(7개면 2·5·7) · 5 답한 질문 ≥ 5 · 6 질문 모두 마지막 점수 PASS_SCORE 이상이고 다시 설명할 개념 없음
  · 7 6일까지 끝났고 이 세션의 한 장 노트를 마지막 설명·답 시각 뒤에 내보냄(exported·skipped. 시각은 두 쪽 모두 isoformat 초 단위라 글자로 비교).
  개념이 3개보다 적으면 할 개념이 없는 날(예: 1개면 2·4일)은 끝난 것으로 본다(계획서 2장의 나눔 0·1·0).
  done_through = 1일부터 이어서 끝낸 마지막 날(6점 미만으로 개념이 다시 열리면 줄어든다). behind = 그 주 안에서만 (오늘 몇째 날 − 1) − done_through
  (지난 주·앞으로의 주는 None. 지난 주에 덜 끝낸 것은 done_through로 본다).
"""
import datetime
import ipaddress
import json
import os
import re
import stat
from urllib.parse import quote, urlsplit

import yaml

import paper_os

FORMAT = "paper-tutor/1"                       # paper-workspace app/tutor.py FORMAT. 다르면 진행을 읽지 않고 unreadable
PASS_SCORE = 6                                 # app/tutor.py PASS_SCORE와 같다
ID_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}$")                     # app/tutor.py ID_RE
CK_RE = re.compile(r"^[0-9A-Za-z가-힣][0-9A-Za-z가-힣_.-]{0,99}$")      # app/catalog.py CITEKEY_RE와 같은 꼴(경로 조각으로 안전)
MAX_BYTES = 8 * 1024 * 1024                    # 세션 기록 상한(app/tutor.py MAX_BYTES)
LOG_TAIL_BYTES = 1024 * 1024                   # 내보내기 기록은 끝에서 이만큼만(최근 줄이 끝에 붙는다)
CONF_MAX_BYTES = 64 * 1024                     # 설정 파일 상한(링크 주소 몇 줄)
AT_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}")   # app/tutor.py·mindmap.py의 isoformat(초) — 이 꼴만 글자로 비교한다
DEFAULT_LINKS = {"이 컴퓨터": "http://127.0.0.1:8765"}
LOOPBACK = ipaddress.ip_address("127.0.0.1")    # 127.0.0.1 소켓은 Host가 127.0.0.1·localhost만(app/server.py LOCAL_HOSTS)
NETS = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10"))   # app/lan.py 사설·Tailscale
LABEL_RE = re.compile(r"^[^\[\]|<>`\\%\r\n]{1,20}$")                    # Markdown 링크 글·표 칸을 깨지 않는 이름(역슬래시는 ]를 이스케이프, %%는 Obsidian 주석)
STATUSES = ("todo", "reopen", "passed", "skipped")                      # app/tutor.py 개념 진행 상태(QUEUE_STATES + passed·skipped)
WEEKDAYS = "월화수목금토일"
HEADING = "## 이번 주 7일 계획 (튜터)"
DAYS = (("지도", "목표(이해·발표·연구 적용)를 고르고 '지도 만들기' → 핵심 개념·쪽 범위·이해 사다리를 본다. '논문에 없음' 표시는 따로 메모", "지도가 있다"),
        ("설명", "개념 앞쪽 1/3(7개면 1~2)을 내 말로 2~4문장 → 힌트 쪽을 읽고 고쳐 통과(어려우면 건너뛰기)", "통과·건너뛴 개념이 1/3 이상"),
        ("설명", "다음 1/3(7개면 3~5)", "2/3 이상"),
        ("설명", "나머지(7개면 6~7)", "모든 개념 통과·건너뜀"),
        ("질문", "'질문 만들기' → Q1~5에 답한다(점수와 근거 원문을 본다)", "5개 이상 답함"),
        ("질문", "Q6~10. 6점 미만이면 그 개념의 설명으로 돌아가 다시 설명한 뒤 그 질문에 다시 답한다", "10개 모두 6점 이상"),
        ("한 장 노트", "노트를 읽고 '노트 폴더로 내보내기' → 근거 3개 이상을 PDF 그 쪽에서 직접 확인(7.3 원문 대조 연습과 함께)", "이 진행의 노트를 내보냄"))


# ── 설정 ──

def config(conf):
    """설정 파일 경로 → (켜짐, 링크 {이름: 바탕 주소} 또는 None, 오류 글 또는 None). 없으면 꺼짐, 읽지 못하면 켜짐 + 오류."""
    try:
        st = os.lstat(conf)
    except (FileNotFoundError, NotADirectoryError):
        return False, None, None
    except OSError as e:                                               # 권한 등으로 있는지조차 모르면 끄지 않고 드러낸다
        return True, None, f"{conf.name}이 있는지 확인하지 못함({type(e).__name__})"
    try:
        if paper_os.is_link(conf) or not stat.S_ISREG(st.st_mode) or st.st_size > CONF_MAX_BYTES:
            raise ValueError("일반 파일이 아니거나 너무 크다")
        given = yaml.safe_load(conf.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError, yaml.YAMLError) as e:  # UnicodeDecodeError는 ValueError, 깊게 겹친 YAML은 RecursionError
        return True, None, f"{conf.name}을 읽지 못함({type(e).__name__}. 링크·폴더가 아닌 {CONF_MAX_BYTES // 1024}KiB 이하 UTF-8 YAML이어야 한다)"
    given = {} if given is None else given
    if not isinstance(given, dict) or set(given) - {"links"}:
        return True, None, f"{conf.name}에는 'links: {{이름: 주소}}'만 적는다"
    links = given.get("links") or DEFAULT_LINKS
    if not isinstance(links, dict) or not 1 <= len(links) <= 3:
        return True, None, "links는 '이름: 주소'를 1~3개 적는다"
    out = {}
    for i, (label, url) in enumerate(links.items(), 1):               # 오류에는 순서와 종류만(붙여 넣은 원문에 개인 경로·자격 정보가 있을 수 있다)
        if not (isinstance(label, str) and LABEL_RE.fullmatch(label)):
            return True, None, f"links {i}번째 항목: 이름 꼴이 아님(20자 이하, 대괄호·세로줄·꺾쇠·역슬래시·% 없이)"
        if not (base := _base(url)):
            return True, None, f"links {i}번째 항목: 주소 꼴이 아님(http://127.0.0.1·localhost·사설 IPv4·100.64.x.x 와 포트)"
        out[label] = base
    return True, out, None


def _base(url):
    """주소 → 'http://<호스트>:<포트>' 또는 None(서버가 받지 않는 꼴)."""
    if not isinstance(url, str):
        return None
    try:
        s = urlsplit(url.strip())
        if s.scheme != "http" or s.path not in ("", "/") or s.query or s.fragment or s.username or s.password or not s.port:
            return None
        if s.hostname != "localhost":
            ip = ipaddress.ip_address(s.hostname or "")
            if ip.version != 4 or not (ip == LOOPBACK or any(ip in n for n in NETS)):
                return None
    except ValueError:                                                 # 포트가 숫자가 아니거나 범위 밖, IP 꼴이 아님(이름 주소)
        return None
    return f"http://{s.hostname}:{s.port}"


def link(base, ck):
    return f"{base}/paper/{quote(ck, safe='')}?tab=tutor"


# ── 안내 절 ──

def plan_lines(conf, entry, pdf_ok):
    """안내 0절 뒤에 넣을 줄 목록. 꺼져 있으면 []. 어떤 경우에도 예외를 내지 않는다(계획 때문에 월요일 안내가 빠지지 않게)."""
    try:
        return _plan(conf, entry, pdf_ok)
    except Exception as e:
        return [HEADING, "", f"> [!warning] 계획을 만들지 못했다({type(e).__name__}). 튜터 탭에서 직접 시작한다.", ""]


def _plan(conf, entry, pdf_ok):
    on, links, err = config(conf)
    if not on:
        return []
    out = [HEADING, "",
           "> 하루에 한 단계씩 튜터 탭에서 한다(정답을 먼저 주지 않고 내가 먼저 설명·답한다). 링크는 웹 화면이 켜져 있을 때만 열린다"
           "(이 컴퓨터는 `./run.sh`, 휴대폰은 macOS에서 `./run.sh --lan`). 진행 확인은 `./paper-run weekly status`의 tutor 칸. "
           "비용은 튜터 상한(하루 $3·논문 $10)을 그대로 따른다.", ""]
    if err:
        out += [f"> [!warning] 튜터 링크 설정 오류: {err}. 링크 없이 계획만 적었다.", ""]
    elif not pdf_ok:
        out += ["> [!warning] 원문 PDF가 없어 튜터를 아직 시작할 수 없다(9절 PDF 확보 뒤 시작).", ""]
    if links:
        out += ["튜터 열기: " + " · ".join(f"[{label}]({link(base, entry['citekey'])})" for label, base in links.items()), ""]
    out += ["| 날 | 할 일 (튜터 단계) | 끝낸 것으로 보는 기준 |", "|---|---|---|"]
    for k, (stage, todo, done) in enumerate(DAYS):
        day = entry["monday"] + datetime.timedelta(days=k)
        out.append(f"| {k + 1}일 {day:%m-%d}({WEEKDAYS[k]}) | {stage}: {todo} | {done} |")
    return out + [""]


# ── 진행(status) ──

def _read_json(path):
    """링크·FIFO가 아닌 일반 파일이고 크기 상한 안의 JSON 객체 → dict, 아니면 None(FIFO는 열면 멈춘다)."""
    try:
        if paper_os.is_link(path) or not path.is_file():
            return None
        with open(path, "rb") as f:
            raw = f.read(MAX_BYTES + 1)
        d = json.loads(raw.decode("utf-8")) if len(raw) <= MAX_BYTES else None
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def _session(web, ck):
    """→ (상태, 진행 중 세션 또는 None, 보관한 세션 수, 사유)."""
    sessions = web / "tutor" / "sessions"
    d = sessions / ck
    if any(paper_os.is_link(p) for p in (web / "tutor", sessions, d)):
        return "unreadable", None, 0, "튜터 기록 폴더가 링크(따라가지 않음)"
    if not d.is_dir():
        return "none", None, 0, "튜터 기록 없음"
    ids = sorted((p.name for p in d.iterdir() if ID_RE.fullmatch(p.name) and p.is_dir() and not paper_os.is_link(p)), reverse=True)
    if not ids:
        return "none", None, 0, "튜터 기록 없음"
    s = _read_json(d / ids[0] / "session.json")
    if (not s or s.get("format") != FORMAT or s.get("id") != ids[0] or s.get("citekey") != ck
            or not isinstance(s.get("progress"), dict) or not isinstance(s.get("answers"), dict)):
        return "unreadable", None, len(ids) - 1, f"최근 진행 기록을 읽지 못함(링크·깨짐·형식이 {FORMAT}이 아님): {ids[0]}"
    if s.get("archived"):
        return "none", None, len(ids), "최근 진행을 보관함(다시 시작 전)"
    if not _shape_ok(s):
        return "unreadable", None, len(ids) - 1, f"최근 진행 기록의 칸 모양이 {FORMAT}과 다름: {ids[0]}"
    return "ok", s, len(ids) - 1, None


def _shape_ok(s):
    """days_done이 읽는 중첩 칸이 app/tutor.py가 쓰는 꼴인가. 하나라도 다르면 진행을 모르는 것으로 본다(미완료로 확정하지 않는다)."""
    def tries(v):
        return isinstance(v, list) and all(isinstance(a, dict) and isinstance(a.get("at"), str) for a in v)
    m, q = s.get("map"), s.get("questions")
    if m is not None:                                                  # None = 지도를 아직 만들지 않음(정상)
        cs = m.get("concepts") if isinstance(m, dict) else None
        if not (isinstance(cs, list) and cs and all(isinstance(c, dict) and isinstance(c.get("id"), str) for c in cs)):
            return False
        for c in cs:
            pr = s["progress"].get(c["id"])
            if not (isinstance(pr, dict) and pr.get("status") in STATUSES and tries(pr.get("attempts"))):
                return False
    if q is not None:
        items = q.get("items") if isinstance(q, dict) else None
        if not (isinstance(items, list) and all(isinstance(x, dict) and type(x.get("n")) is int for x in items)):
            return False
    return all(tries(v) and all(type(a.get("score")) is int for a in v) for v in s["answers"].values())


def _exported_at(records, ck, sid):
    """→ (이 세션의 한 장 노트 내보내기(exported·skipped) 가운데 마지막 시각 또는 None, 기록 상태 none·ok·truncated·damaged·unreadable).
    시각 꼴이 아닌 줄은 세지 않고, JSON 객체가 아닌 줄이 있으면 정상 줄이 있어도 damaged(그 줄이 내보냄이었는지 모른다).
    빈 줄은 건너뛴다. 기록이 크면 끝(최근 줄)만 보고(truncated), 읽기 시작 바로 앞 바이트가 줄바꿈이 아닐 때만 첫 줄을 부분 줄로 보고 버린다
    (손상으로 세지 않음). exports 폴더·기록 파일이 링크이거나 FIFO면 열지 않는다."""
    d = records / "exports"
    f = d / "tutor-export.jsonl"
    try:
        if paper_os.is_link(d):
            return None, "unreadable"
        try:
            os.lstat(f)
        except (FileNotFoundError, NotADirectoryError):
            return None, "none"
        if paper_os.is_link(f) or not f.is_file():
            return None, "unreadable"
        with os.fdopen(paper_os.open_nofollow(f, os.O_RDONLY), "rb") as fh:     # 마지막 요소 링크는 열 때도 거절(기존 nofollow 읽기)
            size = os.fstat(fh.fileno()).st_size
            start = max(0, size - LOG_TAIL_BYTES)
            fh.seek(max(0, start - 1))
            data = fh.read(LOG_TAIL_BYTES + (1 if start else 0))
    except OSError:
        return None, "unreadable"
    partial = start > 0 and data[:1] != b"\n"                         # 시작 바로 앞이 줄바꿈이면 첫 줄은 온전하다
    lines = data[1 if start else 0:].decode("utf-8", "replace").split("\n")
    best, bad = None, 0
    for ln in lines[1:] if partial else lines:
        if not ln.strip():
            continue
        try:
            r = json.loads(ln)
        except ValueError:
            r = None
        if not isinstance(r, dict):                                    # 깨진 줄·null·false·목록 모두 손상
            bad += 1
        elif (r.get("kind") == "tutor-note" and r.get("citekey") == ck and r.get("run_id") == sid
              and r.get("action") in ("exported", "skipped") and isinstance(r.get("at"), str) and AT_RE.fullmatch(r["at"])):
            best = max(best or "", r["at"])
    return best, "damaged" if bad else "truncated" if start else "ok"


def days_done(s, exported_at):
    """세션(_shape_ok를 통과한 것) → (날마다 끝남 7개, 요약)."""
    concepts = s["map"]["concepts"] if s.get("map") else []
    status = [s["progress"][c["id"]]["status"] for c in concepts]
    n, ok = len(concepts), sum(x in ("passed", "skipped") for x in status)
    qs = s["questions"]["items"] if s.get("questions") else []
    last = [(s["answers"].get(str(q["n"])) or [None])[-1] for q in qs]
    answered = sum(a is not None for a in last)
    passing = sum(1 for a in last if a is not None and a["score"] >= PASS_SCORE)
    times = [a["at"] for c in concepts for a in s["progress"][c["id"]]["attempts"]] + [a["at"] for v in s["answers"].values() for a in v]
    latest = max((t for t in times if AT_RE.fullmatch(t)), default="")
    done = [n > 0] + [n > 0 and ok >= round(n * k / 3) for k in (1, 2, 3)]
    done += [bool(qs) and answered >= min(5, len(qs)), bool(qs) and passing == len(qs) and ok == n]
    done.append(done[5] and exported_at is not None and exported_at >= latest)
    info = {"concepts": {"total": n, "done": ok, "skipped": status.count("skipped"), "reopen": status.count("reopen")},
            "questions": {"made": bool(qs), "answered": answered, "passing": passing, "total": len(qs)}, "exported": exported_at is not None}
    return done, info


def status_field(conf, entry, today, web, records):
    """status 주차 행에 합칠 {"tutor": …}. 꺼져 있으면 {}(튜터 기록도 읽지 않는다). 예외를 내지 않는다."""
    try:
        on, _, err = config(conf)
        if not on:
            return {}
        return {"tutor": _status(entry, today, web, records, err)}
    except Exception as e:                      # 누락 알림·반영 확인이 status를 읽는다: 진행을 못 읽어도 status는 끝까지 낸다
        return {"tutor": {"state": "error", "detail": type(e).__name__, "day_today": None, "done_through": None, "behind": None, "archived": None}}


def _status(entry, today, web, records, err):
    k = (today - entry["monday"]).days + 1
    day_today = k if 1 <= k <= 7 else None
    ck = entry["citekey"]
    state, s, archived, why = _session(web, ck) if isinstance(ck, str) and CK_RE.fullmatch(ck) else ("unreadable", None, None, "citekey 꼴이 아님")
    known = state in ("ok", "none")            # 진행을 읽었다(기록 없음도 앎). unreadable이면 끝낸 날·밀림을 모르므로 None
    detail = f"{err}{' / 진행: ' + why if why else ''}" if err else why
    out = {"state": "config_error" if err else state, "detail": detail, "day_today": day_today, "done_through": 0 if known else None,
           "behind": None, "archived": archived}
    if s:
        at, log = _exported_at(records, ck, s["id"])
        done, info = days_done(s, at)
        out |= {"session": s["id"], "done_through": next((i for i, d in enumerate(done) if not d), 7), "export_log": log} | info
    if day_today and known:
        out["behind"] = max(0, day_today - 1 - out["done_through"])
    return out
