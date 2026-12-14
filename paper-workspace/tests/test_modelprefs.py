"""AI 모델·강도 설정 화면(app/modelprefs.py, /settings) 시험: 저장(폴더 0700·파일 0600, 원자적, 다른 프로세스와 차례), 깨진 파일·링크는
덮어쓰지 않음(409), 목록 밖·모르는 칸은 400, 요청 경계(머리글·Origin·Host·LAN 로그인·본문 4KiB), 아이디어·읽은 논문·튜터 요청에
고른 값만 들어가고 기본값이면 지금과 같은 요청, 튜터는 세션을 시작할 때 고정. 진짜 data·claude·codex는 쓰지 않는다(가짜 paper_run)."""
import json
import os
import stat
import subprocess
import sys
import unittest
from unittest import mock

import helpers
import paper_models
import test_ideas
import test_jobs
import test_readideas
import test_tutor
from app import lan as lanmod
from app import modelprefs as mp
from app import readmarks
from app.jobs import JobError
from app.modelprefs import ModelPrefs
from app.server import create_app
from test_reading import Base

BASE = "http://127.0.0.1:8765"
CHOICE = {"tutor": {"model": "haiku", "effort": "high"}, "tutor_verify": {"model": "gpt-6-luna", "effort": "low"},
          "ideas": {"model": "sonnet", "effort": "low"}, "explain": {"model": "fable", "effort": "max"}}


def put(settings, data):
    f = settings.data_dir / "settings" / "models.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(data if isinstance(data, bytes) else json.dumps({"format": paper_models.FORMAT, "features": data}).encode("utf-8"))
    return f


