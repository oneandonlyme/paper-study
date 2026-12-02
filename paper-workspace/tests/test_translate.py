"""번역 탭 시험: 목록·보기의 번역 run(공용·시험 기록 폴더), 번역 JSON 형식 확인(load_translation), 작업 실행기의
translate·resume 작업(명령·대기 규칙·진행·결과·취소), 서버 경로와 요청 경계(머리글·출처·Host), 화면 스크립트의 XSS·링크 방어.
paper_run은 모의 객체(FakePopen)이고 진짜 paper-pipeline·Vault는 건드리지 않는다."""
import json
import re
import unittest
from pathlib import Path

import helpers
from app import catalog
from app.config import Source
from app.jobs import JobError, JobManager, job_op
from app.server import CSP, STATIC, create_app
from test_jobs import FakePopen

CK = "alpha2025x"


def paragraphs():
    return [
        {"id": "p1-01", "page": 1, "pages": [1], "kind": "heading", "src": "A Toy Paper", "ko": "장난감 논문", "chunk": 1},
        {"id": "p1-02", "page": 1, "pages": [1, 2], "kind": "text", "src": "We ran 35 quizzes <script>alert(1)</script>.",
         "ko": "우리는 퀴즈 35개를 실행했다 <img src=x onerror=alert(1)>.", "chunk": 1},
        {"id": "p2-01", "page": 2, "pages": [2], "kind": "figure", "src": "Delimiter 72.4 ± 1.3", "ko": "[원문 p.2 참조]",
         "chunk": None},
        {"id": "p2-02", "page": 2, "pages": [2], "kind": "references", "src": "[1] A. Author. 2020.", "ko": None,
         "chunk": None},
    ]


