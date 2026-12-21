"""휴대폰 화면 개선(묶음 A·B)을 헤드리스 Chrome으로 잰다: 읽던 위치 기억, 읽기 설정 시트("Aa"), 지금 절 줄, 번역 보기 방식·문단별 원문,
조교 입력창, 화면 색 수동 전환, 목록 카드 전체 열기. 실제 paper.html·index.html·app.css·js/*.js를 쓰되 서버는 없다(translate.js는 fetch를 모의 응답으로
바꾼다). 모두 file:// 로컬 파일이며 바깥 주소를 부르지 않는다. Chrome이 없으면 건너뛴다. 저장소(localStorage)가 비었거나 이전 값(pw.fontSize=1.15,
pw.trMode=pair)이거나 깨졌거나 막혔을 때도 본다. 번역·해설이 없을 때의 생성 단추도 본다. 화면 크기 틀(iframe 여러 개)은 test_layout.run_outer를 쓴다."""
import json
import re
import tempfile
import unittest
from pathlib import Path

from test_layout import PHONE, STATIC, find_chrome, run_outer, scene_module

JS = (STATIC / "js").as_uri() + "/"
CSS = (STATIC / "css" / "app.css").as_uri()
MIN_SCROLL = 120
SIZES_M = [(390, 844), (360, 640), (320, 568), (844, 390), (1024, 768), (1440, 900)]   # 휴대폰 세로 셋·가로·태블릿·데스크톱


def is_phone(w, h):
    return w <= PHONE or (w <= 900 and h <= 500)                  # app.css·js/view.js PHONE_QUERY


def page_of(name):
    html = re.sub(r"<script\b[^>]*>.*?</script>\s*", "", (STATIC / name).read_text("utf-8"), flags=re.S)
    return html.replace('"/static/', f'"{STATIC.as_uri()}/')


# ── 장면 1: paper.html 위에서 읽던 위치·읽기 설정 시트·지금 절·번역·조교 입력창 ──
PAPER = r"""
const $ = (id) => document.getElementById(id);
const BASE = "__JS__";
const frames = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const press = (el, key) => el.dispatchEvent(new KeyboardEvent("keydown", {key, bubbles: true}));
// 저장은 pos.js의 250ms 타이머가 한다: 시간이 아니라 저장된 값을 기다린다(느린 컴퓨터에서 앞뒤가 바뀐다)
const until = async (f) => { for (let i = 0; i < 120 && !f(); i++) await sleep(50); return f(); };
// 크기별 iframe은 localStorage를 같이 쓴다(file://): 위치 칸이 섞이지 않게 citekey를 크기마다 다르게 한다(시작할 때 남의 칸도 지우지 않는다. 프로필은 실행마다 새것)
const CK = `ck-${innerWidth}x${innerHeight}`;
const stored = () => JSON.parse(localStorage.getItem("pw.pos." + CK) || "{}");
const phone = matchMedia("(max-width: 760px), (max-width: 900px) and (max-height: 500px)").matches;
out.phone = phone;
const longTitle = "A Very Long Section Title ".repeat(8) + "Supercalifragilisticexpialidocious".repeat(3);   // 200자 넘는 영문 제목
const fill = "실험 결과와 근거 쪽을 설명하는 긴 문장입니다. ".repeat(60);
localStorage.setItem("pw.fontSize", "1.15");                    // 이전 값(단계 이름이 아님) → 보통으로
localStorage.setItem("pw.lineHeight", "oops");
localStorage.setItem("pw.trMode", "pair");                      // 사용자가 이미 고른 값은 휴대폰에서도 따른다
localStorage.setItem("pw.pos." + CK, JSON.stringify({note: {id: "sec4", r: 0.5}, tr: {id: "p40", r: 0.5}}));

// 해설: 절 6개(둘째 절 제목은 아주 길다) + 목차 선택 상자
const opts = [Object.assign(document.createElement("option"), {value: "", textContent: "목차 — 절로 가기"})];
for (let i = 1; i <= 6; i++) {
  const s = document.createElement("section"); s.id = `sec${i}`;
  const h = document.createElement("h2"); h.textContent = `${i}. ${i === 2 ? longTitle : "절 " + i}`;
  const p = document.createElement("p"); p.textContent = fill; s.append(h, p); $("note").append(s);
  opts.push(Object.assign(document.createElement("option"), {value: s.id, textContent: h.textContent}));
}
$("tocSelect").replaceChildren(...opts); $("tocSelect").hidden = false;

const pos = await import(BASE + "pos.js");
const SEC = "#note > section[id]", sc = $("noteScroll");
const mkNote = (ck) => pos.trackPos({citekey: ck, kind: "note", scroller: sc, sel: SEC, idOf: (e) => e.id});
mkNote(CK).ready();
const a = pos.anchorAt(sc, SEC);
out.restore = {id: a && a.el.id, ratio: a && a.ratio};
// 스크롤하면 그 자리를 적는다(번역 칸의 값은 그대로 둔다)
sc.scrollTop += $("sec2").getBoundingClientRect().top - sc.getBoundingClientRect().top + 10;
await until(() => stored().note?.id === "sec2");
out.saved = stored();
// 깨졌거나 맞지 않는 값은 조용히 맨 위
out.bad = [];
for (const v of ["{bad", "[1]", "null", '"x"', '{"note":{"id":5,"r":"x"}}', '{"note":{"id":"nope","r":0.5}}', '{"note":"x"}', '{"note":{"id":"sec3","r":"NaN"}}']) {
  localStorage.setItem("pw.pos.ckbad", v); sc.scrollTop = 0; mkNote("ckbad").ready(); out.bad.push(sc.scrollTop);
}
sc.scrollTop = 0;

// 읽기 설정: 글자 크기(이전 값 1.15 → 보통)·줄 간격(엉뚱한 값 → 보통), 두 묶음이 같이 움직인다
const vw = await import(BASE + "view.js");
vw.initFontSize($("fontSize"), document.documentElement, [$("aaFs")]); vw.initLineHeight([$("aaLh")]);
const pressed = (g) => [...g.querySelectorAll("button")].map((b) => (b.getAttribute("aria-pressed") === "true" ? "1" : "0")).join("");
out.choice = {fs: document.documentElement.dataset.fs, lh: document.documentElement.dataset.lh, fs_pressed: [pressed($("fontSize")), pressed($("aaFs"))]};
$("aaFs").querySelector('[data-fs="l"]').click(); $("aaLh").querySelector('[data-lh="w"]').click();
out.choice.after = {fs: document.documentElement.dataset.fs, lh: document.documentElement.dataset.lh, fs_pressed: [pressed($("fontSize")), pressed($("aaFs"))],
  stored: [localStorage.getItem("pw.fontSize"), localStorage.getItem("pw.lineHeight")], var: getComputedStyle(document.documentElement).getPropertyValue("--read-lh").trim(),
  px: parseFloat(getComputedStyle($("note")).fontSize)};
$("aaFs").querySelector('[data-fs="m"]').click(); $("aaLh").querySelector('[data-lh="n"]').click();

// 지금 절 줄·"Aa" 단추·시트
const rd = (await import(BASE + "reader.js")).initReader();
rd.refresh();
const bar = $("secBar");
out.sec = {shown: vis(bar), h: Math.round(bar.getBoundingClientRect().height), top: Math.round(sc.getBoundingClientRect().top), name: $("secName").textContent};
sc.scrollTop = 0; sc.scrollTop += $("sec3").getBoundingClientRect().top - sc.getBoundingClientRect().top + 5; await frames();
out.sec.name3 = $("secName").textContent;
const tabsSel = (on) => { for (const t of ["Explain", "Translate", "Assistant"]) $("tab" + t).setAttribute("aria-selected", String(t === on)); };
out.aa = {};
for (const t of ["Explain", "Translate", "Assistant"]) { tabsSel(t); out.aa[t] = getComputedStyle($("aaBtn")).display; }
tabsSel("Explain");
const box = $("sheet").querySelector(".sheet"), vp = [innerWidth, innerHeight];
const settle = () => { getComputedStyle(box).transform; box.getAnimations().forEach((a) => a.finish()); };   // 시트가 다 올라온 자리를 잰다(시간을 쓰지 않아 저장 타이머는 그대로)
$("aaBtn").click(); settle();
let r = box.getBoundingClientRect();
out.sheet = {open: !$("sheet").hidden, aa: !$("sheetAa").hidden, toc: !$("sheetToc").hidden, mode_row: !$("aaModeRow").hidden, expanded: $("aaBtn").getAttribute("aria-expanded"),
  focus: document.activeElement === box, inside: r.left >= -0.5 && r.right <= vp[0] + 0.5 && r.bottom <= vp[1] + 0.5, h: Math.round(r.height), vh: vp[1], width: document.documentElement.scrollWidth};
press(document, "Escape");
out.sheet.closed = {hidden: $("sheet").hidden, expanded: $("aaBtn").getAttribute("aria-expanded"), focus_back: document.activeElement === $("aaBtn")};
tabsSel("Translate"); $("aaBtn").click(); out.sheet.mode_row_translate = !$("aaModeRow").hidden;
$("sheet").querySelector(".sheet-back").click(); out.sheet.back_closed = $("sheet").hidden;
tabsSel("Explain");
const changes = []; $("tocSelect").addEventListener("change", (e) => changes.push(e.target.value));
bar.click(); settle();
const items = [...$("sheetToc").querySelectorAll("button")];
r = box.getBoundingClientRect();
out.toc = {open: !$("sheet").hidden, shown: !$("sheetToc").hidden, n: items.length, current: ($("sheetToc").querySelector("[aria-current]") || {}).textContent, width: document.documentElement.scrollWidth,
  fits: r.left >= -0.5 && r.right <= vp[0] + 0.5 && box.scrollWidth <= box.clientWidth + 1};
items[4].click();
out.toc.changes = changes; out.toc.closed = $("sheet").hidden;

// 번역: 실제 translate.js(서버 없이 모의 응답). 보기 방식 기본값·문단별 원문·읽던 문단·두 묶음 동기
const tr = await import(BASE + "translate.js");
out.modes = [tr.trModeFor(null, true), tr.trModeFor("pair", true), tr.trModeFor("ko", false), tr.trModeFor("<b>x</b>", true), tr.trModeFor("1.15", false), tr.trModeFor(null, false)];
const rows = Array.from({length: 60}, (_, i) => ({id: `p${i + 1}`, page: Math.floor(i / 6) + 1, pages: [Math.floor(i / 6) + 1], kind: "text",
  src: `English source paragraph ${i + 1}. `.repeat(8), ko: `한국어 번역 문단 ${i + 1}입니다. `.repeat(8)}));
const detail = {translations: [{run_id: "r1", status: "passed", translation: true, created: "2026-12-01T00:00:00", source: "pipeline"}], default_translation: "r1",
  pdf_available: true, translate_source: "pipeline"};
const body = {run: {citekey: CK}, citekey: CK, title: "T", check: "passed", model: "m", created: "2026-12-01T00:00:00", pages: 10, chunks: 3, totals: {}, stats: {},
  glossary: [], warnings: [], reading_order: {}, paragraphs: rows};
window.fetch = async (url) => new Response(JSON.stringify(String(url).includes("/api/translations/") ? body : {jobs: []}), {status: 200, headers: {"Content-Type": "application/json"}});
const jumps = [];
localStorage.setItem("pw.trMode", "pair");
tr.initTranslate({citekey: CK, detail, goToPage: (n) => jumps.push(n)});
for (let i = 0; i < 60 && document.querySelectorAll("#trDoc .tr-row").length < 60; i++) await sleep(50);
out.tr = {rows: document.querySelectorAll("#trDoc .tr-row").length, mode_ko_stored_pair: $("trDoc").classList.contains("mode-ko")};   // 저장된 "pair"는 휴대폰에서도 따른다
$("aaMode").querySelector('[data-mode="ko"]').click();
out.tr.after_ko = {ko: $("trDoc").classList.contains("mode-ko"), stored: localStorage.getItem("pw.trMode"), pressed: [pressed($("trMode")), pressed($("aaMode"))]};
await until(() => stored().note?.id === "sec3");                                       // 위에서 옮긴 해설 자리가 저장된 뒤에 숨긴다
out.tr.note_before = stored().note;
$("panelExplain").hidden = true; $("panelTranslate").hidden = false;                   // 번역 탭이 처음 보인다 → 읽던 문단으로
await frames(); await sleep(300);
const t = pos.anchorAt($("trScroll"), "#trDoc .tr-row[data-id]");
out.tr.restore = {id: t && t.el.dataset.id, ratio: t && t.ratio};
const row0 = document.querySelector("#trDoc .tr-row"), orig = row0.querySelector(".tr-orig"), src = row0.querySelector(".tr-src");
out.tr.before = {src: getComputedStyle(src).display, orig: getComputedStyle(orig).display, expanded: orig.getAttribute("aria-expanded"), text: orig.textContent};
orig.click();
out.tr.open = {show: row0.classList.contains("show-src"), src: getComputedStyle(src).display, text: orig.textContent, expanded: orig.getAttribute("aria-expanded"), jumps: jumps.length};
press(orig, "Enter"); press(orig, " ");
out.tr.keys = jumps.length;                                                              // 단추의 Enter·Space는 PDF로 보내지 않는다
row0.querySelector(".tr-ko").click();
out.tr.row_click = jumps.slice();                                                       // 문단 글을 누르면 그 쪽으로(지금까지와 같다)
$("trRun").dispatchEvent(new Event("change"));
for (let i = 0; i < 40 && document.querySelectorAll("#trDoc .tr-row").length < 60; i++) await sleep(50);
await sleep(50);
out.tr.kept = document.querySelector("#trDoc .tr-row").classList.contains("show-src");   // 다시 그려도 펼친 문단은 펼쳐 있다
$("aaMode").querySelector('[data-mode="pair"]').click();
out.tr.pair = {ko: $("trDoc").classList.contains("mode-ko"), orig: getComputedStyle(document.querySelector("#trDoc .tr-orig")).display, stored: localStorage.getItem("pw.trMode")};
$("aaMode").querySelector('[data-mode="ko"]').click();
const trs = $("trScroll"), p10 = document.querySelector('#trDoc .tr-row[data-id="p10"]');
trs.scrollTop += p10.getBoundingClientRect().top - trs.getBoundingClientRect().top + 3;
await until(() => stored().tr?.id === "p10");
out.tr.saved = stored();
out.tr.width = document.documentElement.scrollWidth;
out.tr.body_top = Math.round(trs.getBoundingClientRect().top);

// 조교 입력창: 한 줄로 시작해 넉 줄까지, 넓은 화면은 그대로
$("panelTranslate").hidden = true; $("panelAssistant").hidden = false;
const q = $("asQ"), fit = vw.autoGrow(q), hs = [];
for (const v of ["", "첫 줄\n둘째 줄", "1\n2\n3\n4", Array(12).fill("줄").join("\n")]) { q.value = v; fit(); hs.push(Math.round(q.getBoundingClientRect().height)); }
q.value = ""; fit();
out.q = {hs, inline: q.style.height, rows: q.rows, cost: getComputedStyle($("asCost")).display, cost_text: $("asCost").textContent, width: document.documentElement.scrollWidth,
  form_bottom: Math.round($("asForm").getBoundingClientRect().bottom), vh: innerHeight, send_visible: vis($("asSend"))};

// 저장소가 막혀도 던지지 않는다
Object.defineProperty(window, "localStorage", {configurable: true, get() { throw new DOMException("blocked", "SecurityError"); }});
let blocked = "ok";
try { sc.scrollTop = 0; mkNote("ckx").ready(); vw.initFontSize($("fontSize").cloneNode(true)); vw.initLineHeight([$("aaLh").cloneNode(true)]); } catch (e) { blocked = String(e); }
out.blocked = blocked;
"""

