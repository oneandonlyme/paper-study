"""LAN 모드 시험. 실제 LAN IP에는 묶지 않는다(127.0.0.1 임시 포트와 Flask 시험 클라이언트만).
비밀번호 해시는 기본값(N=2^17) 확인 1건 말고는 빠른 매개변수로 만든다(검증은 파일에 적힌 매개변수를 그대로 쓴다)."""
import errno
import io
import json
import logging
import os
import socket
import sys
import threading
import unicodedata
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import helpers
from app import lan as lanmod
from app import server as srv
from app.server import CSP, create_app, make_server

FAST = {"n": 16, "r": 1, "p": 1, "dklen": 32}
PW = "correct horse 7"
LAN_IP, PORT = "192.168.50.21", 8799
IFCONFIG = """lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384
\tinet 127.0.0.1 netmask 0xff000000
\tinet6 ::1 prefixlen 128
en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tether 00:11:22:33:44:55
\tstatus: inactive
en1: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tinet6 fe80::1%en1 prefixlen 64 scopeid 0x5
\tinet 192.168.50.21 netmask 0xffffff00 broadcast 192.168.50.255
en5: flags=8822<BROADCAST,SMART,SIMPLEX,MULTICAST> mtu 1500
\tinet 10.9.9.9 netmask 0xff000000
bridge100: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tinet 192.168.64.1 netmask 0xffffff00 broadcast 192.168.64.255
utun3: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1380
\tinet 100.64.10.2 --> 100.64.10.2 netmask 0xffffffff
"""


MAC_ONLY = unittest.skipUnless(sys.platform == "darwin", "LAN·Tailscale은 macOS 전용이다(다른 OS의 거절은 test_windows.ServerTests가 본다)")


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make_gate(lan_dir, clock=None, ip=LAN_IP, port=PORT, log_bytes=lanmod.LOG_MAX_BYTES):
    clock = clock or Clock()
    store = lanmod.PasswordStore(Path(lan_dir) / "password.json", params=FAST)
    store.set(PW)
    return lanmod.LanGate(lan_dir, ip, port, "en1", passwords=store, sessions=lanmod.Sessions(clock=clock),
                          limiter=lanmod.LoginLimiter(clock=clock),
                          log=lanmod.AccessLog(Path(lan_dir) / "access.log", log_bytes)), clock


class AddressTests(unittest.TestCase):
    def test_remote_kind_allows_only_loopback_and_private_ipv4(self):
        cases = {"127.0.0.1": "loopback", "127.8.9.10": "loopback", "10.0.0.1": "private", "10.255.255.254": "private",
                 "172.16.0.1": "private", "172.31.255.1": "private", "192.168.0.1": "private",
                 "192.168.50.21": "private",
                 "172.15.255.255": None, "172.32.0.1": None, "169.254.10.1": None, "100.64.1.1": None,
                 "8.8.8.8": None, "1.1.1.1": None, "192.169.0.1": None, "0.0.0.0": None, "255.255.255.255": None,
                 "::1": None, "::ffff:192.168.1.5": None, "fe80::1": None, "fd00::1": None, "": None, "abc": None,
                 "192.168.1.1, 127.0.0.1": None, "<local>": None, None: None}
        for addr, want in cases.items():
            with self.subTest(addr=addr):
                self.assertEqual(lanmod.remote_kind(addr), want)

    def test_parse_ifconfig_reads_up_interfaces_ipv4(self):
        self.assertEqual(lanmod.parse_ifconfig(IFCONFIG),
                         [("lo0", "127.0.0.1"), ("en1", "192.168.50.21"), ("bridge100", "192.168.64.1"),
                          ("utun3", "100.64.10.2")])                  # en5는 UP이 아니라 뺌

    def test_choose_lan_ip(self):
        addrs = lanmod.parse_ifconfig(IFCONFIG)
        ip, iface, others = lanmod.choose_lan_ip(None, addrs)
        self.assertEqual((ip, iface), ("192.168.50.21", "en1"))      # en0·en1 … 먼저, 사설만(utun의 CGNAT 제외)
        self.assertEqual(others, [("bridge100", "192.168.64.1")])
        self.assertEqual(lanmod.choose_lan_ip(None, [("en1", "10.0.0.5"), ("en0", "192.168.1.9")])[:2],
                         ("192.168.1.9", "en0"))
        self.assertEqual(lanmod.choose_lan_ip("192.168.64.1", addrs)[:2], ("192.168.64.1", "bridge100"))
        for bad, word in (("192.168.50.99", "인터페이스에 없습니다"), ("8.8.8.8", "사설 IPv4"), ("169.254.1.1", "사설 IPv4"),
                          ("100.64.10.2", "사설 IPv4"), ("127.0.0.1", "사설 IPv4"), ("fe80::1", "IPv4"),
                          ("0.0.0.0", "사설 IPv4"), ("192.168.50", "IPv4")):
            with self.subTest(bad=bad):
                with self.assertRaises(lanmod.LanError) as e:
                    lanmod.choose_lan_ip(bad, addrs)
                self.assertIn(word, str(e.exception))
        with self.assertRaises(lanmod.LanError):
            lanmod.choose_lan_ip(None, [("lo0", "127.0.0.1"), ("utun3", "100.64.10.2")])

    def test_list_ipv4_uses_local_ifconfig(self):
        calls = []

        def run(argv, **kw):
            calls.append(argv)
            return mock.Mock(returncode=0, stdout=IFCONFIG)
        self.assertIn(("en1", LAN_IP), lanmod.list_ipv4(run))
        self.assertEqual(calls, [["/sbin/ifconfig"]])
        with self.assertRaises(lanmod.LanError):
            lanmod.list_ipv4(lambda *a, **k: mock.Mock(returncode=1, stdout=""))

    def test_load_config(self):
        env = helpers.Env()
        self.addCleanup(env.cleanup)
        p = env.data / "config.json"
        self.assertEqual(lanmod.load_config(p), {})
        p.write_text('{"ip": " 192.168.50.21 "}', encoding="utf-8")
        self.assertEqual(lanmod.load_config(p), {"ip": "192.168.50.21"})
        p.write_text("{not json", encoding="utf-8")
        with self.assertRaises(lanmod.LanError):
            lanmod.load_config(p)
        p.write_text('{"ip": 5}', encoding="utf-8")
        with self.assertRaises(lanmod.LanError):
            lanmod.load_config(p)
        link = env.data / "link.json"
        os.symlink(p, link)
        with self.assertRaises(lanmod.LanError):
            lanmod.load_config(link)


