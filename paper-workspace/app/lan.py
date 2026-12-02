"""같은 네트워크(LAN) 접속 모드(같은 Wi-Fi의 휴대폰·태블릿에서 열기). 인터넷 공개·외부 호스팅은 하지 않는다.

켜는 법: ./run.sh --set-password(처음 한 번) → ./run.sh --lan [--lan-ip <이 컴퓨터의 IPv4>]
기본(옵션 없음)은 지금처럼 127.0.0.1 전용이다. LAN 모드는 127.0.0.1과 이 컴퓨터의 사설 IPv4 하나, 그리고 켜져 있으면 Tailscale 주소
하나에만 묶는다(0.0.0.0·IPv6 없음).

규칙
  L1 바인딩: 127.0.0.1 + LAN IP 하나(같은 포트). LAN IP는 사설 IPv4(10/8, 172.16/12, 192.168/16)이고 이 컴퓨터 인터페이스에 있어야 한다.
  L2 요청 경계: LAN 쪽 소켓의 Host는 정확히 "<LAN IP>:<포트>"만 받는다(DNS 리바인딩 차단). 쓰기 요청의 X-Paper-Workspace 머리글·
     Origin 검사는 127.0.0.1과 똑같이 적용한다. 원격 주소는 소켓 주소(REMOTE_ADDR)만 쓰고 X-Forwarded-For·Forwarded 등은 보지 않는다.
  L3 IP 확인: 시작할 때 ifconfig로 이 컴퓨터의 IPv4를 읽어 접속 주소를 출력한다. --lan-ip 또는 web/lan/config.json {"ip": …}로 고정할 수
     있고, 지정한 IP가 인터페이스에 없거나 사설 IPv4가 아니면 시작하지 않는다.
  L4 인증: LAN 쪽 요청(LAN 소켓으로 들어왔거나 원격 주소가 loopback이 아닌 요청)은 로그인해야 한다. 로그인 화면(/login, 그 화면의
     스크립트·스타일, POST /api/login)만 로그인 없이 열린다. 비밀번호는 scrypt 해시(솔트 포함)만 web/lan/password.json(0600)에 둔다.
     세션 ID는 secrets로 만들고 서버 메모리에 SHA-256으로만 둔다. 쿠키는 HttpOnly·SameSite=Strict·Max-Age, 세션은 로그인한 원격 IP에
     묶는다. 실패가 쌓이면 IP별·전체로 잠시 잠근다. 127.0.0.1 소켓으로 온 요청은 지금처럼 로그인 없이 쓴다.
  L5 접속 기록: LAN 쪽 요청과 로그인 성공·실패·잠금·로그아웃을 web/lan/access.log에 JSON 한 줄씩(시각·원격 IP·메서드·경로·상태·결과).
     쿼리 문자열·비밀번호·쿠키 값은 적지 않는다. 1MiB를 넘으면 access.log.1로 넘기고 새로 쓴다(지금 것 + 앞 것 1개, 최대 약 2MiB).
  L6 사설 대역만: LAN 쪽 원격 주소가 loopback(127/8)이나 사설 IPv4가 아니면 403(링크 로컬 169.254/16·CGNAT 100.64/10·공인·IPv6 거절).

Tailscale 소켓(집 밖에서도 같은 --lan으로 열기, Funnel·tailscale serve·Tailscale CLI·설정 변경은 쓰지 않는다)
  T1 바인딩: 이 컴퓨터의 utun 인터페이스에 있는 100.64.0.0/10 주소 하나(같은 포트). web/lan/config.json의 tailscale_ip가 있으면 그 주소만,
     없으면 후보가 정확히 하나일 때만 연다. 소켓은 IP_BOUND_IF로 그 utun에 묶는다(다른 인터페이스로 온 연결은
     성립하지 않음을 확인함. 이 컴퓨터 자신의 접속은 됨. 그래도 대역 검사·로그인을 늘 거친다).
  T2 없을 때: 주소가 없거나 설정과 다르거나 후보가 여럿이거나 열지 못하면 LAN만 열고 이유를 알린다(서버는 시작한다).
  T3 접속자: 이 소켓은 원격 주소가 100.64.0.0/10인 요청만 받는다(loopback·사설·공인·IPv6는 403). LAN 소켓의 L6은 그대로다.
     어느 규칙을 쓸지는 요청이 들어온 소켓(paper_ws.listener)으로만 정하고 머리글은 보지 않는다.
  나머지: Host 머리글은 정확히 "<Tailscale IP>:<포트>"(없어도 거절), 쓰기 검사·로그인·세션·실패 제한·접속 기록은 LAN 소켓과 같은 것을 함께 쓴다.

알려진 한계: LAN 구간은 HTTP라 같은 Wi-Fi에서 비밀번호·쿠키·화면 내용이 도청될 수 있다(HTTPS는 고르지 않음). 신뢰하는 집 네트워크에서만 쓴다.
세션은 서버 메모리에만 있어 서버를 다시 켜면 다시 로그인한다.
"""
import datetime
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import subprocess
import threading
import time
import unicodedata
from collections import deque
from pathlib import Path