# ── 장면 2: 화면 색 수동 전환(바깥 틀의 iframe 안에 작은 문서를 새로 열어, 저장소 상태마다 theme.js를 처음부터 실행한다) ──
THEME = r"""
const THEME = "__THEME__", CSS = "__CSS__";
const frame = (pre = "") => new Promise((res) => {
  const f = document.createElement("iframe"); f.style.cssText = "width:300px;height:160px;border:0";
  f.srcdoc = `<!doctype html><html><head><link rel="stylesheet" href="${CSS}">${pre}<script src="${THEME}"><\/script></head><body><button type="button" data-theme-cycle></button></body></html>`;
  f.onload = () => res(f); document.body.append(f);
});
const snap = (f) => { const d = f.contentDocument; return [d.documentElement.getAttribute("data-theme"), getComputedStyle(d.body).backgroundColor, d.querySelector("[data-theme-cycle]").textContent]; };
const cycle = (f) => { f.contentDocument.querySelector("[data-theme-cycle]").click(); return snap(f); };
out.os_dark = matchMedia("(prefers-color-scheme: dark)").matches;       // 이 컴퓨터(또는 모의)의 시스템 설정
out.cases = {};
localStorage.removeItem("pw.theme");
let f = await frame();
out.cases.empty = {start: snap(f), steps: [cycle(f), cycle(f), cycle(f)], stored: localStorage.getItem("pw.theme")};
localStorage.setItem("pw.theme", "dark");
out.cases.stored_dark = {start: snap(await frame())};
localStorage.setItem("pw.theme", "<b>x</b>");
out.cases.garbage = {start: snap(await frame())};
localStorage.removeItem("pw.theme");
f = await frame(`<script>Object.defineProperty(window, "localStorage", {get() { throw new DOMException("blocked", "SecurityError"); }})<\/script>`);
out.cases.blocked = {start: snap(f), steps: [cycle(f), cycle(f)]};
localStorage.removeItem("pw.theme");
"""

