"""번역을 읽으면 원본 PDF도 같은 쪽으로 넘어가는 동작과 "PDF 함께 넘기기" 단추를 헤드리스 Chrome으로 잰다.

실제 paper.html·paper.js·translate.js와 PDF.js 부품(vendor)을 쓰고, 서버 응답(논문 정보·번역 문단)과 PDF 파일만 모의한다(file:// 로컬 파일, 바깥 주소 없음).
Chrome이 없으면 건너뛴다. 기다림은 고정 시간이 아니라 상태(따라가기 타이머가 비었는가, 쪽 번호가 바뀌었는가)로 한다. 넓은 화면(1360)과 휴대폰(390)을 Chrome을 따로 띄워 본다
(file://의 localStorage는 같은 프로필의 화면끼리 공유하므로 크기마다 새 프로필).
시험 입력: PDF 6쪽, 번역은 3쪽이 빠졌고(p2-04는 2~3쪽에 걸침) 6쪽에 문단이 많다.
"""
import base64
import json
import re
import tempfile
import unittest
from pathlib import Path

from pdfgen import make_pdf
from test_layout import STATIC, find_chrome, run_outer, scene_module

WIDE, NARROW = (1360, 800), (390, 844)
VENDOR = STATIC / "vendor" / "pdfjs"