def add_translate_run(env, run_id, citekey=CK, status="passed", runs=None, out=None, doc=None, stages=None, failure=None):
    """번역 run 하나(state.json + 통과면 <ck>-ko.json·-ko.md)."""
    runs, out = Path(runs or env.runs), Path(out or env.out)
    d = runs / run_id
    d.mkdir(parents=True)
    pdf = env.papers / f"{citekey}.pdf"
    state = {"run_id": run_id, "command": "translate", "citekey": citekey, "status": status, "current": None,
             "created": "2026-11-26T01:00:00", "updated": None, "failure": failure,
             "input": {"pdf": str(pdf), "pdf_rel": str(pdf.relative_to(env.ws))},
             "result": {"status": "passed", "check": "passed", "model": "claude-opus-5-5"} if status == "passed" else None,
             "stages": stages or {}, "translate_plan": {"total": 2},
             "translate_attempts": [{"chunk": 1, "attempt": 1, "pass": True, "cost_usd": 0.2},
                                    {"chunk": 2, "attempt": 1, "pass": None, "cost_usd": None, "cost_unknown": True}]}
    (d / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    if status == "passed":
        o = out / run_id
        o.mkdir(parents=True)
        doc = doc or {"format": "paper-translation/1", "citekey": citekey, "run_id": run_id, "title": "A Toy Paper",
                      "pdf": state["input"]["pdf_rel"], "pages": 2, "created": "2026-11-26", "model": "claude-opus-5-5",
                      "check": "passed", "paragraphs": paragraphs(),
                      "glossary": [{"en": "prompt", "ko": "프롬프트", "first": "p1-02", "occurrences": 1, "consistent": 1,
                                    "misses": [], "earlier": []}],
                      "chunks": [{"k": 1}, {"k": 2}], "totals": {"calls": 2, "retries": 0, "cost_usd": 0.4},
                      "reading_order": {"two_column_pages": [1], "reordered_pages": []},
                      "check_report": {"errors": 0, "warnings": ["[용어집] 경고 <b>x</b>"],
                                       "stats": {"paragraphs": 4, "translated": 2, "glossary_terms": 1}}}
        (o / f"{citekey}-ko.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        (o / f"{citekey}-ko.md").write_text(f'---\npdf: "{state["input"]["pdf_rel"]}"\n---\n# x\n', encoding="utf-8")
    return d


def translate_out(rid, **kw):
    return json.dumps({"run_id": rid, "status": "passed", "check": "passed", "chunks": 7, "called_chunks": 7, "calls": 9,
                       "retries": 2, "stopped": 0, "cost_usd": 1.23, "cost_unknown": 0, "model_seconds": 300.0,
                       "wall_seconds": 310.0, "warnings": 3, **kw}, ensure_ascii=False)


class TransEnv(unittest.TestCase):
    def setUp(self):
        FakePopen.active = FakePopen.max_active = 0
        FakePopen.calls = []
        self.env = helpers.Env()
        self.env.add_pdf(CK)
        self.env.add_pdf("beta2024y")
        self.trial = Source("trial", self.env.root / "trial" / "runs", self.env.root / "trial" / "out")
        self.s = self.env.settings()
        self.managers = []

    def tearDown(self):
        for m in self.managers:
            m.shutdown()
        self.env.cleanup()

    def manager(self, script, settings=None, **kw):
        kw.setdefault("poll_interval", 0.01)
        m = JobManager(settings or self.s, popen=FakePopen(script), **kw)
        self.managers.append(m)
        return m


class CatalogTests(TransEnv):
    def test_translate_runs_in_detail_including_trial_folder(self):
        add_translate_run(self.env, "20261126-010000-alpha2025x-translate")
        add_translate_run(self.env, "20261126-020000-alpha2025x-translate", status="interrupted",
                          stages={"chunk-01": {"status": "done"}, "chunk-02": {"status": "interrupted"}},
                          failure={"stage": "chunk-02", "code": "interrupted", "detail": "SIGTERM"})
        add_translate_run(self.env, "20261126-030000-alpha2025x-translate", runs=self.trial.runs_root,
                          out=self.trial.out_root)
        d = catalog.paper_detail(self.s, CK)                    # 시험 폴더가 설정에 없으면 보이지 않는다
        self.assertEqual([r["run_id"][:15] for r in d["translations"]], ["20261126-020000", "20261126-010000"])
        self.assertEqual(d["default_translation"], "20261126-010000-alpha2025x-translate")
        self.assertEqual(d["translations"][0]["progress"], {"chunks_total": 2, "chunks_done": 1, "calls": 2, "in_flight": 0,
                                                            "cost_usd": 0.2, "cost_unknown": 1})
        self.assertEqual(d["translate_source"], "pipeline")
        s = self.env.settings(translate_source=self.trial)
        d = catalog.paper_detail(s, CK)
        self.assertEqual(d["default_translation"], "20261126-030000-alpha2025x-translate")
        self.assertEqual(d["translate_source"], "trial")
        self.assertEqual(d["runs"], [])                              # 해설 run 목록에는 섞이지 않는다
        row = next(p for p in catalog.build_catalog(s)["papers"] if p["citekey"] == CK)
        self.assertEqual(row["explain"]["count"], 0)

    def test_load_translation_checks_format_and_passes_text_as_data(self):
        rid = "20261126-010000-alpha2025x-translate"
        add_translate_run(self.env, rid)
        data = catalog.load_translation(self.s, catalog.find_run(self.s, rid))
        self.assertEqual([p["id"] for p in data["paragraphs"]], ["p1-01", "p1-02", "p2-01", "p2-02"])
        self.assertIn("<script>", data["paragraphs"][1]["src"])            # 글은 그대로(화면이 textContent로 넣는다)
        self.assertEqual(data["paragraphs"][1]["pages"], [1, 2])
        self.assertEqual(data["totals"], {"calls": 2, "retries": 0, "cost_usd": 0.4})
        self.assertEqual(data["glossary"][0]["en"], "prompt")
        out = self.env.out / rid / f"{CK}-ko.json"
        good = json.loads(out.read_text("utf-8"))
        for change, why in ((lambda d: d.update(format="x"), "format"), (lambda d: d.update(citekey="beta2024y"), "citekey"),
                            (lambda d: d["paragraphs"][0].update(id="../x"), "ID"),
                            (lambda d: d["paragraphs"][0].update(kind="html"), "형식"),
                            (lambda d: d["paragraphs"][0].update(page=9), "형식"),
                            (lambda d: d["paragraphs"].append(dict(d["paragraphs"][0])), "형식")):
            bad = json.loads(json.dumps(good))
            change(bad)
            out.write_text(json.dumps(bad), encoding="utf-8")
            with self.assertRaises(ValueError, msg=why) as e:
                catalog.load_translation(self.s, catalog.find_run(self.s, rid))
            self.assertIn(why, str(e.exception))
        out.unlink()                                                # 링크로 바꿔 둔 파일은 읽지 않는다
        target = self.env.root / "elsewhere.json"
        target.write_text(json.dumps(good), encoding="utf-8")
        out.symlink_to(target)
        run = catalog.find_run(self.s, rid)
        self.assertIsNone(run["translation"])


class JobTests(TransEnv):
    def test_commands_default_and_trial_folder(self):
        m = self.manager(lambda cmd: {}, start_worker=False)
        job = m.submit_translate(CK)
        self.assertEqual((job["op"], job["kind"]), ("translate", "citekey"))
        self.assertEqual(m.command(job)[1:], [str(self.s.paper_run), "translate", "--", CK])
        m.shutdown()
        s = self.env.settings(translate_source=self.trial)
        m = self.manager(lambda cmd: {}, settings=s, start_worker=False)
        job = m.submit_translate("beta2024y")
        self.assertEqual(m.command(job)[2:], ["translate", "--runs-dir", str(self.trial.runs_root), "--out-dir",
                                              str(self.trial.out_root), "--", "beta2024y"])
        rid = "20261126-020000-beta2024y-translate"
        add_translate_run(self.env, rid, citekey="beta2024y", status="interrupted", runs=self.trial.runs_root,
                          out=self.trial.out_root)
        with self.assertRaises(JobError) as e:                    # 같은 논문의 번역이 이미 대기 중
            m.submit_resume(rid)
        self.assertEqual(e.exception.status, 409)
        m.cancel(job["id"])
        res = m.submit_resume(rid)
        self.assertEqual((res["op"], res["target"], res["run_id"]), ("resume", rid, rid))
        self.assertEqual(m.command(res)[2:], ["resume", rid, "--runs-dir", str(self.trial.runs_root)])

    def test_upload_pdf_translation_uses_citekey_option(self):
        up = self.s.uploads_dir
        pdf = self.env.add_pdf("upl2026x", folder=up)
        self.env.add_run("20261125-000001-upl2026x-explain", "upl2026x", pdf=pdf)
        m = self.manager(lambda cmd: {}, start_worker=False)
        job = m.submit_translate("upl2026x")
        self.assertEqual(m.command(job)[2:5], ["translate", "--citekey", "upl2026x"])
        self.assertEqual(Path(m.command(job)[-1]), pdf)
        with self.assertRaises(JobError) as e:
            m.submit_translate("nopdf2026")
        self.assertEqual(e.exception.status, 404)

    def test_resume_rules(self):
        m = self.manager(lambda cmd: {}, start_worker=False)
        add_translate_run(self.env, "20261126-010000-alpha2025x-translate")                         # 끝난 run
        add_translate_run(self.env, "20261126-030000-alpha2025x-translate", runs=self.trial.runs_root,
                          out=self.trial.out_root, status="failed")                                   # 다른 출처
        self.env.add_run("20261125-000001-alpha2025x-explain", CK, status="failed", note=False)       # 해설 run
        for rid, code in (("20261126-010000-alpha2025x-translate", 409), ("20261125-000001-alpha2025x-explain", 404),
                          ("20261126-030000-alpha2025x-translate", 404), ("../../x", 404)):
            with self.assertRaises(JobError) as e:
                m.submit_resume(rid)
            self.assertEqual(e.exception.status, code, rid)

    def test_explain_and_translate_queue_separately(self):
        m = self.manager(lambda cmd: {}, start_worker=False)
        m.submit_citekey(CK)
        m.submit_translate(CK)                                   # 해설과 번역은 따로 대기할 수 있다
        with self.assertRaises(JobError) as e:
            m.submit_translate(CK)
        self.assertEqual(e.exception.status, 409)
        with self.assertRaises(JobError):
            m.submit_citekey(CK)
        self.assertEqual(job_op({"citekey": CK}), "explain")      # 이전 기록(op 없음)은 해설

    def test_progress_result_and_one_at_a_time(self):
        rid = "29991231-235959-alpha2025x-translate"            # 작업 시작 시각보다 늦은 run-id(paper_run이 만든 것으로 찾는다)

        def start(cmd):
            if "translate" in cmd:                               # paper_run이 run 폴더와 진행 상태를 쓴 것처럼
                d = self.env.runs / rid
                d.mkdir(parents=True, exist_ok=True)
                (d / "state.json").write_text(json.dumps({
                    "run_id": rid, "command": "translate", "citekey": CK, "status": "running", "current": "chunk-02",
                    "stages": {"chunk-01": {"status": "done", "attempts": 1}, "chunk-02": {"status": "running", "attempts": 2}},
                    "translate_plan": {"total": 3}, "translate_attempts": [{"chunk": 1, "cost_usd": 0.3}]}), encoding="utf-8")
        m = self.manager(lambda cmd: {"code": 0, "stdout": translate_out(rid), "polls": 40, "on_start": start})
        job = m.submit_translate(CK)
        ex = m.submit_citekey(CK)
        seen = []
        helpers.wait_for(lambda: (seen.append((m.get(job["id"]).get("chunks"), m.get(job["id"]).get("stage"),
                                               m.get(job["id"]).get("attempt")))
                                  or m.get(job["id"])["status"] == "passed"), timeout=10)
        j = m.get(job["id"])
        self.assertEqual(j["status"], "passed")
        self.assertIn(({"chunks_total": 3, "chunks_done": 1, "calls": 1, "in_flight": 0, "cost_usd": 0.3, "cost_unknown": 0},
                       "chunk-02", 2), seen)
        self.assertEqual(j["stage"], None)
        self.assertEqual(j["note_run_id"], rid)
        self.assertIn("덩어리 7개", j["message"])
        self.assertIn("$1.23", j["message"])
        self.assertEqual(j["translate"]["retries"], 2)
        helpers.wait_for(lambda: m.get(ex["id"])["status"] != "queued", timeout=5)
        self.assertEqual(FakePopen.max_active, 1)                 # 해설과 번역도 한 번에 1건

    def test_progress_counts_reserved_call_as_in_flight(self):
        # paper_run이 호출 직전에 적은 pending 회차는 호출 수에 넣되 비용 미확인과 따로 센다
        st = {"translate_plan": {"total": 2}, "stages": {"glossary": {"status": "done"}, "chunk-01": {"status": "running"}},
              "translate_attempts": [{"chunk": 0, "cost_usd": 0.1, "cost_unknown": False, "stopped": None},
                                     {"chunk": 1, "cost_usd": None, "cost_unknown": True, "stopped": "lost"},
                                     {"chunk": 1, "cost_usd": None, "cost_unknown": True, "stopped": "pending"}]}
        self.assertEqual(catalog._translate_progress(st), {"chunks_total": 2, "chunks_done": 0, "calls": 3, "in_flight": 1,
                                                           "cost_usd": 0.1, "cost_unknown": 1})
        js = (STATIC / "js" / "translate.js").read_text("utf-8")
        self.assertIn("용어집 사전 단계", js)
        self.assertIn("응답 기다리는 중", js)

    def test_cancel_running_translation(self):
        m = self.manager(lambda cmd: {"forever": True})
        job = m.submit_translate(CK)
        helpers.wait_for(lambda: m.get(job["id"])["status"] == "running")
        m.cancel(job["id"])
        helpers.wait_for(lambda: m.get(job["id"])["status"] == "cancelled", timeout=5)
        j = m.get(job["id"])
        self.assertEqual((j["status"], j["failure"]["code"], j["cost_unknown"]), ("cancelled", "cancelled", True))


class ServerTests(TransEnv):
    def setUp(self):
        super().setUp()
        self.rid = "20261126-010000-alpha2025x-translate"
        add_translate_run(self.env, self.rid)
        self.env.add_run("20261125-000001-alpha2025x-explain", CK)
        self.jm = self.manager(lambda cmd: {"forever": True}, start_worker=False)
        self.c = create_app(self.s, self.jm).test_client()

    def test_translation_api(self):
        r = self.c.get(f"/api/translations/{self.rid}")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        self.assertEqual((d["run"]["citekey"], d["pdf_url"]), (CK, f"/api/pdf?run={self.rid}"))
        self.assertEqual(r.headers["Content-Security-Policy"], CSP)
        self.assertEqual(r.headers["Content-Type"], "application/json")
        self.assertEqual(self.c.get("/api/translations/20261125-000001-alpha2025x-explain").status_code, 404)
        self.assertEqual(self.c.get("/api/translations/..%2F..%2Fetc").status_code, 404)
        self.assertEqual(self.c.get(f"/api/pdf?run={self.rid}").status_code, 200)
        d = self.c.get(f"/api/papers/{CK}").get_json()
        self.assertEqual(d["default_translation"], self.rid)

    def test_write_requests_need_header_origin_and_local_host(self):
        body = {"citekey": CK, "op": "translate"}
        self.assertEqual(self.c.post("/api/jobs", json=body).status_code, 403)                 # 머리글 없음
        self.assertEqual(self.c.post("/api/jobs", json=body, headers={"X-Paper-Workspace": "1",
                                                                     "Origin": "http://evil.example"}).status_code, 403)
        self.assertEqual(self.c.post("/api/jobs", json=body, headers={"X-Paper-Workspace": "1"},
                                     base_url="http://attacker.example").status_code, 403)      # DNS 리바인딩
        self.assertEqual(self.c.post(f"/api/runs/{self.rid}/resume", headers={"Origin": "http://localhost"}).status_code,
                         403)
        self.assertEqual(self.c.get(f"/api/translations/{self.rid}", base_url="http://attacker.example").status_code, 403)
        r = self.c.post("/api/jobs", json=body, headers={"X-Paper-Workspace": "1", "Origin": "http://localhost"})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.get_json()["op"], "translate")
        r = self.c.post("/api/jobs", json={"citekey": CK, "op": "rm"}, headers={"X-Paper-Workspace": "1"})
        self.assertEqual(r.status_code, 400)
        r = self.c.post(f"/api/runs/{self.rid}/resume", headers={"X-Paper-Workspace": "1"})
        self.assertEqual(r.status_code, 409)                      # 끝난 run은 이어 하지 않는다

    def test_web_request_cannot_raise_limits_or_choose_folders(self):
        # 웹 번역은 paper_run 기본 상한만 쓴다. 요청 본문의 상한·폴더 값은 명령에 들어가지 않는다
        r = self.c.post("/api/jobs", json={"citekey": CK, "op": "translate", "max_cost_usd": 999, "max_calls": 9999,
                                           "max_pages": 5000, "runs_dir": "/tmp/x", "chunk_chars": 50000},
                        headers={"X-Paper-Workspace": "1"})
        self.assertEqual(r.status_code, 201)
        cmd = self.jm.command(self.jm.get(r.get_json()["id"]))
        self.assertEqual(cmd[2:], ["translate", "--", CK])
        self.assertFalse(any(a.startswith("--max") or a.startswith("--chunk") or a == "--runs-dir" for a in cmd))

    def test_page_has_tabs_and_scripts_do_not_build_html_from_data(self):
        html = self.c.get(f"/paper/{CK}").get_data(as_text=True)
        for s in ('id="tabTranslate"', 'role="tablist"', 'data-mode="pair"', 'data-mode="ko"', 'id="trGen"'):
            self.assertIn(s, html)
        js = (STATIC / "js" / "translate.js").read_text("utf-8")
        self.assertNotRegex(js, r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\.href\s*=|createElement\(\"a\"\)")
        self.assertIn("textContent", js)
        self.assertNotRegex(js, r"https?://")                     # 바깥 주소를 부르지 않는다
        self.assertEqual(self.c.get("/static/js/translate.js").status_code, 200)


if __name__ == "__main__":
    unittest.main()