# ── 장면 3: index.html 위에서 목록 카드 전체 열기 ──
CARDS = r"""
const $ = (id) => document.getElementById(id);
const phone = matchMedia("(max-width: 760px), (max-width: 900px) and (max-height: 500px)").matches;
const narrow = matchMedia("(max-width: 900px)").matches;
out.narrow = narrow;
const long = "Towards A Careful Study Of Many Pretend Things In Imaginary Settings ".repeat(3).slice(0, 200);
const mk = (ck, title, viewable) => `<tr data-ck="${ck}" tabindex="-1"><td>
  ${viewable ? `<a class="p-title" href="#open-${ck}">${title}</a>` : `<span class="p-title">${title}</span>`}
  <div class="p-sub"><code>${ck}</code> · Author · 2026</div>
  <div class="p-read"><button class="btn small" type="button" data-read="${ck}">읽음으로 표시</button></div></td>
  <td data-label="PDF"><span class="badge">Papers</span></td><td data-label="해설"><span class="badge ok">통과</span></td><td data-label="check"><span class="badge ok">passed</span></td>
  <td class="small nowrap" data-label="생성">2026.12.01. 10:00</td><td data-label="번역"><span class="badge muted">없음</span></td><td data-label="verified"><span class="muted">—</span></td>
  <td><div class="cell-actions">${viewable ? `<a class="btn small" href="#view-${ck}">보기</a>` : ""}<button class="btn small ghost" type="button" data-gen="${ck}">생성</button></div></td></tr>`;
$("rows").innerHTML = mk("ck1", long, true) + mk("ck2", "x".repeat(200), true) + mk("ck3", "보기 없는 논문", false);
const at = (x, y) => document.elementFromPoint(x, y);
const probe = (tr) => {
  tr.scrollIntoView({block: "center"});
  const r = tr.getBoundingClientRect(), c = (e) => { const b = e.getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2]; };
  const read = tr.querySelector("[data-read]"), view = tr.querySelector(".cell-actions a"), gen = tr.querySelector("[data-gen]");
  const corner = at(r.left + 6, r.top + 6), mid = at(r.left + r.width / 2, r.bottom - 6);
  return {w: Math.round(r.width), corner: corner && (corner.className || corner.tagName), mid: mid && (mid.className || mid.tagName),
    read: at(...c(read)) === read, view: view ? at(...c(view)) === view : null, gen: at(...c(gen)) === gen};
};
out.cards = [...document.querySelectorAll("#rows tr")].map(probe);
out.width = document.documentElement.scrollWidth;
out.theme_btn = !!document.querySelector(".topbar [data-theme-cycle]");
"""


# ── 장면 4: 번역이 없을 때의 본문 "번역 생성" 단추(실제 translate.js·more.js, 모의 작업 실행기) ──
TRGEN = r"""
const $ = (id) => document.getElementById(id);
const BASE = "__JS__", CASE = "__CASE__";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (f) => { for (let i = 0; i < 120 && !f(); i++) await sleep(50); return f(); };   // 최대 6초(폴링 2초)
const vis = (e) => !!e && e.getBoundingClientRect().width > 0 && e.getBoundingClientRect().height > 0;
const phone = matchMedia("(max-width: 760px), (max-width: 900px) and (max-height: 500px)").matches;
const job = (status, extra = {}) => ({id: "j1", citekey: "ck1", op: "translate", status, created: "2026-12-01T00:00:00", started: "2026-12-01T00:00:00", stage: "glossary", chunks: {chunks_total: 14}, ...extra});
const server = {jobs: CASE === "running" ? [job("running")] : [], posts: 0, refuse: false, taken: false, down: {jobs: false, paper: false}, hold: null,
  detail: {translations: [], default_translation: null, pdf_available: CASE !== "nopdf", translate_source: "pipeline"}};
const stopped = (status, run) => { server.jobs = [job(status)]; server.detail.translations = [{run_id: "r0", status: run, source: "pipeline", progress: {}}]; };
const body = {run: {citekey: "ck1"}, citekey: "ck1", title: "T", check: "passed", pages: 1, totals: {}, stats: {}, glossary: [], warnings: [], reading_order: {},
  paragraphs: [{id: "p1", page: 1, pages: [1], kind: "text", src: "s", ko: "번역"}]};
const reply = (data, status = 200) => new Response(JSON.stringify(data), {status, headers: {"Content-Type": "application/json"}});
window.fetch = async (url, opt = {}) => {
  const u = String(url);
  if (opt.method === "POST" && u === "/api/jobs") {
    server.posts++; await sleep(150);
    if (server.taken) { server.jobs = [job("running")]; return reply({error: "이미 대기 중입니다"}, 409); }
    if (server.refuse) return reply({error: "기록 폴더를 쓸 수 없습니다"}, 503);
    server.jobs = [job("queued")]; return reply(server.jobs[0], 201);
  }
  if (opt.method === "POST") { stopped("cancelled", "interrupted"); return reply({}); }
  if (u.includes("/api/translations/")) return reply(body);
  if (u.includes("/api/papers/")) return server.down.paper ? reply({error: "x"}, 500) : reply(server.detail);
  return server.down.jobs ? reply({error: "x"}, 500) : reply({jobs: server.jobs, hold: server.hold});
};
$("panelExplain").hidden = true; $("panelTranslate").hidden = false;
await import(BASE + "more.js");
const tr = await import(BASE + "translate.js");
tr.initTranslate({citekey: "ck1", detail: structuredClone(server.detail), goToPage: () => {}});
const btn = () => $("trGenBody");
const snap = () => {
  const b = btn(), r = b && b.getBoundingClientRect();
  const s = {body: vis(b), disabled: b ? b.disabled : null, h: r ? Math.round(r.height) : null, bottom: r ? Math.round(r.bottom) : null,
    title: ($("trEmptyTitle") || {}).textContent || null, text: $("trDoc").textContent, resume: vis($("trEmptyResume")), top_disabled: $("trGen").disabled,
    top: vis($("trGen")), width: document.documentElement.scrollWidth, posts: server.posts, status: $("trStatus").textContent};
  if (phone) {                                              // ⋯를 열어 안에 무엇이 보이는지
    $("moreBtn").click();
    const items = [...$("moreBox").querySelectorAll("button, a, select")].filter(vis);
    s.more = {open: !$("moreBox").hidden, gen: vis($("trGen")), n: items.length, texts: items.map((e) => e.textContent)};
    $("moreBtn").click();
    s.top = s.more.gen;
  }
  return s;
};
await until(() => (CASE === "nopdf" ? $("trEmptyTitle") : CASE === "running" ? $("trStatus").textContent : btn() && !btn().disabled));
await sleep(100);
out.first = snap();
if (CASE === "nopdf") { btn().click(); $("trGen").click(); await sleep(300); out.clicked = server.posts; }
if (CASE === "main") {
  server.refuse = true; btn().click(); await until(() => !$("trEmptyError").hidden && !btn().disabled);
  out.refused = {error: $("trEmptyError").textContent, ...snap()};
  server.refuse = false; server.posts = 0;
  btn().click(); btn().click(); $("trGen").click();           // 빠르게 여러 번
  out.pressed = {disabled: btn().disabled, top_disabled: $("trGen").disabled};
  await until(() => btn().hidden); out.queued = snap();
  server.jobs = [job("running")]; await until(() => $("trEmptyTitle").textContent.includes("만드는")); out.running = snap();
  stopped("failed", "failed"); await until(() => !btn().hidden); out.failed = snap();
  btn().click(); await until(() => btn().hidden);
  await until(() => $("trStatus").querySelector("button")); $("trStatus").querySelector("button").click();   // 취소
  await until(() => !btn().hidden); out.cancelled = snap();
  server.taken = true; btn().click(); await until(() => btn().hidden); await sleep(300);   // 다른 탭이 이미 시작(409)
  out.taken = {error_shown: vis($("trEmptyError")), ...snap()}; server.taken = false;
  stopped("failed", "failed"); await until(() => !btn().hidden);
  server.hold = {since: "s", reason: "r"}; server.refuse = true; btn().click(); await until(() => !btn().disabled);
  out.held = snap(); server.hold = null; server.refuse = false;
  let focus = null; $("trDoc").addEventListener("focusin", (e) => { focus = e.target.id; });   // 크기별 틀이 초점을 가져가므로 이벤트로 적는다
  server.down.jobs = true; btn().focus(); btn().click(); await until(() => btn().hidden); await sleep(300);   // 접수 뒤 조회 실패
  out.blind = {focus, ...snap()}; server.down.jobs = false;
  await until(() => $("trStatus").textContent.includes("대기"));
  server.down.paper = true;                                  // 끝났는데 결과 조회 실패 → 단추를 열지 않고 다시 확인
  server.jobs = [job("passed", {note_run_id: "r1"})]; await sleep(2500);
  out.stale = snap(); server.down.paper = false;
  server.detail = {...server.detail, translations: [{run_id: "r1", status: "passed", translation: true, source: "pipeline"}], default_translation: "r1"};
  await until(() => document.querySelector("#trDoc .tr-row") && !$("trGen").disabled); out.done = snap();
}
"""


