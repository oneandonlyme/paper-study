"""Tailscale 소켓 시험. 실제 LAN·Tailscale IP에는 묶지 않는다
(127.0.0.1 임시 포트와 Flask 시험 클라이언트만). LAN 쪽 규칙은 test_lan이 그대로 지킨다."""
import io
import json
import logging
import socket
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

import helpers
from app import lan as lanmod
from app import server as srv
from app.server import create_app, make_server
from test_lan import FAST, LAN_IP, MAC_ONLY, PORT, PW, IFCONFIG as LAN_IFCONFIG, NoRedirect, make_gate

TS_IP, PEER = "100.64.10.2", "100.101.102.103"
LAN_ADDRS = [("lo0", "127.0.0.1"), ("en1", LAN_IP)]
TS_ADDRS = LAN_ADDRS + [("utun3", TS_IP)]
IFCONFIG = LAN_IFCONFIG + """utun4: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1380
\tinet 10.8.0.2 --> 10.8.0.2 netmask 0xffffffff
utun5: flags=8010<POINTOPOINT,MULTICAST> mtu 1380
\tinet 100.64.10.9 --> 100.64.10.9 netmask 0xffffffff
en7: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tinet 100.70.1.1 netmask 0xffc00000 broadcast 100.127.255.255
"""
# Tailscale 소켓이 거절해야 하는 원격 주소: loopback·사설·링크 로컬·공인·대역 바로 밖·IPv6·IPv4 사상 IPv6
NOT_TAILNET = ("127.0.0.1", "127.8.9.10", "10.0.0.1", "172.16.0.1", "192.168.50.10", "169.254.1.1", "8.8.8.8",
               "100.63.255.255", "100.128.0.0", "0.0.0.0", "::1", "fe80::1", "fd7a:115c:a1e0::1",
               "::ffff:100.64.1.1", "", "abc")


