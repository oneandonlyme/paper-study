"""논문 보기 화면의 칸 높이를 헤드리스 Chrome으로 잰다(좁은 화면에서 해설·번역·조교 칸 높이가 0이던 결함).

실제 paper.html·app.css를 쓰되 모듈 스크립트를 빼고, 긴 글을 채운 뒤 크기를 정한 iframe 안에서 탭마다 스크롤 칸의 높이를 재어
postMessage로 바깥 쪽에 모은다(헤드리스 Chrome은 창 폭 500px 아래로 줄지 않아 iframe으로 크기를 정한다). 모두 file:// 로컬 파일이며
바깥 주소를 부르지 않는다. Chrome이 없으면 건너뛴다. 화면 스크립트(paper.js 등)는 빼므로 JS가 정하는 상태가 아니라 CSS 배치만 잰다
.
"""
import collections
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

# PW_LAYOUT_STATIC: 다른 화면 사본으로 같은 시험을 돌려 결함 재현을 확인할 때만
# (변경 전 사본에는 js/view.js가 없어 ViewSwitchTests도 실패한다 — 의도한 결과)
STATIC = Path(os.environ.get("PW_LAYOUT_STATIC") or Path(__file__).resolve().parent.parent / "app" / "static").resolve()
SIZES = [(390, 844), (844, 390), (597, 589), (768, 1024), (1024, 768), (1440, 900)]   # 휴대폰 세로/가로·작은 창·태블릿 세로/가로·데스크톱
NARROW = 900                                                                # app.css의 좁은 화면 경계(max-width: 900px, PDF|노트 전환)
PHONE = 760                                                                 # app.css 휴대폰 경계(본문 기준 글자 17px)
MIN_SCROLL = 120                                                            # 글이 몇 줄은 보여야 한다(px)
SCROLLS = {"explain": "noteScroll", "translate": "trScroll", "assistant": "asScroll", "mindmap": "mmView"}


def find_chrome():
    for c in (os.environ.get("CHROME_BIN"), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              shutil.which("google-chrome"), shutil.which("chromium"),
              os.path.join(os.environ.get("ProgramFiles", "-"), "Google", "Chrome", "Application", "chrome.exe")):   # Windows(CI 러너에 있음)
        if c and Path(c).is_file():
            return c
    return None


MEASURE = r"""<script>
(() => { try {
  const $ = (id) => document.getElementById(id);
  const fill = "실험 결과와 근거 쪽을 설명하는 긴 문장입니다. ".repeat(200);
  $("title").textContent = "Invented Sample Title: Made Up Methods For Fictional Models";
  for (const [id, txt] of [["asWho", "보안 위협모델"], ["asConv", "2026.11.27. 00:42 · 이 논문의 retrieval practice와 self explanation은 각각 · 2턴 · 개념 설명"],
                           ["trRun", "2026.11.26. 10:25 · 20261126-102542-dummy2022sample-translate"]]) {
    const o = document.createElement("option"); o.textContent = txt; $(id).append(o);
  }
  $("trRun").hidden = false;
  for (const t of ["Claude · opus  공격자·자산·공격 경로·신뢰 경계로 논문의 위협모델을 정리하고 빈틈을 본다", "이 대화 호출 2/20 · 확인된 비용 $0.9677/$3"]) {
    const d = document.createElement("div"); d.className = "as-info-line"; d.textContent = t; $("asInfo").append(d);
  }
  for (let i = 1; i <= 9; i++) { const a = document.createElement("a"); a.textContent = `${i}. 절 제목`; $("toc").append(a); }
  $("asLog").textContent = fill; $("note").textContent = fill; $("trDoc").textContent = fill; $("mmDetail").textContent = fill;
  $("mmExport").hidden = false; $("mmExportMsg").textContent = "노트 폴더/dummy2022sample-mindmap.canvas에 내보냄";
  $("mmStatus").textContent = "절 8 · 잎 104 (사실 79 · 해석 23 · 배경 2) · 해설 노트 구조에서 만든 그림(모델 호출 없음)";
  const panels = {explain: "panelExplain", translate: "panelTranslate", assistant: "panelAssistant", mindmap: "panelMindmap"};
  const scrolls = __SCROLLS__;
  const box = (e) => e.getBoundingClientRect();
  // app.css가 실제로 읽혔는지(스타일 없는 상자는 키가 커서 높이 시험이 거짓으로 통과할 수 있다)
  const out = {vp: [innerWidth, innerHeight], css_ok: getComputedStyle(document.body).display === "flex"};
  for (const tab of Object.keys(panels)) {
    for (const [t, id] of Object.entries(panels)) $(id).hidden = t !== tab;
    const panel = $(panels[tab]), s = box($(scrolls[tab])), p = box(panel);
    out[tab] = {scroll_h: Math.round(s.height), scroll_bottom: Math.round(s.bottom), panel_bottom: Math.round(p.bottom),
                page_overflow: document.documentElement.scrollHeight - innerHeight,
                panel_overflow: panel.scrollHeight - panel.clientHeight,
                panel_scrollable: ["auto", "scroll"].includes(getComputedStyle(panel).overflowY)};
    if (tab === "assistant") out[tab].form_bottom = Math.round(box($("asForm")).bottom);
  }
  const pdf = box(document.querySelector(".pdf-pane")), note = box(document.querySelector(".note-pane"));
  out.pdf = [Math.round(pdf.left), Math.round(pdf.top), Math.round(pdf.height)];
  out.note = [Math.round(note.left), Math.round(note.top), Math.round(note.height)];
  out.vis = [".pdf-pane", ".note-pane"].map((s) => getComputedStyle(document.querySelector(s)).visibility);
  out.scroll_width = document.documentElement.scrollWidth;
  parent.postMessage(JSON.stringify(out), "*");
} catch (e) { parent.postMessage(JSON.stringify({vp: [innerWidth, innerHeight], error: String(e)}), "*"); } })();
</script>
"""

# 바깥 페이지: iframe이 보낸 결과(out)와 진행 표시(mark)를 console.log로 내보낸다(Chrome --enable-logging=stderr → run_outer가 읽음).
# 글은 ASCII로만(\\uXXXX): 표준 오류의 글자 코드가 OS마다 달라도 깨지지 않게. 큰 결과는 4000자씩 나눈다.
OUTER = """<!doctype html><html><body><script>
const t0 = performance.now(), ascii = (s) => s.replace(/[\\u007f-\\uffff]/g, (c) => "\\\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"));
const say = (kind, key, text) => { const s = ascii(String(text)); for (let i = 0; i === 0 || i < s.length; i += 4000)
  console.log("PWTEST " + JSON.stringify([kind, key, i, s.length, s.slice(i, i + 4000)])); };
addEventListener("message", (e) => { let d; try { d = JSON.parse(e.data); } catch { return; } const key = (d.vp || []).join("x");
  if (d.mark) say("mark", key, `${Math.round(performance.now() - t0)}ms ${d.mark}`); else say("out", key, e.data); });
addEventListener("error", (e) => say("mark", "outer", "error " + e.message));
for (const [w, h] of __SIZES__) { const f = document.createElement("iframe");
  f.style.cssText = `width:${w}px;height:${h}px;border:0;display:block`; f.src = "page.html";
  f.addEventListener("load", () => say("mark", `${w}x${h}`, `${Math.round(performance.now() - t0)}ms iframe load`)); document.body.append(f); }
</script></body></html>
"""


