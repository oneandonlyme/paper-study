"""로컬 웹 서버(Flask). 기본은 127.0.0.1에만 바인딩하고 로그인은 없다. --lan이면 LAN IP 하나를 더 묶고 그쪽은 로그인한다.

실행: ./run.sh [--port 8765] [--demo]   (설치 폴더의 .venv)
  --demo  tests/fixtures/demo의 시험용 고정 노트(수식 포함)도 목록에 보인다(읽기만)
  --set-password  LAN 모드 비밀번호를 정한다(scrypt 해시만 web/lan/password.json에 저장, 서버는 켜지 않음)
  --lan [--lan-ip IP]  같은 Wi-Fi의 기기에서 열기. 127.0.0.1 + 이 컴퓨터의 사설 IPv4 하나에만 묶는다.
          Tailscale이 켜져 있으면 그 주소 하나도 함께 연다(100.64.0.0/10에서 온 연결만, 같은 로그인).
          규칙·한계는 app/lan.py docstring(HTTP라 같은 Wi-Fi에서 도청될 수 있음, 신뢰하는 집 네트워크에서만)

보호 장치(127.0.0.1 쪽은 로그인 없는 로컬 서버라서 둔다. LAN 쪽에도 똑같이 적용하고 로그인을 더한다)
  - 바인딩 127.0.0.1 고정(--lan일 때만 LAN IP 하나와 Tailscale 주소 하나 추가, 0.0.0.0·IPv6 없음). 127.0.0.1 소켓은 Host 머리글이
    127.0.0.1·localhost·[::1]이 아니면 403, LAN·Tailscale 소켓은 Host가 정확히 "<그 소켓의 IP>:<포트>"가 아니면 403(DNS 리바인딩 차단).
  - 쓰기 요청(POST)은 X-Paper-Workspace: 1 머리글과 같은 출처(Origin)만 받는다(다른 사이트가 비용이 드는 실행을 못 걸게).
  - Content-Security-Policy: 스크립트·스타일·글꼴·연결을 이 서버('self')로만 제한한다. 화면이 바깥 주소를 불러오지 못한다.
  - PDF는 지정 폴더(papers, web/uploads, 시험 폴더) 안의 파일만 보낸다. run·citekey는 목록에서 찾은 것만 쓴다.
  - paper-pipeline 호출은 paper_run.py의 explain(작업)·citekey(업로드 제안, PDF 바이트를 표준 입력으로)·export(노트 폴더 내보내기)와
    translate·resume(번역 작업과 그 이어 하기)뿐이다.
  - 번역 화면용 JSON은 catalog.load_translation이 형식을 확인한 칸만 넘기고, 화면은 그 글을 textContent로만 넣는다(HTML로 해석하지 않음).
  - 조교: /api/assistant*·/api/assistants. paper_run.py ask 하위 프로세스(app/assistant.py)만 부른다. 위 장치(Host·
    쓰기 머리글·Origin·LAN 로그인·사설 대역)를 그대로 거치며 경로를 따로 열지 않는다. 질문 본문은 16KiB까지만 받는다.
  - 마인드맵: GET /api/mindmap/<run>(paper_run.py mindmap, 트리 JSON)·POST /api/runs/<run>/mindmap-export
    (paper_run.py mindmap-export, Canvas는 paper-pipeline이 노트 폴더에 쓴다). 위 장치를 그대로 거친다(app/mindmap.py).
  - 연관 논문: /api/related/*. 바깥 조회(OpenAlex·KCI)를 거는 경로는 모두 POST(머리글·Origin 검사)이고 본문은
    4KiB까지. 서버가 정한 엔드포인트만 부른다(app/openalex.py·kci.py, 임의 URL 프록시 없음). 관심 논문 추가는 paper_run.py register.
    GET은 설정·캐시만 읽는다(바깥 요청 없음). 위 장치(Host·쓰기 머리글·Origin·LAN 로그인·사설 대역)를 그대로 거친다.
  - 연구 아이디어: GET /ideas(화면)·/api/ideas*. paper_run.py ideas 하위 프로세스(app/ideas.py)만 부르고 연관 서지는
    캐시만 읽는다(바깥 요청 없음). 위 장치를 그대로 거치며(guard는 고치지 않음) 생성 본문은 4KiB까지. LAN 쪽에서 로그인 전에 /ideas를
    열면 401(로그인 화면으로 보내는 경로는 / ·/paper/만이라 목록에서 로그인한 뒤 연다).
  - AI 모델·강도 설정: GET /settings(화면)·GET·POST /api/settings/models(app/modelprefs.py). web/settings/models.json만 쓰고 값은
    config/paper_models.py 허용 목록의 항목만 받는다(줄마다 엔진 claude·codex·agy(꺼져 있으면 400), 작성·검증 짝이 같은 엔진이면 400, 본문 4KiB). 위 장치를 그대로 거친다(guard는 고치지 않음).
  - 튜터: /api/tutor/<citekey>*. paper_run.py tutor·tutor-export 하위 프로세스(app/tutor.py)만 부른다. 위 장치를 그대로 거치며
    (guard는 고치지 않음) 설명·답 본문은 16KiB, 나머지는 4KiB까지. 정답이 되는 칸은 tutor.public이 걸러 보내지 않는다.
"""
import argparse
import getpass
import json
import mimetypes
import socket
import socketserver
import sys
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from flask import Flask, abort, g, jsonify, redirect, request, send_file, send_from_directory
from werkzeug.serving import ThreadedWSGIServer

import re

from . import catalog, citekeys, kci, keypoints, mindmap, notes, related
from . import lan as lanmod
from .config import DEFAULT_PORT, HOST, default_settings, paper_os, places
import threading
import webbrowser
import time

from .jobs import JobError, JobManager, JobsFileError, RunnerBusy, export_run, read_jobs_file, record_state
from .assistant import AssistantRunner, Conversations, load_assistants, public_assistant, usage
from .openalex import Client as OpenAlexClient, RelatedError
from .ideas import IdeasRunner, IdeaStore, candidates as idea_candidates, summary as idea_summary
from . import readideas, reading
from . import tutor as tutormod
from .modelprefs import ModelPrefs
from .readmarks import ReadMarks
from .tutor import TutorRunner

STATIC = Path(__file__).resolve().parent / "static"
ASK_BODY_MAX = 16 * 1024
RELATED_BODY_MAX = 4 * 1024
NO_ASSISTANT = ("이 서버는 지금 조교 실행기가 없습니다(다른 서버가 쓰는 중이거나 앞서 강제 종료된 서버의 paper_run이 아직 실행 중). "
                "그 실행이 끝나면 자동으로 넘겨받습니다.")