# ── 장면 5: 해설 탭의 생성 단추(실제 paper.js·more.js, PDF.js와 작업 실행기는 모의) ──
EXGEN = r"""
const $ = (id) => document.getElementById(id);
const BASE = "__JS__", CASE = "__CASE__", CK = decodeURIComponent(location.pathname.replace(/^\/paper\//, ""));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (f) => { for (let i = 0; i < 120 && !f(); i++) await sleep(50); return f(); };
const vis = (e) => !!e && e.getBoundingClientRect().width > 0 && e.getBoundingClientRect().height > 0;
const phone = matchMedia("(max-width: 760px), (max-width: 900px) and (max-height: 500px)").matches;
const job = (status, extra = {}) => ({id: "j1", citekey: CK, op: "explain", status, created: "2026-12-01T00:00:00", started: "2026-12-01T00:00:00", stage: "explain", attempt: 1, ...extra});
const server = {jobs: CASE === "running" ? [job("running")] : [], posts: 0, refuse: false, mindmap: [],
  detail: {citekey: CK, title: "T", pdf: CASE !== "nopdf", pdf_available: CASE !== "nopdf", runs: [], default_run: CASE === "note" ? "r1" : null,
    translations: [], default_translation: null, translate_source: "pipeline"}};
const stopped = (status, run) => { server.jobs = [job(status)]; server.detail.runs = [{run_id: "20261201-000000-ck-explain", status: run, failure_code: "check_failed", failure_detail: "자세한 이유 ".repeat(20)}]; };
const note = {run: {citekey: CK, source: "pipeline", status: "passed"}, title: "T", frontmatter: {check: "passed"}, stats: {}, warnings: [], preface_html: "",
  sections: [{id: "sec1", heading: "1. 기본정보", html: "<p>본문</p>"}]};
const reply = (data, status = 200) => new Response(JSON.stringify(data), {status, headers: {"Content-Type": "application/json"}});
window.fetch = async (url, opt = {}) => {
  const u = String(url);
  if (opt.method === "POST" && u === "/api/jobs") {
    server.posts++; server.sent = opt.body; await sleep(150);
    if (server.refuse) return reply({error: "기록 폴더를 쓸 수 없습니다"}, 503);
    server.jobs = [job("queued")]; return reply(server.jobs[0], 201);
  }
  if (opt.method === "POST" && u.includes("/cancel")) { stopped("cancelled", "interrupted"); return reply({}); }
  if (u === "/api/jobs") return reply({jobs: server.jobs});
  if (u.startsWith("/api/papers/")) return reply(server.detail);
  if (u.startsWith("/api/notes/")) return reply(note);
  if (u.startsWith("/api/mindmap/")) server.mindmap.push(u);
  return new Promise(() => {});                              // 나머지(조교·튜터·읽음)는 이 시험과 무관
};
window.pdfjsViewer = {EventBus: class { on() {} }, PDFLinkService: class { setViewer() {} setDocument() {} }, PDFViewer: class { setDocument() {} }, LinkTarget: {BLANK: 2}};
window.pdfjsLib = {GlobalWorkerOptions: {}, getDocument: () => ({promise: Promise.resolve({})})};
await import(BASE + "more.js");
await import(BASE + "paper.js");
const btn = () => $("exGenBody");
const snap = () => {
  const b = btn(), r = b && b.getBoundingClientRect();
  const s = {body: vis(b), disabled: b ? b.disabled : null, label: b ? b.textContent : null, h: r ? Math.round(r.height) : null, bottom: r ? Math.round(r.bottom) : null,
    title: ($("exEmptyTitle") || {}).textContent || null, text: $("note").textContent, status: $("exStatus").hidden ? "" : $("exStatus").textContent,
    top: Math.round($("noteScroll").getBoundingClientRect().top), width: document.documentElement.scrollWidth, posts: server.posts};
  if (phone) {
    $("moreBtn").click();
    const items = [...$("moreBox").querySelectorAll("button, a, select, label")].filter(vis);
    s.more = {n: items.length, texts: items.map((e) => e.textContent.trim())};
    $("moreBtn").click();
  }
  return s;
};
await until(() => (CASE === "note" ? document.querySelector("#note section") : CASE === "nopdf" ? $("exEmptyTitle") : CASE === "running" ? $("exStatus").textContent : btn() && !btn().disabled));
await sleep(100);
out.first = snap();
if (CASE === "running") {                                     // 다른 탭에 갔다 와도 유지
  $("tabTranslate").click(); $("tabExplain").click(); await sleep(2300); out.back = snap();
}
if (CASE === "nopdf") { btn().click(); await sleep(300); out.clicked = server.posts; }
if (CASE === "main") {
  server.refuse = true; btn().click(); await until(() => !$("exEmptyError").hidden && !btn().disabled);
  out.refused = {error: $("exEmptyError").textContent, ...snap()};
  server.refuse = false; server.posts = 0;
  btn().click(); btn().click(); btn().click();                // 빠르게 여러 번
  await until(() => btn().hidden); out.queued = {sent: server.sent, ...snap()};
  server.jobs = [job("running")]; await until(() => $("exEmptyTitle").textContent.includes("만드는")); out.running = snap();
  stopped("failed", "failed"); await until(() => !btn().hidden); out.failed = snap();
  btn().click(); await until(() => btn().hidden);
  await until(() => $("exStatus").querySelector("button")); $("exStatus").querySelector("button").click();   // 취소
  await until(() => !btn().hidden); out.cancelled = snap();
  btn().click(); await until(() => btn().hidden);
  server.jobs = [job("failed", {run_id: null, message: "입력 오류: PDF 없음"})];   // run 없이 끝난 실패
  await until(() => !btn().hidden); await sleep(100); out.norun = {error: $("exEmptyError").textContent, shown: vis($("exEmptyError")), ...snap()};
  btn().click(); await until(() => btn().hidden);
  server.jobs = [job("passed", {note_run_id: "r2"})]; server.detail = {...server.detail, default_run: "r2", runs: [{run_id: "r2", status: "passed"}]};
  await until(() => document.querySelector("#note section"));
  await sleep(100);
  out.done = {export: !$("exportBtn").hidden, ...snap()};
  $("panelExplain").hidden = true; $("panelMindmap").hidden = false; await sleep(100);
  out.mindmap = server.mindmap;
}
"""


