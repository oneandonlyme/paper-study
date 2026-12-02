"""서버를 실제로 띄워(127.0.0.1, 임시 포트) 주요 쪽을 받아 온다. 작업 실행기의 하위 프로세스는 모의 객체다."""
import json
import re
import threading
import unittest
import urllib.error
import urllib.request

import logging

import helpers
from app import config
from app.jobs import JobManager
from app.server import CSP, STATIC, create_app, make_local_server
from test_jobs import FakePopen, passed_out

RUN = "20261124-235504-sample2007how-explain"


class SmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        logging.getLogger("werkzeug").setLevel(logging.ERROR)           # 요청 로그를 줄인다
        cls.env = helpers.Env()
        cls.env.add_pdf("sample2007how")
        cls.env.add_run(RUN, "sample2007how")
        cls.settings = cls.env.settings()
        cls.jobs = JobManager(cls.settings, popen=FakePopen(lambda cmd: {"code": 0, "stdout": passed_out(cmd[-1])}),
                              poll_interval=0.01)
        cls.server = make_local_server(0, create_app(cls.settings, cls.jobs))
        cls.base = f"http://{config.HOST}:{cls.server.server_port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.jobs.shutdown()
        cls.env.cleanup()

    def get(self, path, headers=None):
        req = urllib.request.Request(self.base + path, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, dict(e.headers), e.read()

    def post(self, path, data, headers=None):
        req = urllib.request.Request(self.base + path, data=json.dumps(data).encode(), method="POST",
                                     headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read() or b"{}")

    def test_bound_to_localhost_only(self):
        self.assertEqual(config.HOST, "127.0.0.1")
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_pages(self):
        st, h, body = self.get("/")
        self.assertEqual(st, 200)
        self.assertIn("논문 작업공간", body.decode())
        self.assertEqual(h["Content-Security-Policy"], CSP)
        self.assertIn("default-src 'self'", CSP)
        st, _, body = self.get("/paper/sample2007how")
        self.assertEqual(st, 200)
        self.assertIn("pdf_viewer.mjs", body.decode())

    def test_api(self):
        st, h, body = self.get("/api/papers")
        self.assertEqual(st, 200)
        self.assertEqual(h["Cache-Control"], "no-store")
        papers = json.loads(body)["papers"]
        self.assertEqual(papers[0]["citekey"], "sample2007how")
        st, _, body = self.get("/api/papers/sample2007how")
        self.assertEqual(json.loads(body)["default_run"], RUN)
        st, _, body = self.get(f"/api/notes/{RUN}")
        note = json.loads(body)
        self.assertEqual(st, 200)
        self.assertEqual(note["pdf_url"], f"/api/pdf?run={RUN}")
        self.assertIn('data-page="1"', "".join(s["html"] for s in note["sections"]))
        self.assertEqual(self.get("/api/notes/nope")[0], 404)
        self.assertEqual(self.get("/api/papers/nope2026")[0], 404)

    def test_pdf(self):
        st, h, body = self.get(f"/api/pdf?run={RUN}")
        self.assertEqual(st, 200)
        self.assertEqual(h["Content-Type"], "application/pdf")
        self.assertTrue(body.startswith(b"%PDF-"))
        st, h, body = self.get("/api/pdf?citekey=sample2007how", headers={"Range": "bytes=0-3"})
        self.assertEqual((st, body), (206, b"%PDF"))
        self.assertEqual(self.get("/api/pdf?citekey=../../etc/passwd")[0], 404)
        self.assertEqual(self.get("/api/pdf")[0], 404)

    def test_vendor_assets(self):
        for path, mime in (("/static/vendor/pdfjs/build/pdf.min.mjs", "text/javascript"),
                           ("/static/vendor/pdfjs/build/pdf.worker.min.mjs", "text/javascript"),
                           ("/static/vendor/pdfjs/web/pdf_viewer.mjs", "text/javascript"),
                           ("/static/vendor/katex/katex.min.js", "text/javascript"),
                           ("/static/vendor/katex/katex.min.css", "text/css"),
                           ("/static/vendor/pdfjs/wasm/openjpeg.wasm", "application/wasm"),
                           ("/static/js/paper.js", "text/javascript")):
            st, h, _ = self.get(path)
            self.assertEqual(st, 200, path)
            self.assertTrue(h["Content-Type"].startswith(mime), (path, h["Content-Type"]))

    def test_no_external_references_in_pages(self):
        """화면 자원은 모두 로컬: 우리 HTML·JS·CSS와 vendor CSS에 바깥 주소를 불러오는 src·href·url(), import가 없다."""
        pat = re.compile(r"""(?:src|href)\s*=\s*["']\s*(?:https?:)?//|url\(\s*["']?\s*(?:https?:)?//|"""
                         r"""@import\s+(?:url\()?["']?(?:https?:)?//|from\s+["'](?:https?:)?//|import\(\s*["'](?:https?:)?//""",
                         re.I)
        files = [p for p in STATIC.rglob("*") if p.suffix in (".html", ".js", ".mjs", ".css") and
                 (("vendor" not in p.parts) or p.suffix == ".css")]
        self.assertGreater(len(files), 5)
        for p in files:
            self.assertIsNone(pat.search(p.read_text(encoding="utf-8", errors="replace")), str(p))

    def test_guards(self):
        self.assertEqual(self.get("/", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.post("/api/jobs", {"citekey": "sample2007how"})[0], 403)          # 머리글 없음
        st, _ = self.post("/api/jobs", {"citekey": "sample2007how"},
                          {"X-Paper-Workspace": "1", "Origin": "http://evil.example"})
        self.assertEqual(st, 403)                                                              # 다른 출처

    def test_submit_job_and_poll(self):
        st, job = self.post("/api/jobs", {"citekey": "sample2007how"},
                            {"X-Paper-Workspace": "1", "Origin": self.base})
        self.assertEqual(st, 201, job)

        def finished():
            _, _, body = self.get("/api/jobs")
            j = next(x for x in json.loads(body)["jobs"] if x["id"] == job["id"])
            return j["status"] == "passed"

        self.assertTrue(helpers.wait_for(finished))
        st, err = self.post("/api/jobs", {"citekey": "nopdf"}, {"X-Paper-Workspace": "1"})
        self.assertEqual(st, 404)
        self.assertIn("error", err)

    def test_upload_multipart(self):
        """PDF 올리기: data/uploads에 저장하고 --citekey로 실행한다. 자료 폴더의 papers에는 쓰지 않는다."""
        import io
        from pdfgen import make_pdf
        c = create_app(self.settings, self.jobs).test_client()
        r = c.post("/api/jobs/upload", data={"file": (io.BytesIO(make_pdf([["up"]])), "Up Paper.pdf")},
                   headers={"X-Paper-Workspace": "1"}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 201, r.get_json())
        job = r.get_json()
        self.assertEqual((job["citekey"], job["kind"]), ("Up-Paper", "upload"))
        self.assertTrue((self.settings.uploads_dir / "Up-Paper.pdf").is_file())
        self.assertFalse((self.env.papers / "Up-Paper.pdf").exists())
        self.assertTrue(helpers.wait_for(lambda: self.jobs.get(job["id"])["status"] == "passed"))
        self.assertIn("--citekey", self.jobs.get(job["id"])["command"])
        r = c.post("/api/jobs/upload", data={"file": (io.BytesIO(b"not a pdf"), "x.pdf")},
                   headers={"X-Paper-Workspace": "1"}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)
        r = c.post("/api/jobs/upload", data={}, headers={"X-Paper-Workspace": "1"}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)

    def test_runner_taken_over_when_lock_frees(self):
        """실행기 없이 뜬 서버는 잠금이 풀리면 jobs_factory로 실행기를 넘겨받는다."""
        from app.jobs import RunnerBusy
        calls = []

        def factory():
            calls.append(1)
            if len(calls) == 1:
                raise RunnerBusy("busy")
            return self.jobs

        app = create_app(self.settings, None, jobs_factory=factory)
        c = app.test_client()
        self.assertFalse(c.get("/api/jobs").get_json()["runner"])
        self.assertEqual(c.post("/api/jobs", json={"citekey": "x"}, headers={"X-Paper-Workspace": "1"}).status_code, 503)
        import time as _t
        _t.sleep(5.1)                                                     # 재시도 간격
        self.assertTrue(c.get("/api/jobs").get_json()["runner"])

    def test_runner_less_app(self):
        """실행기 없는 서버(두 번째 인스턴스): 보기는 되고 생성은 503."""
        c = create_app(self.settings, None).test_client()
        self.assertEqual(c.get("/api/papers").status_code, 200)
        self.assertFalse(c.get("/api/jobs").get_json()["runner"])
        r = c.post("/api/jobs", json={"citekey": "sample2007how"}, headers={"X-Paper-Workspace": "1"})
        self.assertEqual(r.status_code, 503)
        self.assertIn("실행기", r.get_json()["error"])


if __name__ == "__main__":
    unittest.main()