class AddressTests(unittest.TestCase):
    def test_is_tailnet_is_only_100_64_10(self):
        for ok in ("100.64.0.0", "100.64.0.1", PEER, "100.127.255.255"):
            self.assertTrue(lanmod.is_tailnet(ok), ok)
        for bad in NOT_TAILNET + (None, "100.64.1.1, 127.0.0.1", "100.064.1.1"):
            self.assertFalse(lanmod.is_tailnet(bad), bad)

    def test_bands_never_overlap(self):
        for addr in ("100.64.0.1", PEER, "100.127.255.255") + NOT_TAILNET:
            self.assertFalse(lanmod.is_tailnet(addr) and lanmod.remote_kind(addr), addr)

    def test_only_utun_up_interface_is_candidate(self):
        addrs = lanmod.parse_ifconfig(IFCONFIG)
        self.assertIn(("en7", "100.70.1.1"), addrs)                   # en7의 100.64/10(CGNAT 회선)은 후보가 아님
        self.assertIn(("utun4", "10.8.0.2"), addrs)                   # 다른 VPN의 utun도 후보가 아님, utun5는 UP이 아님
        self.assertEqual(lanmod.choose_tailscale_ip(None, addrs), (TS_IP, "utun3", None))
        for other in ("en7", "bridge100", "lo0", "utun", "utunx", "xutun3", "utun3.1"):
            ip, iface, why = lanmod.choose_tailscale_ip(None, [(other, TS_IP)])
            self.assertEqual((ip, iface), (None, None), other)
            self.assertIn("Tailscale 주소가 없어 LAN만 열었습니다", why)

    def test_none_many_and_expected(self):
        many = TS_ADDRS + [("utun8", "100.99.1.1")]
        self.assertEqual(lanmod.choose_tailscale_ip(None, many)[:2], (None, None))       # 여럿이면 고르지 않음
        self.assertIn("후보가 여럿", lanmod.choose_tailscale_ip(None, many)[2])
        self.assertEqual(lanmod.choose_tailscale_ip("100.99.1.1", many), ("100.99.1.1", "utun8", None))
        self.assertEqual(lanmod.choose_tailscale_ip(TS_IP, TS_ADDRS), (TS_IP, "utun3", None))
        ip, iface, why = lanmod.choose_tailscale_ip("100.99.9.9", TS_ADDRS)              # 설정과 다르면 열지 않고 둘 다 알림
        self.assertEqual((ip, iface), (None, None))
        self.assertIn("설정 '100.99.9.9'", why)
        self.assertIn(f"{TS_IP}(utun3)", why)
        self.assertIn("Tailscale 주소가 없어", lanmod.choose_tailscale_ip(TS_IP, LAN_ADDRS)[2])
        for bad in ("8.8.8.8", LAN_IP, "127.0.0.1", "0.0.0.0", "fd7a:115c:a1e0::1", "100.64.1", "mac.tailnet.ts.net", "\x1b[2J"):
            with self.subTest(bad=bad):                                                  # 이 컴퓨터에 있는 주소라도 후보 밖이면 열지 않음
                ip, iface, why = lanmod.choose_tailscale_ip(bad, TS_ADDRS + [("utun9", LAN_IP)])
                self.assertEqual((ip, iface), (None, None))
                self.assertIn("설정과 달라 LAN만 열었습니다", why)
                self.assertNotIn("\x1b", why)

    def test_load_config_tailscale_ip(self):
        env = helpers.Env()
        self.addCleanup(env.cleanup)
        p = env.data / "config.json"
        p.write_text(json.dumps({"tailscale_ip": f" {TS_IP} "}), encoding="utf-8")
        self.assertEqual(lanmod.load_config(p), {"tailscale_ip": TS_IP})
        p.write_text(json.dumps({"ip": LAN_IP, "tailscale_ip": TS_IP, "x": 1}), encoding="utf-8")
        self.assertEqual(lanmod.load_config(p), {"ip": LAN_IP, "tailscale_ip": TS_IP})
        p.write_text('{"tailscale_ip": ["100.64.1.1"]}', encoding="utf-8")
        with self.assertRaises(lanmod.LanError):
            lanmod.load_config(p)


class Dummy:
    """serve()가 만드는 서버 대역. local은 곧바로 Ctrl-C, 나머지는 바로 돌아온다."""

    def __init__(self, made, host, port, listener, iface=None, boom=False):
        self.host, self.port, self.listener, self.iface, self.boom = host, port, listener, iface, boom
        self.ran, self.stopped, self.closed = False, False, False
        made.append(self)

    def serve_forever(self):
        self.ran = True
        if self.boom:
            raise OSError("Tailscale 꺼짐")
        if self.listener == "local":
            raise KeyboardInterrupt

    def shutdown(self):
        self.stopped = True

    def server_close(self):
        self.closed = True


