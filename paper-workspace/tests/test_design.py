"""화면 디자인(휴대폰 기본기·눌림·전환·반투명)의 깨지면 안 되는 것: hover는 마우스에서만, 본문·번역 줄·PDF 글자층·문장 칩은 선택된다,
화면 색을 바꾸면 상태 막대 색(theme-color)도 바뀐다. 브라우저 시험은 test_layout.run_outer를 쓰며 Chrome이 없으면 건너뛴다(file:// 로컬 파일만)."""
import re
import tempfile
import unittest
from pathlib import Path

from test_layout import STATIC, find_chrome, run_outer

CSS = (STATIC / "css" / "app.css").read_text("utf-8")
PAGES = ("index", "paper", "reading", "ideas", "settings", "login")


def blocks(css):
    """→ [(그 규칙을 감싼 @media 머리들, 선택자)]. 주석을 빼고 중괄호만 센다(글자 안 중괄호는 이 파일에 없다)."""
    out, stack, buf = [], [], ""
    for ch in re.sub(r"/\*.*?\*/", "", css, flags=re.S):
        if ch == "{":
            head = buf.strip()
            if not head.startswith("@"):
                out.append((tuple(h for h in stack if h.startswith("@")), head))
            stack.append(head)
            buf = ""
        elif ch == "}":
            stack.pop()
            buf = ""
        else:
            buf = "" if ch == ";" else buf + ch
    return out


SCENE = r"""<script type="module">
const out = {vp: [innerWidth, innerHeight]};
try {
  const $ = (id) => document.getElementById(id);
  const sel = (e) => getComputedStyle(e).userSelect;
  $("note").innerHTML = '<section><p id="p">본문 <button type="button" class="ptag ptag-fact" id="chip">p.3</button></p></section>';
  $("trDoc").innerHTML = '<div class="tr-row" id="row"><div class="tr-ko">번역</div></div>';
  $("viewer").innerHTML = '<div class="page"><div class="textLayer"><span id="glyph">PDF text</span></div></div>';
  out.select = {body: sel(document.body), p: sel($("p")), chip: sel($("chip")), row: sel($("row")), glyph: sel($("glyph"))};
  out.button = [sel($("aaBtn")), sel($("tabExplain")), sel(document.querySelector("#viewSwitch button"))];
  const top = getComputedStyle(document.querySelector(".topbar"));
  out.paperBar = [top.backdropFilter, top.backgroundColor];
  const bar = () => [...document.querySelectorAll('meta[name="theme-color"]')].map((m) => m.content);
  const btn = document.querySelector("[data-theme-cycle]");
  out.bar = [bar()];
  for (let i = 0; i < 3; i++) { btn.click(); out.bar.push(bar()); }
  // 시트: 단추로 닫으면 내려가는 동안 남아 있고, Esc로 닫으면 바로 사라진다
  (await import("__JS__reader.js")).initReader();
  const wrap = $("sheet"), box = wrap.querySelector(".sheet");
  const done = () => Promise.all([wrap, box].flatMap((e) => e.getAnimations()).map((a) => a.finished));
  const state = () => [getComputedStyle(wrap).display, box.getAnimations().length > 0];
  $("aaBtn").click(); getComputedStyle(box).transform; out.opening = state(); await done();
  wrap.querySelector("button[data-sheet-close]").click(); out.closing = state(); await done(); out.closed = state();
  $("aaBtn").click(); await done();
  document.dispatchEvent(new KeyboardEvent("keydown", {key: "Escape", bubbles: true})); out.escape = state();
} catch (e) { out.error = String(e && e.stack || e); }
parent.postMessage(JSON.stringify(out), "*");
</script>
"""


class StaticTests(unittest.TestCase):
    def test_hover_rules_are_mouse_only(self):
        hover = [(media, sel) for media, sel in blocks(CSS) if ":hover" in sel]
        self.assertTrue(hover)
        for media, sel in hover:
            self.assertTrue(any("(hover: hover) and (pointer: fine)" in m for m in media), sel)

    def test_translucency_has_fallbacks_and_leaves_the_reading_bar_alone(self):
        glass = [(media, sel) for media, sel in blocks(CSS) if re.search(r"\.topbar|\.sheet(?![\w-])", sel) and any("@supports" in m for m in media)]
        self.assertTrue(glass)
        for media, sel in glass:
            self.assertNotRegex(sel, r"(^|,\s*)\.topbar", sel)               # 논문 보기 위 막대(.paper-top)는 불투명 그대로
        for query in ("prefers-reduced-transparency: reduce", "prefers-contrast: more"):
            self.assertTrue(any(query in m for media, _ in glass for m in media), query)

    def test_every_page_has_both_theme_colors_and_no_zoom_lock(self):
        for page in PAGES:
            html = (STATIC / f"{page}.html").read_text("utf-8")
            self.assertEqual(html.count('name="theme-color"'), 2, page)
            self.assertNotRegex(html, r"user-scalable|maximum-scale", page)
            if page != "login":
                self.assertLess(html.index('name="theme-color"'), html.index("theme.js"), page)   # theme.js가 처음부터 고친다


@unittest.skipUnless(find_chrome(), "Chrome 없음")
class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix="pw-design-", ignore_cleanup_errors=True)
        cls.addClassCleanup(tmp.cleanup)
        html = (STATIC / "paper.html").read_text("utf-8").replace('"/static/', f'"{STATIC.as_uri()}/')
        html = re.sub(r'<script\b(?![^>]*theme\.js)[^>]*>.*?</script>\s*', "", html, flags=re.S)
        (Path(tmp.name) / "page.html").write_text(html.replace("</body>", SCENE.replace("__JS__", (STATIC / "js").as_uri() + "/") + "</body>"), "utf-8")
        res = run_outer(find_chrome(), Path(tmp.name), ("--allow-file-access-from-files",), [(390, 844)])
        cls.r = res.get("390x844", {"error": "결과 없음"})

    def test_text_stays_selectable(self):
        self.assertNotIn("error", self.r, self.r.get("error"))
        for name, value in self.r["select"].items():
            self.assertNotEqual(value, "none", name)
        self.assertEqual(self.r["button"], ["none"] * 3)

    def test_reading_bar_stays_opaque(self):
        self.assertNotIn("error", self.r, self.r.get("error"))
        blur, background = self.r["paperBar"]
        self.assertEqual(blur, "none")
        self.assertRegex(background, r"^rgb\(")                            # 알파 없는 색(밝기 설정과 무관). 비치면 color(…)·rgba(…)로 나온다

    def test_sheet_slides_on_button_and_leaves_at_once_on_escape(self):
        self.assertNotIn("error", self.r, self.r.get("error"))
        self.assertEqual(self.r["opening"], ["flex", True])
        self.assertEqual(self.r["closing"], ["flex", True])
        self.assertEqual(self.r["closed"], ["none", False])
        self.assertEqual(self.r["escape"], ["none", False])

    def test_theme_button_updates_status_bar_color(self):
        start, light, dark, auto = self.r["bar"]
        self.assertEqual(start, ["#ffffff", "#1d2025"])
        self.assertEqual((light, dark, auto), (["#ffffff"] * 2, ["#1d2025"] * 2, start))


if __name__ == "__main__":
    unittest.main()