class StoreTests(Base):
    def setUp(self):
        super().setUp()
        self.prefs = ModelPrefs(self.settings)
        self.file = self.env.data / "settings" / "models.json"

    def test_first_state_is_defaults_and_reading_writes_nothing(self):
        v = self.prefs.view()
        self.assertEqual([r["key"] for r in v["rows"]], ["explain", "translate", "tutor", "tutor_verify", "ideas", "read", "read_check"])
        self.assertTrue(all(r["engine"] is None and r["model"] is None and r["effort"] is None for r in v["rows"]))
        rows = {r["key"]: r for r in v["rows"]}
        self.assertEqual(rows["tutor_verify"]["engines"]["codex"]["default"], {"model": self.settings.tutor_codex_model, "effort": self.settings.tutor_codex_effort})
        self.assertEqual(rows["explain"]["engines"]["claude"]["default"]["effort"], None)  # Claude 강도는 넘기지 않는 것이 기본
        self.assertEqual(rows["tutor"]["engines"]["codex"]["default"]["effort"], mp.CODEX_EFFORT_INTERACTIVE)   # 대화형 줄의 Codex는 medium
        self.assertEqual((rows["read_check"]["default_engine"], rows["read"]["default_engine"]), ("codex", "claude"))
        self.assertIn("fable", rows["explain"]["engines"]["claude"]["models"])
        self.assertNotIn("fable", rows["tutor"]["engines"]["claude"]["models"])
        self.assertEqual((rows["read_check"]["engines"]["claude"]["models"], rows["read_check"]["engines"]["claude"]["efforts"]),
                         (["opus", "sonnet", "haiku"], ["low", "medium", "high", "xhigh"]))    # Codex 검토 M2: 검증 줄에 fable·max 없음
        self.assertEqual(rows["tutor"]["engines"]["codex"]["models"], list(paper_models.CODEX))
        self.assertEqual(rows["ideas"]["cap"]["codex"].split("(")[0], mp.NO_COST)                  # Codex 카드: 비용 미확인 · 호출 수 상한만
        self.assertIn("$1", rows["tutor_verify"]["cap"]["claude"])
        self.assertEqual(v["pairs"], [["tutor", "tutor_verify"], ["read", "read_check"]])
        self.assertEqual((v["warnings"], v["broken"]), ([], None))
        self.assertEqual(self.prefs.pick("ideas"), ("claude", self.settings.ideas_model, None, {"engine": "default", "model": "default", "effort": "default"}))
        self.assertFalse(self.file.parent.exists())

    def test_save_permissions_and_values(self):
        v = self.prefs.save({"features": CHOICE | {"read": {"model": None, "effort": None}}})
        rows = {r["key"]: r for r in v["rows"]}
        self.assertEqual((rows["tutor"]["model"], rows["tutor"]["effort"], rows["read"]["model"]), ("haiku", "high", None))
        d = json.loads(self.file.read_text("utf-8"))
        self.assertEqual((d["format"], set(d["features"])), (paper_models.FORMAT, set(CHOICE)))
        self.assertRegex(d["updated"], r"^20\d\d-\d\d-\d\dT")
        helpers.assert_mode(self, self.file, 0o600)
        helpers.assert_mode(self, self.file.parent, 0o700)
        self.assertEqual({p.name for p in self.file.parent.iterdir()}, {"models.json", "write.lock"})
        self.assertEqual(self.prefs.pick("tutor_verify"), ("codex", "gpt-6-luna", "low", {"engine": "default", "model": "page", "effort": "page"}))
        self.prefs.save({"features": {}})                                                 # 모두 기본값 따름
        self.assertEqual(self.prefs.pick("tutor")[:3], ("claude", self.settings.tutor_model, None))

    def test_out_of_list_and_unknown_fields_are_400_and_nothing_is_written(self):
        for body in ({"features": {"tutor": {"model": "fable"}}}, {"features": {"ideas": {"effort": "max"}}},
                     {"features": {"read": {"engine": "codex"}, "read_check": {"engine": "claude", "model": "fable"}}},
                     {"features": {"read": {"engine": "codex"}, "read_check": {"engine": "claude", "effort": "max"}}},
                     {"features": {"read_check": {"effort": "ultra"}}}, {"features": {"tutor_verify": {"model": "opus"}}},
                     {"features": {"explain": {"model": "opus", "engine": "codex"}}}, {"features": {"assistant": {"model": "opus"}}},
                     {"features": []}, {"features": {"explain": "opus"}}, {}, {"features": {}, "extra": 1}):
            with self.subTest(body=body), self.assertRaises(JobError) as cm:
                self.prefs.save(body)
            self.assertEqual(cm.exception.status, 400)
        self.assertFalse(self.file.exists())

    def test_broken_files_are_shown_and_never_overwritten(self):
        for raw in (b"", b"{", b"[]", b"\xff\xfe", b"[" * 100_000, b'{"format": "x", "features": {}}', b" " * (paper_models.MAX_BYTES + 1)):
            with self.subTest(raw=raw[:30]):
                put(self.settings, raw)
                v = self.prefs.view()
                self.assertTrue(v["broken"])
                self.assertIn("기본값", v["warnings"][0])
                _, m, e, src = ModelPrefs(self.settings).pick("tutor")
                self.assertEqual((m, e, src["model"], src["effort"]), (self.settings.tutor_model, None, "default", "default"))
                self.assertEqual(len(src["warnings"]), 1)
                self.assertIn("기본값", src["warnings"][0])                                # 개수가 아니라 화면에 보일 문장
                with self.assertRaises(JobError) as cm:
                    self.prefs.save({"features": CHOICE})
                self.assertEqual(cm.exception.status, 409)
                self.assertIn("덮어쓰지 않았습니다", str(cm.exception))
                self.assertNotIn(str(self.env.root), str(cm.exception))
                self.assertEqual(self.file.read_bytes(), raw)
        put(self.settings, CHOICE)                                                         # 고치면 다시 된다
        self.prefs.save({"features": {"ideas": {"model": "haiku", "effort": None}}})

    def test_one_action_reads_the_file_once_and_the_cli_reads_the_same_file(self):
        put(self.settings, CHOICE)
        with mock.patch.object(paper_models, "read", wraps=paper_models.read) as rd:
            pm = ModelPrefs(self.settings)
            self.assertEqual((pm.pick("tutor")[1], pm.pick("tutor_verify")[1]), ("haiku", "gpt-6-luna"))
            self.assertEqual(rd.call_count, 1)                                             # 세션의 튜터·검증 값이 같은 판에서 온다
            pm.save({"features": {"tutor": {"model": "sonnet", "effort": None}}})
            self.assertEqual(pm.pick("tutor")[1], "sonnet")                                 # 저장한 뒤에는 다시 읽는다
        import paper_paths
        from app.config import default_settings
        self.assertEqual(ModelPrefs(default_settings()).file, paper_paths.MODEL_PREFS)       # 실제 서버(data_dir 그대로)는 paper_run·doctor와 같은 파일

    def test_one_bad_row_only_falls_back(self):
        put(self.settings, {"tutor": {"model": "fable", "effort": "high"}, "ideas": {"model": "haiku"}})
        v = self.prefs.view()
        self.assertIsNone(v["broken"])
        self.assertEqual(len(v["warnings"]), 1)
        self.assertEqual(self.prefs.pick("tutor"), ("claude", self.settings.tutor_model, "high",
                                                    {"engine": "default", "model": "default", "effort": "page", "warnings": ["tutor.model: 목록 밖 값이라 기본값을 씀"]}))
        self.assertEqual(self.prefs.pick("ideas"), ("claude", "haiku", None, {"engine": "default", "model": "page", "effort": "default"}))   # 다른 줄의 경고는 이 줄 결과에 붙이지 않는다
        self.prefs.save({"features": CHOICE})                                              # 목록 밖 줄은 저장으로 고칠 수 있다(깨진 파일이 아님)

    def test_links_and_special_files_are_refused(self):
        outside = self.env.root / "outside.json"
        outside.write_text(json.dumps({"format": paper_models.FORMAT, "features": CHOICE}), encoding="utf-8")
        want = outside.read_bytes()
        self.file.parent.mkdir()
        for make in (lambda: self.file.symlink_to(outside), lambda: self.file.symlink_to(self.env.root / "gone"), lambda: self.file.mkdir(),
                     *([lambda: os.mkfifo(self.file)] if hasattr(os, "mkfifo") else [])):
            make()
            with self.subTest(kind=stat.filemode(self.file.lstat().st_mode)):
                self.assertEqual(ModelPrefs(self.settings).pick("ideas")[3]["model"], "default")        # 링크 너머 값을 쓰지 않는다
                with self.assertRaises(JobError):
                    self.prefs.save({"features": {"ideas": {"model": "haiku"}}})
                self.assertEqual(outside.read_bytes(), want)
            self.file.rmdir() if self.file.is_dir() and not self.file.is_symlink() else self.file.unlink()
        for name in ("models.json.tmp", "write.lock"):
            p = self.file.parent / name
            p.unlink(missing_ok=True)
            p.symlink_to(outside)
            with self.subTest(name=name), self.assertRaises(JobError):
                self.prefs.save({"features": {"ideas": {"model": "haiku"}}})
            self.assertEqual(outside.read_bytes(), want)
            p.unlink()
        for p in self.file.parent.iterdir():
            p.unlink()
        self.file.parent.rmdir()
        self.file.parent.symlink_to(self.env.root, target_is_directory=True)
        with self.assertRaises(JobError):
            self.prefs.save({"features": {"ideas": {"model": "haiku"}}})
        self.assertFalse((self.env.root / "models.json").exists())

    def test_failed_write_keeps_the_file(self):
        self.prefs.save({"features": CHOICE})
        want = self.file.read_bytes()
        with mock.patch.object(readmarks.paper_os, "replace", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(JobError) as cm:
                self.prefs.save({"features": {}})
        self.assertEqual(cm.exception.status, 500)
        self.assertEqual(self.file.read_bytes(), want)
        self.assertFalse(self.file.with_suffix(".json.tmp").exists())

    def test_busy_lock_is_503(self):
        with mock.patch.object(readmarks, "LOCK_WAIT", 0.1), mock.patch.object(readmarks.paper_os, "lock", side_effect=BlockingIOError):
            with self.assertRaises(JobError) as cm:
                self.prefs.save({"features": CHOICE})
        self.assertEqual(cm.exception.status, 503)
        self.assertIn("모델 설정", str(cm.exception))
        self.prefs.save({"features": CHOICE})                                              # 잠금이 남지 않는다

    def test_two_servers_take_turns(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[1] + '/tests')\nimport helpers\n"
                "from pathlib import Path\nfrom app.config import Settings\nfrom app.modelprefs import ModelPrefs\n"
                "d = Path(sys.argv[2])\nm = ModelPrefs(Settings(workspace=d, pipeline_root=d, pipeline_python=d, papers_dir=d, data_dir=d))\n"
                "[m.save({'features': {'ideas': {'model': sys.argv[3], 'effort': None}}}) for _ in range(10)]")
        ps = [subprocess.Popen([sys.executable, "-B", "-c", code, str(helpers.PROJECT), str(self.env.data), w], stderr=subprocess.PIPE)
              for w in ("opus", "sonnet", "haiku")]
        for p in ps:
            err = p.communicate(timeout=60)[1]
            self.assertEqual(p.returncode, 0, err)
        prefs, warns = paper_models.load(self.file)                                         # 깨지지 않고 셋 중 하나
        self.assertEqual(warns, [])
        self.assertIn(prefs["ideas"]["model"], ("opus", "sonnet", "haiku"))

    def test_effort_env_is_warned(self):
        with mock.patch.dict(os.environ, {mp.EFFORT_ENV: "low"}):
            w = self.prefs.view()["warnings"]
        self.assertEqual(len(w), 1)
        self.assertIn(mp.EFFORT_ENV, w[0])
        self.assertNotIn("low", w[0])

    def test_assistants_are_read_only(self):
        a = self.settings.assistants_path
        before = a.read_bytes() if a.exists() else None
        v = self.prefs.view()
        self.assertIn("assistants", v)
        self.prefs.save({"features": CHOICE})
        self.assertEqual(a.read_bytes() if a.exists() else None, before)