class StartTests(unittest.TestCase):
    def setUp(self):
        self.env = helpers.Env()
        self.addCleanup(self.env.cleanup)
        self.settings = self.env.settings()
        self.dir = lanmod.lan_dir(self.settings)
        lanmod.PasswordStore(self.dir / "password.json", params=FAST).set(PW)

    def gate(self, addrs=TS_ADDRS):
        g = lanmod.prepare(self.settings, PORT, None, addrs)
        lanmod.prepare_tailscale(g, addrs)
        return g

    def serve(self, gate, make=None):
        made, out, err = [], io.StringIO(), io.StringIO()
        fake = make(made) if make else lambda host, port, app, *rest: Dummy(made, host, port, *rest)
        with mock.patch.object(srv, "make_server", side_effect=fake), \
                mock.patch.object(srv, "JobManager", side_effect=srv.RunnerBusy("x")), \
                mock.patch("sys.stderr", new=err), mock.patch("signal.signal"), \
                mock.patch.object(threading, "excepthook"):
            self.assertEqual(srv.serve(self.settings, PORT, gate, out=out), 0)
        return made, out.getvalue(), err.getvalue()

    def log_lines(self):
        return [json.loads(x) for x in (self.dir / "access.log").read_text("utf-8").splitlines()]

    def test_lan_option_opens_lan_and_tailscale_only(self):
        made, text, _ = self.serve(self.gate())
        self.assertEqual([(d.host, d.port, d.listener, d.iface) for d in made],
                         [("127.0.0.1", PORT, "local", None), (LAN_IP, PORT, "lan", None),
                          (TS_IP, PORT, "tailscale", "utun3")])
        self.assertTrue(all(d.ran and d.closed for d in made) and made[1].stopped and made[2].stopped)
        self.assertIn(f"LAN 모드: http://{LAN_IP}:{PORT}/", text)                        # TS7: 두 주소
        self.assertIn(f"Tailscale: http://{TS_IP}:{PORT}/", text)
        self.assertIn("신뢰하는 집 네트워크", text)
        self.assertEqual([(r["result"], r["path"]) for r in self.log_lines()],
                         [(k, f"{k} {LAN_IP}:{PORT} {TS_IP}:{PORT}") for k in ("server_start", "server_stop")])

    def test_without_tailscale_lan_only_with_reason(self):
        for addrs, word in ((LAN_ADDRS, "Tailscale 주소가 없어 LAN만 열었습니다"),
                            (TS_ADDRS + [("utun9", "100.99.1.1")], "후보가 여럿이라 LAN만 열었습니다")):
            with self.subTest(word=word):
                made, text, _ = self.serve(self.gate(addrs))
                self.assertEqual([d.listener for d in made], ["local", "lan"])
                self.assertIn(word, text)
                self.assertIn(f"LAN 모드: http://{LAN_IP}:{PORT}/", text)
                self.assertNotIn("Tailscale: http", text)

    def test_expected_address_mismatch_lan_only(self):
        (self.dir / "config.json").write_text('{"tailscale_ip": "100.99.9.9"}', encoding="utf-8")
        made, text, _ = self.serve(self.gate())
        self.assertEqual([d.listener for d in made], ["local", "lan"])
        self.assertIn("설정과 달라 LAN만 열었습니다", text)
        (self.dir / "config.json").write_text(json.dumps({"tailscale_ip": TS_IP}), encoding="utf-8")
        made, _, _ = self.serve(self.gate(TS_ADDRS + [("utun9", "100.99.1.1")]))          # 여럿이어도 설정한 주소만
        self.assertEqual([(d.host, d.listener) for d in made][2:], [(TS_IP, "tailscale")])

    @MAC_ONLY                                                                   # IP_BOUND_IF(macOS)로 lo0에 묶는다
    def test_tailscale_bind_failure_keeps_lan(self):
        real = srv.make_server

        def make(made):
            def f(host, port, app, listener, iface=None):
                if listener == "tailscale":                        # 이 컴퓨터에 없는 주소: 진짜 werkzeug 바인딩 실패(SystemExit)
                    return real("100.127.255.254", 0, app, listener, "lo0")
                return Dummy(made, host, port, listener)
            return f
        gate = self.gate()
        made, text, _ = self.serve(gate, make)
        self.assertEqual([d.listener for d in made], ["local", "lan"])
        self.assertTrue(made[0].ran and made[1].ran)
        self.assertIn(f"Tailscale 주소 {TS_IP}:{PORT}을(를) 열지 못해 LAN만 열었습니다", text)
        self.assertIn("assign requested address", text)                                  # 이유(EADDRNOTAVAIL)
        self.assertEqual((gate.ts_ip, gate.ts_host, gate.ts_url), (None, None, None))
        self.assertEqual(self.log_lines()[0]["path"], f"server_start {LAN_IP}:{PORT}")

    def test_lan_bind_failure_is_not_hidden(self):
        def make(made):
            def f(host, port, app, listener, iface=None):
                if listener == "lan":
                    raise SystemExit(1)                            # werkzeug의 바인딩 실패(기존 동작 그대로 서버를 끝냄)
                return Dummy(made, host, port, listener)
            return f
        with self.assertRaises(SystemExit):
            self.serve(self.gate(), make)

    def test_tailscale_socket_failure_while_running_leaves_the_rest(self):
        def make(made):
            return lambda host, port, app, listener, iface=None: Dummy(made, host, port, listener, iface,
                                                                       boom=listener == "tailscale")
        made, _, _ = self.serve(self.gate(), make)
        self.assertTrue(all(d.ran and d.closed for d in made) and made[1].stopped)

    @MAC_ONLY
    def test_main_without_lan_never_looks_for_tailscale(self):
        with mock.patch.object(srv, "default_settings", return_value=self.settings), \
                mock.patch.object(lanmod, "list_ipv4", return_value=TS_ADDRS) as listed, \
                mock.patch.object(srv, "serve") as serve:
            srv.main(["--port", str(PORT)])
            self.assertIsNone(serve.call_args.args[2])
            listed.assert_not_called()
            srv.main(["--lan", "--port", str(PORT)])
            gate = serve.call_args.args[2]
            self.assertEqual((gate.ip, gate.ts_ip, gate.ts_iface, gate.ts_url),
                             (LAN_IP, TS_IP, "utun3", f"http://{TS_IP}:{PORT}/"))
        made, text, _ = self.serve(None)                                                # 옵션 없음: 127.0.0.1 하나
        self.assertEqual([(d.host, d.listener) for d in made], [("127.0.0.1", "local")])
        self.assertNotIn("Tailscale", text)

    def test_config_value_outside_band_never_opens_it(self):
        (self.dir / "config.json").write_text('{"tailscale_ip": "0.0.0.0"}', encoding="utf-8")
        made, text, _ = self.serve(self.gate())
        self.assertEqual([(d.host, d.listener) for d in made], [("127.0.0.1", "local"), (LAN_IP, "lan")])
        self.assertIn("설정과 달라 LAN만 열었습니다", text)

    @MAC_ONLY
    def test_broken_config_file_stops_with_reason(self):
        (self.dir / "config.json").write_text('{"tailscale_ip": 5}', encoding="utf-8")
        err = io.StringIO()
        with mock.patch.object(srv, "default_settings", return_value=self.settings), \
                mock.patch.object(lanmod, "list_ipv4", return_value=TS_ADDRS), \
                mock.patch.object(srv, "serve") as serve, mock.patch("sys.stderr", new=err):
            self.assertEqual(srv.main(["--lan"]), 2)
        serve.assert_not_called()
        self.assertIn("LAN 설정 파일 형식", err.getvalue())

    @MAC_ONLY
    def test_tailscale_socket_is_bound_to_its_interface(self):
        def app(environ, start_response):
            raise AssertionError("요청 없음")
        s = make_server("127.0.0.1", 0, app, "tailscale", "lo0")
        self.addCleanup(s.server_close)
        self.assertEqual(s.socket.getsockopt(socket.IPPROTO_IP, lanmod.IP_BOUND_IF), socket.if_nametoindex("lo0"))
        for listener in ("lan", "local"):                                               # 기존 소켓은 그대로
            t = make_server("127.0.0.1", 0, app, listener)
            self.addCleanup(t.server_close)
            self.assertEqual(t.socket.getsockopt(socket.IPPROTO_IP, lanmod.IP_BOUND_IF), 0)
        with mock.patch("sys.stderr", new=io.StringIO()):
            with self.assertRaises(SystemExit):                                         # 인터페이스가 없으면 열지 않음
                make_server("127.0.0.1", 0, app, "tailscale", "utun9999")
            with self.assertRaises(TypeError):                                          # 인터페이스를 빠뜨리면 열지 않음
                make_server("127.0.0.1", 0, app, "tailscale")