SCENE = r"""
const $ = (id) => document.getElementById(id);
const MODE = "__MODE__", PHONE = innerWidth <= 900, PROBE = location.search === "?probe";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const frames = (n = 2) => new Promise((r) => { const f = () => (n-- > 0 ? requestAnimationFrame(f) : r()); f(); });
const until = async (f, n = 400) => { for (let i = 0; i < n && !f(); i++) await sleep(25); return Boolean(f()); };
const CK = decodeURIComponent(location.pathname.replace(/^\/paper\//, ""));
await import("__PDFJS__"); await import("__VIEWER__");
const { pdfjsLib } = globalThis;
// paper.js가 정하는 부품 주소(/static/...)는 file://에서 없으므로 모의 주소로 바꾼다(PDF는 바이트로 연다)
Object.defineProperty(pdfjsLib.GlobalWorkerOptions, "workerSrc", { get: () => "__WORKER__", set: () => {}, configurable: true });
const bytes = Uint8Array.from(atob("__PDF__"), (c) => c.charCodeAt(0));
let gate = null;
if (MODE === "delayed" || MODE === "cancel") gate = (() => { let open; const p = new Promise((r) => { open = r; }); p.open = open; return p; })();
const realGet = pdfjsLib.getDocument;
pdfjsLib.getDocument = (o) => { const task = realGet({ data: bytes.slice(), standardFontDataUrl: "__FONTS__" }); return gate ? { promise: gate.then(() => task.promise) } : task; };

// 따라가기 타이머(translate.js의 followPage를 부르는 것)만 센다: 상태로 기다리려고
const watch = { made: 0, open: new Set() };
const setT = window.setTimeout.bind(window), clrT = window.clearTimeout.bind(window);
window.setTimeout = (f, d, ...a) => {
  if (typeof f !== "function" || !/followPage\(/.test(String(f))) return setT(f, d, ...a);
  watch.made++;
  const id = setT(() => { watch.open.delete(id); f(...a); }, d, ...a);
  watch.open.add(id);
  return id;
};
window.clearTimeout = (id) => { watch.open.delete(id); clrT(id); };

const rows = [];
const add = (page, n, pages) => rows.push({ id: `p${page}-${String(n).padStart(2, "0")}`, page, pages: pages || [page], kind: "text",
  src: `English source paragraph ${page}-${n}. `.repeat(10), ko: `한국어 번역 문단 ${page}-${n}입니다. `.repeat(10) });
for (const [page, count] of [[1, 4], [2, 4], [4, 4], [5, 4], [6, 10]]) for (let n = 1; n <= count; n++) add(page, n, page === 2 && n === 4 ? [2, 3] : null);   // 3쪽 번역 없음, p2-04는 다음 쪽으로 이어짐
const detail = { title: "T", citekey: CK, runs: [], default_run: null, pdf: null, pdf_available: MODE !== "nopdf", translations: [{ run_id: "r1", status: "passed", translation: true, created: "2026-12-01T00:00:00", source: "pipeline" }],
  default_translation: "r1", translate_source: "pipeline", jobs: [] };
const body = { run: { citekey: CK }, citekey: CK, title: "T", check: "passed", model: "m", created: "2026-12-01T00:00:00", pages: 6, chunks: 3, totals: {}, stats: {}, glossary: [], warnings: [], reading_order: {}, paragraphs: rows };
const json = (o) => new Response(JSON.stringify(o), { status: 200, headers: { "Content-Type": "application/json" } });
window.fetch = async (url) => {
  const u = String(url);
  if (u.includes("/api/papers/")) return json(detail);
  if (u.includes("/api/translations/")) return json(body);
  if (u.includes("/api/reading")) return json({ marks: {}, suggest: [], max_papers: 20 });
  return json({ jobs: [], runs: [], current: null, runner: true });
};
if (MODE !== "storage-off" && !PROBE) {
  localStorage.setItem("pw.pos." + CK, JSON.stringify({ tr: { id: "p4-02", r: 0.5 }, note: { id: "x", r: 0.1 } }));   // 읽던 번역 위치(4쪽). PDF는 1쪽으로 열린다
  localStorage.removeItem("pw.trFollow");
}
await import("__JS__paper.js");
await until(() => $("trDoc").querySelector(".tr-row"));
const sc = $("trScroll"), pdf = $("pdfScroll");
const rowEl = (id) => document.querySelector(`#trDoc .tr-row[data-id="${id}"]`);
const align = (id, extra = 2) => sc.scrollTop + rowEl(id).getBoundingClientRect().top - sc.getBoundingClientRect().top + extra;
const wheel = () => sc.dispatchEvent(new WheelEvent("wheel", { deltaY: 1, bubbles: true }));
// at: PDF 칸 맨 위에 걸친 쪽(PDF.js의 "가장 많이 보이는 쪽"인 pageNum은 쪽 높이·화면 폭에 따라 달라 쪽 중간에서는 믿지 않는다)
const topPage = () => [...pdf.querySelectorAll(".page")].filter((p) => p.offsetTop <= pdf.scrollTop).length;
const snap = (name) => ({ name, page: $("pageNum").value, at: String(topPage()), pageH: Math.round(pdf.querySelector(".page")?.getBoundingClientRect().height || 0), top: pdf.scrollTop, left: pdf.scrollLeft, zoom: $("zoomLabel").textContent, made: watch.made, open: watch.open.size, trTop: sc.scrollTop,
  view: $("split").dataset.view, follow: $("trFollow").getAttribute("aria-pressed"), label: $("trFollow").textContent, hidden: $("trFollow").hidden, stored: localStorage.getItem("pw.trFollow") });
// 사용자가 번역을 민다: 입력 → 스크롤 → 따라가기 타이머가 걸렸다가 끝날 때까지
async function userScroll(top) {
  const before = watch.made;
  wheel(); sc.scrollTop = top;
  await until(() => watch.made > before);
  await until(() => watch.open.size === 0);
  await frames();
}
// 사용자 입력 없는 스크롤(읽던 위치 복원·글자 크기·창 크기가 만드는 것): 타이머가 걸리지 않아야 한다
async function quietScroll(top) { const before = watch.made; sc.scrollTop = top; await frames(4); return watch.made === before; }
const visited = [];                                         // PDF 쪽 번호가 바뀐 기록(프레임마다 본다)
(function sample() { const v = $("pageNum").value; if (visited[visited.length - 1] !== v) visited.push(v); requestAnimationFrame(sample); })();
const resetVisited = () => { visited.length = 0; visited.push($("pageNum").value); };
const goPdf = async (n) => { $("pageNum").value = String(n); $("pageNum").dispatchEvent(new Event("change")); await until(() => $("pageNum").value === String(n)); };
const steps = [];
out.steps = steps;
out.mode = MODE;

if (PROBE) {
  await until(() => $("trFollow").textContent);
  out.probe = snap("probe");
} else if (MODE === "nopdf") {
  $("tabTranslate").click();
  await until(() => sc.scrollTop > 0);
  steps.push(snap("복원 직후"));
  await userScroll(align("p4-01"));
  steps.push(snap("PDF 없음에서 스크롤"));
  $("tabExplain").click(); wheel(); sc.dispatchEvent(new Event("scroll")); await frames(4);
  steps.push(snap("다른 탭"));
  out.msg = $("pdfMsg").textContent;
} else if (MODE === "delayed") {
  $("tabTranslate").click();
  await until(() => sc.scrollTop > 0);                      // 복원(PDF는 아직 열리는 중)
  await userScroll(align("p5-02"));
  steps.push(snap("열리는 중 스크롤"));
  resetVisited();
  gate.open();
  await until(() => $("pageCount").textContent === "/ 6");
  await until(() => $("pageNum").value === "5");
  await frames(4);
  steps.push(snap("열린 뒤"));
  out.visited = visited.slice();
} else if (MODE === "cancel") {
  $("tabTranslate").click();
  await until(() => sc.scrollTop > 0);
  await userScroll(align("p5-02"));
  $("trFollow").click();                                      // PDF가 열리기 전에 끈다: 기다리던 이동 취소
  resetVisited();
  gate.open();
  await until(() => $("pageCount").textContent === "/ 6");
  await frames(6);
  steps.push(snap("끄고 열림"));
  out.visited = visited.slice();
} else if (!PHONE) {
  await until(() => $("pageCount").textContent === "/ 6");
  out.reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  out.smooth = [getComputedStyle(pdf).scrollBehavior, getComputedStyle(sc).scrollBehavior, getComputedStyle(document.documentElement).scrollBehavior];
  steps.push(snap("열림"));
  $("tabTranslate").click();
  await until(() => sc.scrollTop > 0);                       // 읽던 위치 복원(4쪽)
  await frames(4);
  const saved = JSON.parse(localStorage.getItem("pw.pos." + CK));
  steps.push(Object.assign(snap("복원 직후"), { restored: sc.scrollTop > 0, savedTr: typeof saved.tr?.id === "string", savedNote: saved.note?.id === "x" }));
  out.initialButton = snap("단추 처음");
  await userScroll(sc.scrollTop + 30);                      // 열고 나서 처음 스크롤: 쪽이 다르면 그때 맞춘다
  steps.push(snap("첫 스크롤"));
  await userScroll(align("p1-03"));
  steps.push(snap("1쪽으로"));
  for (let i = 0; i < 3; i++) $("zoomIn").click();
  await goPdf(5);                                             // 직접 쪽 이동은 PDF.js가 가로 위치를 쪽 왼쪽 끝으로 되돌린다(지금과 같다)
  await frames(); pdf.scrollLeft = 40; await frames();
  steps.push(snap("확대·가로 위치"));
  steps.push(snap("PDF를 직접 5쪽으로"));
  await userScroll(align("p1-04"));
  steps.push(snap("같은 쪽 안(PDF 직접 이동 유지)"));
  await userScroll(align("p2-01"));
  steps.push(snap("2쪽으로"));
  await userScroll(align("p2-04"));
  steps.push(snap("2~3쪽에 걸친 문단"));
  await userScroll(align("p4-01"));
  steps.push(snap("3쪽이 빠진 번역에서 4쪽"));
  await userScroll(align("p5-01"));
  steps.push(snap("5쪽"));
  await goPdf(4); pdf.scrollTop += 200; pdf.scrollLeft = 40; await frames();
  steps.push(snap("PDF가 4쪽 중간(미리)"));
  await userScroll(align("p4-02"));
  steps.push(snap("PDF가 이미 그 쪽"));
  // 빠르게 여러 쪽: 멈춘 뒤 마지막 쪽으로 한 번
  const v0 = visited.length;
  for (const id of ["p2-01", "p5-01", "p6-02"]) { wheel(); sc.scrollTop = align(id); await frames(); }
  await until(() => watch.open.size === 0);
  await frames();
  out.burst = visited.slice(v0);
  steps.push(snap("빠르게 지나감"));
  // 글자 크기·창 크기가 만든 스크롤(사용자 입력 없음). 코드가 "사용자가 민 것"으로 치는 입력 뒤 0.8초가 지나야 이 시험이 뜻을 가진다
  await sleep(900);
  document.querySelector('#fontSize [data-fs="l"]').click();
  const quiet1 = await quietScroll(align("p4-01"));
  $("split").style.setProperty("--left", "70%");
  const quiet2 = await quietScroll(align("p2-01"));
  out.quiet = [quiet1, quiet2];
  steps.push(snap("글자·창 크기 스크롤"));
  $("split").style.removeProperty("--left");
  document.querySelector('#fontSize [data-fs="m"]').click();
  // 번역만
  $("trMode").querySelector('[data-mode="ko"]').click();
  await userScroll(align("p4-01"));
  steps.push(snap("번역만에서 4쪽"));
  $("trMode").querySelector('[data-mode="pair"]').click();
  // 글자 선택·초점
  const range = document.createRange(); range.selectNodeContents(rowEl("p5-02").querySelector(".tr-ko"));
  getSelection().removeAllRanges(); getSelection().addRange(range);
  const selText = getSelection().toString(), active = document.activeElement;
  await userScroll(align("p5-02"));
  const trBefore = sc.scrollTop; await frames(4);
  out.sel = { kept: getSelection().toString() === selText && selText.length > 0, active: document.activeElement === active, feedback: sc.scrollTop === trBefore };
  steps.push(snap("선택 중 5쪽"));
  // 다른 탭
  $("tabExplain").click(); wheel(); sc.dispatchEvent(new Event("scroll")); await until(() => watch.open.size === 0); await frames(2);
  steps.push(snap("해설 탭"));
  $("tabTranslate").click(); await until(() => sc.clientHeight > 0);
  // 쪽 칩·쪽 표시를 직접 누르면 그대로 움직인다
  document.querySelector('#trDoc button.tr-page[data-page="2"]').click();
  steps.push(snap("쪽 칩 누름"));
  $("next").click(); await until(() => $("pageNum").value === "3");
  steps.push(snap("다음 단추"));
  // ── 켜고 끄기 ──
  await userScroll(align("p5-01"));
  steps.push(snap("켠 채 5쪽"));
  $("trFollow").click();                                      // 끈다
  steps.push(snap("끔"));
  await userScroll(align("p2-01"));
  steps.push(snap("끈 채 2쪽으로 스크롤"));
  document.querySelector('#trDoc button.tr-page[data-page="2"]').click();
  steps.push(snap("끈 채 쪽 칩"));
  await goPdf(5);
  steps.push(snap("끈 채 PDF를 5쪽으로"));
  // 켜는 순간 지금 읽는 쪽(2쪽)으로 바로 한 번
  $("trFollow").click();
  steps.push(snap("다시 켬"));
  // 예약만 있고 끄면 취소: 5쪽으로 밀고 곧바로 끈다
  wheel(); sc.scrollTop = align("p5-01"); await until(() => watch.open.size > 0);
  const during = $("pageNum").value;
  $("trFollow").click();
  await sleep(400);                                           // 아무 일도 일어나지 않음을 보는 시험이라 타이머(200ms)보다 길게 본다
  out.cancel = { during, after: $("pageNum").value, open: watch.open.size };
  $("trFollow").click();                                      // 다시 켜 두면 5쪽으로 맞춘다
  steps.push(snap("취소 뒤 다시 켬"));
  out.scrollWidth = [document.documentElement.scrollWidth, innerWidth];
  // 새로고침 뒤에도 기억: 끈 값을 남기고 같은 저장소를 읽는 새 화면을 연다
  $("trFollow").click();
  steps.push(snap("끈 채로 마무리"));
  out.probe = await new Promise((res) => {
    addEventListener("message", (e) => { try { const d = JSON.parse(e.data); if (d.probe) res(d.probe); } catch { /* 다른 메시지 */ } });
    const f = document.createElement("iframe"); f.style.cssText = `width:${innerWidth}px;height:${innerHeight}px;border:0`; f.src = "page.html?probe"; document.body.append(f);
  });
  localStorage.setItem("pw.trFollow", "garbage");            // 이상한 값은 켜짐
  out.garbage = await new Promise((res) => {
    addEventListener("message", (e) => { try { const d = JSON.parse(e.data); if (d.probe && d.probe.stored === "garbage") res(d.probe); } catch { /* 다른 메시지 */ } });
    const f = document.createElement("iframe"); f.style.cssText = `width:${innerWidth}px;height:${innerHeight}px;border:0`; f.src = "page.html?probe"; document.body.append(f);
  });
} else {
  // ── 휴대폰: 본문(PDF)과 번역이 따로 보인다 ──
  await import("__JS__more.js");
  await until(() => $("pageCount").textContent === "/ 6");
  $("tabTranslate").click();
  await until(() => sc.scrollTop > 0);
  const sw = (v) => document.querySelector(`#viewSwitch [data-view="${v}"]`).click();
  const goPdfView = async () => { sw("pdf"); await until(() => $("split").dataset.view === "pdf"); await frames(); };
  const goNoteView = async () => { sw("note"); await until(() => $("split").dataset.view === "note"); await frames(); };
  out.top = [Math.round(sc.getBoundingClientRect().top), innerHeight];
  steps.push(snap("복원 직후"));
  await userScroll(align("p4-01"));
  steps.push(snap("번역을 읽는 중(PDF는 그대로)"));
  await goPdfView();
  await until(() => topPage() === 4);
  await frames(3);
  steps.push(snap("본문으로 바꿈"));
  pdf.scrollTop += 80; await frames();                        // 4쪽 안쪽으로 조금(쪽 맨 위가 아닌 자리). 쪽 번호 칸은 폭에 따라 5쪽으로 바뀔 수 있어 at(맨 위에 걸친 쪽)과 세로 위치로 본다
  steps.push(snap("PDF 4쪽 아래쪽"));
  await goNoteView();
  await userScroll(align("p4-03"));
  await goPdfView();
  await frames(4);
  steps.push(snap("같은 쪽에서 다시 본문"));
  pdf.scrollTop = 0; await frames();                          // PDF.js의 "지금 쪽"이 5쪽이 아닌 자리에서 시작(좁은 화면은 4쪽 안쪽에서도 5쪽으로 보여 이미 그 쪽으로 쳐 움직이지 않는다)
  await goNoteView();
  await userScroll(align("p5-01"));
  await goPdfView();
  await until(() => topPage() === 5);
  steps.push(snap("다음 쪽에서 본문"));
  // 끄면 본문으로 바꿔도 따라가지 않는다. 켜면 다음에 본문으로 바꿀 때 맞춘다
  await goNoteView();
  $("moreBtn").click();
  await until(() => !$("moreBox").hidden);
  const inBox = $("moreBox").contains($("trFollow")), r = $("trFollow").getBoundingClientRect();
  out.box = { inBox, visible: r.width > 0 && r.height > 0, inside: r.left >= 0 && r.right <= innerWidth, w: document.documentElement.scrollWidth };
  $("trFollow").click();
  $("moreBtn").click();
  await userScroll(align("p2-01"));
  await goPdfView(); await frames(4);
  steps.push(snap("끈 채 본문으로"));
  await goNoteView();
  $("moreBtn").click(); await until(() => !$("moreBox").hidden);
  $("trFollow").click();
  $("moreBtn").click();
  await goPdfView();
  await until(() => topPage() === 2);
  steps.push(snap("켜고 본문으로"));
  out.scrollWidth = [document.documentElement.scrollWidth, innerWidth];
}
"""