class ApiTests(Base):
    LAN_IP, PORT = "192.168.50.22", 8798

    def app(self, lan=None):
        return create_app(self.settings, None, lan=lan)

    def post(self, c, data, headers=None, base=BASE):
        return c.post("/api/settings/models", base_url=base, json=data, headers={"X-Paper-Workspace": "1", "Origin": base} if headers is None else headers)

    def test_page_get_and_save(self):
        c = self.app().test_client()
        r = c.get("/settings", base_url=BASE)
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"settings.js", r.data)
        r.close()
        d = c.get("/api/settings/models", base_url=BASE).get_json()
        self.assertEqual(len(d["rows"]), 7)
        self.assertFalse((self.env.data / "settings").exists())                              # GET은 쓰지 않는다
        r = self.post(c, {"features": {"explain": {"model": "fable", "effort": "max"}}})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(next(x for x in r.get_json()["rows"] if x["key"] == "explain")["effort"], "max")
        self.assertEqual(self.post(c, {"features": {"tutor": {"model": "fable"}}}).status_code, 400)
        self.assertEqual(self.post(c, {"features": {"explain": {"model": "opus"}}, "pad": "가" * 3000}).status_code, 413)
        self.assertEqual(c.get("/api/settings/models", base_url=BASE).get_json()["rows"][0]["model"], "fable")
        self.assertNotIn(str(self.env.root), json.dumps(d, ensure_ascii=False))

    def test_broken_file_is_409_and_kept(self):
        f = put(self.settings, b"{broken")
        c = self.app().test_client()
        d = c.get("/api/settings/models", base_url=BASE).get_json()
        self.assertTrue(d["broken"])
        self.assertEqual(self.post(c, {"features": {}}).status_code, 409)
        self.assertEqual(f.read_bytes(), b"{broken")

    def test_body_limit_counts_real_bytes_without_content_length(self):
        """Codex 검토 R2: Content-Length가 없는 본문(wsgi.input_terminated)도 4 KiB를 넘으면 413이고 저장하지 않는다."""
        c = self.app().test_client()
        big = json.dumps({"features": {"explain": {"model": "sonnet"}}}) + " " * 5000
        small = json.dumps({"features": {"explain": {"model": "sonnet"}}})
        hdr = {"X-Paper-Workspace": "1", "Origin": BASE, "Content-Type": "application/json"}
        for body, want in ((big, 413), (small, 200)):
            with self.subTest(size=len(body)):
                r = c.post("/api/settings/models", base_url=BASE, data=body, headers=hdr,
                           environ_overrides={"CONTENT_LENGTH": "", "wsgi.input_terminated": True})
                self.assertEqual(r.status_code, want)
                self.assertEqual(self.env.data.joinpath("settings", "models.json").exists(), want == 200)
        self.assertEqual(c.post("/api/related/explore", base_url=BASE, data=big, headers=hdr,
                                environ_overrides={"CONTENT_LENGTH": "", "wsgi.input_terminated": True}).status_code, 413)   # 같은 도우미

    def test_real_chunked_request_is_limited(self):
        import http.client
        import logging
        import threading
        from app.server import make_local_server
        logging.getLogger("werkzeug").setLevel(logging.ERROR)
        server = make_local_server(0, self.app())
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        for pad, want in ((5000, 413), (0, 200)):
            with self.subTest(pad=pad):
                conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
                body = (json.dumps({"features": {"ideas": {"model": "haiku"}}}) + " " * pad).encode()
                conn.request("POST", "/api/settings/models", body=iter([body[:1000], body[1000:]]), encode_chunked=True,
                             headers={"X-Paper-Workspace": "1", "Origin": base, "Content-Type": "application/json", "Transfer-Encoding": "chunked"})
                r = conn.getresponse()
                r.read()
                conn.close()
                self.assertEqual(r.status, want)
        import socket
        import time
        with socket.create_connection(("127.0.0.1", server.server_port), timeout=5) as sock:   # Codex 재검토 N1: 선언만 큰 요청
            sock.sendall((f"POST /api/settings/models HTTP/1.1\r\nHost: 127.0.0.1:{server.server_port}\r\nOrigin: {base}\r\n"
                          "X-Paper-Workspace: 1\r\nContent-Type: application/json\r\nContent-Length: 5000\r\n\r\n").encode())
            t0 = time.monotonic()
            head = sock.recv(64)                                                           # 본문을 보내지 않는다(기다리면 5초 뒤 timeout)
            self.assertTrue(head.startswith(b"HTTP/1.1 413"), head)
            self.assertLess(time.monotonic() - t0, 3)

    def test_request_boundaries(self):
        c = self.app().test_client()
        body = {"features": {"ideas": {"model": "haiku"}}}
        self.assertEqual(self.post(c, body, headers={}).status_code, 403)
        self.assertEqual(self.post(c, body, headers={"X-Paper-Workspace": "1", "Origin": "http://evil.example"}).status_code, 403)
        self.assertEqual(self.post(c, body, base="http://evil.example:8765").status_code, 403)
        self.assertEqual(c.get("/api/settings/models", base_url="http://evil.example:8765").status_code, 403)
        self.assertEqual(c.get("/settings", base_url="http://evil.example:8765").status_code, 403)
        self.assertFalse((self.env.data / "settings").exists())

    def test_lan_needs_login(self):
        from test_lan import PW, make_gate
        gate, _ = make_gate(lanmod.lan_dir(self.settings), ip=self.LAN_IP, port=self.PORT)
        base = f"http://{self.LAN_IP}:{self.PORT}"
        c = self.app(lan=gate).test_client()
        c.environ_base.update({"REMOTE_ADDR": "192.168.50.10", "paper_ws.listener": "lan"})
        body = {"features": {"ideas": {"model": "haiku"}}}
        self.assertEqual(c.get("/api/settings/models", base_url=base).status_code, 401)
        self.assertEqual(c.get("/settings", base_url=base).status_code, 401)
        self.assertEqual(self.post(c, body, base=base).status_code, 401)
        self.assertFalse((self.env.data / "settings").exists())
        self.assertEqual(c.post("/api/login", base_url=base, json={"password": PW}, headers={"X-Paper-Workspace": "1", "Origin": base}).status_code, 200)
        self.assertEqual(c.get("/api/settings/models", base_url=base).status_code, 200)
        self.assertEqual(self.post(c, body, base=base).status_code, 200)