from .jobs import ensure_real_dir, open_nofollow
from .config import paper_os

PRIVATE_NETS = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
LOOPBACK_NET = ipaddress.ip_network("127.0.0.0/8")
TAILNET = ipaddress.ip_network("100.64.0.0/10")          # Tailscale이 기기에 주는 IPv4 대역(CGNAT). LAN 소켓은 받지 않는다
IP_BOUND_IF = 25                                        # macOS <netinet/in.h>(Python socket 모듈에는 없음)

# scrypt: N=2^17, r=8, p=1(메모리 128MiB) = OWASP Password Storage Cheat Sheet의 scrypt 최소 권고(원문 확인).
# 검증은 한 번에 1건만(동시 요청으로 메모리가 불어나지 않게).
SCRYPT = {"n": 2 ** 17, "r": 8, "p": 1, "dklen": 32}
SCRYPT_MAXMEM = 256 * 1024 * 1024
MIN_PASSWORD, MAX_PASSWORD = 8, 256
SESSION_TTL = 12 * 3600          # 로그인 뒤 최대 12시간
SESSION_IDLE = 2 * 3600          # 2시간 요청이 없으면 끝
MAX_SESSIONS = 20
FAIL_LIMIT, FAIL_WINDOW, LOCK_SECONDS = 5, 15 * 60, 5 * 60              # 같은 IP 15분 안 5번 틀리면 5분 잠금
GLOBAL_FAIL_LIMIT, GLOBAL_LOCK_SECONDS = 20, 15 * 60                     # 모든 LAN IP 합쳐 15분 안 20번이면 15분 잠금
LOG_MAX_BYTES = 1024 * 1024
LOGIN_PATHS = {("GET", "/login"), ("HEAD", "/login"), ("GET", "/static/js/login.js"), ("GET", "/static/css/login.css"),
               ("POST", "/api/login")}
HTTP_WARNING = ("LAN 구간은 HTTP(암호화 없음)입니다. 같은 Wi-Fi에서는 비밀번호와 화면 내용이 도청될 수 있습니다. "
                "신뢰하는 집 네트워크에서만 쓰고, 다 쓰면 Ctrl-C로 끄세요.")


class LanError(Exception):
    """LAN 모드를 시작할 수 없는 이유(사용자에게 그대로 보인다)."""


# ---------- 주소 ----------

def _ipv4(text):
    try:
        ip = ipaddress.ip_address(str(text).strip())
    except ValueError:
        return None
    return ip if ip.version == 4 else None


def remote_kind(addr):
    """원격 주소 → "loopback" | "private" | None(거절: IPv6·링크 로컬·공인·CGNAT·형식 오류)."""
    ip = _ipv4(addr)
    if ip is None:
        return None
    if ip in LOOPBACK_NET:
        return "loopback"
    if any(ip in n for n in PRIVATE_NETS):
        return "private"
    return None


def is_loopback(addr):
    return remote_kind(addr) == "loopback"


def is_tailnet(addr):
    """Tailscale 소켓이 받는 원격 주소인가(100.64.0.0/10 IPv4만)."""
    ip = _ipv4(addr)
    return ip is not None and ip in TAILNET


def parse_ifconfig(text):
    """ifconfig 출력 → [(인터페이스, IPv4)] (UP인 인터페이스만, 나온 순서대로)."""
    out, iface, up = [], None, False
    for line in text.splitlines():
        m = re.match(r"^([A-Za-z0-9_.-]+): flags=\d+<([^>]*)>", line)
        if m:
            iface, up = m.group(1), "UP" in m.group(2).split(",")
            continue
        m = re.match(r"^\s+inet (\d{1,3}(?:\.\d{1,3}){3})\s", line)
        if m and iface and up and _ipv4(m.group(1)):
            out.append((iface, m.group(1)))
    return out