# ── 장면 6: 결과가 있을 때의 "다시 생성"(실제 paper.js·translate.js·reader.js·more.js, 모의 작업 실행기) ──
REGEN = r"""
const $ = (id) => document.getElementById(id);
const BASE = "__JS__", CASE = "__CASE__", CK = decodeURIComponent(location.pathname.replace(/^\/paper\//, ""));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (f) => { for (let i = 0; i < 120 && !f(); i++) await sleep(50); return f(); };
const vis = (e) => !!e && e.getBoundingClientRect().width > 0 && e.getBoundingClientRect().height > 0;
const phone = matchMedia("(max-width: 760px), (max-width: 900px) and (max-height: 500px)").matches;
const [kind, exState, pdf, trState, trPdf] = CASE.split(":");            // state:<해설>:<PDF>:<번역>:<번역 PDF> 또는 흐름 이름
const tr = kind === "translate" || kind === "running-tr";
const job = (status, extra = {}) => ({id: "j1", citekey: CK, op: tr ? "translate" : "explain", status, created: "2026-12-01T00:00:00", started: "2026-12-01T00:00:00",
  stage: tr ? "glossary" : "explain", attempt: 1, chunks: {chunks_total: 3}, ...extra});
const ex = (id, status = "passed") => ({run_id: id, status, note: status === "passed", created: "2026-12-01T00:00:00", failure_code: status === "passed" ? null : "check_failed"});
const tx = (id, status = "passed") => ({run_id: id, status, translation: status === "passed", source: "pipeline", created: "2026-12-01T00:00:00", progress: {}});
const runs = {passed: [ex("r1")], failed: [ex("r0", "failed")], none: []}[exState || "passed"];
const trs = {passed: [tx("t1")], none: [], interrupted: [tx("t0", "interrupted")]}[trState || "passed"];
const server = {jobs: kind.startsWith("running") ? [job("running")] : [], posts: 0, cancels: 0, sent: null, exports: [],
  detail: {citekey: CK, title: "T", pdf: pdf !== "0", pdf_available: trPdf !== "0", runs, default_run: runs.find((r) => r.status === "passed")?.run_id || null,
    translations: trs, default_translation: trs.find((r) => r.status === "passed")?.run_id || null, translate_source: "pipeline"}};
const reply = (data, status = 200) => new Response(JSON.stringify(data), {status, headers: {"Content-Type": "application/json"}});
window.fetch = async (url, opt = {}) => {
  const u = String(url);
  if (opt.method === "POST" && u === "/api/jobs") { server.posts++; server.sent = opt.body; await sleep(150); server.jobs = [job("queued")]; return reply(server.jobs[0], 201); }
  if (opt.method === "POST" && u.endsWith("/cancel")) { server.cancels++; server.jobs = [job("cancelled")]; return reply({}); }
  if (opt.method === "POST" && u.endsWith("/export")) { server.exports.push(u); return reply({action: "exported", path: "/v/x.md"}); }
  if (u === "/api/jobs") return reply({jobs: server.jobs});
  if (u.startsWith("/api/papers/")) return reply(server.detail);
  if (u.startsWith("/api/notes/")) { const id = u.split("/").pop(); return reply({run: {citekey: CK, source: "pipeline", status: "passed"}, title: "T", frontmatter: {check: "passed"}, stats: {}, warnings: [], preface_html: "",
    sections: [{id: "sec1", heading: "1. 기본정보", html: `<p>본문 ${id}</p>`}]}); }
  if (u.startsWith("/api/translations/")) { const id = u.split("/").pop(); return reply({run: {citekey: CK}, citekey: CK, title: "T", check: "passed", pages: 1, totals: {}, stats: {}, glossary: [], warnings: [], reading_order: {},
    paragraphs: [{id: "p1", page: 1, pages: [1], kind: "text", src: "s", ko: `번역 ${id}`}]}); }
  return new Promise(() => {});
};
window.pdfjsViewer = {EventBus: class { on() {} }, PDFLinkService: class { setViewer() {} setDocument() {} }, PDFViewer: class { setDocument() {} }, LinkTarget: {BLANK: 2}};
window.pdfjsLib = {GlobalWorkerOptions: {}, getDocument: () => ({promise: Promise.resolve({})})};
await import(BASE + "more.js");
await import(BASE + "paper.js");
const top = () => $(tr ? "trGen" : "exRegen");
const offered = (e) => {                                      // 넓은 화면은 도구줄, 휴대폰은 ⋯ 안
  if (!phone) return vis(e);
  $("moreBtn").click(); const on = vis(e); $("moreBtn").click(); return on;
};
const open = () => { if (phone) $("moreBtn").click(); top().click(); };
const sheetOpen = () => !$("sheet").hidden;
const statusBox = () => $(tr ? "trStatus" : "exStatus");
// 화면이 작업을 받아 그렸는지(서버 흉내의 jobs만 보면 POST 응답 전이라 옛 상태 줄의 "이어 하기"가 남아 있다)
const shownJob = (status) => until(() => statusBox().dataset.view?.startsWith(`job:j1:${status}:`));
const snap = () => ({ck: CK, top: Math.round($(tr ? "trScroll" : "noteScroll").getBoundingClientRect().top), bar: vis($("secBar")), posts: server.posts, cancels: server.cancels, sheet: sheetOpen(), disabled: top().disabled, label: top().textContent, offered: offered(top()), note: $("note").textContent, doc: $("trDoc").textContent,
  status: $(tr ? "trStatus" : "exStatus").hidden ? "" : $(tr ? "trStatus" : "exStatus").textContent, width: document.documentElement.scrollWidth});
if (kind === "state") {
  await until(() => (server.detail.default_run ? document.querySelector("#note section") : $("exGenBody")));
  await sleep(300);
  out.ex = {regen: offered($("exRegen")), body: vis($("exGenBody"))};
  $("tabTranslate").click(); await sleep(200);
  out.tr = {top: offered($("trGen")), label: $("trGen").textContent, body: vis($("trGenBody")),
    resume: [...$("trStatus").querySelectorAll("button")].some((b) => b.textContent === "이어 하기")};
} else {
  await until(() => document.querySelector(tr ? "#trDoc .tr-row" : "#note section"));
  if (tr) $("tabTranslate").click();
  if (kind.startsWith("running")) await shownJob("running");
  await sleep(300);
  out.first = snap();
  if (!kind.startsWith("running")) {
    open(); await sleep(400);
    const acts = [...$("sheetRegen").querySelectorAll("button")], r = $("sheet").querySelector(".sheet").getBoundingClientRect();
    out.ask = {shown: vis($("sheetRegen")), title: $("sheetTitle").textContent, text: $("regenText").textContent, h: acts.map((b) => Math.round(b.getBoundingClientRect().height)),
      inside: r.left >= -0.5 && r.right <= innerWidth + 0.5 && r.bottom <= innerHeight + 0.5, ...snap()};
    acts[0].click(); await sleep(300); out.no = [snap()];                                                    // 취소
    open(); document.dispatchEvent(new KeyboardEvent("keydown", {key: "Escape", bubbles: true})); await sleep(300); out.no.push(snap());
    open(); $("sheet").querySelector(".sheet-back").click(); await sleep(300); out.no.push(snap());
    const yes = async () => { open(); $("regenGo").click(); await shownJob("queued"); };
    open(); $("regenGo").click(); $("regenGo").click(); $("regenGo").click();                                 // 연달아
    await sleep(50); top().click();                                                                          // 요청 중에는 막혀 있다
    await shownJob("queued"); out.yes = {sent: server.sent, ...snap()};
    server.jobs = [job("running")]; await shownJob("running"); out.running = snap();
    server.jobs = [job("failed")];
    if (tr) server.detail = {...server.detail, translations: [tx("t2", "failed"), tx("t1")]}; else server.detail = {...server.detail, runs: [ex("r2", "failed"), ex("r1")]};
    await until(() => !top().disabled); await sleep(100);
    out.failed = {resume: [...$("trStatus").querySelectorAll("button")].some((b) => b.textContent === "이어 하기"), ...snap()};
    await yes(); [...statusBox().querySelectorAll("button")].find((b) => b.textContent === "취소").click();                  // 상태 줄의 취소
    await until(() => !top().disabled); await sleep(100); out.cancelled = snap();
    await yes(); server.jobs = [job("failed", {run_id: null, message: "입력 오류: 시험"})];
    await until(() => !top().disabled); await sleep(100); out.norun = snap();
    await yes(); server.jobs = [job("passed", {note_run_id: "n9"})];
    if (tr) server.detail = {...server.detail, translations: [tx("n9"), tx("t1")], default_translation: "n9"};
    else server.detail = {...server.detail, runs: [ex("n9"), ex("r1")], default_run: "n9"};
    await until(() => $(tr ? "trDoc" : "note").textContent.includes("n9")); await sleep(200);
    const sel = $(tr ? "trRun" : "runSelect");
    out.done = {select: [sel.hidden, sel.options.length, sel.value], ...snap()};
    if (!tr) { $("exportBtn").click(); await sleep(200); out.exports = server.exports; }
  }
}
"""


def run_page(chrome, html_name, script, extra=(), sizes=SIZES_M, prefix="pw-mobile-"):
    tmp = tempfile.TemporaryDirectory(prefix=prefix, ignore_cleanup_errors=True)
    html = page_of(html_name) if html_name else "<!doctype html><html><head><meta charset='utf-8'></head><body></body></html>"
    script = (script.replace("__JS__", JS).replace("__THEME__", (STATIC / "js" / "theme.js").as_uri()).replace("__CSS__", CSS))
    (Path(tmp.name) / "page.html").write_text(html.replace("</body>", scene_module(script) + "</body>"), "utf-8")
    try:
        return run_outer(chrome, Path(tmp.name), ("--allow-file-access-from-files", *extra), sizes=sizes, timeout=240)
    finally:
        tmp.cleanup()