def run(chrome, mode, size, *extra):
    tmp = tempfile.TemporaryDirectory(prefix="pw-follow-", ignore_cleanup_errors=True)
    t = Path(tmp.name)
    try:
        pdf = make_pdf([[f"Sample page {n + 1}"] for n in range(6)])
        page = re.sub(r"<script\b[^>]*>.*?</script>\s*", "", (STATIC / "paper.html").read_text("utf-8"), flags=re.S).replace('"/static/', f'"{STATIC.as_uri()}/')
        scene = (SCENE.replace("__MODE__", mode).replace("__PDF__", base64.b64encode(pdf).decode()).replace("__JS__", (STATIC / "js").as_uri() + "/")
                 .replace("__PDFJS__", (VENDOR / "build" / "pdf.min.mjs").as_uri()).replace("__VIEWER__", (VENDOR / "web" / "pdf_viewer.mjs").as_uri())
                 .replace("__WORKER__", (VENDOR / "build" / "pdf.worker.min.mjs").as_uri()).replace("__FONTS__", (VENDOR / "standard_fonts").as_uri() + "/"))
        (t / "page.html").write_text(page.replace("</body>", scene_module(scene) + "</body>"), "utf-8")
        res = run_outer(chrome, t, ("--allow-file-access-from-files", *extra), sizes=[size], timeout=240)
    finally:
        tmp.cleanup()
    r = res.get(f"{size[0]}x{size[1]}")
    assert r is not None, "화면 시험 결과가 오지 않았다"
    assert "error" not in r, r.get("error")
    return r