def list_ipv4(run=subprocess.run):
    """이 컴퓨터의 IPv4 목록(/sbin/ifconfig, 바깥으로 아무것도 보내지 않음). 읽지 못하면 LanError."""
    try:
        p = run(["/sbin/ifconfig"], capture_output=True, text=True, encoding="utf-8", timeout=10, env=dict(os.environ, LC_ALL="C"))
    except (OSError, subprocess.SubprocessError) as e:
        raise LanError(f"이 컴퓨터의 IP를 확인하지 못했습니다(ifconfig 실패: {e}).")
    if p.returncode != 0:
        raise LanError(f"이 컴퓨터의 IP를 확인하지 못했습니다(ifconfig 종료 코드 {p.returncode}).")
    return parse_ifconfig(p.stdout)


def _iface_order(name):
    m = re.fullmatch(r"en(\d+)", name)
    return (0, int(m.group(1))) if m else (1, 0)


def choose_lan_ip(requested, addrs):
    """→ (IP, 인터페이스, 다른 후보 [(iface, ip)]). requested(옵션·설정 파일)가 있으면 그것만, 없으면 en0·en1… 순으로 첫 사설 IPv4."""
    private = [(i, a) for i, a in addrs if remote_kind(a) == "private"]
    if requested:
        ip = _ipv4(requested)
        if ip is None:
            raise LanError(f"지정한 LAN IP가 IPv4 주소가 아닙니다: {requested!r}")
        if remote_kind(str(ip)) != "private":
            raise LanError(f"지정한 LAN IP {ip}는 사설 IPv4(10/8, 172.16/12, 192.168/16)가 아닙니다. LAN 모드는 사설 대역에만 엽니다.")
        hit = [(i, a) for i, a in private if a == str(ip)]
        if not hit:
            now = ", ".join(f"{a}({i})" for i, a in private) or "없음"
            raise LanError(f"지정한 LAN IP {ip}가 이 컴퓨터 인터페이스에 없습니다(지금 사설 IPv4: {now}). "
                           "Wi-Fi가 바뀌었으면 --lan-ip나 web/lan/config.json을 고치세요.")
        return str(ip), hit[0][0], [x for x in private if x != hit[0]]
    if not private:
        raise LanError("이 컴퓨터에 사설 IPv4(10/8, 172.16/12, 192.168/16)가 있는 인터페이스가 없습니다(Wi-Fi 연결을 확인하세요).")
    private.sort(key=lambda x: _iface_order(x[0]))
    return private[0][1], private[0][0], private[1:]


def choose_tailscale_ip(expected, addrs):
    """→ (IP, 인터페이스, None) 또는 열지 않을 때 (None, None, 이유). 후보는 utun의 100.64.0.0/10 주소뿐이다.
    expected(설정 파일 tailscale_ip)가 있으면 그 주소만, 없으면 후보가 정확히 하나일 때만 연다."""
    found = [(i, a) for i, a in addrs if re.fullmatch(r"utun\d+", i) and is_tailnet(a)]
    hits = [x for x in found if x[1] == expected] if expected else found
    if len(hits) == 1:
        return hits[0][1], hits[0][0], None
    now = ", ".join(f"{a}({i})" for i, a in found)
    if not found:
        why = "Tailscale 주소가 없어 LAN만 열었습니다(켜진 utun 인터페이스에 100.64.0.0/10 주소가 없음, Tailscale이 켜져 있는지 확인하세요)."
    elif expected and not hits:
        why = (f"Tailscale 주소가 설정과 달라 LAN만 열었습니다(설정 {expected!r}, 지금 {now}). "
               "web/lan/config.json의 tailscale_ip를 확인하세요.")
    else:
        why = (f"Tailscale 주소 후보가 여럿이라 LAN만 열었습니다(지금 {now}). "
               "web/lan/config.json의 tailscale_ip에 쓸 주소를 적으세요.")
    return None, None, why