class IdeasWiring(test_ideas.Base):
    def test_default_request_is_unchanged_and_choice_is_passed(self):
        rec = self.start_wait((test_ideas.CK,))
        req = self.calls()[0]["req"]
        self.assertEqual(req["model"], self.settings.ideas_model)
        self.assertNotIn("effort", req)                                                   # 기본값이면 지금과 같은 요청
        self.assertEqual((rec["model"], rec["effort"], rec["model_source"]), (self.settings.ideas_model, None, {"engine": "default", "model": "default", "effort": "default"}))
        self.assertNotIn("engine", req)                                                   # 기본 엔진이면 엔진 칸도 없다
        put(self.settings, CHOICE)
        rec = self.start_wait((test_ideas.CK,))
        req = self.calls()[1]["req"]
        self.assertEqual((req["model"], req["effort"]), ("sonnet", "low"))
        self.assertEqual((rec["model"], rec["effort"], rec["model_source"]), ("sonnet", "low", {"engine": "default", "model": "page", "effort": "page"}))
        self.assertEqual(self.runner.limits()["model"], "sonnet")


    def test_fallback_warning_is_shown_with_the_result(self):
        """Codex 검토 R3: 깨진 설정 파일로 기본값을 썼으면 결과 화면이 읽는 warnings에 그 문장이 있다(개수만이 아님)."""
        put(self.settings, b"{broken")
        rec = self.start_wait((test_ideas.CK,))
        self.assertEqual(rec["model"], self.settings.ideas_model)
        self.assertTrue(any("모델 설정 파일" in w and "기본값" in w for w in rec["warnings"]), rec["warnings"])


class ReadingWiring(test_readideas.Base):
    def test_gaps_use_the_ideas_row(self):
        self.run_op()
        req = self.model_calls()[0]["req"]
        self.assertEqual(req["model"], self.settings.ideas_model)
        self.assertNotIn("effort", req)
        put(self.settings, {"ideas": {"model": "haiku", "effort": "medium"}})
        rec = self.run_op(again=True)
        req = self.model_calls()[1]["req"]
        self.assertEqual((req["model"], req["effort"], rec["model_source"]["effort"]), ("haiku", "medium", "page"))


    def test_fallback_warning_is_shown_with_the_result(self):
        put(self.settings, {"ideas": {"model": "fable"}})
        rec = self.run_op()
        self.assertEqual(rec["warnings"], ["ideas.model: 목록 밖 값이라 기본값을 씀"])