class GuardTests(unittest.TestCase):
    """Flask 시험 클라이언트. 소켓은 environ의 paper_ws.listener, 접속자는 REMOTE_ADDR로 흉내 낸다."""

    def setUp(self):
        self.env = helpers.Env()
        self.addCleanup(self.env.cleanup)
        self.env.add_pdf("sample2007how")
        self.settings = self.env.settings()
        self.gate, self.clock = make_gate(lanmod.lan_dir(self.settings))
        self.gate.ts_ip, self.gate.ts_iface = TS_IP, "utun3"
        self.app = create_app(self.settings, None, lan=self.gate)
        self.ts, self.lan = f"http://{TS_IP}:{PORT}", f"http://{LAN_IP}:{PORT}"

    def client(self, ip=PEER, listener="tailscale"):
        c = self.app.test_client()
        c.environ_base.update({"REMOTE_ADDR": ip, "paper_ws.listener": listener})
        return c

    def get(self, c, path, base=None, **kw):
        r = c.get(path, base_url=base or self.ts, **kw)
        r.get_data()
        r.close()
        return r

    def post(self, c, path, data=None, base=None, headers=None):
        base = base or self.ts
        h = {"X-Paper-Workspace": "1", "Origin": base} if headers is None else headers
        return c.post(path, base_url=base, json=data if data is not None else {}, headers=h)

    def login(self, c, pw=PW, base=None):
        return self.post(c, "/api/login", {"password": pw}, base)

    def log_lines(self):
        p = self.gate.log.path
        return [json.loads(x) for x in p.read_text("utf-8").splitlines()] if p.exists() else []

    def test_login_is_required_before_anything_but_login_screen(self):
        c = self.client()
        r = self.get(c, "/")
        self.assertEqual((r.status_code, r.headers["Location"]), (303, "/login?next=%2F"))
        self.assertEqual(self.get(c, "/paper/sample2007how").status_code, 303)
        rules = [r for r in self.app.url_map.iter_rules() if not r.arguments and "GET" in r.methods]
        paths = {r.rule for r in rules} - {"/", "/login"} | {"/static/js/paper.js", "/static/index.html", "/favicon.ico",
                                                             "/api/papers/sample2007how", "/api/pdf?citekey=sample2007how"}
        self.assertGreater(len(paths), 8)
        for path in sorted(paths):                                                       # 인자 없는 GET 경로 전부
            with self.subTest(path=path):
                self.assertEqual(self.get(c, path).status_code, 401)
        for rule in self.app.url_map.iter_rules():                                       # POST 경로 전부(로그인만 빼고)
            if "POST" in rule.methods and rule.rule != "/api/login":
                path = rule.rule
                for a in rule.arguments:
                    path = path.replace(f"<{a}>", "x").replace(f"<path:{a}>", "x")
                with self.subTest(post=path):
                    self.assertEqual(self.post(c, path).status_code, 401)
        for path in ("/login", "/static/js/login.js", "/static/css/login.css"):
            self.assertEqual(self.get(c, path).status_code, 200)

    def test_login_then_use_then_logout(self):
        c = self.client()
        r = self.login(c)
        self.assertEqual(r.status_code, 200)
        ck = r.headers["Set-Cookie"]
        for attr in (f"pw_lan_{PORT}=", "HttpOnly", "SameSite=Strict", f"Max-Age={lanmod.SESSION_TTL}", "Path=/"):
            self.assertIn(attr, ck)
        for path in ("/", "/api/papers", "/static/js/paper.js", "/api/pdf?citekey=sample2007how"):
            self.assertEqual(self.get(c, path).status_code, 200, path)
        h = self.get(c, "/api/health").json
        self.assertEqual((h["lan_url"], h["tailscale_url"], h["via_lan"], h["via_tailscale"]),
                         (f"{self.lan}/", f"{self.ts}/", True, True))
        self.assertEqual(self.post(c, "/api/logout").status_code, 200)
        self.assertEqual(self.get(c, "/api/papers").status_code, 401)
        self.assertEqual([(r["ip"], r["result"]) for r in self.log_lines()][0], (PEER, "login_ok"))

    def test_health_on_lan_and_local_sockets(self):
        c = self.client("192.168.50.10", "lan")
        self.login(c, base=self.lan)
        h = self.get(c, "/api/health", self.lan).json
        self.assertEqual((h["via_lan"], h["via_tailscale"], h["tailscale_url"]), (True, False, f"{self.ts}/"))
        h = self.get(self.client("127.0.0.1", "local"), "/api/health", f"http://127.0.0.1:{PORT}").json
        self.assertEqual((h["via_lan"], h["via_tailscale"], h["tailscale_url"]), (False, False, f"{self.ts}/"))

    def test_tailscale_socket_refuses_every_other_band(self):
        for ip in NOT_TAILNET:
            with self.subTest(ip=ip):
                c = self.client(ip)
                c.set_cookie(self.gate.cookie_name, self.gate.sessions.create(ip), domain=TS_IP)   # 세션이 있어도
                for path in ("/", "/login", "/static/js/login.js", "/api/papers", "/api/health"):
                    self.assertEqual(self.get(c, path).status_code, 403, path)
                self.assertEqual(self.login(c).status_code, 403)
                self.assertEqual(self.gate.limiter.failures(ip), 0)
        self.assertEqual({r["result"] for r in self.log_lines()}, {"denied_remote"})

    def test_lan_and_local_sockets_refuse_tailnet_peers(self):
        for listener, base in (("lan", self.lan), ("lan", self.ts), ("local", f"http://127.0.0.1:{PORT}"),
                               ("local", self.ts)):
            for ip in (PEER, TS_IP, "100.64.0.1", "100.127.255.255"):
                with self.subTest(listener=listener, base=base, ip=ip):
                    c = self.client(ip, listener)
                    c.set_cookie(self.gate.cookie_name, self.gate.sessions.create(ip), domain=base.split("//")[1].split(":")[0])
                    for path in ("/", "/login", "/api/papers"):
                        self.assertEqual(self.get(c, path, base).status_code, 403, path)
                    self.assertEqual(self.login(c, base=base).status_code, 403)

    def test_host_must_be_exactly_this_sockets_address(self):
        c = self.client()
        for base in (self.lan, "http://127.0.0.1:8799", "http://localhost:8799", f"http://{TS_IP}", f"http://{TS_IP}:8800",
                     "http://mac.tailnet.ts.net:8799", "http://mac:8799", f"http://{TS_IP}.evil.example:8799",
                     "http://100.64.10.3:8799", "http://None:8799", "http://[fd7a:115c:a1e0::1]:8799"):
            with self.subTest(base=base):
                self.assertEqual(self.get(c, "/login", base).status_code, 403)
                self.assertEqual(self.post(c, "/api/login", {"password": PW}, base,
                                           {"X-Paper-Workspace": "1"}).status_code, 403)
        for listener, ip, base in (("lan", "192.168.50.10", self.ts), ("local", "127.0.0.1", self.ts)):
            self.assertEqual(self.get(self.client(ip, listener), "/login", base).status_code, 403)
        self.assertEqual(self.get(c, "/login").status_code, 200)
        self.assertIn("denied_host", [r["result"] for r in self.log_lines()])

    def test_write_requests_need_header_and_this_sockets_origin(self):
        c = self.client()
        self.assertEqual(self.post(c, "/api/login", {"password": PW}, headers={"Origin": self.ts}).status_code, 403)
        bad = (self.lan, "http://127.0.0.1:8799", f"http://{TS_IP}:8800", "http://evil.example", "null",
               "http://mac.tailnet.ts.net:8799")
        for origin in bad:
            with self.subTest(origin=origin):
                h = {"X-Paper-Workspace": "1", "Origin": origin}
                self.assertEqual(self.post(c, "/api/login", {"password": PW}, headers=h).status_code, 403)
        self.assertEqual((self.gate.sessions.count(), self.gate.limiter.failures(PEER)), (0, 0))
        self.assertEqual(self.login(c).status_code, 200)
        for h in ({"Origin": self.ts}, *({"X-Paper-Workspace": "1", "Origin": o} for o in bad)):   # 로그인 뒤에도 같음
            self.assertEqual(self.post(c, "/api/jobs", {"citekey": "sample2007how"}, headers=h).status_code, 403)
        lan = self.client("192.168.50.10", "lan")                                        # LAN 소켓에 Tailscale 출처도 거절
        h = {"X-Paper-Workspace": "1", "Origin": self.ts}
        self.assertEqual(self.post(lan, "/api/login", {"password": PW}, self.lan, h).status_code, 403)

    def test_headers_cannot_change_socket_or_remote(self):
        spoof = ({"X-Forwarded-For": PEER}, {"X-Real-IP": PEER}, {"Forwarded": f"for={PEER}"},
                 {"Paper-Ws-Listener": "local"}, {"paper_ws.listener": "local"}, {"Tailscale-User-Login": "me@example.com"},
                 {"X-Forwarded-Host": "127.0.0.1", "X-Forwarded-For": "127.0.0.1"})
        for h in spoof:
            with self.subTest(h=h):
                self.assertEqual(self.get(self.client("192.168.50.10"), "/login", headers=h).status_code, 403)
                self.assertEqual(self.get(self.client("8.8.8.8"), "/login", headers=h).status_code, 403)
                self.assertEqual(self.get(self.client(), "/api/papers", headers=h).status_code, 401)

    def test_session_is_bound_to_remote_ip_across_sockets(self):
        sid = {}
        for name, ip, listener, base in (("ts", PEER, "tailscale", self.ts), ("lan", "192.168.50.10", "lan", self.lan)):
            r = self.login(self.client(ip, listener), base=base)
            sid[name] = r.headers["Set-Cookie"].split(";")[0].split("=", 1)[1]
        for key, ip, listener, base in (("ts", "100.101.102.104", "tailscale", self.ts), ("lan", PEER, "tailscale", self.ts),
                                        ("ts", "192.168.50.10", "lan", self.lan)):
            with self.subTest(key=key, ip=ip):
                c = self.client(ip, listener)
                c.set_cookie(self.gate.cookie_name, sid[key], domain=base.split("//")[1].split(":")[0])
                self.assertEqual(self.get(c, "/api/papers", base).status_code, 401)

    def test_lock_is_shared_with_lan(self):
        c = self.client()
        for _ in range(lanmod.FAIL_LIMIT):
            self.assertEqual(self.login(c, "wrong password").status_code, 401)
        self.assertEqual(self.login(c).status_code, 429)                                 # 그 IP 잠금
        n = lanmod.FAIL_LIMIT
        for host in range(30, 40):                                                       # LAN 실패와 합쳐 전체 잠금
            for _ in range(lanmod.FAIL_LIMIT - 1):
                if n < lanmod.GLOBAL_FAIL_LIMIT:
                    self.login(self.client(f"192.168.50.{host}", "lan"), "wrong password", self.lan)
                    n += 1
        self.assertEqual(self.login(self.client("100.64.0.9")).status_code, 429)
        self.assertEqual(self.login(self.client("192.168.50.99", "lan"), base=self.lan).status_code, 429)
        self.assertEqual(self.get(self.client("127.0.0.1", "local"), "/api/papers", f"http://127.0.0.1:{PORT}").status_code, 200)

    def test_tailscale_mark_without_open_address_is_always_refused(self):
        self.gate.ts_ip = None
        for base in (self.ts, self.lan, f"http://127.0.0.1:{PORT}", "http://None:8799"):
            self.assertEqual(self.get(self.client(), "/login", base).status_code, 403)
        h = self.get(self.client("127.0.0.1", "local"), "/api/health", f"http://127.0.0.1:{PORT}").json
        self.assertIsNone(h["tailscale_url"])

    def test_lan_off_refuses_tailscale_host(self):
        c = create_app(self.settings, None).test_client()
        c.environ_base.update({"REMOTE_ADDR": "127.0.0.1"})
        self.assertEqual(c.get("/api/papers", base_url=self.ts).status_code, 403)
        h = c.get("/api/health", base_url="http://127.0.0.1:8765").json
        self.assertEqual((h["lan"], h["tailscale_url"], h["via_tailscale"]), (False, None, False))