def measure(chrome, tmp):
    """→ {"390x844": {...}, …}. paper.html 사본(스크립트 뺌, /static/ → 로컬 파일 주소)을 크기별 iframe에서 잰다."""
    page = (STATIC / "paper.html").read_text("utf-8")
    page = re.sub(r"<script\b[^>]*>.*?</script>\s*", "", page, flags=re.S)
    page = page.replace('"/static/', f'"{STATIC.as_uri()}/')
    page = page.replace("</body>", MEASURE.replace("__SCROLLS__", json.dumps(SCROLLS)) + "</body>")
    (tmp / "page.html").write_text(page, "utf-8")
    return run_outer(chrome, tmp)


def run_outer(chrome, tmp, extra=(), sizes=SIZES, timeout=150):
    """tmp/page.html을 sizes 크기 iframe마다 열고 모은 결과를 돌려준다 → {"390x844": {...}, …}.
    가상 시간(--virtual-time-budget + --dump-dom)에 기대지 않는다: 가상 시간이 먼저 끝나면 iframe이 결과를 보내기 전에 덤프돼 결과가 빠졌다
    (Linux에서 가끔, Windows CI에서 거의 늘). 실제 시간으로 돌리고, 결과가 크기마다 다 오면 바로, 아니면 timeout초에 Chrome을 끈다.
    결과가 빠지면 무엇이 언제 왔는지(iframe load·장면의 진행 표시·오류)와 Chrome 출력 끝을 시험 출력에 남긴다(CI 기록에서 원인을 본다).
    iframe을 모두 창 안에 둔다(창 밖 iframe은 그리기·타이머가 늦춰질 수 있다)."""
    (tmp / "outer.html").write_text(OUTER.replace("__SIZES__", json.dumps(sizes)), "utf-8")
    window = f"{max(w for w, _ in sizes) + 40},{sum(h for _, h in sizes) + 40}"
    argv = [chrome, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
            "--disable-background-networking", "--disable-component-update", "--disable-sync", "--no-pings",
            "--disable-background-timer-throttling", "--disable-renderer-backgrounding", "--allow-file-access-from-files",
            "--enable-logging=stderr", "--v=0", f"--user-data-dir={tempfile.mkdtemp(prefix='profile-', dir=tmp)}", f"--window-size={window}",
            *extra, (tmp / "outer.html").as_uri()]
    want, parts, marks, lines = {f"{w}x{h}" for w, h in sizes}, {}, [], queue.Queue()
    tail, console = collections.deque(maxlen=8), collections.deque(maxlen=12)       # Chrome 출력 끝, 페이지 콘솔(오류 등)
    t0 = time.monotonic()
    p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    threading.Thread(target=lambda: ([lines.put(x) for x in p.stderr], lines.put(None), p.stderr.close()), daemon=True).start()
    full = lambda k: k in parts and sum(map(len, parts[k][1].values())) == parts[k][0]   # noqa: E731  크기마다 (전체 길이, {자리: 조각})
    try:
        while not all(map(full, want)) and (left := timeout - (time.monotonic() - t0)) > 0:
            try:
                line = lines.get(timeout=left)
            except queue.Empty:
                break
            if line is None:
                break
            m = re.search(r'"PWTEST (.*)", source:', line)
            if not m:
                (console if ":CONSOLE" in line else tail).append(line.rstrip()[:240])
                continue
            kind, key, i, n, chunk = json.loads(m.group(1))
            if kind == "mark":
                marks.append(f"{time.monotonic() - t0:6.1f}s {key}: {chunk}")
            else:
                parts.setdefault(key, (n, {}))[1][i] = chunk
    finally:
        p.kill()
        try:
            p.wait(timeout=20)
        except subprocess.TimeoutExpired:
            pass
    res = {k: json.loads("".join(c for _, c in sorted(parts[k][1].items()))) for k in want if full(k)}
    if len(res) < len(want):
        print(f"\n[화면 시험 진단] {time.monotonic() - t0:.1f}초, 받은 결과 {sorted(res)} / 기다린 것 {sorted(want)}\n  "
              + "\n  ".join(marks[-40:] or ["(진행 표시 없음)"]) + "\n  페이지 콘솔:\n    " + "\n    ".join(console or ["(없음)"])
              + "\n  Chrome 출력 끝:\n    " + "\n    ".join(tail), file=sys.stderr, flush=True)
    return res


def scene_module(script, prelude=""):
    """장면 스크립트를 모듈로 감싼다: 끝에 결과(out)를 바깥으로 보내고, 진행 표시(시작·불러오기·기다림·오류·보냄)를 window.__mark로 남긴다.
    진행 표시는 결과가 빠졌을 때 run_outer가 시험 출력에 찍는다(장면 이름·시간만, 화면의 글은 넣지 않는다)."""
    script = script.replace('await import("__MODULE__");', '__mark("import"); await import("__MODULE__"); __mark("imported");')
    return ('<script type="module">const out = {vp: [innerWidth, innerHeight]};'
            ' window.__mark = (m) => parent.postMessage(JSON.stringify({vp: [innerWidth, innerHeight], mark: m}), "*"); __mark("start");' + prelude
            + ' addEventListener("error", (e) => { out.error = e.message; __mark("error"); });'
            ' addEventListener("unhandledrejection", (e) => { out.error = String(e.reason && e.reason.stack || e.reason); __mark("rejection"); });\ntry {' + script
            + '} catch (e) { out.error = String(e && e.stack || e); __mark("caught"); }\n__mark("post"); parent.postMessage(JSON.stringify(out), "*");</script>')