def load_config(path):
    """web/lan/config.json → {"ip": …, "tailscale_ip": …} 중 있는 것(없으면 {}). 링크·형식 오류·큰 파일은 LanError."""
    try:
        fd = paper_os.open_nofollow(path, os.O_RDONLY)
    except FileNotFoundError:
        return {}
    except OSError as e:
        raise LanError(f"LAN 설정 파일을 열 수 없습니다({path}): {e}")
    with os.fdopen(fd, "rb") as f:
        raw = f.read(4097)
    if len(raw) > 4096:
        raise LanError(f"LAN 설정 파일이 너무 큽니다: {path}")
    try:
        cfg = json.loads(raw.decode("utf-8"))
    except ValueError as e:
        raise LanError(f"LAN 설정 파일이 JSON이 아닙니다({path}): {e}")
    keys = ("ip", "tailscale_ip")
    if not isinstance(cfg, dict) or any(k in cfg and not isinstance(cfg[k], str) for k in keys):
        raise LanError(f"LAN 설정 파일 형식: {{\"ip\": \"192.168.x.y\", \"tailscale_ip\": \"100.x.y.z\"}} ({path})")
    return {k: cfg[k].strip() for k in keys if cfg.get(k)}


# ---------- 비밀번호 ----------

def _norm(pw):
    return unicodedata.normalize("NFC", pw)


def hash_password(pw, salt=None, params=SCRYPT):
    salt = salt if salt is not None else secrets.token_bytes(16)
    digest = hashlib.scrypt(_norm(pw).encode("utf-8"), salt=salt, n=params["n"], r=params["r"], p=params["p"],
                            maxmem=SCRYPT_MAXMEM, dklen=params["dklen"])
    return {"v": 1, "alg": "scrypt", "n": params["n"], "r": params["r"], "p": params["p"], "dklen": params["dklen"],
            "salt": salt.hex(), "hash": digest.hex()}


def password_problem(pw):
    if not isinstance(pw, str) or not pw:
        return "비밀번호가 비었습니다."
    if len(_norm(pw)) < MIN_PASSWORD:
        return f"비밀번호는 {MIN_PASSWORD}자 이상이어야 합니다."
    if len(_norm(pw)) > MAX_PASSWORD:
        return f"비밀번호는 {MAX_PASSWORD}자 이하여야 합니다."
    if any(unicodedata.category(c) == "Cc" for c in pw):
        return "비밀번호에 제어 문자를 쓸 수 없습니다."
    return None


