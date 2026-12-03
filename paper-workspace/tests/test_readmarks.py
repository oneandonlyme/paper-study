"""'읽음' 표시 시험: 켜고 끄기와 날짜, 같은 값이면 쓰지 않음, 권한(폴더 0700·파일 0600), 동시 요청(스레드·다른 프로세스), 깨진 파일·
링크·폴더·큰 파일은 덮어쓰지 않음, 저장 실패 때 원본 그대로, 제안만 하고 켜지 않음, 요청 경계(머리글·Origin·Host·LAN 로그인)·GET은 쓰지 않음,
실제 목록 화면(list.js, 헤드리스 Chrome). 진짜 data·Vault는 쓰지 않는다."""
import json
import os
import re
import stat
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

import helpers
import test_jobcards
from app import lan as lanmod
from app import readmarks
from app.jobs import JobError
from app.readmarks import ReadMarks
from app.server import create_app
from test_layout import find_chrome
from test_reading import Base, CK, CK2

BASE = "http://127.0.0.1:8765"


class StoreTests(Base):
    def setUp(self):
        super().setUp()
        self.marks = ReadMarks(self.settings)
        self.file = self.env.data / "reading" / "read.json"

    def test_on_off_and_permissions(self):
        self.assertEqual(self.marks.load(), {})
        self.assertFalse(self.file.parent.exists())                                    # 읽기만으로 폴더를 만들지 않는다
        a = self.marks.set(CK, True)
        self.assertRegex(a["at"], r"^20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d$")
        self.assertEqual(ReadMarks(self.settings).load(), {CK: {"read": True, "at": a["at"]}})
        before = self.file.stat().st_mtime_ns
        with mock.patch.object(readmarks, "now_iso", return_value="2099-01-01T00:00:00"):
            self.assertEqual(self.marks.set(CK, True), a)                               # 같은 값이면 날짜를 바꾸지 않는다
            self.assertEqual(self.file.stat().st_mtime_ns, before)
            self.assertEqual(self.marks.set(CK, False), {"read": False, "at": "2099-01-01T00:00:00"})
        self.marks.set(CK2, True)
        self.assertEqual({k: v["read"] for k, v in self.marks.load().items()}, {CK: False, CK2: True})
        helpers.assert_mode(self, self.file, 0o600)
        helpers.assert_mode(self, self.file.parent, 0o700)
        self.assertEqual({p.name for p in self.file.parent.iterdir()}, {"read.json", "write.lock"})
        for bad in (1, "true", None):
            with self.assertRaises(JobError):
                self.marks.set(CK, bad)

    def test_loose_folder_is_tightened(self):
        self.file.parent.mkdir(mode=0o755)
        self.marks.set(CK, True)
        helpers.assert_mode(self, self.file.parent, 0o700)

    def test_threads_do_not_lose_marks(self):
        cks = [f"paper2026n{k}" for k in range(24)]
        ts = [threading.Thread(target=ReadMarks(self.settings).set, args=(ck, True)) for ck in cks]
        for t in ts:
            t.start()
        for t in ts:
            t.join(20)
        self.assertEqual(set(self.marks.load()), set(cks))

    def test_processes_do_not_lose_marks(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[1] + '/tests')\nimport helpers\n"   # 시험처럼 임시 폴더를 허용(Windows)
                "from pathlib import Path\nfrom app.config import Settings\nfrom app.readmarks import ReadMarks\n"
                "d = Path(sys.argv[2])\nm = ReadMarks(Settings(workspace=d, pipeline_root=d, pipeline_python=d, papers_dir=d, data_dir=d))\n"
                "[m.set(f'{sys.argv[3]}2026n{k}', True) for k in range(10)]")
        ps = [subprocess.Popen([sys.executable, "-B", "-c", code, str(helpers.PROJECT), str(self.env.data), w], stderr=subprocess.PIPE) for w in ("aa", "bb", "cc")]
        for p in ps:
            err = p.communicate(timeout=60)[1]
            self.assertEqual(p.returncode, 0, err)
        self.assertEqual(len(self.marks.load()), 30)

    def test_busy_lock_is_503(self):
        self.marks.set(CK, True)
        with mock.patch.object(readmarks, "LOCK_WAIT", 0.1), mock.patch.object(readmarks.paper_os, "lock", side_effect=BlockingIOError):
            with self.assertRaises(JobError) as cm:
                self.marks.set(CK2, True)
        self.assertEqual(cm.exception.status, 503)
        self.marks.set(CK2, True)                                                       # 잠금이 남지 않는다

    def test_broken_files_are_never_overwritten(self):
        self.file.parent.mkdir()
        good = {"format": readmarks.FORMAT, "papers": {CK: {"read": True, "at": "2026-12-01T00:00:00"}}}
        for raw in (b"", b"{", b"[]", b"\xff\xfe", b"[" * 100_000, json.dumps(good | {"format": "x"}).encode(), json.dumps(good | {"papers": []}).encode(),
                    json.dumps(good | {"papers": {CK: {"read": "yes", "at": "x"}}}).encode(), json.dumps(good | {"papers": {CK: {"read": True}}}).encode(),
                    b" " * (readmarks.MAX_BYTES + 1)):
            with self.subTest(raw=raw[:40]):
                self.file.write_bytes(raw)
                for call in (self.marks.load, lambda: self.marks.set(CK2, True)):
                    with self.assertRaises(JobError) as cm:
                        call()
                    self.assertEqual(cm.exception.status, 409)
                    self.assertNotIn(str(self.env.root), str(cm.exception))
                self.assertEqual(self.file.read_bytes(), raw)
        self.file.write_text(json.dumps(good), encoding="utf-8")                        # 고치면 다시 된다
        self.marks.set(CK2, True)
        self.assertEqual(set(self.marks.load()), {CK, CK2})

    def test_links_and_special_files_are_refused(self):
        outside = self.env.root / "outside.json"
        outside.write_text(json.dumps({"format": readmarks.FORMAT, "papers": {}}), encoding="utf-8")
        want = outside.read_bytes()
        self.file.parent.mkdir()
        for make in (lambda: self.file.symlink_to(outside), lambda: self.file.symlink_to(self.env.root / "gone"), lambda: self.file.mkdir(), *([lambda: os.mkfifo(self.file)] if hasattr(os, "mkfifo") else [])):
            make()
            with self.subTest(kind=stat.filemode(self.file.lstat().st_mode)):
                with self.assertRaises(JobError):
                    self.marks.set(CK, True)
                self.assertEqual(outside.read_bytes(), want)
            self.file.rmdir() if self.file.is_dir() and not self.file.is_symlink() else self.file.unlink()
        for name in ("read.json.tmp", "write.lock"):
            p = self.file.parent / name
            p.unlink(missing_ok=True)
            p.symlink_to(outside)
            with self.subTest(name=name), self.assertRaises(JobError):
                self.marks.set(CK, True)
            self.assertEqual(outside.read_bytes(), want)
            p.unlink()
        for p in self.file.parent.iterdir():
            p.unlink()
        self.file.parent.rmdir()
        self.file.parent.symlink_to(self.env.root, target_is_directory=True)
        for call in (self.marks.load, lambda: self.marks.set(CK, True)):
            with self.assertRaises(JobError):
                call()
        self.assertFalse((self.env.root / "read.json").exists())

    def test_leftover_temp_hard_link_keeps_the_original(self):
        self.marks.set(CK, True)
        other = self.env.root / "kept.json"
        os.link(self.file, other)
        os.link(self.file, self.file.with_suffix(".json.tmp"))
        want = other.read_bytes()
        self.marks.set(CK2, True)
        self.assertEqual(other.read_bytes(), want)
        self.assertEqual(set(self.marks.load()), {CK, CK2})

    def test_failed_write_keeps_the_file(self):
        self.marks.set(CK, True)
        want = self.file.read_bytes()
        with mock.patch.object(readmarks.paper_os, "replace", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(JobError) as cm:
                self.marks.set(CK2, True)
        self.assertEqual(cm.exception.status, 500)
        self.assertEqual(self.file.read_bytes(), want)
        self.assertFalse(self.file.with_suffix(".json.tmp").exists())
        self.marks.set(CK2, True)


class ApiTests(Base):
    LAN_IP, PORT = "192.168.50.21", 8799

    def app(self, lan=None):
        return create_app(self.settings, None, lan=lan)

    def post(self, c, path, data, headers=None, base=BASE):
        return c.post(path, base_url=base, json=data, headers={"X-Paper-Workspace": "1", "Origin": base} if headers is None else headers)

    def test_suggestion_only_and_off_is_not_suggested_again(self):
        self.memo(memo="내 메모")
        self.session(CK2)
        c = self.app().test_client()
        d = c.get("/api/reading", base_url=BASE).get_json()
        self.assertEqual((d["marks"], d["suggest"], d["problem"], d["vault"]["state"]), ({}, sorted([CK, CK2]), None, "ok"))
        self.assertFalse((self.env.data / "reading").exists())                          # 제안만 하고 켜지 않는다(GET은 쓰지 않음)
        r = self.post(c, f"/api/reading/papers/{CK}", {"read": True})
        self.assertEqual((r.status_code, r.get_json()["read"]), (200, True))
        self.assertEqual(self.post(c, f"/api/reading/papers/{CK2}", {"read": False}).status_code, 200)
        d = c.get("/api/reading", base_url=BASE).get_json()
        self.assertEqual((d["marks"][CK]["read"], d["marks"][CK2]["read"], d["suggest"]), (True, False, []))
        for ck, body, code in (("missing2026x", {"read": True}, 404), ("..", {"read": True}, 404), (CK, {"read": "x"}, 400), (CK, {}, 400), (CK, {"read": True, "pad": "가" * 3000}, 413)):
            with self.subTest(ck=ck, body=str(body)[:30]):
                self.assertEqual(self.post(c, f"/api/reading/papers/{ck}", body).status_code, code)
        self.assertNotIn(str(self.env.root), json.dumps(d, ensure_ascii=False))

    def test_broken_file_is_shown_not_replaced(self):
        c = self.app().test_client()
        f = self.env.data / "reading" / "read.json"
        f.parent.mkdir()
        f.write_text("{broken", encoding="utf-8")
        d = c.get("/api/reading", base_url=BASE).get_json()
        self.assertIn("덮어쓰지 않았습니다", d["problem"])
        self.assertEqual((d["marks"], d["suggest"]), ({}, []))
        self.assertEqual(self.post(c, f"/api/reading/papers/{CK}", {"read": True}).status_code, 409)
        self.assertEqual(f.read_text(), "{broken")

    def test_request_boundaries(self):
        c = self.app().test_client()
        url = f"/api/reading/papers/{CK}"
        self.assertEqual(self.post(c, url, {"read": True}, headers={}).status_code, 403)
        self.assertEqual(self.post(c, url, {"read": True}, headers={"X-Paper-Workspace": "1", "Origin": "http://evil.example"}).status_code, 403)
        self.assertEqual(self.post(c, url, {"read": True}, base="http://evil.example:8765").status_code, 403)
        self.assertEqual(c.get("/api/reading", base_url="http://evil.example:8765").status_code, 403)
        self.assertEqual(c.get(url, base_url=BASE).status_code, 405)
        self.assertFalse((self.env.data / "reading").exists())

    def test_lan_needs_login(self):
        from test_lan import PW, make_gate
        self.memo(memo="내 메모")
        gate, _ = make_gate(lanmod.lan_dir(self.settings), ip=self.LAN_IP, port=self.PORT)
        base = f"http://{self.LAN_IP}:{self.PORT}"
        c = self.app(lan=gate).test_client()
        c.environ_base.update({"REMOTE_ADDR": "192.168.50.10", "paper_ws.listener": "lan"})
        self.assertEqual(c.get("/api/reading", base_url=base).status_code, 401)
        self.assertEqual(self.post(c, f"/api/reading/papers/{CK}", {"read": True}, base=base).status_code, 401)
        self.assertFalse((self.env.data / "reading").exists())
        self.assertEqual(self.post(c, "/api/login", {"password": PW}, base=base).status_code, 200)
        self.assertEqual(c.get("/api/reading", base_url=base).get_json()["suggest"], [CK])
        self.assertEqual(self.post(c, f"/api/reading/papers/{CK}", {"read": True}, base=base).status_code, 200)


LIST = r"""
  const posts = [], listFetch = window.fetch;
  api.papers.papers = [paper("alpha2025"), paper("beta2024"), paper("gamma2023", { pdf: false }), paper(EVIL, { title: `<b>${EVIL}</b>` })];
  api.reading = { marks: { beta2024: { read: true, at: "2026-11-30T09:00:00" } }, problem: null, suggest: ["alpha2025", EVIL] };
  let failPost = null;
  window.fetch = async (url, opt) => {
    if (opt?.method !== "POST") return listFetch(url);
    posts.push([url, opt.headers["X-Paper-Workspace"], JSON.parse(opt.body)]);
    if (failPost) return new Response(JSON.stringify({ error: failPost }), { status: 409 });
    return new Response(JSON.stringify({ citekey: "x", read: JSON.parse(opt.body).read, at: "2026-12-01T10:00:00" }), { status: 200 });
  };
  await import("__MODULE__");
  await sleep(300);
  const cell = (ck) => { const r = row(ck)?.querySelector(".p-read"); if (!r) return null; const b = r.querySelector("button");
    return [text(b), b.getAttribute("aria-pressed"), b.getAttribute("aria-label"), r.querySelector(".p-suggest") ? text(r.querySelector(".p-suggest")) : null]; };
  const shown = () => all($("rows"), "tr[data-ck]").map((r) => r.dataset.ck);
  const scope = (s) => document.querySelector(`#scope [data-scope="${s}"]`).click();
  out.first = { alpha: cell("alpha2025"), beta: cell("beta2024"), evil: cell(EVIL), posts: posts.length };
  scope("read"); out.only = shown();
  scope("all"); out.all = shown();
  row("alpha2025").querySelector("[data-read]").focus();
  row("alpha2025").querySelector("[data-read]").click();
  await sleep(200);
  out.on = { alpha: cell("alpha2025"), focus: focusKey(), posts: posts.slice() };
  row("beta2024").querySelector("[data-read]").click();
  await sleep(200);
  out.off = { beta: cell("beta2024"), post: posts.at(-1) };
  failPost = "읽음 기록을 읽을 수 없어 저장하지 않았습니다"; row("gamma2023").querySelector("[data-read]").click();
  await sleep(200);
  out.failed = { gamma: cell("gamma2023"), note: text($("readNote")) };
  scope("read"); out.only2 = shown();
  out.tap = all(document, "#rows [data-read], #scope button").filter((e) => e.checkVisibility()).map((e) => Math.round(e.getBoundingClientRect().height));
  out.safe = { xss: window.__xss === undefined, img: all(document, "#rows img, #rows b").length, other: api.other };
  out.width = document.documentElement.scrollWidth; out.wrap = document.querySelector(".table-wrap").scrollWidth - document.querySelector(".table-wrap").clientWidth;
"""
PROBLEM = r"""
  api.papers.papers = [paper("alpha2025")];
  api.reading = { marks: {}, problem: "읽음 기록을 읽을 수 없어", suggest: [] };
  await import("__MODULE__");
  await sleep(300);
  out.note = text($("readNote")); out.seen = $("readNote").checkVisibility(); out.buttons = all($("rows"), "[data-read]").length;
"""


@unittest.skipUnless(find_chrome(), "Chrome 없음")
class ListScreenTests(unittest.TestCase):
    SIZES = [(360, 640), (768, 1024), (1440, 900)]

    def test_toggle_suggest_and_scope(self):
        for size in self.SIZES:
            r = next(iter(test_jobcards.run_scene(LIST, [size]).values()))
            with self.subTest(size=size):
                self.assertNotIn("error", r, r.get("error"))
                ask = "내 기록이 있습니다. 읽음으로 표시할까요?"
                self.assertEqual(r["first"]["alpha"], ["읽음으로 표시", "false", "읽음으로 표시: alpha2025", ask])
                self.assertEqual(r["first"]["beta"], ["✓ 읽음 2026.11.30.", "true", "✓ 읽음 2026.11.30.: beta2024", None])
                self.assertEqual((r["first"]["evil"][1], r["first"]["posts"]), ("false", 0))   # 제안만 하고 저절로 켜지 않는다
                self.assertEqual(r["only"], ["beta2024"])
                self.assertEqual(len(r["all"]), 4)
                self.assertEqual(r["on"]["alpha"][:2] + r["on"]["alpha"][3:], ["✓ 읽음 2026.12.01.", "true", None])
                self.assertEqual(r["on"]["focus"], "r:alpha2025")                                # 키보드 초점 유지
                self.assertEqual(r["on"]["posts"], [["/api/reading/papers/alpha2025", "1", {"read": True}]])
                self.assertEqual((r["off"]["beta"][1], r["off"]["post"][2]), ("false", {"read": False}))
                self.assertEqual(r["failed"]["gamma"][1], "false")
                self.assertIn("저장하지 않았습니다", r["failed"]["note"])
                self.assertEqual(r["only2"], ["alpha2025"])
                if size[0] <= 900:
                    self.assertTrue(all(h >= 44 for h in r["tap"]), r["tap"])
                self.assertEqual(r["safe"], {"xss": True, "img": 0, "other": []})
                self.assertLessEqual(r["width"], size[0])
                self.assertEqual(r["wrap"], 0)

    def test_broken_record_hides_buttons_and_tells(self):
        r = next(iter(test_jobcards.run_scene(PROBLEM, [(390, 844)]).values()))
        self.assertNotIn("error", r, r.get("error"))
        self.assertEqual((r["note"], r["seen"], r["buttons"]), ("읽음 기록을 읽을 수 없어", True, 0))


class PaperViewTests(unittest.TestCase):
    def test_paper_view_has_the_same_toggle(self):
        html = (helpers.PROJECT / "app" / "static" / "paper.html").read_text("utf-8")
        js = (helpers.PROJECT / "app" / "static" / "js" / "paper.js").read_text("utf-8")
        self.assertIn('id="readBtn" data-more aria-pressed="false" hidden', html)
        body = js[js.index("async function setupRead"):js.index("// ── 시작 ──")]
        self.assertIn('postJSON(`/api/reading/papers/${encodeURIComponent(ck)}`', body)
        self.assertNotIn("innerHTML", body)
        self.assertEqual(len(re.findall(r"postJSON\(", body)), 1)                        # 누를 때만 쓴다
        self.assertLess(body.index("addEventListener"), body.index("postJSON("))


if __name__ == "__main__":
    unittest.main()