@unittest.skipUnless(find_chrome(), "Chrome 없음")
class PaneHeightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix="pw-layout-", ignore_cleanup_errors=True)   # Chrome 보조 프로세스가 늦게 쓸 수 있다
        cls.addClassCleanup(tmp.cleanup)
        cls.res = measure(find_chrome(), Path(tmp.name))

    def test_every_size_measured(self):
        self.assertEqual(sorted(self.res), sorted(f"{w}x{h}" for w, h in SIZES))
        for w, h in SIZES:
            r = self.res[f"{w}x{h}"]
            self.assertNotIn("error", r, r.get("error"))
            self.assertEqual(r["vp"], [w, h])
            self.assertTrue(r["css_ok"], "app.css가 읽히지 않았다")

    def test_scroll_area_is_visible_in_every_tab(self):
        for key, r in self.res.items():
            for tab in SCROLLS:
                with self.subTest(size=key, tab=tab):
                    t, h = r[tab], r["vp"][1]
                    self.assertGreaterEqual(t["scroll_h"], MIN_SCROLL, t)
                    self.assertLessEqual(t["page_overflow"], 0, "화면 밖으로 잘린 부분(본문은 스크롤되지 않는다)")
                    self.assertLessEqual(t["panel_bottom"], h + 1, t)                     # 칸이 화면 아래로 넘치지 않는다
                    if t["panel_overflow"] <= 0:                                           # 탭 칸이 스크롤되지 않으면 글 칸도 화면 안
                        self.assertLessEqual(t["scroll_bottom"], h + 1, t)

    def test_question_box_is_reachable(self):
        for key, r in self.res.items():
            a, h = r["assistant"], r["vp"][1]
            with self.subTest(size=key):
                self.assertTrue(a["form_bottom"] <= h or (a["panel_scrollable"] and a["panel_overflow"] > 0), a)

    def test_narrow_shows_one_pane_wide_keeps_columns(self):
        # 좁은 화면(태블릿 세로 포함)은 PDF와 노트를 같은 칸에 겹치고 하나만 보인다(기본 노트). 넓은 화면은 나란히
        for key, r in self.res.items():
            (pl, pt, ph), (nl, nt, nh) = r["pdf"], r["note"]
            with self.subTest(size=key):
                self.assertGreater(nh, 0)
                self.assertGreater(ph, 0)
                self.assertLessEqual(r["scroll_width"], r["vp"][0])   # M1: 가로 넘침 없음
                if r["vp"][0] <= NARROW:
                    self.assertEqual((pl, pt, ph), (nl, nt, nh))     # 같은 칸(높이 전체)
                    self.assertEqual(r["vis"], ["hidden", "visible"])
                else:
                    self.assertGreater(nl, pl)                      # 왼쪽 PDF, 오른쪽 칸
                    self.assertEqual(r["vis"], ["visible", "visible"])


# ── 마인드맵 탭: 실제 mindmap.js(createMindmap)로 시험 트리를 크기별로 그린다 ──

EVIL = '<img src=x onerror="window.__xss=1"><script>window.__xss=2</script>'


def sample_tree():
    """dummy2022sample 크기(8절·잎 104·제목 5)의 시험 트리. 잎 하나에 악성 글을 넣는다."""
    secs = []
    for k in range(1, 9):
        sec = {"id": f"s{k}", "kind": "section", "label": f"{k}. 절 제목 {k}", "text": f"{k}. 절 제목 {k}",
               "side": "right" if k <= 4 else "left", "children": []}
        parent = sec
        for j in range(1, 14):
            if k in (4, 7) and j in (1, 7):
                parent = {"id": f"{sec['id']}.{len(sec['children']) + 1}", "kind": "heading", "label": f"하위 제목 {j}",
                          "text": f"하위 제목 {j}", "children": []}
                sec["children"].append(parent)
            tag = "fact" if j % 4 else ("interp" if j % 8 else "bg")
            text = EVIL if (k, j) == (1, 1) else f"{k}절 {j}번째 문장은 간격 반복 학습의 인출 연습과 자기 설명을 설명한다 Retrieval practice {j}"
            parent["children"].append({"id": f"{parent['id']}.{len(parent['children']) + 1}", "kind": "leaf",
                                       "label": text if len(text) <= 48 else text[:47] + "…", "text": text, "tag": tag,
                                       "tags": [f"[사실-p.{k}]"] if tag == "fact" else ["[해석]" if tag == "interp" else "[배경]"],
                                       "pages": [k] if tag == "fact" else []})
        secs.append(sec)
    return {"format": "paper-mindmap/1", "citekey": "dummy2022sample", "run_id": "20261125-222128-dummy2022sample-explain",
            "title": "Invented Sample Title: Made Up Methods For Fictional Models",
            "root": {"id": "root", "kind": "root", "label": "Invented Sample Title: Made Up Methods For Fictional Models",
                     "text": "Invented Sample Title: Made Up Methods For Fictional Models", "children": secs}}


RENDER = r"""<script type="module">
import { createMindmap } from "__MODULE__";
const out = {vp: [innerWidth, innerHeight]};
try {
  const $ = (id) => document.getElementById(id);
  for (const id of ["panelExplain", "panelTranslate", "panelAssistant"]) $(id).hidden = true;
  $("panelMindmap").hidden = false;
  $("mmExport").hidden = false;
  const pages = [];
  const mm = createMindmap({ svg: $("mmSvg"), detail: $("mmDetail"), goToPage: (n) => pages.push(n) });
  mm.setTree(__TREE__);
  const view = $("mmView").getBoundingClientRect();
  const nodes = () => [...document.querySelectorAll("#mmSvg .mm-node")];
  const inside = () => nodes().every((g) => { const r = g.getBoundingClientRect();
    return r.left >= view.left - 1 && r.right <= view.right + 1 && r.top >= view.top - 1 && r.bottom <= view.bottom + 1; });
  out.view = [Math.round(view.width), Math.round(view.height), Math.round(view.bottom)];
  out.collapsed = {nodes: nodes().length, inside: inside(), k: mm.state.k};
  mm.expandAll();
  out.expanded = {nodes: nodes().length, inside: inside(), k: mm.state.k};
  const leaf = document.querySelector('#mmSvg .mm-fact[data-id="s2.1"]');
  const r = leaf.getBoundingClientRect();
  const opt = {bubbles: true, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2, pointerId: 7, isPrimary: true};
  leaf.dispatchEvent(new PointerEvent("pointerdown", opt));
  leaf.dispatchEvent(new PointerEvent("pointerup", opt));
  out.pages = pages.slice();
  out.selected = document.querySelector("#mmSvg .mm-node.selected")?.dataset.id || null;
  out.detail_chips = [...$("mmDetail").querySelectorAll("button.ptag-fact")].map((b) => b.dataset.page);
  $("mmDetail").querySelector("button.ptag-fact").click();
  out.pages_after_chip = pages.slice();
  const evil = document.querySelector('#mmSvg [data-id="s1.1"]');
  evil.focus();
  evil.dispatchEvent(new KeyboardEvent("keydown", {key: "Enter", bubbles: true}));
  out.evil_detail = $("mmDetail").querySelector(".mm-text").textContent;
  out.evil_svg_text = [...evil.querySelectorAll("tspan")].map((t) => t.textContent).join("");
  out.elements = [...document.querySelectorAll("#panelMindmap img, #panelMindmap script, #panelMindmap foreignObject")].length;
  out.xss = window.__xss || 0;
  const sec = document.querySelector('#mmSvg [data-id="s3"]');
  sec.focus();
  sec.dispatchEvent(new KeyboardEvent("keydown", {key: "Enter", bubbles: true}));
  out.after_collapse = {nodes: nodes().length, expanded: document.querySelector('#mmSvg [data-id="s3"]').getAttribute("aria-expanded"),
                        focus: document.activeElement?.dataset?.id || null};
  mm.collapseAll();
  const k0 = mm.state.k; mm.zoomBy(1.25); out.zoom = [k0, mm.state.k]; mm.fit();
  out.toolbar_visible = ["mmFit", "mmZoomIn", "mmExpand", "mmExport"].every((id) => {
    const b = $(id).getBoundingClientRect(); return b.width > 0 && b.bottom <= innerHeight + 1; });
} catch (e) { out.error = String(e && e.stack || e); }
parent.postMessage(JSON.stringify(out), "*");
</script>
"""