@unittest.skipUnless(find_chrome(), "Chrome 없음")
class MobileUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        chrome = find_chrome()
        cls.paper = run_page(chrome, "paper.html", PAPER)
        cls.cards = run_page(chrome, "index.html", CARDS)
        cls.theme = run_page(chrome, None, THEME, sizes=[(390, 844)])
        cls.theme_os = [run_page(chrome, None, THEME, (f"--blink-settings=preferredColorScheme={v}",), sizes=[(390, 844)]) for v in (0, 1)]

    def each(self, res, sizes=SIZES_M):
        self.assertEqual(sorted(res), sorted(f"{w}x{h}" for w, h in sizes))
        for key, r in res.items():
            self.assertNotIn("error", r, f"{key}: {r.get('error')}")
        return [(r, r["vp"][0], r["vp"][1]) for r in res.values()]

    # ── 읽던 위치 ──
    def test_position_is_restored_saved_and_bad_values_are_ignored(self):
        for r, w, h in self.each(self.paper):
            with self.subTest(size=(w, h)):
                self.assertEqual(r["restore"]["id"], "sec4")
                self.assertAlmostEqual(r["restore"]["ratio"], 0.5, delta=0.06)
                self.assertEqual(r["saved"]["note"]["id"], "sec2")                 # 스크롤한 자리를 적고
                self.assertEqual(r["saved"]["tr"], {"id": "p40", "r": 0.5})        # 번역 칸의 값은 그대로 둔다
                self.assertEqual(r["bad"], [0] * 8)                                # 깨진·맞지 않는 값은 맨 위
                self.assertEqual(r["blocked"], "ok")                               # 저장소가 막혀도 던지지 않는다

    def test_translation_position_is_restored_when_tab_first_shown_and_saved(self):
        for r, w, h in self.each(self.paper):
            with self.subTest(size=(w, h)):
                self.assertEqual(r["tr"]["rows"], 60)
                self.assertEqual(r["tr"]["restore"]["id"], "p40")                  # 숨은 탭이었다가 보이면 읽던 문단으로
                self.assertAlmostEqual(r["tr"]["restore"]["ratio"], 0.5, delta=0.08)
                self.assertEqual(r["tr"]["saved"]["tr"]["id"], "p10")
                self.assertEqual(r["tr"]["note_before"]["id"], "sec3")
                self.assertEqual(r["tr"]["saved"]["note"], r["tr"]["note_before"])   # 번역 자리를 저장해도 해설 자리는 그대로

    # ── 읽기 설정 ──
    def test_reading_settings_follow_old_and_bad_stored_values_and_stay_in_sync(self):
        for r, w, h in self.each(self.paper):
            with self.subTest(size=(w, h)):
                c = r["choice"]
                self.assertEqual((c["fs"], c["lh"]), ("m", "n"))                   # pw.fontSize=1.15·엉뚱한 줄 간격 → 보통
                self.assertEqual(c["fs_pressed"], ["010", "010"])
                a = c["after"]
                self.assertEqual((a["fs"], a["lh"], a["stored"], a["var"]), ("l", "w", ["l", "w"], "2"))
                self.assertEqual(a["fs_pressed"], ["001", "001"])                  # 위 막대와 시트가 같이 바뀐다
                self.assertAlmostEqual(a["px"], (17 if w <= PHONE else 16) * 1.15, delta=0.2)

    def test_aa_button_and_sheet_on_phones_only_and_fit(self):
        for r, w, h in self.each(self.paper):
            with self.subTest(size=(w, h)):
                if not is_phone(w, h):
                    self.assertEqual(set(r["aa"].values()), {"none"})              # 넓은 화면은 단추가 없다
                    self.assertFalse(r["sec"]["shown"])                            # 지금 절 줄도 없다
                    continue
                self.assertEqual(r["aa"], {"Explain": "flex", "Translate": "flex", "Assistant": "none"})    # 떠 있는 단추는 계산값이 flex
                s = r["sheet"]
                self.assertTrue(s["open"] and s["aa"] and not s["toc"] and s["focus"] and s["inside"], s)
                self.assertEqual(s["expanded"], "true")
                self.assertFalse(s["mode_row"], "번역 보기 방식은 번역 탭에서만")
                self.assertTrue(s["mode_row_translate"])
                self.assertEqual(s["closed"], {"hidden": True, "expanded": "false", "focus_back": True})
                self.assertTrue(s["back_closed"])
                self.assertLessEqual(s["h"], s["vh"] * 0.7 + 2)
                self.assertLessEqual(s["width"], w)

    # ── 지금 절 줄 ──
    def test_section_bar_shows_current_section_lists_sections_and_keeps_top_within_20_percent(self):
        for r, w, h in self.each(self.paper):
            with self.subTest(size=(w, h)):
                if not is_phone(w, h):
                    continue
                s, t = r["sec"], r["toc"]
                self.assertTrue(s["shown"])
                self.assertEqual(s["h"], 36 if h >= 640 and h > w else s["h"])      # 낮은 화면은 20%에 맞게 줄어든다
                self.assertLessEqual(s["h"], 36)
                self.assertEqual(s["name"], "맨 위")                                # 첫 절 앞(스크롤을 되돌린 뒤)
                self.assertEqual(s["name3"], "3. 절 3")                             # 스크롤을 따라간다
                self.assertLessEqual(s["top"], h * 0.2 if h > w else h - MIN_SCROLL)   # 위 고정 영역 ≤ 20%(가로는 본문 120px 이상)
                self.assertTrue(t["open"] and t["shown"] and t["fits"], t)
                self.assertEqual(t["n"], 6)
                self.assertEqual(t["current"], "3. 절 3")
                self.assertEqual(t["changes"], ["sec5"])                            # 기존 목차 선택 상자의 change로 간다
                self.assertTrue(t["closed"])
                self.assertLessEqual(t["width"], w)

    # ── 번역 ──
    def test_translation_modes_default_by_device_but_follow_the_users_choice(self):
        for r, w, h in self.each(self.paper):
            with self.subTest(size=(w, h)):
                self.assertEqual(r["modes"], ["ko", "pair", "ko", "ko", "pair", "pair"])
                self.assertFalse(r["tr"]["mode_ko_stored_pair"])                   # 저장된 pair는 휴대폰에서도 pair
                k = r["tr"]["after_ko"]
                self.assertEqual((k["ko"], k["stored"], k["pressed"]), (True, "ko", ["01", "10"]))   # 시트에서 골라도 위 막대 묶음이 같이 바뀐다

    def test_per_paragraph_original_toggle(self):
        for r, w, h in self.each(self.paper):
            with self.subTest(size=(w, h)):
                t = r["tr"]
                self.assertEqual(t["before"]["src"], "none")                       # 번역만: 원문은 접혀 있다(넓은 화면도 지금과 같다)
                if not is_phone(w, h):
                    self.assertEqual(t["before"]["orig"], "none")                  # 넓은 화면에는 단추가 없다
                    self.assertEqual(t["pair"]["orig"], "none")
                    continue
                self.assertEqual((t["before"]["orig"], t["before"]["expanded"], t["before"]["text"]), ("flex", "false", "원문"))
                self.assertEqual((t["open"]["show"], t["open"]["src"], t["open"]["expanded"], t["open"]["text"]), (True, "block", "true", "원문 접기"))
                self.assertEqual(t["open"]["jumps"], 0)                            # 원문 단추는 PDF 쪽으로 보내지 않는다
                self.assertEqual(t["keys"], 0)
                self.assertEqual(t["row_click"], [1])                              # 문단 글을 누르면 그 쪽으로
                self.assertTrue(t["kept"])                                         # 다시 그려도 펼친 문단은 유지
                self.assertEqual((t["pair"]["ko"], t["pair"]["orig"], t["pair"]["stored"]), (False, "none", "pair"))
                self.assertLessEqual(t["width"], w)
                self.assertLessEqual(t["body_top"], h * 0.2 if h > w else h - MIN_SCROLL)

    # ── 조교 입력창 ──
    def test_question_box_starts_one_line_grows_to_four_and_cost_line_is_shown(self):
        for r, w, h in self.each(self.paper):
            with self.subTest(size=(w, h)):
                q = r["q"]
                self.assertIn("비용", q["cost_text"])
                self.assertLessEqual(q["width"], w)
                self.assertTrue(q["send_visible"])
                if w <= PHONE:
                    self.assertEqual(q["hs"][0], 44)                                # 한 줄로 시작
                    self.assertLess(q["hs"][0], q["hs"][1])
                    self.assertLess(q["hs"][1], q["hs"][2])
                    self.assertEqual(q["hs"][2], 116)                               # 넉 줄
                    self.assertEqual(q["hs"][3], 116)                               # 그 위는 안에서 스크롤
                    self.assertEqual(q["inline"], "")                               # 비우면 css의 한 줄 높이로
                    self.assertEqual(q["cost"], "block")
                elif w <= 900:
                    self.assertEqual(set(q["hs"]), {64})                            # 태블릿은 지금과 같다
                    self.assertEqual(q["cost"], "block")
                else:
                    self.assertEqual(set(q["hs"]), {64})                            # 데스크톱은 지금과 같다(rows 3·최소 64px)
                    self.assertEqual(q["cost"], "none")
                self.assertEqual(q["rows"], 3)
                self.assertLessEqual(q["form_bottom"], q["vh"])

    # ── 목록 카드 ──
    def test_whole_card_opens_but_buttons_keep_working(self):
        for r, w, h in self.each(self.cards):
            with self.subTest(size=(w, h)):
                self.assertTrue(r["theme_btn"])
                if r["narrow"]:
                    self.assertLessEqual(r["width"], w)                             # 200자 영문 제목도 가로 넘침 없음(넓은 화면의 표 너비는 list.js가 맞춘다)
                c1, c2, c3 = r["cards"]
                if r["narrow"]:
                    for c in (c1, c2, c3):
                        self.assertTrue(c["read"] and c["gen"], c)                  # 읽음·생성 단추는 카드를 덮은 링크 위에서 눌린다
                    for c in (c1, c2):
                        self.assertTrue(c["view"], c)
                        self.assertEqual((c["corner"], c["mid"]), ("p-title", "p-title"), c)    # 카드 어디를 눌러도 제목 링크
                    self.assertNotEqual(c3["corner"], "p-title")                    # 열 수 없는 논문은 덮지 않는다
                else:
                    self.assertNotEqual(c1["mid"], "p-title")                       # 데스크톱 표는 지금과 같다
                    self.assertNotEqual(c1["corner"], "p-title")

    # ── 화면 색 ──
    LIGHT, DARK = "rgb(246, 246, 243)", "rgb(21, 23, 27)"

    def check_theme(self, r):
        """시스템 설정(r["os_dark"], 이 컴퓨터나 모의)이 어떻든: 자동은 시스템을 따르고 밝게·어둡게는 시스템과 무관하다."""
        c, auto = r["cases"], (self.DARK if r["os_dark"] else self.LIGHT)
        self.assertEqual(c["empty"]["start"], [None, auto, "화면 자동"])
        self.assertEqual(c["empty"]["steps"], [["light", self.LIGHT, "화면 밝게"], ["dark", self.DARK, "화면 어둡게"], [None, auto, "화면 자동"]])
        self.assertIsNone(c["empty"]["stored"])                                     # 자동은 값을 지운다
        self.assertEqual(c["stored_dark"]["start"], ["dark", self.DARK, "화면 어둡게"])    # 저장된 값은 처음 그릴 때 적용
        self.assertEqual(c["garbage"]["start"], [None, auto, "화면 자동"])           # 엉뚱한 값은 자동
        self.assertEqual(c["blocked"]["start"], [None, auto, "화면 자동"])
        self.assertEqual([s[:2] for s in c["blocked"]["steps"]], [["light", self.LIGHT], ["dark", self.DARK]])   # 저장소가 막혀도 이번 화면에는 적용

    def test_theme_cycles_auto_light_dark_and_is_remembered(self):
        (r,) = self.each(self.theme, [(390, 844)])[0][:1]
        self.check_theme(r)

    def test_theme_with_light_and_dark_system_settings(self):
        runs = [self.each(x, [(390, 844)])[0][0] for x in self.theme_os]
        if {r["os_dark"] for r in runs} != {True, False}:
            self.skipTest("이 Chrome은 시스템 밝기 모의(--blink-settings=preferredColorScheme)를 따르지 않는다")
        for r in runs:
            self.check_theme(r)                                                      # 시스템이 어두워도 "밝게"는 밝고, 밝아도 "어둡게"는 어둡다

    def test_dark_variable_blocks_are_identical_and_pages_load_theme_first(self):
        css = (STATIC / "css" / "app.css").read_text("utf-8")
        auto = re.search(r'@media \(prefers-color-scheme: dark\) \{\s*:root:not\(\[data-theme="light"\]\) \{(.*?)\}\s*\}', css, re.S).group(1)
        manual = re.search(r':root\[data-theme="dark"\] \{(.*?)\}', css, re.S).group(1)
        norm = lambda s: re.sub(r"\s+", " ", s).strip()
        self.assertEqual(norm(auto), norm(manual))
        self.assertIn("--bg: #15171b", manual)
        for page in ("index", "paper", "reading", "ideas", "settings"):
            html = (STATIC / f"{page}.html").read_text("utf-8")
            self.assertIn('<script src="/static/js/theme.js"></script>', html, page)
            self.assertLess(html.index("theme.js"), html.index("<body"), page)
            self.assertIn("data-theme-cycle", html, page)
        theme = (STATIC / "js" / "theme.js").read_text("utf-8")
        self.assertNotRegex(theme, r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(|fetch\(|https?://")

    def test_phone_query_is_the_same_everywhere(self):
        view = (STATIC / "js" / "view.js").read_text("utf-8")
        query = re.search(r'PHONE_QUERY = "([^"]+)"', view).group(1)
        self.assertIn(f"@media {query} {{", (STATIC / "css" / "app.css").read_text("utf-8"))
        self.assertIn(f'matchMedia("{query}")', (STATIC / "js" / "more.js").read_text("utf-8"))
        for name in ("pos.js", "reader.js"):                                        # 새 화면 코드는 HTML을 만들지 않고 바깥 주소를 부르지 않는다
            self.assertNotRegex((STATIC / "js" / name).read_text("utf-8"), r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(|fetch\(|https?://", name)


@unittest.skipUnless(find_chrome(), "Chrome 없음")
class TranslateButtonTests(unittest.TestCase):
    """번역이 없으면 본문에 "번역 생성" 단추를 두고 휴대폰 ⋯에서는 뺀다. 실행 중·대기 중에는 단추 대신 안내."""

    @classmethod
    def setUpClass(cls):
        chrome = find_chrome()
        cls.res = {c: run_page(chrome, "paper.html", TRGEN.replace("__CASE__", c)) for c in ("main", "running", "nopdf")}

    def each(self, case):
        self.assertEqual(sorted(self.res[case]), sorted(f"{w}x{h}" for w, h in SIZES_M))
        for key, r in self.res[case].items():
            self.assertNotIn("error", r, f"{key}: {r.get('error')}")
            w, h = r["vp"]
            with self.subTest(case=case, size=key):
                yield r, w, h, is_phone(w, h)

    def assert_button(self, s, w, h, phone, disabled=False):
        self.assertEqual((s["body"], s["disabled"], s["top_disabled"], s["title"]), (True, disabled, disabled, "번역이 아직 없습니다"), s)
        self.assertLessEqual(s["width"], w)
        self.assertNotIn("\"번역 생성\"은 오른쪽 위", s["text"])
        if phone:
            self.assertGreaterEqual(s["h"], 44)
            if h > w:
                self.assertLessEqual(s["bottom"], h, "세로 휴대폰에서는 스크롤 없이 보인다")
            self.assertEqual((s["more"]["open"], s["more"]["gen"]), (True, False), s["more"])     # ⋯에는 없다
            self.assertGreater(s["more"]["n"], 0, "빈 메뉴가 열리지 않는다")
        else:
            self.assertTrue(s["top"], "넓은 화면 도구줄 단추는 그대로")

    def assert_busy(self, s, w, phone, title):
        self.assertEqual((s["body"], s["top_disabled"], s["title"]), (False, True, title), s)
        self.assertLessEqual(s["width"], w)
        if phone:
            self.assertFalse(s["more"]["gen"], s["more"])
            self.assertIn("취소", s["more"]["texts"])                                           # 취소 단추는 ⋯에 남는다
        else:
            self.assertTrue(s["top"])

    def test_no_translation_shows_button_and_repeated_presses_send_one_request(self):
        for r, w, h, phone in self.each("main"):
            self.assert_button(r["first"], w, h, phone)
            self.assertFalse(r["first"]["resume"])
            self.assertEqual(r["pressed"], {"disabled": True, "top_disabled": True})
            self.assertEqual(r["queued"]["posts"], 1)
            self.assert_busy(r["queued"], w, phone, "번역이 대기 중입니다")
            self.assert_busy(r["running"], w, phone, "번역을 만드는 중입니다")

    def test_button_returns_after_refusal_failure_and_cancel(self):
        for r, w, h, phone in self.each("main"):
            self.assertEqual(r["refused"]["error"], "기록 폴더를 쓸 수 없습니다")
            self.assertEqual((r["refused"]["body"], r["refused"]["disabled"]), (True, False))
            for state in ("failed", "cancelled"):
                s = r[state]
                self.assertEqual((s["body"], s["disabled"], s["resume"]), (True, False, True), (state, s))
                self.assertLessEqual(s["width"], w)
                if phone:
                    if h > w:
                        self.assertLessEqual(s["bottom"], h, (state, "작은 세로 휴대폰도 첫 화면에 단추가 든다"))
                    self.assertFalse(s["more"]["gen"], s["more"])
                    self.assertIn("이어 하기", s["more"]["texts"])

    def test_state_stays_right_when_requests_fail(self):
        for r, w, h, phone in self.each("main"):
            self.assert_busy(r["taken"], w, phone, "번역을 만드는 중입니다")          # 409: 이미 있는 작업을 보여 준다
            self.assertFalse(r["taken"]["error_shown"])
            self.assertEqual((r["held"]["body"], r["held"]["resume"]), (True, False), r["held"])   # 보류 중엔 "이어 하기" 안내 없음
            self.assert_busy(r["blind"], w, phone, "번역이 대기 중입니다")            # 접수 뒤 조회 실패
            self.assertEqual(r["blind"]["focus"], "trEmptyTitle")                      # 키보드 초점이 사라지지 않는다
            self.assertEqual((r["stale"]["body"], r["stale"]["top_disabled"]), (False, True), r["stale"])

    def test_after_translation_appears_without_reload_the_menu_has_the_button_again(self):
        for r, w, h, phone in self.each("main"):
            d = r["done"]
            self.assertEqual((d["title"], d["body"], d["top"], d["top_disabled"]), (None, False, True, False), d)

    def test_page_opened_while_running_and_without_pdf(self):
        for r, w, h, phone in self.each("running"):
            self.assert_busy(r["first"], w, phone, "번역을 만드는 중입니다")
        for r, w, h, phone in self.each("nopdf"):
            s = r["first"]
            self.assertEqual((s["body"], s["disabled"], r["clicked"]), (True, True, 0), s)
            self.assertIn("PDF가 없어", s["text"])
            self.assertFalse(s["top"])
            self.assertLessEqual(s["width"], w)


@unittest.skipUnless(find_chrome(), "Chrome 없음")
class ExplainButtonTests(unittest.TestCase):
    """해설 탭의 생성 단추는 번역 탭과 같게 동작한다(genflow.js 공용)."""

    @classmethod
    def setUpClass(cls):
        chrome = find_chrome()
        cls.res = {c: run_page(chrome, "paper.html", EXGEN.replace("__CASE__", c)) for c in ("main", "running", "note", "nopdf")}

    def each(self, case):
        self.assertEqual(sorted(self.res[case]), sorted(f"{w}x{h}" for w, h in SIZES_M))
        for key, r in self.res[case].items():
            self.assertNotIn("error", r, f"{key}: {r.get('error')}")
        for key, r in self.res[case].items():
            w, h = r["vp"]
            yield key, r, w, h, is_phone(w, h)

    def check_layout(self, s, w, h, phone, where):
        self.assertLessEqual(s["width"], w, where)
        if phone and h > w:
            self.assertLessEqual(s["top"], h * 0.2, (where, "위 고정 영역"))

    def assert_button(self, s, w, h, phone, where):
        self.assertEqual((s["body"], s["disabled"], s["label"], s["title"]), (True, False, "해설 생성", "해설이 아직 없습니다"), (where, s))
        self.assertIn("AI(기본 Claude", s["text"], where)
        self.check_layout(s, w, h, phone, where)
        if phone:
            self.assertGreaterEqual(s["h"], 44, where)
            if h > w:
                self.assertLessEqual(s["bottom"], h, (where, "첫 화면에 단추"))
            self.assertFalse([t for t in s["more"]["texts"] if "생성" in t], (where, "⋯에는 생성 단추가 없다"))
            self.assertGreater(s["more"]["n"], 0, where)

    def assert_busy(self, s, w, h, phone, title, where):
        self.assertEqual((s["body"], s["title"]), (False, title), (where, s))
        self.assertTrue(s["status"].startswith(("실행 중", "대기")), (where, s["status"]))
        self.check_layout(s, w, h, phone, where)
        if phone:
            self.assertIn("취소", s["more"]["texts"], where)

    def test_no_explanation_queue_run_and_repeated_presses(self):
        for key, r, w, h, phone in self.each("main"):
            self.assert_button(r["first"], w, h, phone, key)
            self.assertEqual(r["first"]["status"], "", key)
            self.assertEqual(r["queued"]["posts"], 1, key)
            self.assertEqual(json.loads(r["queued"]["sent"])["citekey"] is not None, True, key)
            self.assertNotIn("op", json.loads(r["queued"]["sent"]), key)               # 해설 요청은 지금까지와 같다
            self.assert_busy(r["queued"], w, h, phone, "해설이 대기 중입니다", key)
            self.assert_busy(r["running"], w, h, phone, "해설을 만드는 중입니다", key)
            self.assertIn("해설 생성·점검", r["running"]["status"], key)

    def test_button_returns_after_refusal_failure_and_cancel(self):
        for key, r, w, h, phone in self.each("main"):
            self.assertEqual((r["refused"]["error"], r["refused"]["body"], r["refused"]["disabled"]), ("기록 폴더를 쓸 수 없습니다", True, False), key)
            for state, badge in (("failed", "실패"), ("cancelled", "중단")):
                self.assert_button(r[state], w, h, phone, (key, state))
                self.assertIn(badge, r[state]["status"], (key, state))
                self.assertIn("check_failed", r[state]["status"], (key, state))

    def test_failure_without_a_run_shows_the_reason(self):
        for key, r, w, h, phone in self.each("main"):
            s = r["norun"]
            self.assertEqual((s["shown"], s["error"], s["body"], s["disabled"]), (True, "입력 오류: PDF 없음", True, False), (key, s))
            self.assertLessEqual(s["width"], w, key)

    def test_finished_explanation_shows_without_reload(self):
        for key, r, w, h, phone in self.each("main"):
            d = r["done"]
            self.assertEqual((d["title"], d["body"], d["status"], d["export"]), (None, False, "", True), (key, d))
            self.assertIn("본문", d["text"], key)
            self.assertEqual(r["mindmap"], ["/api/mindmap/r2"], key)                     # 마인드맵도 새 해설을 쓴다

    def test_opened_while_running_existing_note_and_without_pdf(self):
        for key, r, w, h, phone in self.each("running"):                                # 실행 중 새로고침
            self.assert_busy(r["first"], w, h, phone, "해설을 만드는 중입니다", key)
            self.assert_busy(r["back"], w, h, phone, "해설을 만드는 중입니다", (key, "탭을 갔다 옴"))
        for key, r, w, h, phone in self.each("note"):
            s = r["first"]
            self.assertEqual((s["title"], s["body"], s["status"]), (None, False, ""), (key, s))
        for key, r, w, h, phone in self.each("nopdf"):
            s = r["first"]
            self.assertEqual((s["body"], s["disabled"], r["clicked"]), (True, True, 0), (key, s))
            self.assertIn("PDF가 없어", s["text"], key)
            self.assertLessEqual(s["width"], w, key)


REGEN_STATES = (("passed", 1, "passed", 1), ("passed", 0, "passed", 1), ("failed", 1, "none", 1), ("failed", 0, "none", 0),
                ("none", 1, "interrupted", 1), ("none", 0, "interrupted", 0))                 # 해설, PDF(citekey), 번역, 번역에 쓸 PDF
REGEN_SIZES = [(390, 844), (360, 640), (1440, 900)]


@unittest.skipUnless(find_chrome(), "Chrome 없음")
class RegenerateTests(unittest.TestCase):
    """통과한 결과가 있으면 "다시 생성"(휴대폰은 ⋯ 안)이고 한 번 확인받은 뒤에만 요청한다. 실패·취소해도 보던 결과가 남는다."""

    @classmethod
    def setUpClass(cls):
        chrome = find_chrome()
        cases = ["explain", "translate", "running", "running-tr"] + ["state:%s:%d:%s:%d" % s for s in REGEN_STATES]
        cls.res = {c: run_page(chrome, "paper.html", REGEN.replace("__CASE__", c), sizes=REGEN_SIZES) for c in cases}

    def each(self, case):
        self.assertEqual(sorted(self.res[case]), sorted(f"{w}x{h}" for w, h in REGEN_SIZES))
        for key, r in self.res[case].items():
            self.assertNotIn("error", r, f"{case} {key}: {r.get('error')}")
            w, h = r["vp"]
            yield r, w, is_phone(w, h)

    def test_buttons_follow_the_results_there_are(self):
        for ex, pdf, trs, tr_pdf in REGEN_STATES:
            for r, _, phone in self.each("state:%s:%d:%s:%d" % (ex, pdf, trs, tr_pdf)):
                self.assertEqual(r["ex"], {"regen": ex == "passed" and bool(pdf), "body": ex != "passed"}, r)
                again = trs == "passed"
                self.assertEqual(r["tr"], {"top": bool(tr_pdf) and (again or not phone), "label": "번역 다시 생성" if again else "번역 생성",
                                           "body": not again, "resume": trs == "interrupted"}, r)

    def test_confirmed_once_and_old_result_stays(self):
        for case, noun, old in (("explain", "해설", "본문 r1"), ("translate", "번역", "번역 t1")):
            field = "note" if case == "explain" else "doc"
            for r, w, phone in self.each(case):
                self.assertEqual((r["first"]["offered"], r["first"]["label"], r["first"]["posts"]), (True, f"{noun} 다시 생성", 0), r["first"])
                ask = r["ask"]
                self.assertEqual((ask["shown"], ask["title"], ask["posts"], ask["inside"]), (True, f"{noun} 다시 생성", 0, True), ask)
                for word in (f"이미 통과한 {noun}", "비용"):
                    self.assertIn(word, ask["text"])
                self.assertTrue(all(h >= 44 for h in ask["h"]), ask["h"])
                self.assertEqual([(s["posts"], s["sheet"]) for s in r["no"]], [(0, False)] * 3, "취소·Esc·바깥")
                self.assertEqual((r["yes"]["posts"], r["yes"]["disabled"], r["yes"]["sheet"]), (1, True, False), r["yes"])
                self.assertEqual(json.loads(r["yes"]["sent"]), {"citekey": r["yes"]["ck"]} | ({"op": "translate"} if case == "translate" else {}))
                for stage in ("yes", "running", "failed", "cancelled", "norun"):
                    self.assertIn(old, r[stage][field], (stage, r[stage]))
                    self.assertLessEqual(r[stage]["width"], w, stage)
                self.assertIn("실패", r["failed"]["status"])
                self.assertEqual(r["failed"]["resume"], case == "translate")
                self.assertEqual(r["cancelled"]["cancels"], 1, r["cancelled"])
                self.assertIn("입력 오류: 시험", r["norun"]["status"])
                self.assertIn("n9", r["done"][field])
                self.assertEqual(r["done"]["select"], [False, 2, "n9"])
                self.assertEqual((r["done"]["label"], r["done"]["disabled"], r["done"]["posts"]), (f"{noun} 다시 생성", False, 4), r["done"])
                if case == "explain":
                    self.assertEqual(r["exports"], ["/api/runs/n9/export"], "내보내기는 새 해설 하나만")

    def test_progress_survives_reload(self):
        for case, old, field, stage in (("running", "본문 r1", "note", "해설 생성·점검"), ("running-tr", "번역 t1", "doc", "용어집")):
            for r, _, phone in self.each(case):
                s = r["first"]
                if phone:                                          # 상태 줄이 있어도 위 고정 영역은 화면의 20% 이하
                    self.assertLessEqual(s["top"], r["vp"][1] * 0.2, s)
                    self.assertFalse(s["bar"], s)
                self.assertIn(stage, s["status"])
                self.assertIn(old, s[field])
                self.assertEqual((s["disabled"], s["posts"]), (True, 0), s)


if __name__ == "__main__":
    unittest.main()