NO_IDEAS = ("이 서버는 지금 아이디어 실행기가 없습니다(다른 서버가 쓰는 중이거나 앞서 강제 종료된 서버의 paper_run이 아직 실행 중). "
            "그 실행이 끝나면 자동으로 넘겨받습니다.")
NO_TUTOR = ("이 서버는 지금 튜터 실행기가 없습니다(다른 서버가 쓰는 중이거나 앞서 강제 종료된 서버의 paper_run이 아직 실행 중). "
            "그 실행이 끝나면 자동으로 넘겨받습니다.")
NO_RUNNER = ("이 서버는 지금 실행기가 없습니다(다른 서버가 실행기를 쓰는 중이거나, 앞서 강제 종료된 서버의 paper_run이 "
             "아직 실행 중). 그 실행이 끝나면 자동으로 넘겨받습니다.")
NO_RECORD = ("작업 기록 파일 문제로 실행기를 시작하지 않았습니다: {}. 기록 파일은 덮어쓰지 않았습니다. 고치면 자동으로 시작합니다"
             "(README '작업 기록이 깨졌을 때').")
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1"}
CSP = ("default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; worker-src 'self' blob:; "
       "object-src 'none'; frame-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")

for ext, typ in ((".js", "text/javascript"), (".css", "text/css"), (".html", "text/html"), (".svg", "image/svg+xml"),   # Windows는 레지스트리 값을 쓴다
                 (".mjs", "text/javascript"), (".wasm", "application/wasm"), (".bcmap", "application/octet-stream"),
                 (".pfb", "application/octet-stream"), (".icc", "application/vnd.iccprofile"),
                 (".woff2", "font/woff2"), (".woff", "font/woff"), (".ttf", "font/ttf")):
    mimetypes.add_type(typ, ext)


def _hostname(netloc):
    host = (netloc or "").strip().lower()
    if host.startswith("["):
        return host.split("]")[0] + "]"
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


BIND_TRIES = 20


def _answers(host, port):
    """그 포트에서 누가 받고 있는가(켜져 있는 다른 서버)."""
    try:
        socket.create_connection((host, port), timeout=1).close()
        return True
    except OSError:
        return False


class LocalServer(ThreadedWSGIServer):
    """127.0.0.1 전용 서버. http.server의 server_bind는 socket.getfqdn()으로 역방향 이름 조회를 해서 환경에 따라
    수십 초 걸린다. 이름 조회 없이 묶는다. Windows의 SO_REUSEADDR는 다른 프로그램이 같은 포트를 함께 열 수 있어 독점으로 연다."""

    allow_reuse_address = not paper_os.IS_WINDOWS

    def server_bind(self):
        if not paper_os.IS_WINDOWS:
            socketserver.TCPServer.server_bind(self)
        else:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            for n in range(BIND_TRIES):                       # 방금 끈 서버의 연결이 정리될 때까지 독점 열기가 실패할 수 있다
                try:
                    socketserver.TCPServer.server_bind(self)
                    break
                except OSError:
                    if n == BIND_TRIES - 1 or _answers(*self.server_address[:2]):
                        raise
                    if n == 0:
                        print("방금 끈 서버가 정리되기를 기다립니다(최대 1분).", flush=True)
                    time.sleep(2)
        self.server_name, self.server_port = self.server_address[:2]


class TailscaleServer(LocalServer):
    """Tailscale 주소 하나의 서버. IP_BOUND_IF로 그 utun에 묶는다(macOS Tailscale에는 다른 인터페이스로 온 100.64/10을 버리는 규칙이 없다)."""

    def __init__(self, iface, *args):
        self.iface = iface
        super().__init__(*args)

    def server_bind(self):
        self.socket.setsockopt(socket.IPPROTO_IP, lanmod.IP_BOUND_IF, socket.if_nametoindex(self.iface))
        super().server_bind()


def make_local_server(port, app):
    return make_server(HOST, port, app, "local")


def make_server(host, port, app, listener, iface=None):
    """host:port에 묶은 서버. listener("local" | "lan" | "tailscale")를 요청 environ에 적어 둔다(머리글로는 바꿀 수 없는 값).
    iface: tailscale 소켓을 묶을 인터페이스."""
    def wsgi(environ, start_response):
        environ["paper_ws.listener"] = listener
        return app(environ, start_response)
    if listener == "tailscale":
        return TailscaleServer(iface, host, port, wsgi)
    return LocalServer(host, port, wsgi)