def render_mindmap(chrome, tmp):
    page = (STATIC / "paper.html").read_text("utf-8")
    page = re.sub(r"<script\b[^>]*>.*?</script>\s*", "", page, flags=re.S)
    page = page.replace('"/static/', f'"{STATIC.as_uri()}/')
    script = RENDER.replace("__MODULE__", (STATIC / "js" / "mindmap.js").as_uri()).replace(
        "__TREE__", json.dumps(sample_tree(), ensure_ascii=False).replace("</", "<\\/"))   # 글 속 </script>가 태그를 닫지 않게
    (tmp / "page.html").write_text(page.replace("</body>", script + "</body>"), "utf-8")
    return run_outer(chrome, tmp, ("--allow-file-access-from-files",))   # file:// 모듈(mindmap.js → common.js)을 읽게


@unittest.skipUnless(find_chrome(), "Chrome 없음")
class MindmapRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix="pw-mindmap-", ignore_cleanup_errors=True)
        cls.addClassCleanup(tmp.cleanup)
        cls.res = render_mindmap(find_chrome(), Path(tmp.name))

    def test_every_size_rendered_without_error(self):
        self.assertEqual(sorted(self.res), sorted(f"{w}x{h}" for w, h in SIZES))
        for key, r in self.res.items():
            with self.subTest(size=key):
                self.assertNotIn("error", r, r.get("error"))
                self.assertGreaterEqual(r["view"][1], MIN_SCROLL)              # 그림 칸이 보인다
                self.assertLessEqual(r["view"][2], r["vp"][1] + 1)
                self.assertTrue(r["toolbar_visible"])

    def test_collapsed_overview_fits_and_expand_collapse_works(self):
        for key, r in self.res.items():
            with self.subTest(size=key):
                self.assertEqual(r["collapsed"]["nodes"], 9)                   # 제목 + 8개 절
                self.assertTrue(r["collapsed"]["inside"], r)                   # 맞춤: 모두 그림 칸 안
                self.assertGreaterEqual(r["collapsed"]["k"], 0.6, "맞춤 배율이 너무 작아 글을 읽기 어렵다(좁은 칸은 압축 배치)")
                self.assertEqual(r["expanded"]["nodes"], 1 + 8 + 4 + 104)
                self.assertTrue(r["expanded"]["inside"] or r["expanded"]["k"] <= 0.12 + 1e-9)
                self.assertEqual(r["after_collapse"]["expanded"], "false")
                self.assertEqual(r["after_collapse"]["focus"], "s3")            # 다시 그려도 초점 유지
                self.assertLess(r["after_collapse"]["nodes"], r["expanded"]["nodes"])
                self.assertGreater(r["zoom"][1], r["zoom"][0])

    def test_fact_leaf_and_chip_move_pdf(self):
        for key, r in self.res.items():
            with self.subTest(size=key):
                self.assertEqual(r["pages"], [2])                              # 사실 잎 → PDF 2쪽
                self.assertEqual(r["selected"], "s2.1")
                self.assertEqual(r["detail_chips"], ["2"])
                self.assertEqual(r["pages_after_chip"], [2, 2])

    def test_hostile_note_text_stays_text(self):
        for key, r in self.res.items():
            with self.subTest(size=key):
                self.assertEqual((r["xss"], r["elements"]), (0, 0))
                self.assertEqual(r["evil_detail"], EVIL)
                self.assertTrue(r["evil_svg_text"].startswith("<img src=x"))


# ── 목록 화면: 휴대폰에서 화면 전체가 좌우로 넘치던 결함(.list-main 열이 표 min-width 860px에 끌려 882px) ──

LIST = r"""<script>
(() => { try {
  const $ = (id) => document.getElementById(id);
  // 수정 1회차: 공백 없는 긴 토큰·citekey(줄 안 code)·run_id·보류 사유·citekey 제안 칸도 칸 안에서 줄을 바꿔야 한다
  const tok = "Supercalifragilisticexpialidocious".repeat(4), ck = "verylongcitekey2026" + "withoutanyseparatorsorbreaks".repeat(3);
  const row = (i) => `<tr><td><a class="p-title" href="#">Invented Sample Title: Made Up Methods For Fictional Models ${tok} ${i}</a>
    <div class="p-sub"><code>${ck}${i}</code> · Fábio Sample, Ian Placeholder · 2022 · Fictional Workshop</div></td>
    <td data-label="PDF"><span class="badge">Papers</span></td><td data-label="해설"><span class="badge ok">통과</span></td>
    <td data-label="check"><span class="badge ok">passed</span></td><td class="small nowrap" data-label="생성">2026.11.25. 22:21</td>
    <td data-label="번역"><span class="badge run"><span class="dot"></span>실행 중</span> <span class="muted small nowrap">123회 · 웹&nbsp;없음</span></td>
    <td data-label="verified"><span class="badge ok">✓ 있음(이전)</span></td>
    <td><div class="cell-actions"><a class="btn small" href="#">보기</a><button class="btn small ghost" type="button">생성</button></div></td></tr>`;
  $("rows").innerHTML = Array.from({length: 6}, (_, i) => row(i)).join("");
  $("jobs").innerHTML = `<li class="error-box">다음 작업 보류: ${tok}</li><li class="job"><span class="badge ok">통과</span><span class="who">${ck}</span>
    <span class="actions"><a class="btn small primary" href="#">결과 열기</a></span>
    <span class="meta">번역 통과(덩어리 11개, 호출 13회) · <code>20261127-172844-${ck}-translate</code></span></li>`;
  $("ckSuggest").hidden = false;
  $("ckWhy").innerHTML = `제안 <code>${ck}</code> ← 첫 저자 <b>${tok}</b>`;
  document.querySelector("table.papers").classList.add("tight");   // list.js fitTable이 넘칠 때 붙이는 것(실제 list.js로는 test_jobcards가 잰다)
  const tr = document.querySelector("#rows tr"), thead = document.querySelector("table.papers thead");
  const wide = [...document.querySelectorAll(".list-main *")].filter((e) => e.getBoundingClientRect().right > innerWidth + 0.5).length
    + [...document.querySelectorAll(".jobs, .ck-suggest")].filter((e) => e.scrollWidth > e.clientWidth + 1).length;
  parent.postMessage(JSON.stringify({vp: [innerWidth, innerHeight], scroll_width: document.documentElement.scrollWidth, wide,
    thead: getComputedStyle(thead).display, tr: getComputedStyle(tr).display,
    table_wrap_scroll: document.querySelector(".table-wrap").scrollWidth - document.querySelector(".table-wrap").clientWidth}), "*");
} catch (e) { parent.postMessage(JSON.stringify({vp: [innerWidth, innerHeight], error: String(e)}), "*"); } })();
</script>
"""


