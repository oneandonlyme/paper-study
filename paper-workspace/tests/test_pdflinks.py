"""PDF 화면의 링크 상자(LaTeX hyperref의 빨강·연두 테두리)가 글자와 같은 자리에 그려지는지 헤드리스 Chrome으로 잰다.

실제 paper.html·app.css와 PDF.js 부품(vendor)을 쓰고(paper.js는 빼고 같은 방식으로 뷰어를 세운다), 쪽의 네 모서리 근처에
링크가 있는 작은 PDF를 배율·창 크기·나누기 막대·늦게 그려지는 쪽마다 열어, 링크 상자가 PDF 주석 좌표(배율을 곱한 자리)와
2px 안에서 맞는지, 링크 글자(글자 층)의 가운데가 상자 안에 드는지 본다. 모두 file:// 로컬 파일이며 바깥 주소를 부르지 않는다.
Chrome이 없으면 건너뛴다. devicePixelRatio 1과 2는 Chrome을 따로 띄워 본다.
"""
import base64
import json
import re
import tempfile
import unittest
from pathlib import Path

from pdfgen import make_pdf
from test_layout import SIZES, STATIC, find_chrome, run_outer, scene_module

# 쪽(612x792) 위·아래·왼쪽·오른쪽·가운데에 링크: (x0, y0, x1, y1, 색, 글) — PDF 좌표(왼쪽 아래 원점)
RED, GREEN = (1, 0, 0), (0, 1, 0)
LINKS = [(72, 740, 112, 754, RED, "B10"), (480, 740, 520, 754, GREEN, "[19]"), (72, 380, 112, 394, RED, "F4"),
         (300, 380, 340, 394, GREEN, "[12]"), (480, 380, 520, 394, RED, "C4"), (72, 40, 112, 54, GREEN, "[18]"),
         (480, 40, 520, 54, RED, "B11")]
PAGES = 5
SIZES_VIEW = [s for s in SIZES if s != (597, 589)]                   # 휴대폰 세로·가로, 태블릿, 데스크톱