class TutorWiring(test_tutor.Base):
    def test_fallback_warning_is_in_the_state(self):
        put(self.settings, b"{broken")
        self.assertIn("기본값", " ".join(self.runner.state(test_tutor.CK)["model_warnings"]))   # 새 세션에 쓸 값
        self.to_explain()
        self.assertIn("기본값", " ".join(self.runner.state(test_tutor.CK)["model_warnings"]))   # 시작할 때 고정한 세션의 값
        put(self.settings, CHOICE)
        self.assertEqual(self.runner.state(test_tutor.CK)["model_warnings"][:1], self.session()["model_source"]["tutor"]["warnings"][:1])

    def test_session_fixes_values_at_start(self):
        put(self.settings, CHOICE)
        self.to_explain()
        self.assertEqual((self.calls("map")[0]["req"]["model"], self.calls("map")[0]["req"]["effort"]), ("haiku", "high"))
        s = self.session()
        self.assertEqual((s["engine"], s["model"], s["effort"], s["verify"]), ("claude", "haiku", "high", {"engine": "codex", "model": "gpt-6-luna", "effort": "low"}))
        self.assertEqual(self.runner.state(test_tutor.CK)["limits"]["model"], "haiku")
        put(self.settings, {"tutor": {"model": "opus", "effort": "low"}, "tutor_verify": {"model": "gpt-6.2-astra", "effort": "xhigh"}})
        self.to_questions_from_explain()
        for op in ("explain", "questions"):
            req = self.calls(op)[-1]["req"]
            self.assertEqual((req["model"], req["effort"]), ("haiku", "high"), op)     # 세션 중에 바꿔도 그 세션은 처음 값
        for n, m in ((1, "SCORE9"), (2, "SCORE7"), (3, "SCORE6"), (4, "SCORE10")):
            self.do(self.runner.answer, n, f"{n}번 답", mode=m)
        self.assertEqual(self.calls("grade")[-1]["req"]["effort"], "high")
        self.do(self.runner.verify, mode="OK")
        req = self.calls("verify")[0]["req"]
        self.assertEqual((req["model"], req["effort"]), ("gpt-6-luna", "low"))
        self.runner.restart(test_tutor.CK)                                                 # 새 세션부터 새 값
        self.do(self.runner.start, "present", mode="OK")
        req = self.calls("map")[-1]["req"]
        self.assertEqual((req["model"], req["effort"]), ("opus", "low"))

    def test_no_file_keeps_todays_requests(self):
        self.to_explain()
        req = self.calls("map")[0]["req"]
        self.assertEqual((req["op"], req["model"]), ("map", self.settings.tutor_model))
        self.assertNotIn("effort", req)                                                   # 파일이 없으면 지금과 같은 요청
        self.assertIsNone(self.session()["effort"])

    def to_questions_from_explain(self):
        for c in ("c1", "c2"):
            self.do(self.runner.explain, c, test_tutor.E1)
        return self.do(self.runner.make_questions)

    def test_old_session_without_fixed_values_still_works(self):
        self.to_explain()
        s = self.session()
        for k in ("effort", "verify", "model_source"):
            s.pop(k)
        self.runner.store.save_session(s)
        self.to_questions_from_explain()
        self.assertNotIn("effort", self.calls("questions")[-1]["req"])
        for n in (1, 2, 3, 4):
            self.do(self.runner.answer, n, f"{n}번 답", mode="SCORE9")
        self.do(self.runner.verify, mode="OK")
        req = self.calls("verify")[0]["req"]
        self.assertEqual((req["model"], req["effort"]), (self.settings.tutor_codex_model, self.settings.tutor_codex_effort))


class JobsWiring(test_jobs.JobTestBase):
    """Codex 검토 R4·R3: 웹 해설·번역은 줄에 넣을 때 이 서버(data_dir)의 화면 값을 인자로 고정하고, 대체 경고를 작업에 남긴다."""

    def test_no_file_keeps_todays_argv(self):
        m = self.manager(lambda cmd: {}, start_worker=False)
        self.assertEqual(m.command(m.submit_citekey("alpha2025x"))[2:], ["explain", "--", "alpha2025x"])
        self.assertEqual(m.command(m.submit_translate("beta2024y"))[2:], ["translate", "--", "beta2024y"])
        self.assertNotIn("model_args", m.list()[0])

    def test_page_values_are_fixed_when_queued(self):
        self.assertNotEqual(self.s.data_dir, __import__("paper_paths").WEB)                    # 별도 data_dir(시험 인스턴스와 같은 경우)
        put(self.s, {"explain": {"model": "sonnet"}, "translate": {"effort": "low"}})
        m = self.manager(lambda cmd: {}, start_worker=False)
        job, tr = m.submit_citekey("alpha2025x"), m.submit_translate("beta2024y")
        put(self.s, {"explain": {"model": "haiku", "effort": "high"}})                         # 줄에 넣은 뒤에 바꿔도 그 작업은 그때 값
        self.assertEqual(m.command(job)[2:], ["explain", "--claude-model", "sonnet", "--model-source", "page", "--", "alpha2025x"])
        self.assertEqual(m.command(tr)[2:], ["translate", "--claude-effort", "low", "--model-source", "page", "--", "beta2024y"])

    def test_fallback_warnings_reach_the_job(self):
        put(self.s, {"explain": {"model": "gpt-6.2-sol"}})
        out = json.loads(test_jobs.passed_out("alpha2025x")) | {"model_warnings": ["explain.model: 목록 밖 값이라 기본값을 씀", "다른 경고"]}
        m = self.manager(lambda cmd: {"code": 0, "stdout": json.dumps(out)})
        job = m.submit_citekey("alpha2025x")
        self.assertEqual(job["model_warnings"], ["explain.model: 목록 밖 값이라 기본값을 씀"])
        self.assertTrue(self.done(m, job["id"]))
        self.assertEqual(m.get(job["id"])["model_warnings"], ["explain.model: 목록 밖 값이라 기본값을 씀", "다른 경고"])   # 겹치면 하나


BOTH = {"claude": True, "codex": True}
SWAP_TUTOR = {"tutor": {"engine": "codex", "model": None, "effort": None}, "tutor_verify": {"engine": "claude", "model": "sonnet", "effort": None}}