@unittest.skipUnless(find_chrome(), "Chrome 없음")
class ListPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix="pw-list-", ignore_cleanup_errors=True)
        cls.addClassCleanup(tmp.cleanup)
        page = (STATIC / "index.html").read_text("utf-8")
        page = re.sub(r"<script\b[^>]*>.*?</script>\s*", "", page, flags=re.S).replace('"/static/', f'"{STATIC.as_uri()}/')
        (Path(tmp.name) / "page.html").write_text(page.replace("</body>", LIST + "</body>"), "utf-8")
        cls.res = run_outer(find_chrome(), Path(tmp.name))

    def test_no_horizontal_overflow_and_cards_on_narrow(self):
        self.assertEqual(sorted(self.res), sorted(f"{w}x{h}" for w, h in SIZES))
        for key, r in self.res.items():
            with self.subTest(size=key):
                self.assertNotIn("error", r, r.get("error"))
                self.assertLessEqual(r["scroll_width"], r["vp"][0])       # 화면 전체가 좌우로 넘치지 않는다
                self.assertEqual(r["wide"], 0)                            # 작업 줄·제안 칸·카드·표가 긴 토큰에 밀리지 않는다
                self.assertLessEqual(r["table_wrap_scroll"], 0)                   # 표 칸도 옆으로 밀지 않는다(모든 폭)
                if r["vp"][0] <= NARROW:
                    self.assertEqual((r["thead"], r["tr"]), ("none", "flex"))   # 표 → 카드(한 열)


# ── 좁은 화면 전환·글자 크기·PDF 확대: 실제 view.js를 크기별로 돌린다 ──

VIEW = r"""<script type="module">
import { initPaneSwitch, initFontSize, pinchZoom, NARROW_QUERY } from "__MODULE__";
const out = {vp: [innerWidth, innerHeight]};
try {
  const $ = (id) => document.getElementById(id);
  const notePane = document.querySelector(".note-pane");
  const vis = () => [".pdf-pane", ".note-pane"].map((s) => getComputedStyle(document.querySelector(s)).visibility);
  const view = () => $("split").dataset.view;
  out.narrow = matchMedia(NARROW_QUERY).matches;
  const pane = initPaneSwitch({ split: $("split"), switcher: $("viewSwitch"), back: $("backToNote"), notePane });
  out.start = {view: view(), vis: vis(), switch_shown: getComputedStyle($("viewSwitch")).display !== "none"};
  $("viewSwitch").querySelector('[data-view="pdf"]').click();
  out.after_pdf = {view: view(), vis: vis(), pressed: [...$("viewSwitch").querySelectorAll("button")].map((b) => b.getAttribute("aria-pressed"))};
  $("viewSwitch").querySelector('[data-view="note"]').click();
  out.after_note = {view: view(), vis: vis()};
  // 칩 → PDF(goToPage가 pane.jump()을 부른다) → "← 노트로": 노트 위치·초점이 돌아온다
  const note = $("note");
  let chip = null;
  for (let i = 0; i < 80; i++) {
    const para = document.createElement("p");
    para.textContent = `실험 결과와 근거 쪽을 설명하는 긴 문장입니다 ${i}. `.repeat(4);
    if (i === 50) { chip = document.createElement("button"); chip.className = "ptag ptag-fact"; chip.dataset.page = "3"; chip.textContent = "p.3"; para.append(chip); }
    note.append(para);
  }
  chip.addEventListener("click", () => pane.jump());
  const sc = $("noteScroll");
  chip.scrollIntoView({block: "center"});
  const before = sc.scrollTop;
  chip.click();
  out.jumped = {view: view(), back_hidden: $("backToNote").hidden, focus_back: document.activeElement === $("backToNote"), vis: vis()};
  $("backToNote").click();
  out.returned = {view: view(), moved: Math.abs(sc.scrollTop - before), before: Math.round(before), focus_chip: document.activeElement === chip,
                  back_hidden: $("backToNote").hidden};
  // 다시 그려 바뀐 요소(마인드맵 노드처럼 data-id가 같은 새 요소)로 돌아온다
  const node = document.createElement("button");
  node.dataset.id = "s2.1"; node.textContent = "잎"; note.append(node);
  node.addEventListener("click", () => pane.jump());
  node.dispatchEvent(new PointerEvent("pointerdown", {bubbles: true}));
  node.click();
  const fresh = node.cloneNode(true); node.replaceWith(fresh);
  $("backToNote").click();
  out.redrawn = {focus_fresh: document.activeElement === fresh, view: view()};
  // 주소의 #page=N으로 열 때(사용자가 누르지 않은 이동): 보기만 바꾸고 초점은 옮기지 않는다
  document.activeElement?.blur();
  pane.jump({focus: false});
  out.auto = {view: view(), focus_back: document.activeElement === $("backToNote"), back_hidden: $("backToNote").hidden};
  $("backToNote").click();
  // 글자 크기: 기본 보통 → 크게 누르면 본문이 커지고 기억 → 다시 열 때(새 단추 묶음) 크게 → 저장소가 막혀도 동작
  try { localStorage.removeItem("pw.fontSize"); } catch { /* 무시 */ }
  const px = () => parseFloat(getComputedStyle(note).fontSize);
  initFontSize($("fontSize"));
  out.fs = {start: document.documentElement.dataset.fs, m: px()};
  $("fontSize").querySelector('[data-fs="l"]').click();
  out.fs.l = px(); out.fs.stored = localStorage.getItem("pw.fontSize");
  out.fs.pressed = [...$("fontSize").querySelectorAll("button")].map((b) => b.getAttribute("aria-pressed"));
  delete document.documentElement.dataset.fs;
  initFontSize($("fontSize").cloneNode(true));
  out.fs.reload = document.documentElement.dataset.fs;
  $("fontSize").querySelector('[data-fs="s"]').click();
  out.fs.s = px();
  localStorage.setItem("pw.fontSize", "<b>x</b>");                    // 엉뚱한 값은 보통으로
  delete document.documentElement.dataset.fs;
  initFontSize($("fontSize").cloneNode(true));
  out.fs.bad_value = document.documentElement.dataset.fs;
  Object.defineProperty(window, "localStorage", {configurable: true, get() { throw new DOMException("blocked", "SecurityError"); }});
  delete document.documentElement.dataset.fs;
  const g = $("fontSize").cloneNode(true);
  initFontSize(g);
  out.fs.blocked_start = document.documentElement.dataset.fs;
  g.querySelector('[data-fs="l"]').click();
  out.fs.blocked_click = document.documentElement.dataset.fs;
  // PDF 칸 두 손가락 확대: 손가락 사이가 두 배가 되면 배율도 두 배, 페이지 확대(기본 동작)는 막는다
  const fake = {currentScale: 1}, el = $("pdfScroll");
  pinchZoom(el, () => fake);
  const touch = (id, x) => new Touch({identifier: id, target: el, clientX: x, clientY: 100});
  el.dispatchEvent(new TouchEvent("touchstart", {touches: [touch(1, 100), touch(2, 200)], bubbles: true, cancelable: true}));
  const move = new TouchEvent("touchmove", {touches: [touch(1, 50), touch(2, 250)], bubbles: true, cancelable: true});
  el.dispatchEvent(move);
  await new Promise((r) => requestAnimationFrame(() => r()));
  out.pinch = {prevented: move.defaultPrevented, scale: fake.currentScale};
  el.dispatchEvent(new TouchEvent("touchend", {touches: [], bubbles: true}));
  const one = new TouchEvent("touchmove", {touches: [touch(1, 80)], bubbles: true, cancelable: true});
  el.dispatchEvent(one);
  out.pinch.one_finger_prevented = one.defaultPrevented;                // 한 손가락은 스크롤(막지 않음)
  out.scroll_width = document.documentElement.scrollWidth;
} catch (e) { out.error = String(e && e.stack || e); }
parent.postMessage(JSON.stringify(out), "*");
</script>
"""