class PasswordTests(unittest.TestCase):
    def setUp(self):
        self.env = helpers.Env()
        self.addCleanup(self.env.cleanup)
        self.path = self.env.data / "password.json"

    def test_default_store_keeps_only_salted_scrypt_hash(self):
        store = lanmod.PasswordStore(self.path)
        store.set(PW)
        raw = self.path.read_text("utf-8")
        rec = json.loads(raw)
        self.assertNotIn(PW, raw)
        self.assertNotIn(PW.encode().hex(), raw)
        self.assertEqual({k: rec[k] for k in ("alg", "n", "r", "p", "dklen")},
                         {"alg": "scrypt", "n": 2 ** 17, "r": 8, "p": 1, "dklen": 32})
        self.assertEqual(len(bytes.fromhex(rec["salt"])), 16)
        helpers.assert_mode(self, self.path, 0o600)
        self.assertTrue(store.verify(PW))
        self.assertFalse(store.verify(PW + "x"))
        first = rec["salt"], rec["hash"]
        store.set(PW)                                                # 같은 비밀번호도 솔트가 달라 해시가 다르다
        rec2 = json.loads(self.path.read_text("utf-8"))
        self.assertNotEqual(first, (rec2["salt"], rec2["hash"]))

    def test_verify_and_normalization(self):
        store = lanmod.PasswordStore(self.path, params=FAST)
        store.set("논문작업공간비밀")
        self.assertTrue(store.verify(unicodedata.normalize("NFD", "논문작업공간비밀")))   # 휴대폰 자판의 NFD도 같은 비밀번호
        for wrong in ("", "논문작업공간비", None, 123, "x" * 5000):
            self.assertFalse(store.verify(wrong))

    def test_weak_or_odd_passwords_are_refused(self):
        store = lanmod.PasswordStore(self.path, params=FAST)
        for bad in ("", "short7", "a\x00bcdefghij", "x" * (lanmod.MAX_PASSWORD + 1)):
            with self.subTest(bad=bad[:10]):
                with self.assertRaises(lanmod.LanError):
                    store.set(bad)
        self.assertFalse(self.path.exists())

    def test_tampered_file_is_refused(self):
        store = lanmod.PasswordStore(self.path, params=FAST)
        store.set(PW)
        rec = json.loads(self.path.read_text("utf-8"))
        for change in ({"n": 2 ** 30}, {"n": 1000}, {"r": 64}, {"alg": "md5"}, {"salt": "zz"}, {"hash": "ab"}):
            with self.subTest(change=change):
                self.path.write_text(json.dumps(rec | change), encoding="utf-8")
                with self.assertRaises(lanmod.LanError):
                    store.load()
        self.path.unlink()
        os.symlink(self.env.root / "elsewhere.json", self.path)
        with self.assertRaises(lanmod.LanError):
            store.load()

    def test_set_password_command(self):
        settings = self.env.settings()
        out = io.StringIO()
        answers = iter([PW, PW])
        self.assertEqual(srv.set_password(settings, ask=lambda _: next(answers), out=out), 0)
        self.assertNotIn(PW, out.getvalue())
        path = settings.data_dir / "lan" / "password.json"
        self.assertTrue(lanmod.PasswordStore(path).verify(PW))
        helpers.assert_mode(self, path.parent, 0o700)
        before = path.read_bytes()
        answers = iter(["another pass 1", "another pass 2"])          # 두 입력이 다르면 저장하지 않음
        with mock.patch("sys.stderr", new=io.StringIO()):
            self.assertEqual(srv.set_password(settings, ask=lambda _: next(answers), out=out), 2)
        self.assertEqual(path.read_bytes(), before)