class EngineSaveTests(Base):
    """#102: 줄마다 엔진 → 모델 → 강도, 작성자·검증자 짝이 같은 엔진이면 저장 400, 실행 파일이 없는 엔진은 400, 판 1 파일 위에 저장하면 판 2."""

    def setUp(self):
        super().setUp()
        self.prefs = ModelPrefs(self.settings)
        self.file = self.env.data / "settings" / "models.json"

    def save(self, features):
        with mock.patch.object(mp, "installed", return_value=BOTH):
            return self.prefs.save({"features": features})

    def test_engine_is_saved_and_lists_follow_the_engine(self):
        v = self.save(SWAP_TUTOR | {"explain": {"engine": "codex", "model": "gpt-6.2-astra", "effort": "xhigh"}})
        rows = {r["key"]: r for r in v["rows"]}
        self.assertEqual((rows["tutor"]["engine"], rows["tutor_verify"]["engine"], rows["explain"]["model"]), ("codex", "claude", "gpt-6.2-astra"))
        d = json.loads(self.file.read_text("utf-8"))
        self.assertEqual(d["features"]["tutor"], {"engine": "codex", "model": None, "effort": None})
        self.assertEqual(self.prefs.pick("tutor"), ("codex", self.settings.tutor_codex_model, mp.CODEX_EFFORT_INTERACTIVE,
                                                    {"engine": "page", "model": "default", "effort": "default"}))
        self.assertEqual(self.prefs.pick("tutor_verify")[:3], ("claude", "sonnet", None))
        self.assertEqual(self.prefs.request("tutor")[0], {"engine": "codex", "model": self.settings.tutor_codex_model, "effort": "medium"})
        self.assertEqual(self.prefs.request("tutor_verify")[0], {"engine": "claude", "model": "sonnet"})   # 기본 엔진(Codex)과 다르면 엔진 칸

    def test_same_engine_pairs_are_400_and_nothing_is_written(self):
        for body in ({"tutor": {"engine": "codex"}},                                       # 검증은 기본값(Codex)
                     {"tutor_verify": {"engine": "claude"}},                                # 튜터는 기본값(Claude)
                     {"read_check": {"engine": "claude", "model": "opus"}},
                     {"read": {"engine": "codex"}, "read_check": {"engine": "codex", "model": "gpt-6-luna"}}):
            with self.subTest(body=body), self.assertRaises(JobError) as cm:
                self.save(body)
            self.assertEqual(cm.exception.status, 400)
            self.assertIn("같은 엔진", str(cm.exception))
            self.assertRegex(str(cm.exception), r"튜터·튜터 표본 검증|독해 작성·독해 검증")       # 두 줄 이름이 다 보인다
        self.assertFalse(self.file.exists())

    def test_out_of_list_per_engine_is_400(self):
        for body in ({"tutor": {"engine": "codex", "model": "opus"}}, {"tutor_verify": {"engine": "claude", "model": "gpt-6-luna"}},
                     {"explain": {"engine": "codex", "effort": "max"}}, {"explain": {"engine": "codex", "model": "fable"}},
                     {"explain": {"engine": "gemini"}}, {"explain": {"engine": ["codex"]}}, {"explain": {"engine": "Codex"}}):
            with self.subTest(body=body), self.assertRaises(JobError) as cm:
                self.save(body)
            self.assertEqual(cm.exception.status, 400)
        self.assertFalse(self.file.exists())

    def test_engine_without_executable_is_400(self):
        with mock.patch.object(mp.shutil, "which", side_effect=lambda c: None if "codex" in c else "/bin/" + c):
            self.assertEqual(mp.installed(), {"claude": True, "codex": False, "agy": False})   # agy는 켜기 칸이 비어 꺼짐(찾지 않음)
            with self.assertRaises(JobError) as cm:
                self.prefs.save({"features": {"explain": {"engine": "codex"}}})
            self.assertEqual(cm.exception.status, 400)
            self.assertIn("codex 실행 파일", str(cm.exception))
            self.assertFalse(self.file.exists())
            self.prefs.save({"features": {"ideas": {"model": "haiku"}}})                     # 엔진을 고르지 않은 저장은 된다
            self.assertFalse(self.prefs.view()["installed"]["codex"])

    def test_v1_file_is_read_without_engines_and_saved_as_v2(self):
        put(self.settings, json.dumps({"format": "paper-model-settings/1", "features": {"explain": {"engine": "codex", "model": "sonnet"}}}).encode())
        self.assertEqual(self.prefs.pick("explain")[:2], ("claude", "sonnet"))               # 판 1의 엔진 칸은 읽지 않는다
        self.save({"ideas": {"model": "haiku"}})
        self.assertEqual(json.loads(self.file.read_text("utf-8"))["format"], paper_models.FORMAT)

    def test_hand_edited_bad_engine_falls_back_with_a_warning(self):
        put(self.settings, {"explain": {"engine": "gemini", "model": "sonnet"}, "ideas": {"engine": "codex", "model": "opus"}})
        e, m, _, src = ModelPrefs(self.settings).pick("explain")
        self.assertEqual((e, m), ("claude", "sonnet"))
        self.assertEqual(src["warnings"], ["explain.engine: 목록 밖 값이라 기본값을 씀"])
        self.assertEqual(ModelPrefs(self.settings).pick("ideas")[:2], ("codex", paper_models_codex_default()))   # 모델은 그 엔진 목록 밖

    def test_api_save_400_names_both_rows(self):
        c = create_app(self.settings, None).test_client()
        with mock.patch.object(mp, "installed", return_value=BOTH):
            r = c.post("/api/settings/models", base_url=BASE, json={"features": {"tutor": {"engine": "codex"}}}, headers={"X-Paper-Workspace": "1", "Origin": BASE})
        self.assertEqual(r.status_code, 400)
        self.assertIn("튜터·튜터 표본 검증", r.get_json()["error"])
        self.assertFalse(self.file.exists())