def run_view(chrome, tmp):
    page = (STATIC / "paper.html").read_text("utf-8")
    page = re.sub(r"<script\b[^>]*>.*?</script>\s*", "", page, flags=re.S)
    page = page.replace('"/static/', f'"{STATIC.as_uri()}/')
    script = VIEW.replace("__MODULE__", (STATIC / "js" / "view.js").as_uri())
    (tmp / "page.html").write_text(page.replace("</body>", script + "</body>"), "utf-8")
    return run_outer(chrome, tmp, ("--allow-file-access-from-files", "--touch-events=enabled"))


@unittest.skipUnless(find_chrome(), "Chrome 없음")
class ViewSwitchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix="pw-view-", ignore_cleanup_errors=True)
        cls.addClassCleanup(tmp.cleanup)
        cls.res = run_view(find_chrome(), Path(tmp.name))

    def test_every_size_ran(self):
        self.assertEqual(sorted(self.res), sorted(f"{w}x{h}" for w, h in SIZES))
        for key, r in self.res.items():
            with self.subTest(size=key):
                self.assertNotIn("error", r, r.get("error"))
                self.assertEqual(r["narrow"], r["vp"][0] <= NARROW)
                self.assertLessEqual(r["scroll_width"], r["vp"][0])

    def test_switch_shows_one_pane_on_narrow_only(self):
        for key, r in self.res.items():
            with self.subTest(size=key):
                self.assertEqual(r["start"]["view"], "note")
                self.assertEqual(r["start"]["switch_shown"], r["narrow"])
                self.assertEqual(r["after_pdf"]["pressed"], ["true", "false"])
                if r["narrow"]:
                    self.assertEqual(r["start"]["vis"], ["hidden", "visible"])
                    self.assertEqual(r["after_pdf"]["vis"], ["visible", "hidden"])
                    self.assertEqual(r["after_note"]["vis"], ["hidden", "visible"])
                else:                                                  # 데스크톱은 늘 나란히
                    self.assertEqual(r["after_pdf"]["vis"], ["visible", "visible"])

    def test_chip_jumps_to_pdf_and_back_restores_place(self):
        for key, r in self.res.items():
            with self.subTest(size=key):
                j, b = r["jumped"], r["returned"]
                if r["narrow"]:
                    self.assertEqual((j["view"], j["back_hidden"], j["focus_back"]), ("pdf", False, True))
                    self.assertEqual(j["vis"], ["visible", "hidden"])
                    self.assertEqual((b["view"], b["back_hidden"], b["focus_chip"]), ("note", True, True))
                    self.assertGreater(b["before"], 0)
                    self.assertLessEqual(b["moved"], 1)                  # 보던 위치 그대로
                    self.assertEqual(r["redrawn"], {"focus_fresh": True, "view": "note"})
                    self.assertEqual(r["auto"], {"view": "pdf", "focus_back": False, "back_hidden": False})
                else:
                    self.assertEqual((j["view"], j["back_hidden"]), ("note", True))   # 넓은 화면은 바꾸지 않는다
                    self.assertEqual(r["auto"]["view"], "note")

    def test_font_size_is_remembered_and_survives_blocked_storage(self):
        for key, r in self.res.items():
            f = r["fs"]
            with self.subTest(size=key):
                self.assertEqual(f["start"], "m")
                self.assertGreater(f["l"], f["m"])
                self.assertLess(f["s"], f["m"])
                self.assertEqual(f["stored"], "l")
                self.assertEqual(f["pressed"], ["false", "false", "true"])
                self.assertEqual(f["reload"], "l")
                self.assertEqual(f["bad_value"], "m")
                self.assertEqual((f["blocked_start"], f["blocked_click"]), ("m", "l"))
                if r["vp"][0] <= PHONE:                                 # M4: 휴대폰 본문은 "작게"도 16px 이상
                    self.assertGreaterEqual(f["s"], 16)

    def test_pinch_zooms_pdf_only(self):
        for key, r in self.res.items():
            with self.subTest(size=key):
                self.assertEqual(r["pinch"], {"prevented": True, "scale": 2, "one_finger_prevented": False})


# ── 휴대폰 막대: 위쪽 고정 영역이 화면 높이의 20% 이하, 나머지는 ⋯(실제 more.js)로 펼친다 ──

BAR_SIZES = [(360, 640), (390, 664), (390, 844), (430, 932), (844, 390), (768, 1024), (1024, 768), (1440, 900)]
BAR_TABS = {"explain": "noteScroll", "translate": "trScroll", "assistant": "asScroll", "mindmap": "mmView", "related": "rpScroll", "tutor": "tuScroll"}