class PrepareTests(unittest.TestCase):
    def setUp(self):
        self.env = helpers.Env()
        self.addCleanup(self.env.cleanup)
        self.settings = self.env.settings()
        self.addrs = lanmod.parse_ifconfig(IFCONFIG)

    def set_pw(self):
        lanmod.PasswordStore(lanmod.lan_dir(self.settings) / "password.json", params=FAST).set(PW)

    def test_without_password_lan_mode_does_not_start(self):
        with self.assertRaises(lanmod.LanError) as e:
            lanmod.prepare(self.settings, PORT, None, self.addrs)
        self.assertIn("--set-password", str(e.exception))

    def test_ip_choice_option_and_config(self):
        self.set_pw()
        gate = lanmod.prepare(self.settings, PORT, None, self.addrs)
        self.assertEqual((gate.ip, gate.iface, gate.host, gate.url), (LAN_IP, "en1", f"{LAN_IP}:{PORT}",
                                                                      f"http://{LAN_IP}:{PORT}/"))
        (self.settings.data_dir / "lan" / "config.json").write_text('{"ip": "192.168.64.1"}', encoding="utf-8")
        self.assertEqual(lanmod.prepare(self.settings, PORT, None, self.addrs).ip, "192.168.64.1")
        self.assertEqual(lanmod.prepare(self.settings, PORT, LAN_IP, self.addrs).ip, LAN_IP)   # 옵션이 설정 파일보다 우선
        (self.settings.data_dir / "lan" / "config.json").write_text('{"ip": "192.168.1.200"}', encoding="utf-8")
        with self.assertRaises(lanmod.LanError) as e:
            lanmod.prepare(self.settings, PORT, None, self.addrs)
        self.assertIn("인터페이스에 없습니다", str(e.exception))

    @MAC_ONLY
    def test_main_refuses_lan_mode_with_reason(self):
        err = io.StringIO()
        with mock.patch.object(srv, "default_settings", return_value=self.settings), \
                mock.patch.object(lanmod, "list_ipv4", return_value=self.addrs), \
                mock.patch.object(srv, "serve") as serve, mock.patch("sys.stderr", new=err):
            self.assertEqual(srv.main(["--lan", "--port", str(PORT)]), 2)          # 비밀번호 없음
            self.set_pw()
            self.assertEqual(srv.main(["--lan", "--lan-ip", "8.8.8.8"]), 2)          # 공인 IP
            self.assertEqual(srv.main(["--lan", "--lan-ip", "192.168.50.99"]), 2)    # 인터페이스에 없음
            serve.assert_not_called()
            with self.assertRaises(SystemExit):
                srv.main(["--lan-ip", LAN_IP])                                       # --lan 없이 --lan-ip
            self.assertEqual(srv.main(["--lan", "--port", str(PORT)]), serve.return_value)
            gate = serve.call_args.args[2]
            self.assertEqual((gate.ip, gate.port), (LAN_IP, PORT))
            self.assertEqual(srv.main([]), serve.return_value)                       # 옵션 없으면 LAN 없음
            self.assertIsNone(serve.call_args.args[2])
        text = err.getvalue()
        self.assertIn("비밀번호가 필요합니다", text)
        self.assertIn("사설 IPv4", text)
        self.assertIn("인터페이스에 없습니다", text)

    def test_serve_binds_loopback_and_lan_ip_only(self):
        self.set_pw()
        gate = lanmod.prepare(self.settings, PORT, None, self.addrs)
        made = []

        class Dummy:
            def __init__(self, host, port, listener):
                self.host, self.port, self.listener = host, port, listener
                made.append(self)

            def serve_forever(self):
                if self.listener == "local":
                    raise KeyboardInterrupt

            def shutdown(self):
                pass

            def server_close(self):
                pass

        out = io.StringIO()
        with mock.patch.object(srv, "make_server", side_effect=lambda h, p, app, li: Dummy(h, p, li)), \
                mock.patch.object(srv, "JobManager", side_effect=srv.RunnerBusy("x")), \
                mock.patch("sys.stderr", new=io.StringIO()), mock.patch("signal.signal"):
            self.assertEqual(srv.serve(self.settings, PORT, gate, out=out), 0)
        self.assertEqual([(d.host, d.port, d.listener) for d in made],
                         [("127.0.0.1", PORT, "local"), (LAN_IP, PORT, "lan")])          # 0.0.0.0·IPv6 없음
        text = out.getvalue()
        self.assertIn(f"http://{LAN_IP}:{PORT}/", text)
        self.assertIn("HTTP(암호화 없음)", text)
        self.assertIn("신뢰하는 집 네트워크", text)
        log = [json.loads(line) for line in gate.log.path.read_text("utf-8").splitlines()]
        self.assertEqual([r["result"] for r in log], ["server_start", "server_stop"])