@unittest.skipUnless(find_chrome(), "Chrome 없음")
class FollowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        chrome = find_chrome()
        cls.wide = run(chrome, "main", WIDE, "--force-prefers-reduced-motion")
        cls.phone = run(chrome, "main", NARROW)
        cls.delayed = run(chrome, "delayed", WIDE)
        cls.cancel = run(chrome, "cancel", WIDE)
        cls.nopdf = run(chrome, "nopdf", WIDE)

    @staticmethod
    def by(r):
        return {s["name"]: s for s in r["steps"]}

    # ── 넓은 화면 ──
    def test_follows_only_when_the_page_changes_and_keeps_the_users_own_pdf_place(self):
        s = self.by(self.wide)
        self.assertEqual(s["열림"]["page"], "1")
        self.assertTrue(s["복원 직후"]["restored"])
        self.assertEqual((s["복원 직후"]["page"], s["복원 직후"]["made"]), ("1", 0), "읽던 위치 복원이 만든 스크롤로 PDF가 끌려가면 안 된다")
        self.assertTrue(s["복원 직후"]["savedTr"] and s["복원 직후"]["savedNote"], "번역 위치 기록이 해설 위치 기록을 덮어쓰지 않는다")
        self.assertEqual(s["첫 스크롤"]["page"], "4", "열고 나서 처음 스크롤할 때 쪽이 다르면 맞춘다")
        self.assertEqual(s["1쪽으로"]["page"], "1")
        self.assertEqual(s["PDF를 직접 5쪽으로"]["page"], "5")
        self.assertEqual((s["같은 쪽 안(PDF 직접 이동 유지)"]["page"], s["같은 쪽 안(PDF 직접 이동 유지)"]["top"]), ("5", s["PDF를 직접 5쪽으로"]["top"]), "같은 쪽 안에서는 PDF를 건드리지 않는다")
        self.assertEqual(s["2쪽으로"]["page"], "2")
        self.assertEqual(s["2~3쪽에 걸친 문단"]["page"], "2", "문단의 쪽은 시작 쪽")
        self.assertEqual(s["3쪽이 빠진 번역에서 4쪽"]["page"], "4")
        self.assertEqual(s["5쪽"]["page"], "5")
        self.assertEqual(s["PDF가 4쪽 중간(미리)"]["at"], "4")
        self.assertEqual((s["PDF가 이미 그 쪽"]["at"], s["PDF가 이미 그 쪽"]["top"]), ("4", s["PDF가 4쪽 중간(미리)"]["top"]), "이미 그 쪽이면 쪽 맨 위로 튀지 않는다")

    def test_fast_scrolling_goes_once_to_the_last_page_and_pdf_never_moves_the_translation(self):
        self.assertEqual(self.wide["burst"], ["6"], "여러 쪽을 지나가도 멈춘 뒤 마지막 쪽으로 한 번만")
        self.assertEqual(self.wide["sel"], {"kept": True, "active": True, "feedback": True}, "글자 선택·초점이 그대로이고 번역 스크롤이 되돌아가지 않는다")

    def test_pdf_scale_fit_and_horizontal_place_survive_following(self):
        s, base = self.by(self.wide), self.by(self.wide)["확대·가로 위치"]
        self.assertGreater(base["left"], 0)
        for name in ("PDF를 직접 5쪽으로", "2쪽으로", "3쪽이 빠진 번역에서 4쪽", "5쪽"):
            self.assertEqual((s[name]["zoom"], s[name]["left"]), (base["zoom"], base["left"]), name)
        mid = s["PDF가 4쪽 중간(미리)"]
        self.assertEqual(mid["left"], 40)
        self.assertEqual((s["빠르게 지나감"]["zoom"], s["빠르게 지나감"]["left"]), (mid["zoom"], mid["left"]), "여러 쪽을 건너뛰어도 가로 위치 그대로")

    def test_scrolls_without_user_input_never_move_the_pdf(self):
        self.assertEqual(self.wide["quiet"], [True, True])
        s = self.by(self.wide)
        self.assertEqual(s["글자·창 크기 스크롤"]["page"], s["빠르게 지나감"]["page"])

    def test_translation_only_mode_follows_too_and_other_tabs_do_not(self):
        s = self.by(self.wide)
        self.assertEqual(s["번역만에서 4쪽"]["page"], "4")
        self.assertEqual(s["선택 중 5쪽"]["page"], "5")
        self.assertEqual((s["해설 탭"]["page"], s["해설 탭"]["top"]), (s["선택 중 5쪽"]["page"], s["선택 중 5쪽"]["top"]))

    def test_direct_page_moves_still_work(self):
        s = self.by(self.wide)
        self.assertEqual(s["쪽 칩 누름"]["page"], "2")
        self.assertEqual(s["다음 단추"]["page"], "3")

    def test_no_smooth_scrolling_and_no_sideways_overflow(self):
        self.assertTrue(self.wide["reduced"])
        self.assertNotIn("smooth", self.wide["smooth"])
        self.assertLessEqual(self.wide["scrollWidth"][0], self.wide["scrollWidth"][1])
        self.assertLessEqual(self.phone["scrollWidth"][0], self.phone["scrollWidth"][1])

    # ── 켜고 끄기 ──
    def test_button_starts_on_looks_different_when_off_and_remembers(self):
        b, s = self.wide["initialButton"], self.by(self.wide)
        self.assertEqual((b["follow"], b["label"], b["hidden"], b["stored"]), ("true", "✓ PDF 함께 넘기기", False, None))
        self.assertEqual((s["끔"]["follow"], s["끔"]["label"], s["끔"]["stored"]), ("false", "PDF 함께 넘기기", "off"))
        self.assertEqual((self.wide["probe"]["follow"], self.wide["probe"]["stored"]), ("false", "off"), "새로 연 화면에서도 꺼진 채")
        self.assertEqual(self.wide["garbage"]["follow"], "true", "이상한 저장값은 켜짐")

    def test_off_means_no_follow_but_direct_moves_work_and_on_catches_up_at_once(self):
        s = self.by(self.wide)
        self.assertEqual((s["끈 채 2쪽으로 스크롤"]["page"], s["끈 채 2쪽으로 스크롤"]["top"]), (s["끔"]["page"], s["끔"]["top"]), "끄면 PDF 이동 0회")
        self.assertEqual(s["끈 채 쪽 칩"]["page"], "2", "끈 채로도 쪽 칩은 그대로")
        self.assertEqual((s["끈 채 PDF를 5쪽으로"]["page"], s["다시 켬"]["page"]), ("5", "2"), "켜면 지금 읽는 쪽으로 바로 한 번")
        self.assertEqual((self.wide["cancel"]["during"], self.wide["cancel"]["after"]), ("2", "2"), "끄는 순간 예약된 이동이 취소된다")
        self.assertEqual(self.wide["cancel"]["open"], 0)
        self.assertEqual(s["취소 뒤 다시 켬"]["page"], "5")

    def test_off_cancels_the_move_waiting_for_the_pdf_to_open(self):
        s = self.by(self.cancel)
        self.assertEqual(s["끄고 열림"]["page"], "1")
        self.assertEqual(self.cancel["visited"], ["1"], "끄면 열린 뒤에도 PDF가 움직이지 않는다")

    # ── 예외 상황 ──
    def test_pdf_still_opening_goes_once_to_the_last_page(self):
        s = self.by(self.delayed)
        self.assertEqual(s["열리는 중 스크롤"]["page"], "1")
        self.assertEqual(s["열린 뒤"]["page"], "5")
        self.assertEqual(self.delayed["visited"], ["1", "5"])

    def test_no_pdf_hides_the_button_and_raises_no_error(self):
        s = self.by(self.nopdf)
        self.assertTrue(s["복원 직후"]["hidden"])
        self.assertEqual(s["PDF 없음에서 스크롤"]["page"], "1")
        self.assertEqual(s["다른 탭"]["page"], "1")
        self.assertIn("PDF가 없습니다", self.nopdf["msg"])

    # ── 휴대폰 ──
    def test_phone_opens_the_translation_page_only_when_it_changed(self):
        s = self.by(self.phone)
        self.assertEqual(s["번역을 읽는 중(PDF는 그대로)"]["page"], "1", "PDF가 안 보이는 동안은 움직이지 않는다")
        self.assertEqual(s["본문으로 바꿈"]["at"], "4")
        mid = s["PDF 4쪽 아래쪽"]
        self.assertGreater(mid["top"], s["본문으로 바꿈"]["top"], "쪽 맨 위가 아닌 자리에서 시작한다")
        self.assertEqual((s["같은 쪽에서 다시 본문"]["at"], s["같은 쪽에서 다시 본문"]["top"]), ("4", mid["top"]), "쪽이 안 바뀌었으면 보던 세로 자리를 그대로(쪽 맨 위로 튀지 않는다)")
        self.assertEqual(s["다음 쪽에서 본문"]["at"], "5")

    def test_phone_button_is_in_the_more_menu_and_toggles(self):
        s = self.by(self.phone)
        self.assertLessEqual(self.phone["top"][0], self.phone["top"][1] * 0.2, "위 메뉴 높이 20% 이하")
        self.assertEqual(self.phone["box"]["inBox"], True)
        self.assertTrue(self.phone["box"]["visible"] and self.phone["box"]["inside"])
        self.assertEqual(s["끈 채 본문으로"]["at"], "5", "끄면 본문으로 바꿔도 따라가지 않는다")
        self.assertEqual(s["켜고 본문으로"]["at"], "2", "켜고 본문으로 바꾸면 맞춘다")


if __name__ == "__main__":
    unittest.main()