BAR = r"""<script type="module">
const out = {vp: [innerWidth, innerHeight], tabs: {}};
try {
  const $ = (id) => document.getElementById(id);
  const long = "A Pretend Long Title: Sample Methods Here ".repeat(6) + "Supercalifragilisticexpialidocious".repeat(4);
  $("title").textContent = long;
  for (const id of ["readBtn", "runSelect", "exportBtn", "tocSelect", "trRun", "mmExport", "mmExportRelWrap", "tuRestart"]) $(id).hidden = false;
  for (const id of ["runSelect", "trRun", "asWho", "asConv", "tocSelect"]) { const o = document.createElement("option"); o.textContent = id === "asWho" ? "보안 위협모델" : long; o.value = "s1"; $(id).append(o); }
  for (const t of ["✓ 지도", "2 설명", "3 질문", "4 한 장 노트"]) { const li = document.createElement("li"), b = document.createElement("button"); li.className = "tu-stage"; b.textContent = t; li.append(b); $("tuStages").append(li); }
  $("tuMore").textContent = "$12.99+? ▾";
  $("rpStatus").className = "rp-status small warn"; $("rpStatus").textContent = long; $("mmStatus").textContent = long;
  $("trStatus").hidden = false; $("trStatus").innerHTML = `<div class="tr-status-line"><span class="badge run">실행 중</span><span class="tr-status-text">${long}</span><code class="small">${long}</code><button class="btn small" type="button">취소</button></div><div class="tr-bar"><span></span></div>`;
  for (const id of ["asInfo", "tuLine"]) $(id).textContent = long;
  for (const id of ["note", "trDoc", "asLog", "tuDoc", "rpList"]) $(id).textContent = "실험 결과와 근거 쪽을 설명하는 긴 문장입니다. ".repeat(200);
  // lanbar.js가 붙이는 것과 같은 요소(배지·로그아웃·짧은 배지)
  const lan = document.createElement("span"); lan.className = "lan-badge"; lan.textContent = "LAN 접속 · HTTP(암호화 없음)"; lan.dataset.more = "";
  const bye = document.createElement("button"); bye.className = "btn small"; bye.textContent = "로그아웃"; bye.id = "bye"; bye.dataset.more = "";
  document.querySelector(".topbar").append(lan, bye);
  const s = document.createElement("span"); s.className = "more-badge"; s.textContent = "Tailscale"; $("moreBtn").append(s);
  await import("__MODULE__");
  const btn = $("moreBtn"), box = $("moreBox");
  const seen = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.left >= -1 && r.right <= innerWidth + 1; };
  const place = () => [...document.querySelectorAll("[data-more]")].map((e) => `${e.parentElement.id || e.parentElement.className}:${[...e.parentElement.children].indexOf(e)}:${e.id || e.className}`).join("|");
  const key = (k) => document.activeElement.dispatchEvent(new KeyboardEvent("keydown", {key: k, bubbles: true}));
  const tabs = __TABS__, ids = Object.keys(tabs), cap = (t) => "panel" + t[0].toUpperCase() + t.slice(1);
  out.btn = seen(btn); out.short = seen(s); out.full = seen(lan);
  for (const t of ids) {
    ids.forEach((x) => { $(cap(x)).hidden = x !== t; });
    const top = () => Math.round($(tabs[t]).getBoundingClientRect().top * 10) / 10, p0 = place(), r = {top: top()};
    const bars = [...$(cap(t)).querySelectorAll("button, select, input, label")].filter((e) => !e.closest("[hidden], .note-scroll, form, .mm-view, .mm-detail, .explain-cover"));
    const before = new Set(bars.filter(seen));
    r.closed = bars.filter(seen).length;
    btn.click();
    r.open = {hidden: box.hidden, expanded: btn.getAttribute("aria-expanded"), shift: top() - r.top > 0,
      logout: seen(bye), lan: seen(lan), font: seen($("fontSize")), run: seen($("runSelect")), vault: seen($("exportBtn")), read: seen($("readBtn")),
      lost: bars.filter((e) => !before.has(e) && !seen(e)).map((e) => e.id || e.className || e.tagName), outside: [...box.children].filter((e) => !seen(e) && !e.matches(":empty")).map((e) => e.id || e.className)};
    key("Escape");
    r.closed_again = {hidden: box.hidden, expanded: btn.getAttribute("aria-expanded"), same: place() === p0, top: top()};
    out.tabs[t] = r;
  }
  const height = (e) => Math.round(e.getBoundingClientRect().height);
  out.toolbars = [height(document.querySelector(".pdf-toolbar")), ...["panelMindmap", "panelTutor"].map((p) => { ids.forEach((x) => { $(cap(x)).hidden = cap(x) !== p; }); return height($(p).querySelector(".note-toolbar")); })];
  const tb = [...document.querySelectorAll(".pane-tabs [role=tab]")].map((e) => e.getBoundingClientRect());
  out.tab_line = new Set(tb.map((r) => Math.round(r.top))).size === 1 && tb.every((r) => r.left >= 0 && r.right <= innerWidth + 0.5);
  out.title = [height($("title")), Math.round($("title").getBoundingClientRect().width)];
  // 바깥 누르기·목차 고르기·다른 단추(튜터 비용)로 열기·Esc 뒤 초점
  btn.click(); document.querySelector(".pane-tabs").dispatchEvent(new PointerEvent("pointerdown", {bubbles: true})); out.outside_closed = box.hidden;
  $("tuMore").focus(); $("tuMore").click(); out.by_cost = {hidden: box.hidden, inside: box.contains(document.activeElement), expanded: $("tuMore").getAttribute("aria-expanded")};
  key("Escape"); out.by_cost.back = document.activeElement === $("tuMore"); out.by_cost.closed = box.hidden;
  // Canvas 내보내기(막대의 단추): 처음 누르면 상자만 열고(내보내기 처리기는 돌지 않음), 상자 안에서 누르면 실행
  ids.forEach((x) => { $(cap(x)).hidden = x !== "mindmap"; });
  let runs = 0; $("mmExport").addEventListener("click", () => { runs++; });
  $("mmExport").click(); out.canvas = {runs, open: !box.hidden, moved: box.contains($("mmExport")) && box.contains($("mmExportRelWrap"))};
  if (!box.hidden) { $("mmExport").click(); out.canvas.runs2 = runs; key("Escape"); out.canvas.back = $("panelMindmap").contains($("mmExport")); }
  ids.forEach((x) => { $(cap(x)).hidden = x !== "explain"; });
  btn.click(); $("tocSelect").dispatchEvent(new Event("change", {bubbles: true})); out.toc_closed = box.hidden;
  $("panelExplain").classList.add("covered"); btn.click(); out.covered_toc = box.contains($("tocSelect")); key("Escape"); $("panelExplain").classList.remove("covered");
  $("split").dataset.view = "pdf"; btn.click(); out.pdf = {toc: box.contains($("tocSelect")), font: box.contains($("fontSize")), top: Math.round($("pdfScroll").getBoundingClientRect().top)}; key("Escape");
  out.scroll_width = document.documentElement.scrollWidth;
} catch (e) { out.error = String(e && e.stack || e); }
parent.postMessage(JSON.stringify(out), "*");
</script>
"""

