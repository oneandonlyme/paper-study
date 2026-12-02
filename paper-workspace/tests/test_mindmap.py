"""마인드맵 탭 시험: 트리·Canvas 내보내기 경로(paper_run mindmap·mindmap-export 하위 프로세스만), run 확인,
출력 형식 확인, 요청 경계(머리글·Origin·Host)·LAN 로그인, 화면 스크립트가 HTML을 만들지 않는지. paper_run은 임시 폴더의 가짜
스크립트다(진짜 paper-pipeline·Vault를 건드리지 않는다). 크기별 화면·노드 그리기는 test_layout(헤드리스 Chrome)."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

import helpers
from app import lan as lanmod
from app import mindmap
from app.jobs import JobError
from app.server import create_app

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"
CK, RID = "sample2007how", "20261125-201427-sample2007how-explain"
EVIL = '<img src=x onerror="window.__xss=1"><script>window.__xss=2</script>'

# 가짜 paper_run: 부른 인자를 calls.jsonl에 남기고, MODE 파일에 따라 정상·거절·깨진 출력을 낸다.
FAKE = r'''
import json, sys
from pathlib import Path
here = Path(__file__).resolve().parent
with open(here / "calls.jsonl", "a", encoding="utf-8") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
mode = (here / "MODE").read_text().strip() if (here / "MODE").exists() else "ok"
cmd, rid = sys.argv[1], sys.argv[2]
ck = rid.split("-", 2)[2].rsplit("-explain", 1)[0]
if mode == "refused":
    print(json.dumps({"action": "refused", "run_id": rid, "error": "점검을 통과한 run이 아니다"})); sys.exit(2)
if mode == "toolarge":
    print(json.dumps({"action": "refused", "code": "too_large", "run_id": rid,
                      "error": "노트가 너무 커서 마인드맵을 만들지 않음: 노드가 1,500개를 넘는다"})); sys.exit(2)
if mode == "failed":
    print(json.dumps({"action": "failed", "run_id": rid, "error": "OSError: [Errno 28] 쓰다가 실패했다"})); sys.exit(2)
if mode == "garbage":
    print("Traceback: boom", file=sys.stderr); sys.exit(1)
if cmd == "mindmap":
    leaf = {"id": "s1.1", "kind": "leaf", "label": EVIL, "text": EVIL, "tag": "fact", "tags": ["[사실-p.1]"], "pages": [1]}
    tree = {"format": "paper-mindmap/1" if mode != "badformat" else "x", "citekey": ck,
            "run_id": rid if mode != "otherrun" else "20991231-000000-x-explain", "title": "T",
            "root": {"id": "root", "kind": "root", "label": "T", "text": "T", "children": [
                {"id": "s1", "kind": "section", "label": "1. 기본정보", "text": "1. 기본정보", "side": "right",
                 "children": [leaf]}]}, "stats": {"leaves": 1}}
    print(json.dumps(tree, ensure_ascii=False, indent=2))
else:
    print(json.dumps({"action": "exported", "run_id": rid, "path": f"/vault/{ck}-mindmap.canvas", "sha256": "0" * 64,
                      "reason": "새 파일"}))
'''.replace("EVIL", json.dumps(EVIL))


class MindmapApiTest(unittest.TestCase):
    LAN_IP, PORT = "192.168.50.21", 8799

    def setUp(self):
        self.env = helpers.Env()
        self.addCleanup(self.env.cleanup)
        self.env.add_pdf(CK)
        self.env.add_run(RID, CK)
        self.env.add_run("20261125-000000-sample2007how-explain", CK, status="failed", note=False)
        scripts = self.env.pipeline / "scripts"
        scripts.mkdir(parents=True)
        (scripts / "paper_run.py").write_text(FAKE, encoding="utf-8")
        self.scripts = scripts
        self.settings = self.env.settings(pipeline_python=Path(sys.executable))

    def calls(self):
        p = self.scripts / "calls.jsonl"
        return [json.loads(x) for x in p.read_text("utf-8").splitlines()] if p.exists() else []

    def mode(self, m):
        (self.scripts / "MODE").write_text(m, encoding="utf-8")

    def client(self, lan=None):
        return create_app(self.settings, lan=lan).test_client()

    def post(self, c, path, headers=None, base="http://127.0.0.1:8765"):
        h = {"X-Paper-Workspace": "1", "Origin": base} if headers is None else headers
        return c.post(path, headers=h, base_url=base, json={})

    def test_tree_and_export_call_only_paper_run_subcommands(self):
        c = self.client()
        r = c.get(f"/api/mindmap/{RID}", base_url="http://127.0.0.1:8765")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.mimetype, "application/json")
        self.assertIn("default-src 'self'", r.headers["Content-Security-Policy"])
        tree = r.get_json()
        self.assertEqual(tree["root"]["children"][0]["children"][0]["text"], EVIL)   # 글 그대로(화면이 textContent로)
        r = self.post(c, f"/api/runs/{RID}/mindmap-export")
        self.assertEqual((r.status_code, r.get_json()["action"]), (200, "exported"))
        self.assertEqual(self.calls(), [["mindmap", RID], ["mindmap-export", RID]])

    def test_unknown_failed_or_demo_runs_are_not_passed_to_paper_run(self):
        c = self.client()
        self.assertEqual(c.get("/api/mindmap/20991231-000000-none-explain", base_url="http://127.0.0.1:8765").status_code,
                         404)
        self.assertEqual(c.get("/api/mindmap/20261125-000000-sample2007how-explain",
                               base_url="http://127.0.0.1:8765").status_code, 409)
        self.assertEqual(self.post(c, "/api/runs/..%2F..%2Fetc/mindmap-export").status_code, 404)
        demo = helpers.Env()
        self.addCleanup(demo.cleanup)
        demo.add_run("20261125-000000-demo2026math-explain", "demo2026math")
        s = self.env.settings(pipeline_python=Path(sys.executable),
                              sources=(self.settings.main_source, helpers.Source("demo", demo.runs, demo.out)))
        with self.assertRaises(JobError) as cm:
            mindmap.tree(s, "20261125-000000-demo2026math-explain")
        self.assertEqual(cm.exception.status, 404)
        self.assertEqual(self.calls(), [])

    def test_refused_garbage_bad_format_and_other_run_outputs(self):
        c = self.client()
        cases = {"refused": (409, "점검을 통과한 run이 아니다"), "failed": (500, "쓰다가 실패했다"), "garbage": (500, "JSON이 아닙니다"),
                 "badformat": (500, "형식이 아닙니다"), "otherrun": (500, "요청과 다릅니다")}
        for m, (code, msg) in cases.items():
            with self.subTest(mode=m):
                self.mode(m)
                r = c.get(f"/api/mindmap/{RID}", base_url="http://127.0.0.1:8765")
                self.assertEqual(r.status_code, code)
                self.assertIn(msg, r.get_json()["error"])
        self.mode("refused")
        r = self.post(c, f"/api/runs/{RID}/mindmap-export")
        self.assertEqual(r.status_code, 409)
        self.assertIn("내보내지 않았습니다", r.get_json()["error"])

    def test_too_large_note_is_shown_and_limit_cannot_be_raised_by_request(self):
        """회귀: 상한을 넘은 노트는 "노트가 너무 커서 마인드맵을 만들지 않음"(422), 요청 값은 명령에 닿지 않는다."""
        self.mode("toolarge")
        c = self.client()
        r = c.get(f"/api/mindmap/{RID}?max_nodes=999999&MAX_NOTE_BYTES=9", base_url="http://127.0.0.1:8765")
        self.assertEqual(r.status_code, 422)
        self.assertTrue(r.get_json()["error"].startswith("노트가 너무 커서 마인드맵을 만들지 않음"), r.get_json())
        h = {"X-Paper-Workspace": "1", "Origin": "http://127.0.0.1:8765"}
        r = c.post(f"/api/runs/{RID}/mindmap-export?max_nodes=999999", headers=h, base_url="http://127.0.0.1:8765",
                   json={"max_nodes": 999999, "max_note_bytes": 10 ** 9})
        self.assertEqual(r.status_code, 422)
        self.assertIn("노트가 너무 커서", r.get_json()["error"])
        self.assertEqual(self.calls(), [["mindmap", RID], ["mindmap-export", RID]])   # run-id 말고는 넘기지 않는다

    def test_busy_gate_answers_503_instead_of_waiting_forever(self):
        """회귀: 다른 마인드맵 명령이 오래 돌면 기다림에 상한을 두고 503."""
        old = mindmap.GATE_WAIT
        mindmap.GATE_WAIT = 0.05
        self.addCleanup(setattr, mindmap, "GATE_WAIT", old)
        with mindmap._gate:
            with self.assertRaises(JobError) as cm:
                mindmap.tree(self.settings, RID)
        self.assertEqual(cm.exception.status, 503)
        self.assertEqual(self.calls(), [])

    def test_export_timeout_says_file_may_exist(self):
        """회귀(silent-failure 검토): 내보내기 시간 초과면 파일이 이미 써졌을 수 있다고 알린다(다시 누르면 같은 내용은 건너뜀)."""
        def slow(*a, **kw):
            raise subprocess.TimeoutExpired(a[0], kw.get("timeout"))
        with self.assertRaises(JobError) as cm:
            mindmap.export_canvas(self.settings, RID, runner=slow)
        self.assertEqual(cm.exception.status, 504)
        self.assertIn("이미 써졌을 수", str(cm.exception))
        with self.assertRaises(JobError) as cm:
            mindmap.tree(self.settings, RID, runner=slow)
        self.assertEqual(cm.exception.status, 504)

    def test_request_boundary_header_origin_host(self):
        c = self.client()
        path = f"/api/runs/{RID}/mindmap-export"
        self.assertEqual(self.post(c, path, headers={}).status_code, 403)
        self.assertEqual(self.post(c, path, headers={"X-Paper-Workspace": "1", "Origin": "http://evil.example"})
                         .status_code, 403)
        self.assertEqual(self.post(c, path, base="http://evil.example:8765").status_code, 403)
        self.assertEqual(c.get(f"/api/mindmap/{RID}", base_url="http://evil.example:8765").status_code, 403)
        self.assertEqual(self.calls(), [])

    def test_lan_requires_login_then_keeps_origin_check(self):
        from test_lan import PW, make_gate
        gate, _ = make_gate(lanmod.lan_dir(self.settings), ip=self.LAN_IP, port=self.PORT)
        c = self.client(lan=gate)
        base = f"http://{self.LAN_IP}:{self.PORT}"
        c.environ_base.update({"REMOTE_ADDR": "192.168.50.10", "paper_ws.listener": "lan"})
        self.assertEqual(c.get(f"/api/mindmap/{RID}", base_url=base).status_code, 401)
        self.assertEqual(self.post(c, f"/api/runs/{RID}/mindmap-export", base=base).status_code, 401)
        self.assertEqual(self.calls(), [])
        r = c.post("/api/login", json={"password": PW}, base_url=base,
                   headers={"X-Paper-Workspace": "1", "Origin": base})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(c.get(f"/api/mindmap/{RID}", base_url=base).status_code, 200)
        r = self.post(c, f"/api/runs/{RID}/mindmap-export",
                      headers={"X-Paper-Workspace": "1", "Origin": "http://127.0.0.1:8765"}, base=base)
        self.assertEqual(r.status_code, 403)                                  # 로그인 뒤에도 출처 검사
        self.assertEqual(self.calls(), [["mindmap", RID]])
        log = [json.loads(x) for x in gate.log.path.read_text("utf-8").splitlines()]
        self.assertTrue(any(e["path"].startswith("/api/mindmap") and e["result"] == "login_required" for e in log))


class MindmapPageTest(unittest.TestCase):
    def test_page_has_mindmap_tab_and_script_never_builds_html(self):
        html = (STATIC / "paper.html").read_text("utf-8")
        for needle in ('id="tabMindmap"', 'data-tab="mindmap"', 'id="panelMindmap"', 'id="mmSvg"', 'id="mmExport"'):
            self.assertIn(needle, html)
        self.assertIn('import { initMindmap } from "./mindmap.js";', (STATIC / "js" / "paper.js").read_text("utf-8"))
        js = (STATIC / "js" / "mindmap.js").read_text("utf-8")
        code = js.replace('"http://www.w3.org/2000/svg"', "")                   # SVG 이름공간 글자만 빼고 본다
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function",
                    "setAttribute(\"on", ".href", "xlink", "createElement(\"a\")", "createElement(\"script\")",
                    "\"foreignObject\"", "DOMParser", "http://", "https://"):
            with self.subTest(bad=bad):
                self.assertNotIn(bad, code)
        self.assertIn("textContent", js)
        self.assertNotIn("<script", html.split("</body>")[0].split('id="panelMindmap"')[1].split("</section>")[0])


if __name__ == "__main__":
    unittest.main()
