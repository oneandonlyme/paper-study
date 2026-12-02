"""웹 서버의 Windows 갈래. 대역으로만 본다(Windows에서 실행한 시험이 아니다)."""
import contextlib
import io
import os
import socket
import subprocess
import types
import unittest
from unittest import mock

import helpers
from app import catalog, citekeys, proctree, server
from app.config import paper_os
from app.jobs import JobManager
from test_library import HANDLES


@contextlib.contextmanager
def windows(*trusted):
    with mock.patch.object(paper_os, "IS_WINDOWS", True), mock.patch.object(paper_os, "IS_MAC", False), mock.patch.object(os, "O_BINARY", 0, create=True), mock.patch.object(os, "O_NOINHERIT", 0, create=True), \
            mock.patch.object(paper_os, "_ROOTS", {}), mock.patch.multiple(paper_os, **HANDLES or {"IS_WINDOWS": True}):
        for d in trusted:
            paper_os.trust(d)
        yield


class FakePopen(subprocess.Popen):
    """Popen으로 보이지만 프로세스를 만들지 않는다."""

    def __init__(self):
        self.pid, self.returncode, self.tree_job = 4321, None, object()

    def __del__(self):
        pass

    def poll(self):
        return self.returncode


class TreeTests(unittest.TestCase):
    def test_terminate_ends_the_whole_job(self):
        for left, want in (([], {"remaining": [], "ps_ok": True, "observed": True}), ([7], {"remaining": [7], "ps_ok": True}), (None, {"remaining": [], "ps_ok": False})):
            with windows(), mock.patch.object(paper_os, "end_tree", return_value=left) as end:
                r = JobManager._terminate(FakePopen(), grace=15)
            self.assertEqual(end.call_args.args[1], 15)
            self.assertTrue(r["own"])
            self.assertEqual({k: r[k] for k in want}, want)

    def test_hold_is_kept_until_the_job_is_empty(self):
        env = helpers.Env()
        self.addCleanup(env.cleanup)
        m = JobManager(env.settings(), start_worker=False)
        self.addCleanup(m.shutdown)
        job = types.SimpleNamespace(pids=lambda: self.left, close=mock.Mock())
        with windows(env.root), mock.patch.dict(paper_os.HELD, {4321: job}, clear=True):
            self.left = [7]
            with mock.patch.object(paper_os, "end_tree", return_value=[7]):
                m._set_hold({"id": "j"}, JobManager._terminate(FakePopen()))
            self.assertIn("남은 프로세스", m.hold["reason"])
            m._recheck_hold()
            self.assertEqual(m.hold["remaining"], [7])
            self.left = None                                          # 커널에 묻지 못하면 풀지 않는다
            m._recheck_hold()
            self.assertIsNotNone(m.hold)
            self.left = []
            m._recheck_hold()
            self.assertIsNone(m.hold)
            self.assertTrue(job.close.called)

    def test_survey_without_the_job_is_unknown(self):
        with windows(), mock.patch.dict(paper_os.HELD, clear=True):
            self.assertEqual(proctree.survey(4321, {}), {"ps_ok": False, "kill": [], "mismatched": []})
            self.assertIsNone(proctree.snapshot())

    def test_suggest_memory_is_left_to_the_kernel(self):
        with windows():
            self.assertEqual(citekeys._rss_mb(1), 0.0)
            with mock.patch.object(paper_os, "end_tree") as end:
                citekeys.SuggestRunner._kill(FakePopen())
            self.assertTrue(end.called)


class ServerTests(unittest.TestCase):
    def test_lan_options_are_refused(self):
        for argv in (["--lan"], ["--lan", "--lan-ip", "192.168.0.2"], ["--set-password"]):
            err = io.StringIO()
            with windows(), mock.patch.object(paper_os, "utf8_stdio"), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm, \
                    mock.patch.object(server, "serve") as serve, mock.patch.object(server, "set_password") as setpw:
                server.main(argv)
            self.assertEqual(cm.exception.code, 2)
            self.assertIn("지원하지 않습니다", err.getvalue())
            self.assertFalse(serve.called or setpw.called)

    def test_lan_options_are_refused_on_linux(self):
        for argv in (["--lan"], ["--lan-ip", "192.168.0.2"], ["--set-password"]):
            err = io.StringIO()
            with mock.patch.object(paper_os, "IS_MAC", False), mock.patch.object(paper_os, "IS_LINUX", True), contextlib.redirect_stderr(err), \
                    self.assertRaises(SystemExit) as cm, mock.patch.object(server, "serve") as serve, mock.patch.object(server, "set_password") as setpw:
                server.main(argv)
            self.assertEqual(cm.exception.code, 2)
            self.assertIn("macOS에서만", err.getvalue())
            self.assertFalse(serve.called or setpw.called)

    def test_port_is_exclusive(self):
        s = mock.Mock()
        s.socket = mock.Mock()
        s.server_address = ("127.0.0.1", 8865)
        with windows(), mock.patch.object(socket, "SO_EXCLUSIVEADDRUSE", -5, create=True), mock.patch.object(server.socketserver.TCPServer, "server_bind"):
            server.LocalServer.server_bind(s)
        s.socket.setsockopt.assert_called_once_with(socket.SOL_SOCKET, -5, 1)

    def test_waits_for_the_old_port_but_not_for_a_running_server(self):
        s = mock.Mock(server_address=("127.0.0.1", 8865))
        busy = OSError(10048, "busy")
        for effects, answers, calls in (([busy, busy, None], False, 3), ([busy] * 99, True, 1), ([busy] * 99, False, server.BIND_TRIES)):
            with windows(), mock.patch.object(socket, "SO_EXCLUSIVEADDRUSE", -5, create=True), mock.patch.object(server.time, "sleep"), mock.patch("builtins.print"), \
                    mock.patch.object(server, "_answers", return_value=answers), mock.patch.object(server.socketserver.TCPServer, "server_bind", side_effect=effects) as bind:
                if effects[-1] is None:
                    server.LocalServer.server_bind(s)
                else:
                    with self.assertRaises(OSError):
                        server.LocalServer.server_bind(s)
            self.assertEqual(bind.call_count, calls)

    def test_browser_opens_only_this_computer(self):
        with mock.patch.object(server, "default_settings"), mock.patch.object(server, "serve", return_value=0) as serve:
            server.main(["--open", "--port", "8866"])
        self.assertEqual(serve.call_args.kwargs, {"open_browser": True})

    def test_script_types_do_not_depend_on_the_registry(self):
        import mimetypes
        for name, want in (("a.js", "text/javascript"), ("a.mjs", "text/javascript"), ("a.css", "text/css"), ("a.wasm", "application/wasm")):
            self.assertEqual(mimetypes.guess_type(name)[0], want)


class CitekeyTests(unittest.TestCase):
    def test_names_windows_cannot_store(self):
        for ck in ("con", "NUL", "aux.1", "com1", "lpt9", "abc."):
            self.assertFalse(catalog.valid_citekey(ck), ck)
            self.assertIn("Windows", catalog.citekey_problem(ck))
        for ck in ("console2025x", "hong2025aux", "com2025a"):
            self.assertTrue(catalog.valid_citekey(ck), ck)


if __name__ == "__main__":
    unittest.main()