BAR_LIST = r"""<script>
(() => { const $ = (id) => document.getElementById(id), seen = (e) => e.getBoundingClientRect().height > 0;
  $("genState").textContent = "작업 보류 중 · 진행 3건 " + "Supercalifragilisticexpialidocious".repeat(4);
  const top = Math.round(document.querySelector('section[aria-labelledby="papersTitle"]').getBoundingClientRect().top), bar = document.querySelector(".topbar").getBoundingClientRect().bottom;
  const out = {vp: [innerWidth, innerHeight], list: top, bar, gen_btn: seen($("genMore")), grid: seen($("topGrid")), width: document.documentElement.scrollWidth};
  document.querySelector(".list-main").classList.add("gen-open");
  out.grid_open = seen($("topGrid")); out.form_open = seen($("upForm")) && seen($("jobs"));
  parent.postMessage(JSON.stringify(out), "*"); })();
</script>
"""


def phone_bar(w, h):
    return w <= PHONE or (w <= NARROW and h <= 500)                          # app.css·more.js의 휴대폰 막대 경계


@unittest.skipUnless(find_chrome(), "Chrome 없음")
class PhoneBarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = cls.run_page("paper.html", BAR.replace("__MODULE__", (STATIC / "js" / "more.js").as_uri()).replace("__TABS__", json.dumps(BAR_TABS)))
        cls.lst = cls.run_page("index.html", BAR_LIST)

    @classmethod
    def run_page(cls, name, script):
        tmp = tempfile.TemporaryDirectory(prefix="pw-bar-", ignore_cleanup_errors=True)
        cls.addClassCleanup(tmp.cleanup)
        page = re.sub(r"<script\b[^>]*>.*?</script>\s*", "", (STATIC / name).read_text("utf-8"), flags=re.S).replace('"/static/', f'"{STATIC.as_uri()}/')
        (Path(tmp.name) / "page.html").write_text(page.replace("</body>", script + "</body>"), "utf-8")
        return run_outer(find_chrome(), Path(tmp.name), ("--allow-file-access-from-files",), BAR_SIZES)

    def each(self, res=None):
        res = res or self.res
        self.assertEqual(sorted(res), sorted(f"{w}x{h}" for w, h in BAR_SIZES))
        for r in res.values():
            self.assertNotIn("error", r, r.get("error"))
        return [(r, phone_bar(*r["vp"])) for r in res.values()]

    def test_fixed_top_is_at_most_20_percent_in_every_tab(self):              # H1(세로 휴대폰), 가로는 본문이 120px 이상
        for r, phone in self.each():
            with self.subTest(size=r["vp"]):
                w, h = r["vp"]
                if not phone:
                    continue
                for tab, t in r["tabs"].items():
                    self.assertLessEqual(t["top"], h * 0.2 if h > w else h - MIN_SCROLL, (tab, t))
                    self.assertLessEqual(t["closed_again"]["top"], t["top"], tab)
                    self.assertFalse(t["open"]["shift"], f"{tab}: 펼쳐도 막대는 높아지지 않는다(상자가 겹쳐 보인다)")
                self.assertLessEqual(r["pdf"]["top"], h * 0.2 if h > w else h - MIN_SCROLL)
                self.assertEqual(r["toolbars"], [41, 41, 41])                     # 낮은 화면에서도 눌려 줄지 않는다

    def test_every_control_stays_reachable(self):
        for r, phone in self.each():
            with self.subTest(size=r["vp"]):
                if not phone:
                    continue
                self.assertEqual((r["btn"], r["short"], r["full"]), (True, True, False))
                for tab, t in r["tabs"].items():
                    o = t["open"]
                    self.assertEqual((o["hidden"], o["expanded"]), (False, "true"), tab)
                    self.assertEqual(o["lost"], [], f"{tab}: 닫힌 막대에도 펼친 상자에도 없는 기능")
                    self.assertEqual(o["outside"], [], tab)
                    self.assertTrue(all(o[k] for k in ("logout", "lan", "font", "run", "vault", "read")), (tab, o))
                    self.assertEqual(t["closed_again"]["same"], True, f"{tab}: 닫으면 제자리")
                    self.assertEqual((t["closed_again"]["hidden"], t["closed_again"]["expanded"]), (True, "false"))

    def test_title_and_tabs_stay_on_one_line(self):                            # H3(긴 제목)
        for r, _ in self.each():
            with self.subTest(size=r["vp"]):
                self.assertTrue(r["tab_line"])
                self.assertLessEqual(r["scroll_width"], r["vp"][0])
                self.assertLessEqual(r["title"][0], 30)
                self.assertGreaterEqual(r["title"][1], 60)

    def test_box_closes_and_returns_focus(self):
        for r, phone in self.each():
            with self.subTest(size=r["vp"]):
                if not phone:
                    continue
                self.assertTrue(r["outside_closed"])
                self.assertTrue(r["toc_closed"])
                self.assertEqual(r["canvas"], {"runs": 0, "open": True, "moved": True, "runs2": 1, "back": True})
                self.assertEqual(r["by_cost"], {"hidden": False, "inside": True, "expanded": "true", "back": True, "closed": True})
                self.assertFalse(r["covered_toc"], "튜터가 덮은 해설의 목차는 꺼내지 않는다")
                self.assertEqual((r["pdf"]["toc"], r["pdf"]["font"]), (False, True))

    def test_wide_screens_are_untouched(self):
        for r, phone in self.each():
            with self.subTest(size=r["vp"]):
                if phone:
                    continue
                self.assertEqual((r["btn"], r["short"], r["full"]), (False, False, True))
                self.assertEqual(r["canvas"], {"runs": 1, "open": False, "moved": False})      # 넓은 화면은 바로 내보낸다
                for tab, t in r["tabs"].items():
                    self.assertEqual((t["open"]["hidden"], t["open"]["expanded"], t["closed_again"]["same"]), (True, "false", True), tab)

    def test_list_shows_papers_first_on_phones(self):
        for r, phone in self.each(self.lst):
            with self.subTest(size=r["vp"]):
                w, h = r["vp"]
                self.assertLessEqual(r["width"], w)
                self.assertEqual((r["gen_btn"], r["grid"]), (phone, not phone))
                self.assertTrue(r["grid_open"] and r["form_open"])
                if phone and h > w:
                    self.assertLessEqual(r["bar"], h * 0.2)
                    self.assertLessEqual(r["list"], h * 0.2)                       # 논문 목록이 첫 화면의 80% 이상

    def test_more_script_is_loaded_and_builds_no_html(self):
        js = (STATIC / "js" / "more.js").read_text("utf-8")
        self.assertNotRegex(js, r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(|fetch\(|https?://")
        query = re.search(r'matchMedia\("([^"]+)"\)', js).group(1)
        self.assertIn(f"@media {query} {{", (STATIC / "css" / "app.css").read_text("utf-8"), "more.js와 app.css의 경계가 같다")
        for page in ("index.html", "paper.html", "ideas.html", "reading.html", "settings.html"):
            self.assertIn('src="/static/js/more.js"', (STATIC / page).read_text("utf-8"))


if __name__ == "__main__":
    unittest.main()