def create_app(settings, jobs=None, jobs_factory=None, lan=None, assistant=None, assistant_factory=None, ideas=None,
               ideas_factory=None, tutor=None, tutor_factory=None):
    """jobs: 작업 실행기(없으면 목록·보기만). jobs_factory: 실행기가 없을 때 잠금이 풀렸는지 다시 시도하는 함수
    (예: 강제 종료된 서버가 남긴 paper_run이 끝나면 이 서버가 실행기를 넘겨받는다).
    lan: LAN 모드(lan.LanGate). None이면 이전과 같은 127.0.0.1 전용 동작이다.
    assistant: 조교 실행기(assistant.AssistantRunner). 없으면 조교 기록·설정 보기만 하고 질문은 503.
    assistant_factory: 실행기가 없을 때 잠금이 풀렸는지 다시 시도하는 함수(jobs_factory와 같은 방식).
    ideas·ideas_factory: 연구 아이디어 실행기(ideas.IdeasRunner)와 그 재시도 함수(assistant와 같은 방식).
    tutor·tutor_factory: 튜터 실행기(tutor.TutorRunner)와 그 재시도 함수(assistant와 같은 방식)."""
    app = Flask(__name__, static_folder=str(STATIC), static_url_path="/static")
    app.config["MAX_CONTENT_LENGTH"] = settings.max_upload_mb * 1024 * 1024 + 1024 * 1024
    app.config["JSON_AS_ASCII"] = False
    app.json.ensure_ascii = False
    app.extensions["paper_ws"] = {"settings": settings, "jobs": jobs, "assistant": assistant, "ideas": ideas, "tutor": tutor}
    app.extensions["paper_ws"]["jobs_blocked"] = None         # 작업 기록 파일 문제로 실행기가 없는 사유(JobsFileError)
    retry = {"at": 0.0, "lock": threading.Lock()}
    retry_ask = {"at": 0.0, "lock": threading.Lock()}
    retry_ideas = {"at": 0.0, "lock": threading.Lock()}
    retry_tutor = {"at": 0.0, "lock": threading.Lock()}

    def tutor_runner():
        tr = app.extensions["paper_ws"]["tutor"]
        if tr or not tutor_factory:
            return tr
        with retry_tutor["lock"]:
            if app.extensions["paper_ws"]["tutor"] is None and time.monotonic() - retry_tutor["at"] > 5:
                retry_tutor["at"] = time.monotonic()
                try:
                    app.extensions["paper_ws"]["tutor"] = tutor_factory()
                except (RunnerBusy, JobError, OSError) as e:      # 실행기 없이 보기만(원인은 서버 출력에)
                    if not isinstance(e, RunnerBusy):
                        print(f"주의: 튜터 실행기를 만들지 못했습니다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return app.extensions["paper_ws"]["tutor"]

    def need_tutor_runner():
        tr = tutor_runner()
        if not tr:
            raise JobError(NO_TUTOR, 503)
        return tr

    def ideas_runner():
        ir = app.extensions["paper_ws"]["ideas"]
        if ir or not ideas_factory:
            return ir
        with retry_ideas["lock"]:
            if app.extensions["paper_ws"]["ideas"] is None and time.monotonic() - retry_ideas["at"] > 5:
                retry_ideas["at"] = time.monotonic()
                try:
                    app.extensions["paper_ws"]["ideas"] = ideas_factory()
                except (RunnerBusy, JobError, OSError) as e:      # 실행기 없이 기록 보기만(원인은 서버 출력에)
                    if not isinstance(e, RunnerBusy):
                        print(f"주의: 아이디어 실행기를 만들지 못했습니다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return app.extensions["paper_ws"]["ideas"]

    def need_ideas_runner():
        ir = ideas_runner()
        if not ir:
            raise JobError(NO_IDEAS, 503)
        return ir

    def ask_runner():
        ar = app.extensions["paper_ws"]["assistant"]
        if ar or not assistant_factory:
            return ar
        with retry_ask["lock"]:
            if app.extensions["paper_ws"]["assistant"] is None and time.monotonic() - retry_ask["at"] > 5:
                retry_ask["at"] = time.monotonic()
                try:
                    app.extensions["paper_ws"]["assistant"] = assistant_factory()
                except RunnerBusy:
                    pass
        return app.extensions["paper_ws"]["assistant"]

    def need_ask_runner():
        ar = ask_runner()
        if not ar:
            raise JobError(NO_ASSISTANT, 503)
        return ar

    def runner():
        jm = app.extensions["paper_ws"]["jobs"]
        if jm or not jobs_factory:
            return jm
        with retry["lock"]:
            if app.extensions["paper_ws"]["jobs"] is None and time.monotonic() - retry["at"] > 5:
                retry["at"] = time.monotonic()
                why = None
                try:
                    app.extensions["paper_ws"]["jobs"] = jobs_factory()
                except RunnerBusy:
                    pass
                except JobsFileError as e:
                    why = str(e)
                    if why != app.extensions["paper_ws"]["jobs_blocked"]:
                        print(f"주의: {NO_RECORD.format(why)}", file=sys.stderr, flush=True)
                app.extensions["paper_ws"]["jobs_blocked"] = why
        return app.extensions["paper_ws"]["jobs"]

    def need_runner():
        jm = runner()
        if not jm:
            why = app.extensions["paper_ws"]["jobs_blocked"]
            raise JobError(NO_RECORD.format(why) if why else NO_RUNNER, 503)
        return jm

    def via_lan():
        """LAN 쪽 요청인가: LAN·Tailscale 소켓으로 들어왔거나 원격 주소(소켓 주소, 프록시 머리글은 보지 않음)가 loopback이 아님."""
        return lan is not None and (request.environ.get("paper_ws.listener") in ("lan", "tailscale")
                                    or not lanmod.is_loopback(request.remote_addr))

    def lan_deny(code, result, message):
        g.lan_result = result
        abort(code, message)

    @app.before_request
    def guard():
        host = request.headers.get("Host")                    # 원문(request.host는 Host가 없으면 소켓 주소로 채워진다)
        if lan is None:                                       # 127.0.0.1 전용(이전과 같음)
            if host is None or _hostname(request.host) not in LOCAL_HOSTS:
                abort(403, "localhost 전용 서버입니다.")
            hosts_ok = lambda netloc: _hostname(netloc) in LOCAL_HOSTS           # noqa: E731
        elif not via_lan():                                   # LAN 모드의 127.0.0.1 소켓: 이전과 같은 검사, 로그인 없음
            if host is None or _hostname(request.host) not in LOCAL_HOSTS:
                abort(403, "localhost 전용 서버입니다.")
            hosts_ok = lambda netloc: _hostname(netloc) in LOCAL_HOSTS           # noqa: E731
        else:                                                 # LAN 쪽: 소켓별 접속자 대역 → Host → 쓰기 검사 → 로그인
            g.lan_log, g.lan_result = True, "ok"
            g.lan_tailscale = request.environ.get("paper_ws.listener") == "tailscale"
            if g.lan_tailscale:
                remote_ok, own_host = lanmod.is_tailnet(request.remote_addr), lan.ts_host
                message = "Tailscale 주소(100.64.0.0/10) 밖에서는 받지 않습니다."
            else:
                remote_ok, own_host = lanmod.remote_kind(request.remote_addr) is not None, lan.host
                message = "사설 IPv4(10/8, 172.16/12, 192.168/16) 밖의 주소에서는 받지 않습니다."
            if not remote_ok:
                lan_deny(403, "denied_remote", message)
            if (host or "").lower() != own_host:      # 주소가 없는(열지 않은) 소켓이면 own_host가 None이라 늘 거절
                lan_deny(403, "denied_host", "허용되지 않은 Host입니다.")
            hosts_ok = lambda netloc: (netloc or "").lower() == own_host           # noqa: E731
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            if request.headers.get("X-Paper-Workspace") != "1":
                if g.get("lan_log"):
                    g.lan_result = "denied_header"
                abort(403, "허용되지 않은 요청입니다.")
            origin = request.headers.get("Origin")
            if origin and (not hosts_ok(urlsplit(origin).netloc)
                           or urlsplit(origin).netloc.lower() != request.host.lower()):
                if g.get("lan_log"):
                    g.lan_result = "denied_origin"
                abort(403, "다른 출처의 요청은 받지 않습니다.")
        if g.get("lan_log"):
            if (request.method, request.path) in lanmod.LOGIN_PATHS:
                return None
            if lan.sessions.check(request.cookies.get(lan.cookie_name), request.remote_addr):
                g.lan_user = True
                return None
            g.lan_result = "login_required"
            if request.method in ("GET", "HEAD") and (request.path == "/" or request.path.startswith("/paper/")):
                nxt = request.full_path if request.query_string else request.path
                return redirect("/login?" + urlencode({"next": nxt}), code=303)
            abort(401, "로그인이 필요합니다.")

    @app.after_request
    def headers(resp):
        if g.get("lan_log"):                                  # L5: LAN 쪽 요청 기록(쿼리·비밀번호·쿠키 값은 적지 않음)
            try:
                lan.log.write(request.remote_addr, request.method, request.path, resp.status_code,
                              g.get("lan_result", "ok"))
            except OSError as e:                              # 기록 실패로 응답을 막지는 않는다(서버 출력에 남김)
                print(f"주의: LAN 접속 기록을 쓰지 못했습니다: {e}", file=sys.stderr, flush=True)
        resp.headers["Content-Security-Policy"] = CSP
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        resp.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        resp.headers["X-Frame-Options"] = "DENY"
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.errorhandler(JobError)
    @app.errorhandler(RelatedError)
    def job_error(e):
        return jsonify({"error": str(e)}), e.status

    @app.errorhandler(401)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(413)
    @app.errorhandler(429)
    def http_error(e):
        if request.path.startswith("/api/"):
            return jsonify({"error": getattr(e, "description", str(e))}), e.code
        return (f"<!doctype html><meta charset=utf-8><title>{e.code}</title><p>{e.code}: "
                f"{getattr(e, 'description', '')}</p><p><a href='/'>목록으로</a></p>"), e.code

    def page(name):
        return send_from_directory(STATIC, name, max_age=0)

    @app.get("/")
    def index():
        return page("index.html")

    @app.get("/paper/<path:citekey>")
    def paper_page(citekey):
        return page("paper.html")

    @app.get("/api/health")
    def health():
        return jsonify({"ok": True, "demo": settings.demo, "host": HOST, "lan": bool(lan),
                        "lan_url": lan.url if lan else None, "via_lan": bool(g.get("lan_user")),
                        "tailscale_url": lan.ts_url if lan else None,
                        "via_tailscale": bool(g.get("lan_user") and g.lan_tailscale)})

    @app.get("/login")
    def login_page():
        if not g.get("lan_log") or lan.sessions.check(request.cookies.get(lan.cookie_name), request.remote_addr):
            return redirect("/", code=303)                    # 127.0.0.1이거나 이미 로그인함
        return page("login.html")

    @app.post("/api/login")
    def login():
        """LAN 로그인. 잠긴 동안은 비밀번호를 검사하지 않는다. 비밀번호·쿠키 값은 어디에도 기록하지 않는다."""
        if not g.get("lan_log"):
            abort(404)
        ip = request.remote_addr
        wait, token = lan.limiter.begin(ip)
        if wait:
            g.lan_result = "login_locked"
            resp = jsonify({"error": f"로그인 실패가 많아 잠시 잠갔습니다. {wait}초 뒤에 다시 하세요.", "retry_after": wait})
            resp.status_code, resp.headers["Retry-After"] = 429, str(wait)
            return resp
        size = request.content_length
        body = request.get_json(silent=True) if size is not None and size <= 4096 else None
        pw = body.get("password") if isinstance(body, dict) else None
        try:
            ok = isinstance(pw, str) and lan.passwords.verify(pw)
        except lanmod.LanError as e:                          # 비밀번호 파일이 사라졌거나 형식이 깨짐: 로그인 받지 않음
            lan.limiter.release(ip, token)
            g.lan_result = "login_unavailable"
            return jsonify({"error": f"지금은 로그인할 수 없습니다: {e}"}), 503
        if not ok:
            g.lan_result = "login_fail"
            left = max(0, lanmod.FAIL_LIMIT - lan.limiter.failures(ip))
            return jsonify({"error": "비밀번호가 맞지 않습니다." + (f" (잠기기 전까지 {left}번)" if left else
                                                                     " 잠시 잠갔습니다."), "left": left}), 401
        lan.limiter.success(ip, token)
        sid = lan.sessions.create(ip)
        g.lan_result = "login_ok"
        resp = jsonify({"ok": True})
        resp.set_cookie(lan.cookie_name, sid, max_age=lanmod.SESSION_TTL, path="/", httponly=True, samesite="Strict")
        return resp

    @app.post("/api/logout")
    def logout():
        if not g.get("lan_log"):
            abort(404)
        lan.sessions.drop(request.cookies.get(lan.cookie_name))
        g.lan_result = "logout"
        resp = jsonify({"ok": True})
        resp.delete_cookie(lan.cookie_name, path="/", httponly=True, samesite="Strict")
        return resp

    @app.get("/api/papers")
    def papers():
        return jsonify(catalog.build_catalog(settings) | {"demo": settings.demo})

    @app.get("/api/papers/<path:citekey>")
    def paper(citekey):
        d = catalog.paper_detail(settings, citekey)
        if not d:
            abort(404, "논문이 목록에 없습니다.")
        return jsonify(d)

    @app.get("/api/notes/<run_id>")
    def note(run_id):
        run = catalog.find_run(settings, run_id)
        if not run or run["command"] != "explain":
            abort(404, "해설 run이 없습니다.")
        if not run.get("note"):
            abort(404, "이 run에는 해설 노트가 없습니다(점검 불통과·실패·실행 중).")
        raw = Path(run["note"]).read_bytes()                  # 핵심 표시는 이 바이트의 sha256과 맞을 때만 쓴다
        text = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")   # 예전 read_text와 같은 글(줄바꿈 변환)
        marks, want, view = keypoints.for_note(settings, run, raw, text)
        data = notes.render_note(text, keys=marks, want=want)
        pdf = catalog.note_pdf_path(settings, run)
        return jsonify(data | {"keypoints": keypoints.summary(view, data.pop("units"), data["pages"]),
                               "run": {k: run.get(k) for k in ("run_id", "citekey", "status", "check", "created",
                                                                 "model", "source")},
                               "pdf_url": f"/api/pdf?run={run_id}" if pdf else None})

    @app.get("/api/pdf")
    def pdf():
        run_id, ck = request.args.get("run"), request.args.get("citekey")
        path = None
        if run_id:
            run = catalog.find_run(settings, run_id)
            path = catalog.note_pdf_path(settings, run) if run else None
        elif ck:
            path = catalog.citekey_pdf(settings, ck)
        if not path or not catalog.is_allowed_pdf(settings, path):
            abort(404, "PDF가 없습니다.")
        return send_file(path, mimetype="application/pdf", conditional=True, max_age=0,
                         download_name=Path(path).name)

    @app.get("/api/jobs")
    def jobs_list():
        jm = runner()
        if jm:
            jobs, hold = jm.status()                         # 잠금 안에서 읽은 일관된 사본
            record = record_state(settings)
        else:
            (jobs, problem), hold = read_jobs_file(settings), None
            blocked = app.extensions["paper_ws"]["jobs_blocked"]
            record = record_state(settings, " · ".join(filter(None, (blocked, problem))) or None, bool(blocked))
        return jsonify({"jobs": jobs, "runner": bool(jm), "hold": hold, "record": record})

    @app.post("/api/jobs")
    def jobs_submit():
        jm = need_runner()
        body = request.get_json(silent=True) or {}
        op = body.get("op") or "explain"
        if op == "translate":
            return jsonify(jm.submit_translate(body.get("citekey"))), 201
        if op == "keypoints":
            return jsonify(jm.submit_keypoints(body.get("run_id"))), 201
        if op != "explain":
            raise JobError("작업 종류(op)는 explain·translate·keypoints만 받습니다.")
        return jsonify(jm.submit_citekey(body.get("citekey"))), 201

    @app.post("/api/runs/<run_id>/resume")
    def run_resume(run_id):
        """중단·실패한 번역 run 이어 하기(paper_run resume, 끝난 덩어리는 다시 부르지 않는다)."""
        return jsonify(need_runner().submit_resume(run_id)), 201

    @app.get("/api/translations/<run_id>")
    def translation(run_id):
        run = catalog.find_run(settings, run_id)
        if not run or run["command"] != "translate":
            abort(404, "번역 run이 없습니다.")
        if not run.get("translation"):
            abort(404, "이 run에는 번역 결과가 없습니다(점검 불통과·실패·실행 중).")
        try:
            data = catalog.load_translation(settings, run)
        except (OSError, ValueError) as e:
            abort(404, f"번역 파일을 읽지 못했습니다: {e}")
        pdf = catalog.note_pdf_path(settings, run)
        return jsonify(data | {"run": {k: run.get(k) for k in ("run_id", "citekey", "status", "check", "created",
                                                                 "source")},
                               "pdf_url": f"/api/pdf?run={run_id}" if pdf else None})

    @app.post("/api/jobs/upload")
    def jobs_upload():
        jm = need_runner()
        f = request.files.get("file")
        if not f:
            raise JobError("파일이 없습니다.")
        data = f.read()
        return jsonify(jm.submit_upload(data, f.filename, (request.form.get("citekey") or "").strip() or None)), 201

    @app.post("/api/jobs/<job_id>/cancel")
    def jobs_cancel(job_id):
        return jsonify(need_runner().cancel(job_id))

    @app.post("/api/citekey/suggest")
    def citekey_suggest():
        """올릴 PDF → citekey 제안(paper_run citekey -, PDF 메타데이터·1쪽만, 파일은 저장하지 않는다)."""
        f = request.files.get("file")
        if not f:
            raise JobError("파일이 없습니다.")
        data = f.read()
        if not data.startswith(b"%PDF-"):
            raise JobError("PDF 형식이 아닙니다(파일 머리 %PDF- 없음).")
        try:
            return jsonify(citekeys.suggest(settings, data))
        except citekeys.SuggestCancelled as e:
            raise JobError(f"citekey 제안을 취소했습니다: {e}", 409)
        except citekeys.SuggestFailed as e:
            raise JobError(f"citekey를 제안하지 못했습니다: {e}", 422)

    @app.get("/api/citekey/check")
    def citekey_check():
        digest = request.args.get("sha256") or None
        if digest and not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise JobError("sha256 형식이 아닙니다.")
        return jsonify(citekeys.check(settings, request.args.get("citekey", ""), digest))

    @app.post("/api/runs/<run_id>/export")
    def run_export(run_id):
        """통과한 해설 run → 노트 폴더/(paper_run export, 덮어쓰지 않음)."""
        return jsonify(export_run(settings, run_id))

    # ── 마인드맵: 위 guard를 그대로 거친다. 트리·Canvas는 paper_run mindmap·mindmap-export가 만든다 ──

    @app.get("/api/mindmap/<run_id>")
    def mindmap_tree(run_id):
        return jsonify(mindmap.tree(settings, run_id))

    @app.post("/api/runs/<run_id>/mindmap-export")
    def mindmap_export(run_id):
        """통과한 해설 run의 마인드맵 → 노트 폴더/<citekey>-mindmap.canvas(paper_run이 쓴다, 덮어쓰지 않음).
        본문 {"related": true}면 캐시된 연관 논문 가지를 넣는다(기본 끔, 바깥 요청 없음)."""
        body = request.get_json(silent=True)
        rel = None
        if isinstance(body, dict) and body.get("related") is True:
            run = catalog.find_run(settings, run_id)
            if run and run["command"] == "explain":
                rel = related.mindmap_items(settings, run["citekey"])["items"]
                if not rel:                                   # 조용히 빼지 않는다(내보낸 Canvas는 덮어쓰지 않으므로)
                    raise JobError("캐시된 연관 논문이 없어 Canvas에 넣지 않았습니다. 연관 논문 탭에서 먼저 조회하거나 "
                                   "\"Canvas에 연관 가지\"를 끄고 내보내세요.", 409)
        return jsonify(mindmap.export_canvas(settings, run_id, related=rel))

    # ── 연관 논문: 위 guard를 그대로 거친다. 바깥 조회는 POST만, 엔드포인트는 서버가 정한다 ──

    def small_body():
        size = request.content_length
        if size is not None and size > RELATED_BODY_MAX:     # 선언만으로 넘으면 본문을 기다리지 않고 거절
            raise JobError(f"요청이 너무 큽니다(최대 {RELATED_BODY_MAX}바이트).", 413)
        raw = request.stream.read(RELATED_BODY_MAX + 1)      # Content-Length가 없거나 0인(chunked) 본문도 실제 바이트로 센다
        if len(raw) > RELATED_BODY_MAX:
            raise JobError(f"요청이 너무 큽니다(최대 {RELATED_BODY_MAX}바이트).", 413)
        try:                                                 # get_json(silent=True)와 같게: JSON 형식이 아니거나 깨졌으면 빈 본문
            body = json.loads(raw) if request.is_json else None
        except (ValueError, RecursionError):
            body = None
        return body if isinstance(body, dict) else {}

    @app.get("/api/related/config")
    def related_config():
        cfg = related.load_config(settings)
        return jsonify(related.public_config(cfg) | {"budget": OpenAlexClient(settings).budget_view(),
                                                     "kci": kci.enabled(settings), "kci_message": None if kci.enabled(settings)
                                                     else kci.NO_KEY})

    @app.post("/api/related/paper/<citekey>")
    def related_lookup(citekey):
        small_body()
        return jsonify(related.lookup(settings, citekey))

    @app.get("/api/related/paper/<citekey>/mindmap")
    def related_mindmap(citekey):
        """마인드맵 연관 가지: 캐시된 연관 논문만(바깥 요청 없음)."""
        return jsonify(related.mindmap_items(settings, citekey))

    @app.post("/api/related/explore")
    def related_explore():
        return jsonify(related.explore(settings, small_body()))

    @app.post("/api/related/kci")
    def related_kci():
        res = kci.search(settings, small_body())
        related.decorate(settings, res["items"])
        return jsonify(res)

    @app.post("/api/related/register")
    def related_register():
        """관심 논문 추가: OpenAlex work → paper_run register(등록부 병합·공개 PDF는 paper-pipeline이 한다)."""
        return jsonify(related.register(settings, small_body().get("work_id")))

    # ── 연구 아이디어: 위 guard를 그대로 거친다. 모델 호출은 ideas.IdeasRunner → paper_run ideas ──

    @app.get("/ideas")
    def ideas_page():
        return page("ideas.html")

    @app.get("/api/ideas")
    def ideas_list():
        ir = ideas_runner()
        if ir:
            return jsonify(ir.overview() | {"runner": True})
        return jsonify({"records": [idea_summary(r) for r in IdeaStore(settings).list()], "current": None, "hold": None,
                        "usage": None, "limits": None, "runner": False})

    @app.get("/api/ideas/candidates")
    def ideas_candidates():
        return jsonify({"papers": idea_candidates(settings)})

    @app.post("/api/ideas")
    def ideas_start():
        body = small_body()
        count = body.get("count", 3)
        return jsonify(need_ideas_runner().start(body.get("citekeys"), body.get("use_rq") is not False, count)), 202

    @app.get("/api/ideas/<rid>")
    def ideas_record(rid):
        ir = ideas_runner()
        if ir:
            return jsonify(ir.record(rid))
        rec = IdeaStore(settings).load(rid)
        if not rec:
            abort(404, "아이디어 기록이 없습니다.")
        return jsonify(rec)

    @app.post("/api/ideas/<rid>/cancel")
    def ideas_cancel(rid):
        return jsonify(need_ideas_runner().cancel(rid))

    @app.post("/api/ideas/<rid>/delete")
    def ideas_delete(rid):
        return jsonify(need_ideas_runner().delete(rid))

    # ── 읽은 논문: 위 guard를 그대로 거친다. 읽음 표시만 web/reading에 쓰고, 빈틈·아이디어는 아이디어 실행기(기록 web/ideas)로 만든다.
    # 나머지는 읽기다(app/reading.py·readmarks.py·readideas.py). 기록 열기·취소·삭제·목록은 /api/ideas 경로를 그대로 쓴다 ──

    @app.get("/reading")
    def reading_page():
        return page("reading.html")

    @app.get("/api/reading/compare")
    def reading_compare():
        """비교표(모델 없음): ?ck=…&ck=…(최대 20편). 검증 노트는 paper_run reading(op notes)이 읽는다."""
        return jsonify(reading.compare(settings, request.args.getlist("ck")))

    @app.post("/api/reading/<op>")
    def reading_start(op):
        """빈틈 후보(gaps)·아이디어(ideas) 만들기. 같은 입력의 기록이 있으면 부르지 않고 {"saved"}로 알린다(200)."""
        if op not in ("gaps", "ideas"):
            abort(404, "없는 동작입니다.")
        size = request.content_length
        if size is None or size > ASK_BODY_MAX:
            raise JobError(f"요청이 너무 큽니다(최대 {ASK_BODY_MAX}바이트).", 413)
        body = request.get_json(silent=True)
        res = readideas.start(need_ideas_runner(), op, body if isinstance(body, dict) else {})
        return jsonify(res), 200 if "saved" in res else 202

    @app.get("/api/reading")
    def reading_state():
        """읽음 표시와 '읽음으로 표시할까요?' 제안(내 기록이 있는데 켜거나 끈 적이 없는 논문). 저절로 켜지 않는다."""
        marks, problem, vault = {}, None, reading.Vault(settings)
        try:
            marks = ReadMarks(settings).load()
        except JobError as e:
            problem = str(e)
        found = [] if problem else reading.with_records(settings, vault)
        return jsonify({"marks": marks, "problem": problem, "suggest": [ck for ck in found if ck not in marks],
                        "vault": vault.view, "max_papers": settings.reading_max_papers})

    @app.post("/api/reading/papers/<citekey>")
    def reading_mark(citekey):
        ck = catalog.normalize_citekey(citekey)
        if not any(p["citekey"] == ck for p in catalog.build_catalog(settings)["papers"]):
            abort(404, "논문이 목록에 없습니다.")
        return jsonify({"citekey": ck} | ReadMarks(settings).set(ck, small_body().get("read")))

    # ── AI 모델·강도 설정: 위 guard를 그대로 거친다. web/settings/models.json만 쓰고(settings.yaml은 고치지 않음) 값은 허용 목록의 항목만 ──

    @app.get("/settings")
    def settings_page():
        return page("settings.html")

    @app.get("/api/settings/models")
    def model_settings():
        return jsonify(ModelPrefs(settings).view())

    @app.post("/api/settings/models")
    def model_settings_save():
        return jsonify(ModelPrefs(settings).save(small_body()))

    # ── 튜터: 위 guard를 그대로 거친다. 모델 호출은 tutor.TutorRunner → paper_run tutor ──

    def tutor_body(limit=RELATED_BODY_MAX):
        size = request.content_length
        if size is None or size > limit:
            raise JobError(f"튜터 요청이 너무 큽니다(최대 {limit}바이트).", 413)
        body = request.get_json(silent=True)
        return body if isinstance(body, dict) else {}

    @app.get("/api/tutor/<citekey>")
    def tutor_state(citekey):
        tr = tutor_runner()
        if tr:
            return jsonify(tr.state(citekey) | {"runner": True})
        return jsonify(tutormod.state(settings, citekey) | {"current": None, "hold": None, "runner": False})

    @app.post("/api/tutor/<citekey>/<action>")
    def tutor_action(citekey, action):
        body = tutor_body(ASK_BODY_MAX if action in ("explain", "answer") else RELATED_BODY_MAX)
        if action == "export":                                # 쓰기는 paper_run이 한다(실행기 없이도 된다)
            return jsonify(tutormod.export(settings, citekey))
        calls = {"start": lambda r: r.start(citekey, body.get("goal")), "goal": lambda r: r.set_goal(citekey, body.get("goal")),
                 "explain": lambda r: r.explain(citekey, body.get("concept"), body.get("text")), "skip": lambda r: r.skip(citekey, body.get("concept")),
                 "questions": lambda r: r.make_questions(citekey), "answer": lambda r: r.answer(citekey, body.get("n"), body.get("text")),
                 "verify": lambda r: r.verify(citekey), "cancel": lambda r: r.cancel(citekey), "restart": lambda r: r.restart(citekey)}
        if action not in calls:
            abort(404, "튜터에 없는 동작입니다.")
        return jsonify(calls[action](need_tutor_runner())), 202

    # ── 조교: 위 guard를 그대로 거친다. 모델 호출은 assistant.AssistantRunner → paper_run ask ──

    @app.get("/api/assistants")
    def assistants_list():
        ar = ask_runner()
        if ar:
            return jsonify(ar.assistants() | {"runner": True})
        cfg = load_assistants(settings.assistants_path)
        return jsonify({"assistants": [public_assistant(a) for a in cfg["assistants"]], "error": cfg["error"],
                        "limits": None, "runner": False})

    @app.get("/api/assistant/status")
    def assistant_status():
        ar = ask_runner()
        return jsonify((ar.status() if ar else {"current": None, "hold": None}) | {"runner": bool(ar)})

    @app.get("/api/assistant/<citekey>/conversations")
    def assistant_conversations(citekey):
        ck = catalog.normalize_citekey(citekey)
        if not catalog.valid_citekey(ck):
            abort(404, "citekey 형식이 아닙니다.")
        return jsonify({"conversations": Conversations(settings).list(ck)})

    @app.post("/api/assistant/<citekey>/conversations")
    def assistant_new(citekey):
        return jsonify(need_ask_runner().new_conversation(citekey)), 201

    @app.get("/api/assistant/<citekey>/conversations/<conv_id>")
    def assistant_conversation(citekey, conv_id):
        ar = ask_runner()
        if ar:
            return jsonify(ar.conversation(catalog.normalize_citekey(citekey), conv_id))
        conv = Conversations(settings).load(catalog.normalize_citekey(citekey), conv_id)
        if not conv:
            abort(404, "대화가 없습니다.")
        return jsonify(conv | {"usage": usage(conv)})

    @app.post("/api/assistant/<citekey>/conversations/<conv_id>/ask")
    def assistant_ask(citekey, conv_id):
        size = request.content_length
        if size is None or size > ASK_BODY_MAX:
            raise JobError(f"질문 요청이 너무 큽니다(최대 {ASK_BODY_MAX}바이트).", 413)
        body = request.get_json(silent=True)
        body = body if isinstance(body, dict) else {}
        ar = need_ask_runner()
        return jsonify(ar.ask(catalog.normalize_citekey(citekey), conv_id, body.get("assistant"), body.get("question"),
                              body.get("use_rq") is not False)), 202

    @app.post("/api/assistant/<citekey>/conversations/<conv_id>/cancel")
    def assistant_cancel(citekey, conv_id):
        return jsonify(need_ask_runner().cancel(catalog.normalize_citekey(citekey), conv_id))

    @app.post("/api/assistant/<citekey>/conversations/<conv_id>/delete")
    def assistant_delete(citekey, conv_id):
        return jsonify(need_ask_runner().delete(catalog.normalize_citekey(citekey), conv_id))

    return app


def set_password(settings, ask=getpass.getpass, out=sys.stdout):
    """--set-password: 두 번 입력받아 scrypt 해시만 저장한다(화면에 보이지 않게 입력, 평문은 저장·출력하지 않음)."""
    store = lanmod.PasswordStore(lanmod.lan_dir(settings) / "password.json")
    print(f"LAN 모드 비밀번호를 정합니다({lanmod.MIN_PASSWORD}자 이상). 입력은 화면에 보이지 않습니다.", file=out, flush=True)
    pw = ask("새 비밀번호: ")
    problem = lanmod.password_problem(pw)
    if problem:
        print(f"저장하지 않았습니다: {problem}", file=sys.stderr)
        return 2
    if ask("한 번 더: ") != pw:
        print("저장하지 않았습니다: 두 입력이 다릅니다.", file=sys.stderr)
        return 2
    try:
        store.set(pw)
    except (lanmod.LanError, OSError) as e:
        print(f"저장하지 못했습니다: {e}", file=sys.stderr)
        return 2
    print(f"저장했습니다(scrypt 해시·솔트만): {store.path}\n"
          "이미 켜 둔 LAN 서버가 있으면 다시 켜야 새 비밀번호가 쓰이고, 기존 로그인은 서버를 끌 때 끝납니다.", file=out, flush=True)
    return 0


def serve(settings, port, gate=None, out=sys.stdout, open_browser=False):
    """서버를 켜고 Ctrl-C·SIGTERM까지 돈다. gate(LanGate)가 있으면 LAN IP 소켓을 하나 더 열고, gate.ts_ip가 있으면 Tailscale 소켓도
    연다(같은 포트). Tailscale 소켓만 열지 못하면 이유를 알리고 LAN으로 계속한다."""
    try:
        jobs = JobManager(settings)
    except RunnerBusy as e:
        jobs = None
        print(f"주의: {e}. 잠금이 풀릴 때까지 목록·보기만 하고 해설 생성은 받지 않습니다.", file=sys.stderr, flush=True)
    except JobsFileError as e:                                # 작업 기록 문제로 서버 전체를 막지 않는다
        jobs = None
        print(f"주의: {NO_RECORD.format(e)}", file=sys.stderr, flush=True)
    try:
        asker = AssistantRunner(settings)
    except RunnerBusy as e:
        asker = None
        print(f"주의: {e}. 잠금이 풀릴 때까지 조교 질문은 받지 않습니다(기록 보기만).", file=sys.stderr, flush=True)
    try:
        ideas = IdeasRunner(settings)
    except (RunnerBusy, JobError, OSError) as e:              # 아이디어 실행기 문제로 서버 전체를 막지 않는다
        ideas = None
        print(f"주의: {type(e).__name__}: {e}. 아이디어 생성은 받지 않습니다(기록 보기만).", file=sys.stderr, flush=True)
    try:
        tutor = TutorRunner(settings)
    except (RunnerBusy, JobError, OSError) as e:              # 튜터 실행기 문제로 서버 전체를 막지 않는다
        tutor = None
        print(f"주의: {type(e).__name__}: {e}. 튜터 호출은 받지 않습니다(진행 보기만).", file=sys.stderr, flush=True)
    app = create_app(settings, jobs, jobs_factory=lambda: JobManager(settings), lan=gate, assistant=asker,
                     assistant_factory=lambda: AssistantRunner(settings), ideas=ideas,
                     ideas_factory=lambda: IdeasRunner(settings), tutor=tutor, tutor_factory=lambda: TutorRunner(settings))
    servers = []
    try:
        servers.append(make_local_server(port, app))
        if gate:
            servers.append(make_server(gate.ip, port, app, "lan"))
    except (OSError, SystemExit) as e:                        # werkzeug는 바인딩 OSError를 출력하고 SystemExit(1)으로 바꾼다
        for s in servers:
            s.server_close()
        if jobs:
            jobs.shutdown()
        if asker:
            asker.shutdown()
        if ideas:
            ideas.shutdown()
        if tutor:
            tutor.shutdown()
        where = f"{HOST}·{gate.ip}" if gate else HOST
        print(f"포트 {port}을(를) 열 수 없습니다({where}): {e.__context__ or e}\n이미 켜 둔 창이 있으면 그 창을 쓰거나 닫고 다시 켜세요. "
              f"다른 프로그램이 쓰는 포트면 --port로 다른 번호를 줍니다.", file=sys.stderr)
        if isinstance(e, SystemExit):                         # 종료 코드는 werkzeug가 정한 그대로
            raise
        return 2

    if gate and gate.ts_ip:
        try:
            servers.append(make_server(gate.ts_ip, port, app, "tailscale", gate.ts_iface))
        except (OSError, SystemExit) as e:                    # werkzeug는 바인딩 OSError를 출력하고 SystemExit으로 바꾼다
            gate.ts_note = f"Tailscale 주소 {gate.ts_ip}:{port}을(를) 열지 못해 LAN만 열었습니다({e.__context__ or e})."
            gate.ts_ip = gate.ts_iface = None

    def _term(*_):
        raise KeyboardInterrupt

    paper_os.on_stop_signal(_term)
    print(f"논문 작업공간: http://{HOST}:{port}/  (이 컴퓨터에서만{' · 로그인 없음' if gate else ''}, 끄려면 Ctrl-C"
          f"{', 시험 노트 표시' if settings.demo else ''})\n"
          "혼자 쓰는 컴퓨터에서만 켜세요. 로그인이 없어 이 컴퓨터의 다른 계정도 열 수 있으니 공용 컴퓨터에서는 쓰지 마세요.", flush=True, file=out)
    threads = []
    if gate:
        others = ", ".join(f"{a}({i})" for i, a in getattr(gate, "others", [])) or "없음"
        print(f"LAN 모드: {gate.url}  (같은 Wi-Fi의 휴대폰·태블릿에서 이 주소, 비밀번호 로그인. 인터페이스 {gate.iface}, "
              f"다른 사설 IPv4: {others})\n"
              + (f"Tailscale: {gate.ts_url}  (집 밖에서도 같은 tailnet의 기기에서 이 주소, 같은 비밀번호. 인터페이스 {gate.ts_iface}, "
                 f"100.64.0.0/10에서 온 연결만. 같은 tailnet의 다른 기기도 로그인 화면까지 닿습니다)\n" if gate.ts_ip else
                 f"주의: {gate.ts_note}\n" if gate.ts_note else "")
              + f"주의: {lanmod.HTTP_WARNING}\n"
              f"접속 기록: {gate.log.path}  · macOS 방화벽이 Python 수신을 물으면 README 'LAN 모드' 절을 보세요.", flush=True,
              file=out)
        hosts = " ".join(h for h in (gate.host, gate.ts_host) if h)
        try:
            gate.log.write("-", "-", f"server_start {hosts}", 0, "server_start")
        except OSError as e:
            print(f"주의: LAN 접속 기록을 쓰지 못했습니다: {e}", file=sys.stderr, flush=True)
        for s, name in zip(servers[1:], ("lan-server", "tailscale-server")):
            t = threading.Thread(target=s.serve_forever, name=name, daemon=True)
            t.start()
            threads.append(t)
    if open_browser:                                          # 소켓은 이미 열려 있어 곧 응답한다
        webbrowser.open(f"http://{HOST}:{port}/")
    try:
        servers[0].serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        print("서버를 끄는 중… (실행 중인 해설이 있으면 중단하고 기록한다)", flush=True, file=out)
        for s in servers[1:]:
            s.shutdown()
        for t in threads:
            t.join(10)
        for s in servers:
            s.server_close()
        if gate:
            try:
                gate.log.write("-", "-", f"server_stop {hosts}", 0, "server_stop")
            except OSError:
                pass
        jm = app.extensions["paper_ws"]["jobs"]                # 나중에 넘겨받은 실행기 포함
        if jm:
            jm.shutdown()
        ar = app.extensions["paper_ws"]["assistant"]
        if ar:
            ar.shutdown()
        ir = app.extensions["paper_ws"]["ideas"]
        if ir:
            ir.shutdown()
        tr = app.extensions["paper_ws"]["tutor"]
        if tr:
            tr.shutdown()
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="논문 작업공간 로컬 서버(기본 127.0.0.1 전용, --lan이면 같은 Wi-Fi에서도)")
    paper_os.utf8_stdio()
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--open", action="store_true", help="켠 뒤 이 컴퓨터의 브라우저로 연다")
    ap.add_argument("--demo", action="store_true", help="시험용 고정 노트(tests/fixtures/demo)도 보인다")
    ap.add_argument("--lan", action="store_true",
                    help="같은 Wi-Fi와 Tailscale의 기기에서도 열기(127.0.0.1 + 이 컴퓨터의 사설 IPv4 하나 + 있으면 Tailscale 주소 하나, "
                         "바깥 쪽은 비밀번호 로그인, HTTP)")
    ap.add_argument("--lan-ip", metavar="IP", help="--lan에서 쓸 이 컴퓨터의 IPv4(web/lan/config.json의 ip보다 우선)")
    ap.add_argument("--set-password", action="store_true", help="LAN 모드 비밀번호를 정한다(해시만 저장, 서버는 켜지 않음)")
    args = ap.parse_args(argv)
    if not paper_os.IS_MAC and (args.lan or args.lan_ip or args.set_password):     # 인터페이스 확인(ifconfig)·묶기(IP_BOUND_IF)가 macOS 전용
        ap.error("다른 기기에서 열기(LAN·Tailscale)는 macOS에서만 됩니다. Windows·Linux에서는 지원하지 않습니다. 이 컴퓨터(127.0.0.1)에서만 엽니다.")
    settings = default_settings(demo=args.demo)
    if args.set_password:
        if args.lan or args.lan_ip:
            ap.error("--set-password는 혼자 씁니다(비밀번호를 정한 뒤 ./run.sh --lan)")
        return set_password(settings)
    if args.lan_ip and not args.lan:
        ap.error("--lan-ip는 --lan과 함께 씁니다")
    gate = None
    if args.lan:
        try:
            gate = lanmod.prepare(settings, args.port, args.lan_ip)
            lanmod.prepare_tailscale(gate)
        except (lanmod.LanError, OSError) as e:
            print(f"LAN 모드를 시작하지 않습니다: {e}", file=sys.stderr)
            return 2
    print(places(), flush=True)                               # 어디를 쓰는지(설정 위치 칸·판 알림)
    return serve(settings, args.port, gate, open_browser=args.open)


if __name__ == "__main__":
    sys.exit(main())