SCENE = r"""
  const bytes = Uint8Array.from(atob("__PDF__"), (c) => c.charCodeAt(0));
  const LINKS = __LINKS__, PAGES = __PAGES__;
  await import("__PDFJS__"); await import("__VIEWER__");
  const { pdfjsLib, pdfjsViewer } = globalThis, $ = (id) => document.getElementById(id);
  pdfjsLib.GlobalWorkerOptions.workerSrc = "__WORKER__";
  const eventBus = new pdfjsViewer.EventBus();
  const linkService = new pdfjsViewer.PDFLinkService({ eventBus });
  const viewer = new pdfjsViewer.PDFViewer({ container: $("pdfScroll"), viewer: $("viewer"), eventBus, linkService });
  linkService.setViewer(viewer);
  const ready = new Promise((r) => eventBus.on("pagesinit", r));
  const doc = await pdfjsLib.getDocument({ data: bytes, standardFontDataUrl: "__FONTS__" }).promise;
  viewer.setDocument(doc); linkService.setDocument(doc, null);
  await ready;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  // paper.js(setupViewer)와 같게: 칸 너비가 바뀌면 "폭 맞춤"일 때만 120ms 늦춰 다시 맞춘다(콜백 안에서 바로 바꾸면 Linux Chrome이 ResizeObserver 오류를 낸다)
  let fitTimer = null, fits = 0;
  new ResizeObserver(() => {
    if (viewer.currentScaleValue !== "page-width") return;
    clearTimeout(fitTimer);
    fitTimer = setTimeout(() => { viewer.currentScaleValue = "page-width"; fits++; }, 120);
  }).observe($("pdfScroll"));
  // 나누기 막대를 옮기고, 칸 너비가 실제로 바뀌었으면 늦춘 폭 맞춤이 다시 적용될 때까지 기다린다(고정 시간으로 때우지 않는다)
  async function moveSplit(left) {
    const w = $("pdfScroll").clientWidth, n = fits;
    $("split").style.setProperty("--left", left);
    const changed = $("pdfScroll").clientWidth !== w;
    for (let i = 0; changed && fits === n && i < 100; i++) await sleep(50);
    return { changed, refit: fits - n };
  }
  // 보이는 쪽이 모두 그려지고(글자·링크 층까지) 한동안 바뀌지 않을 때까지 기다린다
  async function settle() {
    let last = "", same = 0;
    for (let i = 0; i < 100 && same < 4; i++) {
      await sleep(100);
      const vis = viewer._getVisiblePages().views.map((v) => v.view);
      const ok = vis.every((v) => v.div.dataset.loaded === "true" && v.annotationLayer && v.textLayer && v.div.querySelector(".linkAnnotation"));
      const sig = vis.map((v) => `${v.id}:${v.div.getBoundingClientRect().width}:${v.div.querySelector("canvas")?.getBoundingClientRect().width}`).join("|") + viewer.currentScale;
      same = ok && sig === last ? same + 1 : 0; last = sig;
    }
    return same >= 4;
  }
  // 한 쪽의 링크 상자·글자를 PDF 주석 좌표(배율을 곱한 자리)와 견준다. 기준은 그 쪽 canvas의 화면 자리
  function measure(view) {
    const page = view.div, c = page.querySelector("canvas").getBoundingClientRect();
    const sx = c.width / 612, sy = c.height / 792, k = view.scale * 96 / 72;                // PDF.js의 CSS 단위(96/72)
    const res = { page: view.id, canvas_w: +(c.width - 612 * k).toFixed(2), canvas_h: +(c.height - 792 * k).toFixed(2), links: [] };
    const sections = [...page.querySelectorAll(".annotationLayer .linkAnnotation")], spans = [...page.querySelectorAll(".textLayer span")];
    for (const [x0, y0, x1, y1, text] of LINKS) {
      const want = [c.left + x0 * sx, c.top + (792 - y1) * sy, c.left + x1 * sx, c.top + (792 - y0) * sy];     // 왼·위·오른·아래
      let best = null;
      for (const s of sections) {
        const r = s.getBoundingClientRect(), d = [r.left - want[0], r.top - want[1], r.right - want[2], r.bottom - want[3]];
        const m = Math.max(...d.map(Math.abs));
        if (!best || m < best.max) best = { max: m, d: d.map((v) => +v.toFixed(2)) };
      }
      const sp = spans.find((s) => s.textContent.trim() === text), t = sp && sp.getBoundingClientRect();
      const a = sections.map((s) => s.querySelector("a")).filter(Boolean).map((e) => e.getBoundingClientRect()).find((r) => Math.abs(r.left - want[0]) < 6 && Math.abs(r.top - want[1]) < 6);   // 누르는 영역
      const text_dx = t ? +(t.left - (want[0] + 2 * sx)).toFixed(2) : 999;                                 // 글자 층의 글자가 PDF 글자(x0+2)와 어긋난 정도
      const inside = t && (t.left + t.right) / 2 >= want[0] - 1 && (t.left + t.right) / 2 <= want[2] + 1 && (t.top + t.bottom) / 2 >= want[1] - 1 && (t.top + t.bottom) / 2 <= want[3] + 1;
      const click = a ? Math.max(Math.abs(a.left - want[0]), Math.abs(a.top - want[1]), Math.abs(a.right - want[2]), Math.abs(a.bottom - want[3])) : 999;
      res.links.push({ text, box: best && best.d, max: best ? +best.max.toFixed(2) : 999, text_inside: Boolean(inside), text_dx, click: +click.toFixed(2) });
    }
    return res;
  }
  async function snap(name) {
    const settled = await settle();
    const vis = viewer._getVisiblePages().views.map((v) => v.view);
    const sc = $("pdfScroll"), top = viewer.getPageView(viewer.currentPageNumber - 1).div.querySelector("canvas").getBoundingClientRect().top - sc.getBoundingClientRect().top;
    out.steps.push({ name, settled, scale: +viewer.currentScale.toFixed(3), dpr: devicePixelRatio, pages: vis.map(measure),
                     fit: viewer.currentScaleValue === "page-width" ? sc.scrollWidth - sc.clientWidth : null, canvas_top: +top.toFixed(1), page: viewer.currentPageNumber });
  }
  out.steps = [];
  viewer.currentScaleValue = "page-width"; await snap("폭 맞춤");
  for (let i = 0; i < 3; i++) viewer.increaseScale(); await snap("확대 3번");
  for (let i = 0; i < 6; i++) viewer.decreaseScale(); await snap("축소 6번");
  viewer.currentScaleValue = "page-width"; await snap("폭 맞춤 다시");
  out.splits = [await moveSplit("70%")]; await snap("나누기 막대 70%");
  out.splits.push(await moveSplit("30%")); await snap("나누기 막대 30%");
  viewer.currentScaleValue = "1.5"; await snap("150%");
  viewer.currentPageNumber = PAGES; await snap("마지막 쪽(나중에 그려짐)");
  viewer.currentScaleValue = "page-width"; viewer.currentPageNumber = 3; await snap("폭 맞춤 3쪽");
"""


def run(chrome, tmp, extra=(), sizes=SIZES_VIEW):
    links = {n: LINKS for n in range(PAGES)}
    (tmp / "doc.pdf").write_bytes(make_pdf([[f"Sample page {n + 1}"] for n in range(PAGES)], links))
    page = (STATIC / "paper.html").read_text("utf-8")
    page = re.sub(r"<script\b[^>]*>.*?</script>\s*", "", page, flags=re.S)
    page = page.replace('"/static/', f'"{STATIC.as_uri()}/')
    v = STATIC / "vendor" / "pdfjs"
    scene = (SCENE.replace("__PDF__", base64.b64encode((tmp / "doc.pdf").read_bytes()).decode())
             .replace("__LINKS__", json.dumps([[*x[:4], x[5]] for x in LINKS])).replace("__PAGES__", str(PAGES))
             .replace("__PDFJS__", (v / "build" / "pdf.min.mjs").as_uri()).replace("__VIEWER__", (v / "web" / "pdf_viewer.mjs").as_uri())
             .replace("__WORKER__", (v / "build" / "pdf.worker.min.mjs").as_uri()).replace("__FONTS__", (v / "standard_fonts").as_uri() + "/"))
    (tmp / "page.html").write_text(page.replace("</body>", scene_module(scene) + "</body>"), "utf-8")
    return run_outer(chrome, tmp, ("--allow-file-access-from-files", *extra), sizes=sizes, timeout=240)