def paper_models_codex_default():
    from app.config import SETTINGS
    return SETTINGS["codex_model"]


class TutorEngineWiring(test_tutor.Base):
    """#102: 튜터 엔진은 세션을 시작할 때 고정, 짝이 같은 엔진이면 시작·검증을 예약 전에 400, 표본 검증 하루 1회는 op로 센다."""

    def answer_all(self):
        for c in ("c1", "c2"):
            self.do(self.runner.explain, c, test_tutor.E1)
        self.do(self.runner.make_questions)
        for n, m in ((1, "SCORE9"), (2, "SCORE7"), (3, "SCORE6"), (4, "SCORE10")):
            self.do(self.runner.answer, n, f"{n}번 답", mode=m)

    def test_codex_tutor_and_claude_verify(self):
        put(self.settings, SWAP_TUTOR)
        self.to_explain()
        s = self.session()
        self.assertEqual((s["engine"], s["model"], s["effort"], s["verify"]),
                         ("codex", self.settings.tutor_codex_model, "medium", {"engine": "claude", "model": "sonnet", "effort": None}))
        req = self.calls("map")[0]["req"]
        self.assertEqual((req["engine"], req["model"], req["effort"]), ("codex", self.settings.tutor_codex_model, "medium"))
        self.answer_all()
        self.assertTrue(all(c["req"].get("engine") == "codex" for c in self.calls() if c["req"]["op"] != "verify"))
        u = self.runner.store.usage(test_tutor.CK)
        self.assertGreater(u["codex_today"], 1)                                              # 튜터 호출도 Codex
        self.assertEqual(u["verify_today"], 0)
        self.do(self.runner.verify, mode="OK")                                               # Codex 튜터 호출이 있어도 검증 1회는 된다
        req = self.calls("verify")[0]["req"]
        self.assertEqual((req["engine"], req["model"], req["author_engine"]), ("claude", "sonnet", "codex"))
        self.assertNotIn("effort", req)                                                      # Claude 강도 '기본값 따름'은 넘기지 않음
        rec = self.runner.store.usage_items()[0]
        self.assertTrue(any(i.get("op") == "verify" and i.get("engine") == "claude" for i in rec))
        st = self.runner.state(test_tutor.CK)
        self.assertEqual((st["limits"]["engine"], st["limits"]["verify_engine"], st["limits"]["pair_problem"]), ("codex", "claude", None))
        self.assertEqual(st["limits"]["verify_budget_usd"], 1.0)                             # paper_run TUTOR_OPS["verify"]["budget_usd"]와 같은 값
        self.assertEqual(st["session"]["verifications"][0]["engine"], "claude")
        self.assert_error(429, self.runner.verify, test_tutor.CK, text="하루 1회")
        put(self.settings, {})                                                               # 세션 중에 바꿔도 그 세션은 처음 엔진
        self.runner.restart(test_tutor.CK)
        self.do(self.runner.start, "present", mode="OK")
        self.assertNotIn("engine", self.calls("map")[-1]["req"])                             # 새 세션은 기본(Claude) = 지금과 같은 요청

    def test_codex_after_claude_dollars_on_the_same_day(self):
        """Codex 검토 M6: 같은 날 Claude로 달러 임계값에 이른 뒤 Codex로 바꾸면, 호출 수가 한도 아래인 동안 Codex 호출은 된다.
        달러 임계값은 이번에 예약할 엔진이 Claude일 때만 보고, 호출 수 상한은 두 엔진 모두 그대로다."""
        self.to_explain()                                                                    # Claude $0.1
        self.swap(tutor_daily_cost_usd=0.1, tutor_paper_cost_usd=0.1)
        self.assert_error(429, self.runner.explain, test_tutor.CK, "c1", test_tutor.E1, text="확인된")   # Claude는 달러에 막힌다
        put(self.settings, SWAP_TUTOR)
        self.runner.restart(test_tutor.CK)
        self.do(self.runner.start, "present", mode="OK")                                     # Codex 튜터는 달러를 보지 않는다
        self.do(self.runner.explain, "c1", test_tutor.E1)
        self.assertEqual([c["req"].get("engine") for c in self.calls()], [None, "codex", "codex"])
        u = self.runner.store.usage(test_tutor.CK)
        self.assertGreaterEqual(u["cost_usd"], 0.1)
        self.swap(tutor_daily_cost_usd=0.1, tutor_paper_cost_usd=0.1, tutor_daily_calls=u["calls"])
        self.assert_error(429, self.runner.explain, test_tutor.CK, "c2", test_tutor.E1, text=f"{u['calls']}회")   # 호출 수 상한은 Codex에도
        self.assertEqual(len(self.calls()), 3)

    def test_same_engine_is_refused_before_any_call(self):
        put(self.settings, {"tutor": {"engine": "codex"}})                                  # 손으로 고친 파일(저장 화면은 막는다)
        st = self.runner.state(test_tutor.CK)
        self.assertIn("같은 엔진", st["limits"]["pair_problem"])
        self.assert_error(400, self.runner.start, test_tutor.CK, "present", text="같은 엔진")
        self.assertEqual((self.calls(), self.runner.store.usage(test_tutor.CK)["calls"]), ([], 0))   # 예약·호출 없음
        self.assertIsNone(self.session())

    def test_old_session_verify_without_engine_is_codex_and_checked(self):
        self.to_explain()
        s = self.session()
        s.pop("engine")
        s["verify"] = {"model": "gpt-6-luna", "effort": "low"}                               # #94 세션(엔진 칸 없음)
        self.runner.store.save_session(s)
        self.answer_all()
        self.do(self.runner.verify, mode="OK")
        req = self.calls("verify")[0]["req"]
        self.assertEqual((req["model"], req["effort"]), ("gpt-6-luna", "low"))
        self.assertNotIn("engine", req)
        self.assertNotIn("author_engine", req)                                               # 지금과 같은 요청

    def test_session_with_same_engines_cannot_verify(self):
        self.to_explain()
        s = self.session()
        s["verify"] = {"engine": "claude", "model": "sonnet", "effort": None}                # 손으로 고친 세션
        self.runner.store.save_session(s)
        self.answer_all()
        n = len(self.calls())
        self.assert_error(400, self.runner.verify, test_tutor.CK, text="같은 엔진")
        self.assertEqual((len(self.calls()), self.runner.store.usage(test_tutor.CK)["verify_today"]), (n, 0))