class PasswordStore:
    """web/lan/password.json(0600, 링크 거절): scrypt 해시와 솔트만. 평문은 어디에도 남기지 않는다."""

    def __init__(self, path, params=SCRYPT):
        self.path = Path(path)
        self.params = params
        self._verify_lock = threading.Lock()

    def set(self, pw):
        problem = password_problem(pw)
        if problem:
            raise LanError(problem)
        rec = hash_password(pw, params=self.params) | {
            "created": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
        tmp = self.path.with_name(self.path.name + ".tmp")
        with open_nofollow(tmp, "w") as f:
            json.dump(rec, f)
        os.chmod(tmp, 0o600)
        paper_os.replace(tmp, self.path)

    def load(self):
        """→ 저장된 기록(dict) | None(없음). 링크·형식 오류·범위 밖 매개변수(조작된 파일로 메모리 폭주 방지)는 LanError."""
        try:
            fd = paper_os.open_nofollow(self.path, os.O_RDONLY)
        except FileNotFoundError:
            return None
        except OSError as e:
            raise LanError(f"비밀번호 파일을 열 수 없습니다: {e}")
        with os.fdopen(fd, "rb") as f:
            raw = f.read(4097)
        try:
            rec = json.loads(raw.decode("utf-8")) if len(raw) <= 4096 else None
        except ValueError:
            rec = None
        ok = (isinstance(rec, dict) and rec.get("alg") == "scrypt"
              and all(isinstance(rec.get(k), int) and not isinstance(rec.get(k), bool) for k in ("n", "r", "p", "dklen"))
              and isinstance(rec.get("salt"), str) and re.fullmatch(r"[0-9a-f]{32,128}", rec["salt"])
              and isinstance(rec.get("hash"), str) and re.fullmatch(r"[0-9a-f]{32,128}", rec["hash"]))
        if ok:
            n, r, p = rec["n"], rec["r"], rec["p"]
            ok = (2 <= n <= 2 ** 18 and n & (n - 1) == 0 and 1 <= r <= 16 and 1 <= p <= 4
                  and 128 * r * n * p <= SCRYPT_MAXMEM // 2 and len(rec["hash"]) == 2 * rec["dklen"])
        if not ok:
            raise LanError(f"비밀번호 파일 형식이 맞지 않습니다: {self.path} (./run.sh --set-password로 다시 정하세요)")
        return rec

    def exists(self):
        return self.load() is not None

    def verify(self, pw):
        """맞으면 True. scrypt는 한 번에 1건만 돈다(동시 요청 메모리 상한)."""
        rec = self.load()
        if rec is None or not isinstance(pw, str) or not pw or len(pw) > MAX_PASSWORD * 4:
            return False
        with self._verify_lock:
            got = hash_password(pw, bytes.fromhex(rec["salt"]), {k: rec[k] for k in ("n", "r", "p", "dklen")})["hash"]
        return hmac.compare_digest(got, rec["hash"])


# ---------- 세션 ----------

def _sid_key(sid):
    return hashlib.sha256(sid.encode("utf-8", "replace")).hexdigest()


class Sessions:
    """로그인 세션(메모리). 키는 세션 ID의 SHA-256, 값은 원격 IP·만든 시각·마지막 요청 시각."""

    def __init__(self, ttl=SESSION_TTL, idle=SESSION_IDLE, max_sessions=MAX_SESSIONS, clock=time.monotonic):
        self.ttl, self.idle, self.max, self.clock = ttl, idle, max_sessions, clock
        self._s, self._lock = {}, threading.Lock()

    def create(self, ip):
        sid = secrets.token_urlsafe(32)
        now = self.clock()
        with self._lock:
            self._expire(now)
            while len(self._s) >= self.max:                       # 가장 오래된 세션부터 내보낸다
                del self._s[min(self._s, key=lambda k: self._s[k]["created"])]
            self._s[_sid_key(sid)] = {"ip": ip, "created": now, "seen": now}
        return sid

    def _expire(self, now):
        for k in [k for k, v in self._s.items() if now - v["created"] > self.ttl or now - v["seen"] > self.idle]:
            del self._s[k]

    def check(self, sid, ip):
        if not isinstance(sid, str) or not (20 <= len(sid) <= 128):
            return False
        now = self.clock()
        with self._lock:
            self._expire(now)
            s = self._s.get(_sid_key(sid))
            if not s or s["ip"] != ip:
                return False
            s["seen"] = now
            return True

    def drop(self, sid):
        if isinstance(sid, str):
            with self._lock:
                self._s.pop(_sid_key(sid), None)

    def count(self):
        with self._lock:
            self._expire(self.clock())
            return len(self._s)


# ---------- 로그인 실패 제한 ----------

class LoginLimiter:
    """시도를 시작할 때 실패로 먼저 세고(동시 요청으로 한도를 넘기지 못하게), 성공하면 그 IP 기록을 지운다.
    같은 IP 15분 안 5번 → 5분, 모든 IP 합쳐 15분 안 20번 → 15분 잠금(잠긴 동안은 비밀번호를 검사하지 않는다)."""

    def __init__(self, limit=FAIL_LIMIT, window=FAIL_WINDOW, lock=LOCK_SECONDS, global_limit=GLOBAL_FAIL_LIMIT,
                 global_lock=GLOBAL_LOCK_SECONDS, clock=time.monotonic, max_ips=4096):
        self.limit, self.window, self.lock_s = limit, window, lock
        self.g_limit, self.g_lock_s, self.clock, self.max_ips = global_limit, global_lock, clock, max_ips
        self._ip, self._ip_until, self._g, self._g_until = {}, {}, deque(), 0.0
        self._lock = threading.Lock()

    def _trim(self, now):
        while self._g and now - self._g[0][0] > self.window:
            self._g.popleft()
        for ip in list(self._ip):
            q = self._ip[ip]
            while q and now - q[0][0] > self.window:
                q.popleft()
            if not q:
                del self._ip[ip]
        for ip in [ip for ip, t in self._ip_until.items() if t <= now]:
            del self._ip_until[ip]

    def locked(self, ip):
        """→ 남은 잠금 초(0이면 잠기지 않음)."""
        now = self.clock()
        with self._lock:
            self._trim(now)
            return self._wait(ip, now)

    def _wait(self, ip, now):
        left = max(self._ip_until.get(ip, 0.0), self._g_until) - now
        return int(left) + 1 if left > 0 else 0

    def begin(self, ip):
        """→ (잠금 남은 초, 시도 표). 잠겨 있으면 (초, None)이고 비밀번호를 검사하지 않는다."""
        now = self.clock()
        with self._lock:
            self._trim(now)
            wait = self._wait(ip, now)
            if wait:
                return wait, None
            if ip not in self._ip and len(self._ip) >= self.max_ips:
                del self._ip[next(iter(self._ip))]
            token = [now]
            self._ip.setdefault(ip, deque()).append(token)
            self._g.append(token)
            if len(self._ip[ip]) >= self.limit:
                self._ip_until[ip] = now + self.lock_s
            if len(self._g) >= self.g_limit:
                self._g_until = now + self.g_lock_s
            return 0, token

    def success(self, ip, token):
        with self._lock:
            self._ip.pop(ip, None)
            self._ip_until.pop(ip, None)
            try:
                self._g.remove(token)
            except ValueError:
                pass

    def release(self, ip, token):
        """검사하지 못한 시도(비밀번호 파일 오류 등)를 실패에서 뺀다(그 IP의 다른 기록은 그대로)."""
        with self._lock:
            for q in (self._ip.get(ip), self._g):
                try:
                    q.remove(token)
                except (ValueError, AttributeError):
                    pass

    def failures(self, ip):
        with self._lock:
            self._trim(self.clock())
            return len(self._ip.get(ip, ()))


# ---------- 접속 기록 ----------

class AccessLog:
    """web/lan/access.log: JSON 한 줄씩. 넘치면 access.log.1로 넘긴다(그 전 .1은 덮어씀: 지금 + 앞 1개)."""

    def __init__(self, path, max_bytes=LOG_MAX_BYTES):
        self.path, self.max = Path(path), max_bytes
        self._lock = threading.Lock()

    def write(self, ip, method, path, status, result):
        rec = {"t": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "ip": str(ip)[:64],
               "method": str(method)[:10], "path": str(path)[:300], "status": int(status), "result": str(result)[:40]}
        line = (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8")
        with self._lock:
            try:
                size = os.lstat(self.path).st_size
            except FileNotFoundError:
                size = 0
            if size and size + len(line) > self.max:
                paper_os.replace(self.path, self.path.with_name(self.path.name + ".1"))
            fd = paper_os.open_nofollow(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                os.write(fd, line)
            finally:
                os.close(fd)


# ---------- 묶음 ----------

class LanGate:
    """LAN 모드 상태: 묶은 IP·포트, 비밀번호, 세션, 실패 제한, 접속 기록. ts_*는 Tailscale 소켓(없으면 ts_ip는 None, ts_note에 이유)."""

    def __init__(self, lan_dir, ip, port, iface=None, passwords=None, sessions=None, limiter=None, log=None):
        self.dir = Path(lan_dir)
        self.ip, self.port, self.iface = ip, int(port), iface
        self.ts_ip = self.ts_iface = self.ts_note = None
        self.passwords = passwords or PasswordStore(self.dir / "password.json")
        self.sessions = sessions or Sessions()
        self.limiter = limiter or LoginLimiter()
        self.log = log or AccessLog(self.dir / "access.log")

    @property
    def host(self):
        return f"{self.ip}:{self.port}"

    @property
    def cookie_name(self):
        return f"pw_lan_{self.port}"                               # 같은 IP의 다른 포트 서비스와 쿠키를 나눈다

    @property
    def url(self):
        return f"http://{self.host}/"

    @property
    def ts_host(self):
        return f"{self.ts_ip}:{self.port}" if self.ts_ip else None

    @property
    def ts_url(self):
        return f"http://{self.ts_host}/" if self.ts_ip else None


def lan_dir(settings):
    d = ensure_real_dir(settings.data_dir / "lan", settings.data_dir)
    os.chmod(d, 0o700)
    return d


def prepare(settings, port, requested_ip=None, addrs=None):
    """LAN 모드 준비 → LanGate. 비밀번호가 없거나, IP가 인터페이스에 없거나, 사설 IPv4가 아니면 LanError(시작하지 않음)."""
    d = lan_dir(settings)
    store = PasswordStore(d / "password.json")
    if not store.exists():
        raise LanError("LAN 모드는 비밀번호가 필요합니다. 먼저 ./run.sh --set-password 로 정하세요.")
    requested = requested_ip or load_config(d / "config.json").get("ip")
    ip, iface, others = choose_lan_ip(requested, list_ipv4() if addrs is None else addrs)
    gate = LanGate(d, ip, port, iface, passwords=store)
    gate.others = others
    return gate


def prepare_tailscale(gate, addrs=None):
    """gate에 Tailscale 소켓의 주소를 정한다. 열 주소가 없으면 gate.ts_note에 이유. 설정 파일이 깨졌으면 LanError."""
    expected = load_config(gate.dir / "config.json").get("tailscale_ip")
    gate.ts_ip, gate.ts_iface, gate.ts_note = choose_tailscale_ip(expected, list_ipv4() if addrs is None else addrs)