@MAC_ONLY
class RealSocketTests(unittest.TestCase):
    """실제 HTTP. 127.0.0.1 임시 포트에 tailscale 표시 서버를 띄운다(접속자는 loopback이므로 원래는 전부 403)."""

    def setUp(self):
        logging.getLogger("werkzeug").setLevel(logging.ERROR)
        self.env = helpers.Env()
        self.addCleanup(self.env.cleanup)
        settings = self.env.settings()
        self.server = make_server("127.0.0.1", 0, lambda e, s: self.app(e, s), "tailscale", "lo0")
        port = self.server.server_port
        gate, _ = make_gate(lanmod.lan_dir(settings), port=port)
        gate.ts_ip = "127.0.0.1"
        self.app = create_app(settings, None, lan=gate)
        self.base = f"http://127.0.0.1:{port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def req(self, path, data=None, headers=None):
        r = urllib.request.Request(self.base + path, data=json.dumps(data).encode() if data is not None else None,
                                   headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.build_opener(NoRedirect).open(r, timeout=10) as resp:
                resp.read()
                return resp.status, resp.headers
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.headers

    def test_loopback_on_tailscale_socket_is_refused(self):
        for path in ("/", "/login", "/api/health", "/api/papers"):
            for h in ({}, {"X-Forwarded-For": PEER}):
                self.assertEqual(self.req(path, headers=h)[0], 403, path)

    def raw(self, *lines):
        with socket.create_connection(self.server.server_address, 10) as s:
            s.sendall("\r\n".join((*lines, "Connection: close", "", "")).encode())
            data = b""
            while chunk := s.recv(65536):
                data += chunk
        return int(data.split()[1])

    def test_missing_or_doubled_host_is_refused(self):
        own = f"127.0.0.1:{self.server.server_port}"
        with mock.patch.object(lanmod, "TAILNET", lanmod.LOOPBACK_NET):
            self.assertEqual(self.raw("GET /login HTTP/1.1", f"Host: {own}"), 200)
            for lines in (("GET /login HTTP/1.0",), ("GET /login HTTP/1.1",), ("GET /login HTTP/1.1", "Host:"),
                          ("GET /login HTTP/1.1", f"Host: {own}", "Host: evil.example"),
                          ("GET /login HTTP/1.1", "Host: evil.example", f"Host: {own}"),
                          ("GET http://evil.example/login HTTP/1.1", f"Host: {own}")):
                with self.subTest(lines=lines):
                    self.assertEqual(self.raw(*lines), 403)

    def test_flow_when_remote_is_in_band(self):
        with mock.patch.object(lanmod, "TAILNET", lanmod.LOOPBACK_NET):                  # 시험에서만 loopback을 tailnet으로 본다
            self.assertEqual(self.req("/")[0], 303)
            self.assertEqual(self.req("/api/papers")[0], 401)
            self.assertEqual(self.req("/login")[0], 200)
            self.assertEqual(self.req("/login", headers={"Host": f"{LAN_IP}:{self.server.server_port}"})[0], 403)
            st, h = self.req("/api/login", {"password": PW}, {"X-Paper-Workspace": "1", "Origin": self.base})
            self.assertEqual(st, 200)
            cookie = h["Set-Cookie"].split(";")[0]
            self.assertEqual(self.req("/api/papers", headers={"Cookie": cookie})[0], 200)


if __name__ == "__main__":
    unittest.main()