class IdeasEngineWiring(test_ideas.Base):
    def test_codex_ideas_request_and_record(self):
        with mock.patch.object(mp, "installed", return_value=BOTH):
            ModelPrefs(self.settings).save({"features": {"ideas": {"engine": "codex", "model": None, "effort": None}}})
        rec = self.start_wait((test_ideas.CK,))
        req = self.calls()[0]["req"]
        self.assertEqual((req["engine"], req["model"], req["effort"]), ("codex", paper_models_codex_default(), mp.CODEX_EFFORT_INTERACTIVE))
        self.assertEqual((rec["engine"], self.runner.limits()["engine"]), ("codex", "codex"))

    def test_codex_after_claude_dollars_on_the_same_day(self):
        """Codex 검토 M6: Claude 아이디어로 하루 달러 임계값에 이른 뒤 Codex로 바꾸면 호출 수 한도 아래에서는 된다."""
        self.start_wait((test_ideas.CK,))                                                   # Claude $0.5
        self.runner.shutdown()
        r = self.make_runner(ideas_daily_cost_usd=0.5)
        with self.assertRaises(JobError) as cm:
            r.start([test_ideas.CK])
        self.assertIn("확인된 비용", str(cm.exception))
        with mock.patch.object(mp, "installed", return_value=BOTH):
            ModelPrefs(self.settings).save({"features": {"ideas": {"engine": "codex", "model": None, "effort": None}}})
        rec = self.start_wait((test_ideas.CK,), runner=r)
        self.assertEqual((rec["engine"], self.calls()[-1]["req"]["engine"]), ("codex", "codex"))
        r.shutdown()
        r = self.make_runner(ideas_daily_cost_usd=0.5, ideas_daily_calls=2)
        with self.assertRaises(JobError) as cm:                                              # 호출 수 상한은 Codex에도
            r.start([test_ideas.CK])
        self.assertEqual(cm.exception.status, 429)
        self.assertIn("2회", str(cm.exception))
        self.assertEqual(len(self.calls()), 2)


class JobsEngineWiring(test_jobs.JobTestBase):
    def test_codex_engine_is_passed_only_when_chosen(self):
        put(self.s, {"explain": {"engine": "codex"}, "translate": {"engine": "codex", "model": "gpt-6-luna", "effort": "high"}})
        m = self.manager(lambda cmd: {}, start_worker=False)
        job, tr = m.submit_citekey("alpha2025x"), m.submit_translate("beta2024y")
        self.assertEqual(m.command(job)[2:], ["explain", "--engine", "codex", "--model-source", "page", "--", "alpha2025x"])
        self.assertEqual(m.command(tr)[2:], ["translate", "--engine", "codex", "--codex-model", "gpt-6-luna", "--codex-effort", "high",
                                             "--model-source", "page", "--", "beta2024y"])
        put(self.s, {"explain": {"engine": "claude", "model": "sonnet"}})                     # Claude를 골라도 엔진을 고정한다(줄에 넣은 뒤 바꿔도 그대로)
        job = m.submit_citekey("gamma2026z")
        put(self.s, {"explain": {"engine": "codex"}})
        self.assertEqual(m.command(job)[2:], ["explain", "--engine", "claude", "--claude-model", "sonnet", "--model-source", "page", "--", "gamma2026z"])


class StaticTests(unittest.TestCase):
    STATIC = helpers.PROJECT / "app" / "static"

    def test_page_builds_no_html_and_calls_no_outside(self):
        js = (self.STATIC / "js" / "settings.js").read_text("utf-8")
        self.assertNotRegex(js, r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(|https?://")
        html = (self.STATIC / "settings.html").read_text("utf-8")
        self.assertNotRegex(html, r"https?://|<script(?![^>]*src=\"/static/)")
        for name in ("settings.js", "more.js", "lanbar.js"):
            self.assertIn(f'src="/static/js/{name}"', html)

    def test_every_page_links_to_settings_inside_the_phone_menu(self):
        for page in ("index.html", "paper.html", "ideas.html", "reading.html"):
            with self.subTest(page=page):
                self.assertIn('<a class="topbar-link" href="/settings" data-more>AI 모델 설정</a>', (self.STATIC / page).read_text("utf-8"))
        self.assertNotRegex((self.STATIC / "index.html").read_text("utf-8"), r'id="moreBtn"[^>]*\shidden')   # 목록 화면도 ⋯로 설정을 연다

    def test_fallback_warnings_are_drawn_as_text(self):
        lst = (self.STATIC / "js" / "list.js").read_text("utf-8")
        self.assertIn('querySelectorAll("[data-mw]").forEach((e) => { e.textContent', lst)
        self.assertIn("d.model_warnings", (self.STATIC / "js" / "tutor.js").read_text("utf-8"))

    def test_costly_warning_matches_the_decision(self):
        js = (self.STATIC / "js" / "settings.js").read_text("utf-8")
        for word in ("Fable은 Opus의 약 2배 단가", "$10", "달러 상한이 없습니다"):
            self.assertIn(word, js)


if __name__ == "__main__":
    unittest.main()