class GuardTests(unittest.TestCase):
    """Flask 시험 클라이언트. LAN 소켓 요청은 environ에 paper_ws.listener=lan과 원격 주소를 넣어 흉내 낸다."""

    def setUp(self):
        self.env = helpers.Env()
        self.addCleanup(self.env.cleanup)
        self.env.add_pdf("sample2007how")
        self.env.add_run("20261124-235504-sample2007how-explain", "sample2007how")
        self.settings = self.env.settings()
        self.gate, self.clock = make_gate(lanmod.lan_dir(self.settings))
        self.app = create_app(self.settings, None, lan=self.gate)
        self.base = f"http://{LAN_IP}:{PORT}"

    def client(self, ip="192.168.50.10", listener="lan"):
        env = {"REMOTE_ADDR": ip}
        if listener:
            env["paper_ws.listener"] = listener
        c = self.app.test_client()
        c.environ_base.update(env)
        return c

    def get(self, c, path, **kw):
        kw.setdefault("base_url", self.base)
        r = c.get(path, **kw)
        r.get_data()                                                 # 본문을 읽고 파일을 닫는다(ResourceWarning 방지)
        r.close()
        return r

    def post(self, c, path, data=None, headers=None, base=None):
        h = {"X-Paper-Workspace": "1", "Origin": self.base} if headers is None else headers
        return c.post(path, base_url=base or self.base, json=data if data is not None else {}, headers=h)

    def login(self, c, pw=PW):
        return self.post(c, "/api/login", {"password": pw})

    def log_lines(self):
        p = self.gate.log.path
        return [json.loads(line) for line in p.read_text("utf-8").splitlines()] if p.exists() else []

    def test_unauthenticated_lan_requests_are_refused_except_login_screen(self):
        c = self.client()
        r = self.get(c, "/")
        self.assertEqual(r.status_code, 303)
        self.assertEqual(r.headers["Location"], "/login?next=%2F")
        r = self.get(c, "/paper/sample2007how?run=x")
        self.assertEqual(r.status_code, 303)
        self.assertIn("next=%2Fpaper%2Fsample2007how%3Frun%3Dx", r.headers["Location"])
        for path in ("/api/papers", "/api/papers/sample2007how", "/api/health", "/api/jobs",
                     "/api/pdf?citekey=sample2007how", "/api/notes/20261124-235504-sample2007how-explain",
                     "/api/translations/x", "/api/citekey/check?citekey=a", "/static/js/paper.js",
                     "/static/js/common.js", "/static/css/app.css", "/static/index.html",
                     "/static/vendor/VERSIONS.json", "/static/vendor/pdfjs/LICENSE", "/favicon.ico"):
            with self.subTest(path=path):
                r = self.get(c, path)
                self.assertEqual(r.status_code, 401, r.data[:200])
                self.assertNotIn(b"sample2007how page", r.data)
        for path in ("/api/jobs", "/api/jobs/upload", "/api/runs/x/export", "/api/runs/x/resume", "/api/logout"):
            with self.subTest(path=path):
                self.assertEqual(self.post(c, path).status_code, 401)
        for path in ("/login", "/static/js/login.js", "/static/css/login.css"):
            with self.subTest(path=path):
                r = self.get(c, path)
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.headers["Content-Security-Policy"], CSP)
        self.assertIn("HTTP(암호화 없음)", self.get(c, "/login").data.decode())

    def test_loopback_socket_needs_no_login_in_lan_mode(self):
        c = self.client("127.0.0.1", listener="local")
        self.assertEqual(c.get("/api/papers", base_url=f"http://127.0.0.1:{PORT}").status_code, 200)
        r = c.get("/api/health", base_url=f"http://127.0.0.1:{PORT}")
        self.assertEqual((r.json["lan"], r.json["via_lan"], r.json["lan_url"]), (True, False, f"http://{LAN_IP}:{PORT}/"))
        self.assertEqual(c.get("/api/papers", base_url=self.base).status_code, 403)    # 127.0.0.1 소켓에 LAN Host는 거절
        self.assertEqual(self.log_lines(), [])                                         # 127.0.0.1 요청은 기록하지 않음

    def test_loopback_address_on_lan_socket_still_needs_login(self):
        self.assertEqual(self.get(self.client("127.0.0.1", listener="lan"), "/api/papers").status_code, 401)

    def test_non_loopback_remote_without_listener_mark_is_treated_as_lan(self):
        self.assertEqual(self.get(self.client("192.168.50.10", listener=None), "/api/papers").status_code, 401)

    def test_non_private_remote_is_refused_even_with_session(self):
        for ip in ("8.8.8.8", "169.254.10.1", "100.64.1.1", "172.32.0.1", "::1", "::ffff:192.168.1.5", "fe80::1"):
            with self.subTest(ip=ip):
                sid = self.gate.sessions.create(ip)
                c = self.client(ip)
                c.set_cookie(self.gate.cookie_name, sid, domain=LAN_IP)
                r = self.get(c, "/api/papers")
                self.assertEqual(r.status_code, 403)
                self.assertEqual(self.login(c).status_code, 403)
        self.assertTrue(all(r["result"] == "denied_remote" for r in self.log_lines()))

    def test_proxy_headers_are_not_trusted(self):
        c = self.client("192.168.50.10")
        for h in ({"X-Forwarded-For": "127.0.0.1"}, {"X-Real-IP": "127.0.0.1"}, {"Forwarded": "for=127.0.0.1"},
                  {"X-Forwarded-Host": "127.0.0.1", "X-Forwarded-For": "127.0.0.1, 127.0.0.1"}):
            with self.subTest(h=h):
                self.assertEqual(self.get(c, "/api/papers", headers=h).status_code, 401)
        bad = self.client("8.8.8.8")
        self.assertEqual(self.get(bad, "/api/papers", headers={"X-Forwarded-For": "192.168.50.10"}).status_code, 403)

    def test_host_header_must_be_lan_ip_and_port(self):
        c = self.client()
        for base in ("http://evil.example:8799", f"http://{LAN_IP}", f"http://{LAN_IP}:8800", "http://127.0.0.1:8799",
                     "http://localhost:8799", "http://192.168.50.22:8799"):
            with self.subTest(base=base):
                self.assertEqual(c.get("/login", base_url=base).status_code, 403)
                self.assertEqual(self.post(c, "/api/login", {"password": PW}, base=base,
                                           headers={"X-Paper-Workspace": "1"}).status_code, 403)
        self.assertEqual(self.get(c, "/login").status_code, 200)
        self.assertIn("denied_host", [r["result"] for r in self.log_lines()])

    def test_write_requests_need_header_and_same_origin(self):
        c = self.client()
        self.assertEqual(self.post(c, "/api/login", {"password": PW}, headers={"Origin": self.base}).status_code, 403)
        for origin in ("http://evil.example", f"http://{LAN_IP}:8800", "http://127.0.0.1:8799", "null",
                       f"http://{LAN_IP}:8799.evil.example"):
            with self.subTest(origin=origin):
                r = self.post(c, "/api/login", {"password": PW}, headers={"X-Paper-Workspace": "1", "Origin": origin})
                self.assertEqual(r.status_code, 403)
        self.assertEqual(self.gate.sessions.count(), 0)
        self.assertEqual(self.gate.limiter.failures("192.168.50.10"), 0)              # 거절된 요청은 시도로 세지 않음
        results = [r["result"] for r in self.log_lines()]
        self.assertIn("denied_header", results)
        self.assertIn("denied_origin", results)
        # 로그인한 뒤에도 쓰기 요청은 같은 검사
        self.assertEqual(self.login(c).status_code, 200)
        r = self.post(c, "/api/jobs", {"citekey": "sample2007how"}, headers={"Origin": self.base})
        self.assertEqual(r.status_code, 403)
        r = self.post(c, "/api/jobs", {"citekey": "sample2007how"}, headers={"X-Paper-Workspace": "1",
                                                                             "Origin": "http://evil.example"})
        self.assertEqual(r.status_code, 403)

    def test_login_sets_strict_httponly_expiring_cookie_bound_to_ip(self):
        c = self.client()
        r = self.login(c)
        self.assertEqual(r.status_code, 200)
        cookies = r.headers.getlist("Set-Cookie")
        self.assertEqual(len(cookies), 1)
        ck = cookies[0]
        name, sid = ck.split(";")[0].split("=", 1)
        self.assertEqual(name, f"pw_lan_{PORT}")
        self.assertGreaterEqual(len(sid), 40)
        for attr in ("HttpOnly", "SameSite=Strict", f"Max-Age={lanmod.SESSION_TTL}", "Path=/", "Expires="):
            self.assertIn(attr, ck)
        self.assertEqual(self.get(c, "/api/papers").status_code, 200)
        self.assertEqual(self.get(c, "/").status_code, 200)
        self.assertEqual(self.get(c, "/static/js/paper.js").status_code, 200)
        self.assertEqual(self.get(c, "/api/pdf?citekey=sample2007how").status_code, 200)
        h = self.get(c, "/api/health").json
        self.assertEqual((h["lan"], h["via_lan"]), (True, True))
        self.assertEqual(self.get(c, "/login").status_code, 303)                       # 이미 로그인
        other = self.client("192.168.50.11")                                          # 같은 쿠키를 다른 IP에서
        other.set_cookie(name, sid, domain=LAN_IP)
        self.assertEqual(self.get(other, "/api/papers").status_code, 401)
        guess = self.client()
        guess.set_cookie(name, "x" * 43, domain=LAN_IP)
        self.assertEqual(self.get(guess, "/api/papers").status_code, 401)

    def test_session_idle_and_absolute_expiry(self):
        c = self.client()
        self.login(c)
        self.clock.t += lanmod.SESSION_IDLE - 10
        self.assertEqual(self.get(c, "/api/papers").status_code, 200)
        self.clock.t += lanmod.SESSION_IDLE + 1
        self.assertEqual(self.get(c, "/api/papers").status_code, 401)                  # 오래 쉬면 끝
        self.login(c)
        for _ in range(int(lanmod.SESSION_TTL // (lanmod.SESSION_IDLE - 60)) + 1):     # 계속 써도 12시간이면 끝
            self.clock.t += lanmod.SESSION_IDLE - 60
            self.get(c, "/api/papers")
        self.assertEqual(self.get(c, "/api/papers").status_code, 401)

    def test_logout_ends_session(self):
        c = self.client()
        r = self.login(c)
        sid = r.headers["Set-Cookie"].split(";")[0].split("=", 1)[1]
        r = self.post(c, "/api/logout")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Max-Age=0", r.headers["Set-Cookie"])
        again = self.client()
        again.set_cookie(self.gate.cookie_name, sid, domain=LAN_IP)                   # 옛 쿠키를 다시 보내도
        self.assertEqual(self.get(again, "/api/papers").status_code, 401)
        self.assertIn("logout", [r["result"] for r in self.log_lines()])

    def test_failed_logins_lock_the_ip_then_unlock(self):
        c = self.client("192.168.50.20")
        for i in range(lanmod.FAIL_LIMIT):
            r = self.login(c, "wrong password")
            self.assertEqual(r.status_code, 401)
            self.assertEqual(r.json["left"], lanmod.FAIL_LIMIT - i - 1)
        r = self.login(c)                                                              # 맞는 비밀번호도 잠긴 동안은 거절
        self.assertEqual(r.status_code, 429)
        self.assertGreater(int(r.headers["Retry-After"]), 0)
        self.assertNotIn("Set-Cookie", r.headers)
        self.assertEqual(self.login(self.client("192.168.50.21")).status_code, 200)   # 다른 IP는 영향 없음
        self.clock.t += lanmod.LOCK_SECONDS + 1
        self.assertEqual(self.login(c).status_code, 200)
        self.assertEqual(self.gate.limiter.failures("192.168.50.20"), 0)               # 성공하면 그 IP 기록을 지움
        results = [r["result"] for r in self.log_lines()]
        self.assertEqual(results.count("login_fail"), lanmod.FAIL_LIMIT)
        self.assertIn("login_locked", results)
        self.assertEqual(results.count("login_ok"), 2)

    def test_failures_across_ips_lock_all_lan_logins(self):
        n = 0
        for host in range(30, 40):
            c = self.client(f"10.0.0.{host}")
            for _ in range(lanmod.FAIL_LIMIT - 1):
                if n < lanmod.GLOBAL_FAIL_LIMIT:
                    self.assertEqual(self.login(c, "nope nope").status_code, 401)
                    n += 1
        r = self.login(self.client("10.0.0.99"))
        self.assertEqual(r.status_code, 429)
        self.assertEqual(self.get(self.client("127.0.0.1", "local"), "/api/papers",
                                  base_url=f"http://127.0.0.1:{PORT}").status_code, 200)   # 이 컴퓨터은 영향 없음
        self.clock.t += lanmod.GLOBAL_LOCK_SECONDS + 1
        self.assertEqual(self.login(self.client("10.0.0.99")).status_code, 200)

    def test_concurrent_attempts_cannot_exceed_limit(self):
        lim = lanmod.LoginLimiter(clock=Clock())
        got = [lim.begin("192.168.1.2") for _ in range(12)]
        self.assertEqual(sum(1 for wait, tok in got if tok is not None), lanmod.FAIL_LIMIT)
        self.assertTrue(all(wait > 0 for wait, tok in got[lanmod.FAIL_LIMIT:]))

    def test_broken_password_file_refuses_login_without_clearing_failures(self):
        c = self.client("192.168.50.30")
        self.login(c, "wrong password 9")
        self.gate.passwords.path.write_text("{broken", encoding="utf-8")
        r = self.login(c)
        self.assertEqual(r.status_code, 503)
        self.assertNotIn("Set-Cookie", r.headers)
        self.assertEqual(self.gate.limiter.failures("192.168.50.30"), 1)               # 앞선 실패는 그대로, 이번 시도는 뺌
        self.assertIn("login_unavailable", [x["result"] for x in self.log_lines()])

    def test_oversized_or_bad_login_body(self):
        c = self.client()
        r = c.post("/api/login", base_url=self.base, data=json.dumps({"password": PW, "x": "y" * 5000}),
                   content_type="application/json", headers={"X-Paper-Workspace": "1", "Origin": self.base})
        self.assertEqual(r.status_code, 401)
        r = c.post("/api/login", base_url=self.base, data="password=" + PW,
                   content_type="application/x-www-form-urlencoded", headers={"X-Paper-Workspace": "1"})
        self.assertEqual(r.status_code, 401)
        self.assertEqual(self.gate.sessions.count(), 0)

    def test_access_log_records_without_secrets(self):
        c = self.client()
        self.login(c, "wrong password 1")
        r = self.login(c)
        sid = r.headers["Set-Cookie"].split(";")[0].split("=", 1)[1]
        self.get(c, "/api/papers?q=secret-query")
        self.get(self.client("192.168.50.50"), "/api/pdf?citekey=sample2007how")
        self.get(c, "/api/papers", base_url="http://evil.example:8799")
        raw = self.gate.log.path.read_text("utf-8")
        for secret in (PW, "wrong password 1", sid, "secret-query", "citekey=sample2007how"):
            self.assertNotIn(secret, raw)
        lines = self.log_lines()
        self.assertTrue(all(set(r) == {"t", "ip", "method", "path", "status", "result"} for r in lines))
        got = [(r["ip"], r["method"], r["path"], r["status"], r["result"]) for r in lines]
        self.assertEqual(got, [("192.168.50.10", "POST", "/api/login", 401, "login_fail"),
                               ("192.168.50.10", "POST", "/api/login", 200, "login_ok"),
                               ("192.168.50.10", "GET", "/api/papers", 200, "ok"),
                               ("192.168.50.50", "GET", "/api/pdf", 401, "login_required"),
                               ("192.168.50.10", "GET", "/api/papers", 403, "denied_host")])
        self.assertRegex(lines[0]["t"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$")
        helpers.assert_mode(self, self.gate.log.path, 0o600)

    def test_access_log_size_is_capped(self):
        log = lanmod.AccessLog(self.env.root / "cap.log", max_bytes=600)
        for i in range(200):
            log.write("192.168.1.2", "GET", f"/api/papers/{i}" + "x" * 40, 200, "ok")
        cur, old = log.path, log.path.with_name("cap.log.1")
        self.assertLessEqual(cur.stat().st_size, 600)
        self.assertLessEqual(old.stat().st_size, 600)
        self.assertEqual(sorted(p.name for p in self.env.root.glob("cap.log*")), ["cap.log", "cap.log.1"])
        self.assertIn("/api/papers/199", cur.read_text("utf-8"))

    def test_lan_off_keeps_localhost_only_behavior(self):
        app = create_app(self.settings, None)
        c = app.test_client()
        c.environ_base.update({"REMOTE_ADDR": "127.0.0.1"})
        self.assertEqual(c.get("/api/papers", base_url=self.base).status_code, 403)
        h = c.get("/api/health", base_url="http://127.0.0.1:8765").json
        self.assertEqual((h["lan"], h["via_lan"], h["lan_url"]), (False, False, None))
        self.assertEqual(c.get("/login", base_url="http://127.0.0.1:8765").status_code, 303)
        self.assertEqual(c.post("/api/login", base_url="http://127.0.0.1:8765", json={"password": PW},
                                headers={"X-Paper-Workspace": "1"}).status_code, 404)

    def test_login_and_bar_scripts_do_not_build_html(self):
        for name in ("login.js", "lanbar.js"):
            js = (srv.STATIC / "js" / name).read_text("utf-8")
            self.assertNotRegex(js, r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\.href\s*=|eval\(")
        js = (srv.STATIC / "js" / "login.js").read_text("utf-8")
        self.assertIn(r"/^\/(?![\/\\])/", js)                                         # 로그인 뒤 이동은 같은 서버 경로만
        for page in ("index.html", "paper.html"):
            self.assertIn('src="/static/js/lanbar.js"', (srv.STATIC / page).read_text("utf-8"))


class RealSocketTests(unittest.TestCase):
    """실제 HTTP로 LAN 소켓 흐름을 확인한다. 실제 LAN IP 대신 127.0.0.1 임시 포트에 'lan' 표시 서버를 띄운다
    (LAN 소켓이면 원격 주소가 loopback이어도 로그인해야 하므로 같은 흐름이다)."""

    @classmethod
    def setUpClass(cls):
        logging.getLogger("werkzeug").setLevel(logging.ERROR)
        cls.env = helpers.Env()
        cls.env.add_pdf("sample2007how")
        cls.settings = cls.env.settings()
        cls.server = make_server("127.0.0.1", 0, lambda e, s: cls.app(e, s), "lan")
        port = cls.server.server_port
        cls.gate, _ = make_gate(lanmod.lan_dir(cls.settings), ip="127.0.0.1", port=port)
        cls.app = create_app(cls.settings, None, lan=cls.gate)
        cls.base = f"http://127.0.0.1:{port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.env.cleanup()

    def req(self, path, data=None, headers=None):
        r = urllib.request.Request(self.base + path, data=json.dumps(data).encode() if data is not None else None,
                                   method="POST" if data is not None else "GET",
                                   headers={"Content-Type": "application/json", **(headers or {})})
        opener = urllib.request.build_opener(NoRedirect)
        try:
            with opener.open(r, timeout=10) as resp:
                return resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.headers, e.read()

    def test_flow_over_real_http(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        st, h, _ = self.req("/")
        self.assertEqual((st, h["Location"]), (303, "/login?next=%2F"))
        self.assertEqual(self.req("/api/papers")[0], 401)
        self.assertEqual(self.req("/api/papers", headers={"X-Forwarded-For": "127.0.0.1"})[0], 401)
        self.assertEqual(self.req("/login")[0], 200)
        st, h, _ = self.req("/api/login", {"password": PW}, {"X-Paper-Workspace": "1", "Origin": self.base})
        self.assertEqual(st, 200)
        cookie = h["Set-Cookie"].split(";")[0]
        self.assertIn("HttpOnly", h["Set-Cookie"])
        self.assertIn("SameSite=Strict", h["Set-Cookie"])
        st, _, body = self.req("/api/papers", headers={"Cookie": cookie})
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(body)["papers"][0]["citekey"], "sample2007how")
        st, _, _ = self.req("/api/logout", {}, {"X-Paper-Workspace": "1", "Origin": self.base, "Cookie": cookie})
        self.assertEqual(st, 200)
        self.assertEqual(self.req("/api/papers", headers={"Cookie": cookie})[0], 401)


class MissingHostTests(unittest.TestCase):
    """Host 머리글이 없는 요청을 실제 소켓으로 보낸다. request.host는 Host가 없으면 소켓 주소로 채워지므로 원문으로 거절해야 한다."""

    def start(self, listener, lan_mode):
        logging.getLogger("werkzeug").setLevel(logging.ERROR)
        env = helpers.Env()
        self.addCleanup(env.cleanup)
        settings = env.settings()
        server = make_server("127.0.0.1", 0, lambda e, s: app(e, s), listener)
        self.gate = make_gate(lanmod.lan_dir(settings), ip="127.0.0.1", port=server.server_port)[0] if lan_mode else None
        app = create_app(settings, None, lan=self.gate)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_port

    def raw(self, line, *headers):
        with socket.create_connection(("127.0.0.1", self.port), 10) as s:
            s.sendall("\r\n".join((line, *headers, "Connection: close", "", "")).encode())
            data = b""
            while chunk := s.recv(65536):
                data += chunk
        return int(data.split()[1])

    def check_refused(self):
        for version in ("HTTP/1.0", "HTTP/1.1"):
            for path in ("/", "/login", "/api/health", "/api/papers", "/static/js/login.js"):
                with self.subTest(path=path, version=version):
                    self.assertEqual(self.raw(f"GET {path} {version}"), 403)
                    self.assertEqual(self.raw(f"GET {path} {version}", "Host:"), 403)
            self.assertEqual(self.raw(f"POST /api/login {version}", "X-Paper-Workspace: 1", "Content-Length: 0"), 403)

    def check_local_hosts(self):
        for host in (f"127.0.0.1:{self.port}", f"localhost:{self.port}", f"[::1]:{self.port}", "127.0.0.1", "localhost",
                     "[::1]", f"LOCALHOST:{self.port}"):
            with self.subTest(host=host):
                self.assertEqual(self.raw("GET /api/papers HTTP/1.1", f"Host: {host}"), 200)
                self.assertEqual(self.raw("GET /api/papers HTTP/1.0", f"Host: {host}"), 200)
        for host in ("evil.example", "192.168.50.21:8799", "127.0.0.1:1/x", "localhost:1 x", "127.0.0.1:a@evil.example",
                     f"127.0.0.1:{self.port}\r\nHost: evil.example"):     # 이상한 문자·겹친 Host는 전처럼 거절
            with self.subTest(host=host):
                self.assertEqual(self.raw("GET /api/papers HTTP/1.1", f"Host: {host}"), 403)

    def test_local_only_server(self):
        self.start("local", False)
        self.check_refused()
        self.check_local_hosts()

    def test_local_socket_in_lan_mode(self):
        self.start("local", True)
        self.check_refused()
        self.check_local_hosts()

    def test_lan_socket(self):
        self.start("lan", True)
        self.check_refused()
        log = [json.loads(x) for x in self.gate.log.path.read_text("utf-8").splitlines()]
        self.assertEqual({r["result"] for r in log}, {"denied_host"})
        for version in ("HTTP/1.0", "HTTP/1.1"):
            self.assertEqual(self.raw(f"GET /login {version}", f"Host: {self.gate.host}"), 200)
            self.assertEqual(self.raw(f"GET /api/papers {version}", f"Host: {self.gate.host}"), 401)
        self.assertEqual(self.raw("GET /login HTTP/1.1", "Host: 127.0.0.1"), 403)


class BindFailureTests(unittest.TestCase):
    """127.0.0.1·LAN 바인딩 실패(werkzeug가 OSError를 SystemExit(1)로 바꿈) 때 이미 만든 소켓·실행기를 정리한다.
    진짜 실행기(임시 data)를 만들고, 끝난 뒤 같은 data로 다시 만들 수 있으면 잠금이 풀린 것이다."""
    RUNNERS = ("JobManager", "AssistantRunner", "IdeasRunner", "TutorRunner")

    def setUp(self):
        self.env = helpers.Env()
        self.addCleanup(self.env.cleanup)
        self.settings = self.env.settings()
        self.made = []

    def serve_fails(self, port, gate):
        for name in self.RUNNERS:
            cls = getattr(srv, name)
            p = mock.patch.object(srv, name, side_effect=lambda s, cls=cls: self.made.append(cls(s)) or self.made[-1])
            p.start()
            self.addCleanup(p.stop)
        err = io.StringIO()
        with mock.patch("sys.stderr", new=err), mock.patch("signal.signal"):
            with self.assertRaises(SystemExit) as e:
                srv.serve(self.settings, port, gate, out=io.StringIO())
        mock.patch.stopall()
        self.addCleanup(lambda: [r.shutdown() for r in self.made])
        self.assertEqual(e.exception.code, 1)                        # 종료 코드는 전과 같음
        self.assertEqual(len(self.made), len(self.RUNNERS))
        for name in self.RUNNERS:
            with self.subTest(runner=name):
                getattr(srv, name)(self.settings).shutdown()         # 정리되지 않았으면 RunnerBusy
        return err.getvalue()

    def test_local_port_in_use(self):
        with socket.socket() as busy:
            busy.bind(("127.0.0.1", 0))
            busy.listen(1)
            port = busy.getsockname()[1]
            text = self.serve_fails(port, None)
        self.assertIn(f"Port {port} is in use", text)                # werkzeug 메시지는 전과 같음
        self.assertIn(f"포트 {port}을(를) 열 수 없습니다(127.0.0.1)", text)
        if os.name != "nt":                                            # Windows 소켓 오류 글은 다르고 지역화된다
            self.assertIn("Address already in use", text)

    @unittest.skipIf(os.name == "nt", "LAN은 macOS 전용이고 Windows 소켓 오류 글은 지역화된다")
    def test_lan_address_unavailable(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        gate, _ = make_gate(lanmod.lan_dir(self.settings), ip="192.0.2.1", port=port)   # 이 컴퓨터에 없는 주소(TEST-NET-1)
        text = self.serve_fails(port, gate)
        self.assertIn(os.strerror(errno.EADDRNOTAVAIL), text)               # 운영체제의 이유 글(macOS Can't·Linux Cannot …)
        self.assertIn(f"포트 {port}을(를) 열 수 없습니다(127.0.0.1·192.0.2.1)", text)
        with socket.socket() as s:                                   # 먼저 연 127.0.0.1 소켓이 닫혔다
            self.assertNotEqual(s.connect_ex(("127.0.0.1", port)), 0)
        self.assertFalse(gate.log.path.exists())                     # server_start를 적지 않음


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


if __name__ == "__main__":
    unittest.main()