@unittest.skipUnless(find_chrome(), "Chrome 없음")
class LinkBoxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = {}
        for dpr in (1, 2):
            tmp = tempfile.TemporaryDirectory(prefix="pw-links-", ignore_cleanup_errors=True)
            cls.addClassCleanup(tmp.cleanup)
            cls.res[dpr] = run(find_chrome(), Path(tmp.name), (f"--force-device-scale-factor={dpr}",))

    def test_every_size_ran_every_step(self):
        for dpr, res in self.res.items():
            self.assertEqual(sorted(res), sorted(f"{w}x{h}" for w, h in SIZES_VIEW), dpr)
            for key, r in res.items():
                with self.subTest(dpr=dpr, size=key):
                    self.assertNotIn("error", r, r.get("error"))
                    self.assertEqual(len(r["steps"]), 9)
                    for st in r["steps"]:
                        self.assertTrue(st["settled"], st["name"])
                        self.assertEqual(st["dpr"], dpr)
                        self.assertTrue(st["pages"], st["name"])

    def test_steps_really_changed_scale_and_page_and_canvas_has_pdf_size(self):
        for dpr, res in self.res.items():
            for key, r in res.items():
                with self.subTest(dpr=dpr, size=key):
                    by = {st["name"]: st for st in r["steps"]}
                    self.assertGreater(by["확대 3번"]["scale"], by["폭 맞춤"]["scale"])
                    self.assertLess(by["축소 6번"]["scale"], by["폭 맞춤"]["scale"])
                    self.assertEqual((by["150%"]["scale"], by["마지막 쪽(나중에 그려짐)"]["page"], by["폭 맞춤 3쪽"]["page"]), (1.5, PAGES, 3))
                    for st in r["steps"]:           # canvas가 PDF 쪽 크기(배율 x 96/72)와 같다. 테두리 18px이 줄어 있으면 안 된다(PDF.js는 분수 배율에서 쪽 크기를 몇 px 반올림한다)
                        for pg in st["pages"]:
                            self.assertLessEqual(max(abs(pg["canvas_w"]), abs(pg["canvas_h"])), 8, f"{st['name']} 쪽 {pg['page']}")

    def test_split_move_refits_page_width_when_pane_width_changed(self):
        for dpr, res in self.res.items():
            for key, r in res.items():
                with self.subTest(dpr=dpr, size=key):
                    self.assertEqual(len(r["splits"]), 2)
                    for sp in r["splits"]:
                        if sp["changed"]:
                            self.assertGreaterEqual(sp["refit"], 1, "칸 너비가 바뀌었는데 폭 맞춤이 다시 적용되지 않음")
                    self.assertTrue(any(sp["changed"] for sp in r["splits"]) or r["vp"][0] <= 900, "나누기 막대가 칸 너비를 바꾸지 못함(데스크톱 폭)")

    def test_link_boxes_match_pdf_annotation_rects(self):
        for dpr, res in self.res.items():
            for key, r in res.items():
                for st in r["steps"]:
                    for pg in st["pages"]:
                        for ln in pg["links"]:
                            with self.subTest(dpr=dpr, size=key, step=st["name"], page=pg["page"], link=ln["text"]):
                                self.assertLessEqual(ln["max"], 2, f"상자가 PDF 주석 좌표에서 {ln['max']}px 어긋남 {ln['box']}")

    def test_link_text_selection_and_click_area_share_the_box(self):
        for dpr, res in self.res.items():
            for key, r in res.items():
                for st in r["steps"]:
                    for pg in st["pages"]:
                        for ln in pg["links"]:
                            with self.subTest(dpr=dpr, size=key, step=st["name"], page=pg["page"], link=ln["text"]):
                                self.assertTrue(ln["text_inside"], "링크 글자(글자 층)가 상자 밖")
                                self.assertLessEqual(abs(ln["text_dx"]), 3, "글자 층의 글자가 PDF 글자 자리에서 벗어남")
                                self.assertLessEqual(ln["click"], 2, "누르는 영역이 상자와 다름")

    def test_fit_width_has_no_sideways_scroll_and_page_jump_lands_on_page_top(self):
        for dpr, res in self.res.items():
            for key, r in res.items():
                for st in r["steps"]:
                    with self.subTest(dpr=dpr, size=key, step=st["name"]):
                        if st["fit"] is not None:
                            self.assertLessEqual(st["fit"], 0, "폭 맞춤인데 가로 스크롤이 생김")
                        if st["name"].startswith(("마지막 쪽", "폭 맞춤 3쪽")):
                            self.assertLessEqual(abs(st["canvas_top"]), 2, "쪽 이동이 쪽 위에 닿지 않음")


if __name__ == "__main__":
    unittest.main()
